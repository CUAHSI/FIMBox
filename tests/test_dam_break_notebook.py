import builtins
import io
import json
import math
import tempfile
import unittest
from contextlib import redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx

NOTEBOOK = Path(__file__).resolve().parents[1] / "notebooks" / "dam-break" / "oroville_dam_break.ipynb"
NEEDS_NOTEBOOK_ENV = unittest.skipUnless(
    all(find_spec(name) for name in ("geopandas", "contextily", "dataretrieval", "matplotlib", "pynhd", "pygeohydro", "shapely")),
    "run with: pixi run -e notebooks python -m unittest tests.test_dam_break_notebook",
)

# Four consecutive reaches of about 0.85 km each, running west along one latitude.
REACH_COORDINATES = {
    101: [[-121.490, 39.53], [-121.500, 39.53]],
    102: [[-121.500, 39.53], [-121.510, 39.53]],
    103: [[-121.510, 39.53], [-121.520, 39.53]],
    104: [[-121.520, 39.53], [-121.530, 39.53]],
}
# Two HUC-8 watersheds: the midpoints of reaches 101-102 fall in the first, 103-104 in the second.
WATERSHEDS = {
    "11111111": [[-121.512, 39.5], [-121.480, 39.5], [-121.480, 39.6], [-121.512, 39.6], [-121.512, 39.5]],
    "22222222": [[-121.540, 39.5], [-121.512, 39.5], [-121.512, 39.6], [-121.540, 39.6], [-121.540, 39.5]],
}
STREAMING_HUCS = ("11111111", "22222222", "33333333")  # HUC-8s the fake dataset's dataset-info.txt lists
SERVER_ERROR_HUC8 = "33333333"  # listed, but the fake HydroShare answers it with HTTP 500
# Reach 104 has no rating curve, like the reaches the streaming dataset leaves out.
RATING_CURVES = {
    "11111111": ["101", "102", "102"],
    "22222222": ["103"],
}


def flowlines(comids):
    """Builds the GeoDataFrame pynhd's NLDI.navigate_byloc returns."""
    import geopandas as gpd
    from shapely.geometry import LineString

    return gpd.GeoDataFrame(
        {"nhdplus_comid": list(comids)},
        geometry=[LineString(REACH_COORDINATES[comid]) for comid in comids], crs=4326,
    )


def watersheds(hucs):
    """Builds the GeoDataFrame pygeohydro's WBD.bygeom returns."""
    import geopandas as gpd
    from shapely.geometry import Polygon

    return gpd.GeoDataFrame(
        {"huc8": list(hucs)}, geometry=[Polygon(WATERSHEDS[huc8]) for huc8 in hucs], crs=4326,
    )


class _Response:
    """A minimal context-managed response, like the one urllib.request.urlopen returns."""

    def __init__(self, body):
        self.body = body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class Services:
    """Stands in for pynhd (NLDI), pygeohydro (WBD) and the HydroShare streaming dataset."""

    def __init__(self, comids=(101, 102, 103, 104), hucs=("11111111", "22222222"), nldi_error=None):
        self.comids = comids
        self.hucs = hucs
        self.nldi_error = nldi_error
        self.nldi_calls = []
        self.wbd_calls = []
        self.read_urls = []  # (url, timeout) of every download

    def navigate_byloc(self, coords, navigation, source, distance=500, **kwargs):
        self.nldi_calls.append({"coords": coords, "navigation": navigation, "source": source, "distance": distance, **kwargs})
        if self.nldi_error:
            raise self.nldi_error
        return flowlines(self.comids)

    def bygeom(self, geometry, *args, **kwargs):
        self.wbd_calls.append(geometry)
        return watersheds(self.hucs)

    def dataset_info(self, listed=STREAMING_HUCS, version="4.5.2.11"):
        header = f"format=fimbox-hand-stream\nfim_version={version}\nhuc_count={len(listed)}\nhucs:\n"
        return (header + "\n".join(listed) + "\n").encode()

    def urlopen(self, url, timeout=None):
        """Stands in for urllib.request.urlopen on the streaming dataset's two kinds of file."""
        import io
        import pandas as pd
        from urllib.error import HTTPError

        self.read_urls.append((url, timeout))
        if url.endswith("/dataset-info.txt"):
            body = self.dataset_info()
        else:
            huc8 = url.split("/")[-2]
            if huc8 == SERVER_ERROR_HUC8:
                raise HTTPError(url, 500, "Internal Server Error", {}, None)
            buffer = io.BytesIO()
            pd.DataFrame({"feature_id": RATING_CURVES[huc8], "hydroid": range(len(RATING_CURVES[huc8]))}).to_parquet(buffer)
            body = buffer.getvalue()
        return _Response(body)

    def patches(self):
        """Patches the library entry points the notebook's setup cell imports."""
        from contextlib import ExitStack

        stack = ExitStack()
        # The notebook keeps the names it imported during setup, so these mocks look the
        # fake's methods up on every call; replacing a method on the fake then takes effect.
        nldi = MagicMock()
        nldi.return_value.navigate_byloc.side_effect = lambda *args, **kwargs: self.navigate_byloc(*args, **kwargs)
        wbd = MagicMock()
        wbd.return_value.bygeom.side_effect = lambda *args, **kwargs: self.bygeom(*args, **kwargs)
        stack.enter_context(patch("pynhd.NLDI", nldi))
        stack.enter_context(patch("pygeohydro.WBD", wbd))
        stack.enter_context(patch("urllib.request.urlopen", lambda *args, **kwargs: self.urlopen(*args, **kwargs)))
        return stack


class DamBreakNotebookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.notebook = json.loads(NOTEBOOK.read_text())
        cls.sources = {
            cell["id"]: "".join(cell["source"])
            for cell in cls.notebook["cells"] if cell["cell_type"] == "code"
        }

    def test_code_compiles(self):
        for cell_id, source in self.sources.items():
            compile(source, cell_id, "exec")

    def test_no_saved_outputs_or_execution_counts(self):
        for cell in self.notebook["cells"]:
            if cell["cell_type"] == "code":
                self.assertEqual(cell["outputs"], [], cell["id"])
                self.assertIsNone(cell["execution_count"], cell["id"])

    def test_notebook_names_the_pixi_environment_and_avoids_pip_installs(self):
        self.assertIn("pixi run -e notebooks jupyter lab", self.sources["setup"])
        for source in self.sources.values():
            self.assertNotIn("%pip", source)

    def test_the_flow_section_states_what_the_single_flow_ignores(self):
        text = next("".join(cell["source"]) for cell in self.notebook["cells"] if cell["id"] == "flow-md").lower()
        for phrase in ("attenuation", "tributary", "real breach", "peak_flow_cms", "11407000"):
            self.assertIn(phrase, text)


@NEEDS_NOTEBOOK_ENV
class DamBreakHelperTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import matplotlib

        matplotlib.use("Agg")
        notebook = json.loads(NOTEBOOK.read_text())
        cls.sources = {
            cell["id"]: "".join(cell["source"])
            for cell in notebook["cells"] if cell["cell_type"] == "code"
        }

    def namespace(self, services=None, **overrides):
        """Runs the setup, config and helper cells with the services patched, like a fresh kernel."""
        namespace = {}
        with (services or Services()).patches():
            for cell_id in ("setup", "config", "helpers"):
                exec(self.sources[cell_id], namespace)
        namespace.update(overrides)
        return namespace

    def run_cells(self, services, cell_ids=("trace", "coverage"), **overrides):
        namespace = self.namespace(services, **overrides)
        output = io.StringIO()
        with services.patches(), redirect_stdout(output):
            for cell_id in cell_ids:
                exec(self.sources[cell_id], namespace)
        return namespace, output.getvalue()

    def test_missing_dependencies_name_the_pixi_environment(self):
        real_import = builtins.__import__

        def block_contextily(name, *args, **kwargs):
            if name == "contextily":
                raise ImportError("blocked")
            return real_import(name, *args, **kwargs)

        with patch("builtins.__import__", block_contextily):
            with self.assertRaisesRegex(RuntimeError, r"pixi run -e notebooks jupyter lab"):
                exec(self.sources["setup"], {})

    def test_setup_keeps_hyriver_caches_out_of_the_working_directory(self):
        with patch.dict("os.environ", {}, clear=False) as environment:
            environment.pop("HYRIVER_CACHE_DISABLE", None)
            environment.pop("HYRIVER_CACHE_NAME", None)
            self.namespace()
            self.assertEqual(environment["HYRIVER_CACHE_DISABLE"], "true")
            self.assertTrue(environment["HYRIVER_CACHE_NAME"].startswith(tempfile.gettempdir()))

    def test_invalid_downstream_miles_are_rejected(self):
        namespace = {}
        exec(self.sources["setup"], namespace)
        for bad in (0, -5, "float('nan')", "float('inf')", "'40'", "None"):
            with self.subTest(value=bad):
                source = self.sources["config"].replace("DOWNSTREAM_MILES = 40", f"DOWNSTREAM_MILES = {bad}")
                with self.assertRaisesRegex(ValueError, "DOWNSTREAM_MILES"):
                    exec(source, dict(namespace))

    def test_trace_starts_at_the_dam_and_rounds_the_distance_up_to_whole_kilometres(self):
        for miles, kilometres in ((0.5, 1), (2, 4), (40, 65), (41, 66)):
            with self.subTest(miles=miles):
                services = Services()
                namespace = self.namespace(services)
                with services.patches():
                    namespace["__trace_downstream"]((-121.4876, 39.5383), miles)
                call = services.nldi_calls[0]
                self.assertEqual(call["coords"], (-121.4876, 39.5383))
                self.assertEqual((call["navigation"], call["source"]), ("downstreamMain", "flowlines"))
                self.assertEqual(call["distance"], kilometres)
                self.assertGreaterEqual(call["distance"], miles * 1.609344)
                self.assertFalse(call.get("trim_start", False))

    def test_trace_returns_whole_reaches_in_downstream_order_with_lengths(self):
        services = Services()
        namespace = self.namespace(services)
        with services.patches():
            reaches = namespace["__trace_downstream"]((-121.4876, 39.5383), 2)
        self.assertEqual(list(reaches["feature_id"]), ["101", "102", "103", "104"])
        self.assertTrue(reaches["length_km"].between(0.8, 0.9).all())
        self.assertAlmostEqual(reaches["cumulative_km"].iloc[-1], reaches["length_km"].sum())
        self.assertTrue(reaches["cumulative_km"].is_monotonic_increasing)
        self.assertEqual(reaches.crs.to_epsg(), 4326)
        self.assertEqual(list(reaches.columns), ["feature_id", "length_km", "cumulative_km", "geometry"])

    def test_no_reach_at_the_point_is_a_readable_error(self):
        # pynhd raises this ValueError when NLDI returns nothing for the point.
        crs_error = ValueError("Cannot transform naive geometries.  Please set a crs on the object first.")
        services = Services(nldi_error=crs_error)
        namespace = self.namespace(services)
        with services.patches():
            with self.assertRaisesRegex(RuntimeError, "No NHDPlus reach found at longitude 0.0, latitude 0.0") as raised:
                namespace["__trace_downstream"]((0.0, 0.0), 2)
        self.assertIs(raised.exception.__cause__, crs_error)

    def test_an_empty_trace_is_a_readable_error(self):
        services = Services(comids=())
        namespace = self.namespace(services)
        with services.patches():
            with self.assertRaisesRegex(RuntimeError, "No NHDPlus reach found"):
                namespace["__trace_downstream"]((-121.4876, 39.5383), 2)

    def test_other_nldi_failures_are_not_hidden(self):
        services = Services(nldi_error=ConnectionError("USGS is down"))
        namespace = self.namespace(services)
        with services.patches():
            with self.assertRaisesRegex(ConnectionError, "USGS is down"):
                namespace["__trace_downstream"]((-121.4876, 39.5383), 2)

    def test_huc8_is_assigned_per_reach_midpoint_and_unmatched_reaches_are_empty(self):
        services = Services(hucs=("11111111",))
        namespace = self.namespace(services)
        with services.patches():
            reaches = namespace["__assign_huc8"](namespace["__trace_downstream"]((-121.4876, 39.5383), 2))
        self.assertEqual(list(reaches["huc8"].fillna("none")), ["11111111", "11111111", "none", "none"])
        self.assertEqual(len(reaches), 4)
        self.assertEqual(len(services.wbd_calls), 1)
        self.assertEqual(len(services.wbd_calls[0]), 4)

    def test_huc8_assignment_does_not_duplicate_a_reach_on_a_boundary(self):
        from shapely.geometry import Polygon

        services = Services()
        overlap = [[-121.508, 39.5], [-121.502, 39.5], [-121.502, 39.6], [-121.508, 39.6], [-121.508, 39.5]]  # covers reach 102's midpoint (-121.505), which 11111111 also contains
        namespace = self.namespace(services)
        original = services.bygeom

        def overlapping(geometry, *args, **kwargs):
            frame = original(geometry)
            frame.loc[len(frame)] = ["33333333", Polygon(overlap)]
            return frame

        services.bygeom = overlapping
        with services.patches():
            reaches = namespace["__assign_huc8"](namespace["__trace_downstream"]((-121.4876, 39.5383), 2))
        self.assertEqual(len(reaches), 4)
        self.assertFalse(reaches.index.duplicated().any())
        self.assertEqual(reaches.loc[1, "huc8"], "11111111")  # the first watershed wins

    def test_dataset_info_gives_the_version_and_the_covered_huc8s(self):
        services = Services()
        namespace = self.namespace(services)
        with services.patches():
            version, hucs = namespace["__streaming_dataset_info"]()
        self.assertEqual(version, "4.5.2.11")
        self.assertEqual(hucs, set(STREAMING_HUCS))
        self.assertTrue(services.read_urls[0][0].endswith("/parquet/dataset-info.txt"))
        self.assertEqual(services.read_urls[0][1], 90)

    def test_dataset_info_without_a_version_is_reported_as_unknown(self):
        services = Services()
        services.dataset_info = lambda *a, **k: b"format=x\nhucs:\n11111111\n"
        namespace = self.namespace(services)
        with services.patches():
            version, hucs = namespace["__streaming_dataset_info"]()
        self.assertEqual((version, hucs), ("unknown", {"11111111"}))

    def test_rating_curve_ids_come_from_the_huc8s_reaches_parquet(self):
        services = Services()
        namespace = self.namespace(services)
        with services.patches():
            ids = namespace["__hand_fim_feature_ids"]("11111111", set(STREAMING_HUCS))
        self.assertEqual(ids, {"101", "102"})
        url, timeout = services.read_urls[0]
        self.assertTrue(url.endswith("/parquet/hucs/11111111/reaches.parquet"))
        self.assertTrue(url.startswith("https://www.hydroshare.org/resource/1edaa4d7b8e54fddb8e2ae4601dc78a9/"))
        self.assertEqual(timeout, 90)

    def test_rating_curve_ids_match_even_when_a_parquet_stores_them_as_numbers(self):
        import pandas as pd

        services = Services()
        original = services.urlopen

        def numeric_ids(url, timeout=None):
            if url.endswith("/reaches.parquet"):
                import io

                buffer = io.BytesIO()
                pd.DataFrame({"feature_id": [101, 102, 102]}).to_parquet(buffer)
                services.read_urls.append((url, timeout))
                return _Response(buffer.getvalue())
            return original(url, timeout)

        services.urlopen = numeric_ids
        namespace = self.namespace(services)
        with services.patches():
            self.assertEqual(namespace["__hand_fim_feature_ids"]("11111111", set(STREAMING_HUCS)), {"101", "102"})

    def test_a_huc8_outside_the_dataset_is_empty_without_a_request(self):
        services = Services()
        namespace = self.namespace(services)
        with services.patches():
            self.assertEqual(namespace["__hand_fim_feature_ids"]("99999999", set(STREAMING_HUCS)), set())
        self.assertEqual(services.read_urls, [])

    def test_download_failures_for_a_covered_huc8_are_not_mistaken_for_missing_data(self):
        from urllib.error import HTTPError

        services = Services()
        namespace = self.namespace(services)
        with services.patches():
            with self.assertRaises(HTTPError) as raised:
                namespace["__hand_fim_feature_ids"](SERVER_ERROR_HUC8, set(STREAMING_HUCS))
        self.assertEqual(raised.exception.code, 500)

    def test_coverage_split_reports_each_reason(self):
        import geopandas as gpd
        import pandas as pd
        from shapely.geometry import LineString

        namespace = self.namespace()
        line = LineString([[0, 0], [1, 1]])
        reaches = gpd.GeoDataFrame({
            "feature_id": ["1", "2", "3", "4"],
            "huc8": ["A", "A", "B", None],
            "length_km": [1.0] * 4, "cumulative_km": [1.0, 2.0, 3.0, 4.0],
        }, geometry=[line] * 4, crs=4326)
        covered, dropped = namespace["__split_by_hand_fim_coverage"](reaches, {"A": {"1"}, "B": set()})
        self.assertEqual(list(covered["feature_id"]), ["1"])
        self.assertEqual(dict(zip(dropped["feature_id"], dropped["reason"])), {
            "2": "reach has no rating curve in the streaming dataset",
            "3": "HUC-8 is not in the streaming dataset",
            "4": "no HUC-8 contains the reach",
        })
        self.assertIsInstance(dropped["reason"], pd.Series)

    def test_trace_and_coverage_cells_end_to_end_across_two_huc8s(self):
        services = Services()
        namespace, output = self.run_cells(services, DOWNSTREAM_MILES=2)
        self.assertEqual(list(namespace["hand_fim_reaches"]["feature_id"]), ["101", "102", "103"])
        self.assertEqual(list(namespace["hand_fim_reaches"]["huc8"]), ["11111111", "11111111", "22222222"])
        self.assertEqual(list(namespace["dropped"]["feature_id"]), ["104"])
        self.assertIn("Start reach: 101", output)
        self.assertIn("traced 2.1 miles over 4 reaches", output)
        self.assertIn("3 of 4 reaches can be mapped; 1 dropped", output)
        self.assertIn("11111111, 22222222", output)
        self.assertNotIn("Warning", output)
        self.assertIn("Streaming dataset: HAND-FIM version 4.5.2.11, 3 HUC-8 watersheds.", output)
        self.assertEqual([url.rsplit("/", 1)[-1] for url, _ in services.read_urls],
                         ["dataset-info.txt", "reaches.parquet", "reaches.parquet"])
        self.assertEqual([url.split("/")[-2] for url, _ in services.read_urls[1:]], ["11111111", "22222222"])

    def test_trace_that_falls_short_of_the_distance_warns(self):
        services = Services(comids=(101, 102))
        _, output = self.run_cells(services, cell_ids=("trace",), DOWNSTREAM_MILES=40)
        self.assertIn("traced 1.1 miles over 2 reaches", output)
        self.assertIn("the river ends before the requested distance", output)

    def test_trace_longer_than_the_distance_is_reported_not_trimmed(self):
        services = Services()
        namespace, output = self.run_cells(services, cell_ids=("trace",), DOWNSTREAM_MILES=0.5)
        self.assertEqual(len(namespace["traced"]), 4)
        self.assertGreaterEqual(namespace["traced"]["cumulative_km"].iloc[-1] / 1.609344, 0.5)
        self.assertNotIn("Warning", output)

    def test_coverage_cell_fails_when_nothing_can_be_mapped(self):
        services = Services(comids=(104,), hucs=("22222222",))
        with self.assertRaisesRegex(RuntimeError, "can map none of the traced reaches"):
            self.run_cells(services, DOWNSTREAM_MILES=0.5)

    def test_plot_uses_the_usgs_topographic_basemap_and_survives_a_basemap_failure(self):
        import contextily
        import matplotlib.pyplot as plt

        services = Services()
        namespace, _ = self.run_cells(services, DOWNSTREAM_MILES=2)
        with patch.object(contextily, "add_basemap") as add_basemap:
            figure = namespace["__plot_network"](namespace["covered"], namespace["dropped"], namespace["DAM_LONLAT"])
        self.assertIs(add_basemap.call_args.kwargs["source"], contextily.providers.USGS.USTopo)
        self.assertEqual(len(figure.axes), 1)
        plt.close(figure)

        output = io.StringIO()
        with patch.object(contextily, "add_basemap", side_effect=OSError("offline")), redirect_stdout(output):
            figure = namespace["__plot_network"](namespace["covered"], namespace["dropped"], namespace["DAM_LONLAT"])
        self.assertIn("Basemap unavailable (OSError)", output.getvalue())
        plt.close(figure)

    def test_display_cells_run_on_the_traced_data(self):
        services = Services()
        namespace, _ = self.run_cells(services, cell_ids=("trace", "coverage"), DOWNSTREAM_MILES=2)
        shown = MagicMock()
        namespace["display"] = shown
        for cell_id in ("table", "dropped"):
            exec(self.sources[cell_id], namespace)
        self.assertEqual(shown.call_count, 2)
        dropped_frame = shown.call_args_list[1].args[0]
        self.assertEqual(list(dropped_frame["reason"]), ["reach has no rating curve in the streaming dataset"])


class FakeWaterData:
    """Stands in for dataretrieval.waterdata, whose functions return (table, metadata)."""

    def __init__(self, peak=(112000.0, "2017-02-13", ["REGULATED"]), daily=((104000.0, "2017-02-13"), (105000.0, "2017-02-14"), (93500.0, "2017-02-16")),
                 units="ft^3/s", error=None):
        self.peak, self.daily, self.units, self.error = peak, daily, units, error
        self.calls = []

    def get_peaks(self, **kwargs):
        import pandas as pd

        self.calls.append(("get_peaks", kwargs))
        if self.error:
            raise self.error
        rows = [] if self.peak is None else [self.peak]
        return pd.DataFrame({
            "value": [value for value, _, _ in rows], "time": [pd.Timestamp(day) for _, day, _ in rows],
            "qualifier": [qualifier for _, _, qualifier in rows], "unit_of_measure": [self.units] * len(rows)}), None

    def get_daily(self, **kwargs):
        import pandas as pd

        self.calls.append(("get_daily", kwargs))
        if self.error:
            raise self.error
        return pd.DataFrame({
            "value": [value for value, _ in self.daily], "time": [pd.Timestamp(day) for _, day in self.daily],
            "qualifier": [None] * len(self.daily), "unit_of_measure": [self.units] * len(self.daily)}), None


@NEEDS_NOTEBOOK_ENV
class PeakFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        notebook = json.loads(NOTEBOOK.read_text())
        cls.sources = {
            cell["id"]: "".join(cell["source"])
            for cell in notebook["cells"] if cell["cell_type"] == "code"
        }

    def namespace(self, waterdata=None, **overrides):
        namespace = {}
        exec(self.sources["setup"], namespace)
        override = overrides.get("PEAK_FLOW_CMS")
        literal = f"float({str(override)!r})" if isinstance(override, float) and not math.isfinite(override) else repr(override)
        exec(self.sources["flow-config"].replace("PEAK_FLOW_CMS = None", f"PEAK_FLOW_CMS = {literal}"), namespace)
        exec(self.sources["flow-helpers"], namespace)
        if waterdata is not None:
            namespace["waterdata"] = waterdata
        return namespace

    def test_the_default_gauge_and_period_are_the_february_2017_event(self):
        namespace = self.namespace()
        self.assertEqual(namespace["GAUGE_ID"], "USGS-11407000")
        self.assertEqual((namespace["EVENT_START"], namespace["EVENT_END"]), ("2017-02-01", "2017-02-28"))
        self.assertIsNone(namespace["PEAK_FLOW_CMS"])

    def test_invalid_flow_overrides_are_rejected(self):
        for bad in (0, -5, float("nan"), float("inf"), "3000", [3000]):
            with self.subTest(value=bad):
                with self.assertRaisesRegex(ValueError, "PEAK_FLOW_CMS"):
                    self.namespace(PEAK_FLOW_CMS=bad)

    def test_valid_flow_overrides_are_accepted(self):
        for good in (3000, 2970.5):
            self.assertEqual(self.namespace(PEAK_FLOW_CMS=good)["PEAK_FLOW_CMS"], good)

    def test_largest_value_ignores_missing_days_and_reports_nothing_for_no_data(self):
        import pandas as pd

        largest = self.namespace()["__largest_value"]
        frame = pd.DataFrame({"value": [10.0, float("nan"), 30.0, 20.0], "unit_of_measure": ["ft^3/s"] * 4})
        self.assertEqual(largest(frame)["value"], 30.0)
        self.assertIsNone(largest(frame.iloc[0:0]))
        self.assertIsNone(largest(frame.assign(value=float("nan"))))

    def test_largest_value_refuses_other_units(self):
        import pandas as pd

        frame = pd.DataFrame({"value": [10.0], "unit_of_measure": ["m^3/s"]})
        with self.assertRaisesRegex(RuntimeError, r"ft\^3/s but USGS returned \['m\^3/s'\]"):
            self.namespace()["__largest_value"](frame)

    def test_gauge_flows_ask_for_discharge_in_the_period_without_geometry(self):
        fake = FakeWaterData()
        peak, mean = self.namespace(fake)["__gauge_flows"]("USGS-11407000", "2017-02-01", "2017-02-28")
        calls = dict(fake.calls)
        self.assertEqual(calls["get_peaks"], {"monitoring_location_id": "USGS-11407000", "parameter_code": "00060",
                                              "time": "2017-02-01/2017-02-28", "skip_geometry": True})
        self.assertEqual(calls["get_daily"], {"monitoring_location_id": "USGS-11407000", "parameter_code": "00060",
                                              "statistic_id": "00003", "time": "2017-02-01/2017-02-28", "skip_geometry": True})
        self.assertEqual(peak, {"cfs": 112000.0, "date": "2017-02-13", "qualifiers": ["REGULATED"]})
        self.assertEqual(mean, {"cfs": 105000.0, "date": "2017-02-14"})

    def test_a_peak_without_qualifiers_has_an_empty_list(self):
        peak, _ = self.namespace(FakeWaterData(peak=(50000.0, "2017-02-10", None)))["__gauge_flows"]("USGS-1", "2017-02-01", "2017-02-28")
        self.assertEqual(peak["qualifiers"], [])

    def test_a_gauge_with_no_peak_still_reports_its_daily_mean(self):
        peak, mean = self.namespace(FakeWaterData(peak=None))["__gauge_flows"]("USGS-1", "2017-02-01", "2017-02-28")
        self.assertIsNone(peak)
        self.assertEqual(mean["cfs"], 105000.0)

    def test_the_annual_peak_is_converted_to_cubic_metres_per_second(self):
        flow = self.namespace(FakeWaterData())["__select_peak_flow"](None, "USGS-11407000", "2017-02-01", "2017-02-28")
        self.assertEqual(flow["cfs"], 112000.0)
        self.assertAlmostEqual(flow["cms"], 3171.49, places=2)
        self.assertEqual(flow["source"], "the USGS annual peak record for USGS-11407000 on 2017-02-13 (regulated)")
        self.assertEqual(flow["notes"], ["Highest daily mean: 105,000 cfs on 2017-02-14."])

    def test_the_highest_daily_mean_is_used_when_there_is_no_annual_peak(self):
        flow = self.namespace(FakeWaterData(peak=None))["__select_peak_flow"](None, "USGS-1", "2017-02-01", "2017-02-28")
        self.assertAlmostEqual(flow["cms"], 105000.0 * 0.028316846592)
        self.assertEqual(flow["source"], "the highest daily mean at USGS-1, on 2017-02-14")
        self.assertIn("USGS has no annual peak for the period, so the highest daily mean is used.", flow["notes"])

    def test_no_record_at_all_is_an_error_that_names_the_override(self):
        fake = FakeWaterData(peak=None, daily=())
        with self.assertRaisesRegex(RuntimeError, "no discharge for USGS-1 from 2017-02-01 to 2017-02-28. Set PEAK_FLOW_CMS"):
            self.namespace(fake)["__select_peak_flow"](None, "USGS-1", "2017-02-01", "2017-02-28")

    def test_the_override_replaces_the_gauge_and_the_gauge_is_not_read(self):
        fake = FakeWaterData()
        flow = self.namespace(fake)["__select_peak_flow"](5000, "USGS-11407000", "2017-02-01", "2017-02-28")
        self.assertEqual(fake.calls, [])
        self.assertEqual(flow["cms"], 5000.0)
        self.assertAlmostEqual(flow["cfs"], 5000 / 0.028316846592)
        self.assertEqual(flow["source"], "the PEAK_FLOW_CMS setting")

    def test_gauge_request_failures_are_not_hidden(self):
        fake = FakeWaterData(error=ConnectionError("USGS is down"))
        with self.assertRaisesRegex(ConnectionError, "USGS is down"):
            self.namespace(fake)["__select_peak_flow"](None, "USGS-11407000", "2017-02-01", "2017-02-28")

    def run_flow_cell(self, waterdata, **overrides):
        namespace = self.namespace(waterdata, **overrides)
        output = io.StringIO()
        with redirect_stdout(output):
            exec(self.sources["flow"], namespace)
        return namespace, output.getvalue()

    def test_the_flow_cell_prints_the_peak_in_both_units_with_its_source(self):
        namespace, output = self.run_flow_cell(FakeWaterData())
        self.assertIn("Dam-break peak flow: 3,171 cms (112,000 cfs)", output)
        self.assertIn("Source: the USGS annual peak record for USGS-11407000 on 2017-02-13 (regulated).", output)
        self.assertIn("Highest daily mean: 105,000 cfs on 2017-02-14.", output)
        self.assertAlmostEqual(namespace["peak_flow_cms"], 3171.49, places=2)

    def test_setting_peak_flow_cms_replaces_the_default_in_the_flow_cell(self):
        fake = FakeWaterData()
        namespace, output = self.run_flow_cell(fake, PEAK_FLOW_CMS=4000)
        self.assertEqual(namespace["peak_flow_cms"], 4000.0)
        self.assertIn("Dam-break peak flow: 4,000 cms (141,259 cfs)", output)
        self.assertIn("Source: the PEAK_FLOW_CMS setting.", output)
        self.assertEqual(fake.calls, [])


JOB_ID = "4ec24445-d50f-434b-bce6-c1364762bfac"
WORKSPACE_LOCATION = "s3://resource/rid/data/contents/study"


class FakeFimboxApi:
    """Stands in for the FIMBox cloud API behind an httpx MockTransport."""

    def __init__(self, states=("queued", "success"), manifests=None):
        self.states = iter(states)
        self.manifests = manifests if manifests is not None else [
            {"ScenarioID": "oroville-spillway-failure-observed-peak", "key": "rid/data/contents/study/jobs/j/outputs/oroville/manifest.json",
             "tile_count": 12, "bounds": [-121.6, 38.9, -121.4, 39.5], "resolution": 10.0, "tile_size": 256}]
        self.requests = []

    def submissions(self):
        return [request for request in self.requests if request.url.path == "/jobs/hand-fim"]

    def respond(self, request):
        self.requests.append(request)
        path = request.url.path
        if path == "/auth/config":
            return httpx.Response(200, json={"authentication_enabled": True, "require_hydroshare_output": True, "workspace_required": True})
        if path == "/auth/session":
            return httpx.Response(200, json={"user_id": "test", "expires_at": 9999999999})
        if path == "/workspaces/open":
            return httpx.Response(200, json={
                "workspace_id": "91ebf4cc-f901-4445-a59e-f45dac551f36", "name": "Study", "bucket": "resource",
                "prefix": "rid/data/contents/study", "created_by": "alice", "created_at": "2026-01-01T00:00:00Z"})
        if path == "/jobs/hand-fim":
            return httpx.Response(202, json={"job_id": JOB_ID, "status": "queued", "status_url": f"/jobs/{JOB_ID}"})
        if path == f"/jobs/{JOB_ID}/logs":
            return httpx.Response(200, json={"job_id": JOB_ID, "status": next(self.states), "logs": "", "next_offset": 0})
        if path == f"/jobs/{JOB_ID}":
            return httpx.Response(200, json={"job_id": JOB_ID, "status": "success", "result": {
                "output_bucket": "resource", "output_prefix": "rid/data/contents/study/jobs/j/outputs", "outputs": [],
                "execution_mode": "streaming-2026",
                "files": [{"path": f"{JOB_ID}-scenarios.json", "size_bytes": 321}],
                "scenario_manifests": self.manifests}})
        return httpx.Response(404, json={"detail": "unexpected"})


@NEEDS_NOTEBOOK_ENV
class CloudJobTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        notebook = json.loads(NOTEBOOK.read_text())
        cls.sources = {
            cell["id"]: "".join(cell["source"])
            for cell in notebook["cells"] if cell["cell_type"] == "code"
        }

    def reaches(self):
        import pandas as pd

        return pd.DataFrame({
            "feature_id": ["7968063", "7968113", "7000001"], "huc8": ["18020159", "18020159", "18020160"],
            "length_km": [0.1, 4.1, 2.0], "cumulative_km": [0.1, 4.2, 6.2]})

    def namespace(self, config_changes=(), **extra):
        namespace = {}
        config = self.sources["cloud-config"]
        for old, new in config_changes:
            self.assertIn(old, config)
            config = config.replace(old, new)
        with patch.dict("os.environ", {"FIMBOX_API_URL": "https://api.example.org/"}):
            exec(self.sources["setup"], namespace)
            exec(self.sources["cloud-setup"], namespace)
            exec(config, namespace)
        namespace.update(extra)
        return namespace

    def test_the_cloud_cells_import_without_the_sdk_only_with_a_helpful_error(self):
        real_import = builtins.__import__

        def block_sdk(name, *args, **kwargs):
            if name == "fimbox_sdk":
                raise ImportError("blocked")
            return real_import(name, *args, **kwargs)

        with patch("builtins.__import__", block_sdk):
            with self.assertRaisesRegex(RuntimeError, "pixi run sdk-generate"):
                exec(self.sources["cloud-setup"], {})

    def test_config_defaults_to_the_latest_streaming_mode_and_one_process(self):
        namespace = self.namespace()
        self.assertEqual(namespace["EXECUTION_MODE"].value, "streaming-2026")
        self.assertEqual(namespace["MAX_PROCS"], 1)
        self.assertEqual(namespace["API_URL"], "https://api.example.org")
        self.assertEqual(namespace["RESUME_JOB_ID"], "")
        self.assertTrue(namespace["WORKSPACE_LOCATION"].startswith("s3://"))

    def test_the_api_defaults_to_the_development_deployment_not_localhost(self):
        namespace = {}
        exec(self.sources["setup"], namespace)
        exec(self.sources["cloud-setup"], namespace)
        with patch.dict("os.environ", {}, clear=False) as environment:
            environment.pop("FIMBOX_API_URL", None)
            exec(self.sources["cloud-config"], namespace)
        self.assertEqual(namespace["API_URL"], "https://fimbox-dev-api-307400264918.us-central1.run.app")
        self.assertNotIn("localhost", self.sources["cloud-config"])

    def test_an_unreachable_api_is_reported_with_the_url_to_check(self):
        namespace = self.namespace()
        operation = MagicMock()
        operation.sync_detailed.side_effect = httpx.ConnectError("refused")
        with self.assertRaisesRegex(RuntimeError, "API connection failed. Check that API_URL is reachable"):
            namespace["call_api"](operation, client=MagicMock())

    def test_the_login_address_is_printed_as_text_as_well_as_shown_as_a_link(self):
        url = "https://api.example.org/auth/device/verify?code=" + "a" * 43
        login = MagicMock()
        login.return_value.authorization_url = url
        login.return_value.wait.return_value = "browser-session-token"
        shown = []
        with patch("webbrowser.open", return_value=False) as opener:
            namespace, output = self.run_job(FakeFimboxApi(), cells=("authentication",), env_token="", login=login, display=shown.append)
        opener.assert_called_once_with(url)
        self.assertIn(f"or copy this address into your browser:\n{url}\n", output)
        self.assertIn("use only the newest one", output)
        self.assertEqual(len(shown), 1)
        self.assertIn(f'href="{url}"', shown[0].data)
        self.assertEqual(namespace["session_token"], "browser-session-token")
        self.assertNotIn("browser-session-token", output)
        login.assert_called_once()

    def test_the_login_page_is_opened_in_the_browser_when_possible(self):
        url = "https://api.example.org/auth/device/verify?code=" + "a" * 43
        login = MagicMock()
        login.return_value.authorization_url = url
        login.return_value.wait.return_value = "browser-session-token"
        with patch("webbrowser.open", return_value=True) as opener:
            _, output = self.run_job(FakeFimboxApi(), cells=("authentication",), env_token="", login=login, display=lambda *args: None)
        opener.assert_called_once_with(url)
        self.assertIn("Opened the login page in your browser.", output)
        self.assertNotIn("or copy this address", output)
        self.assertIn(f"\n{url}\n", output)

    def test_an_environment_token_never_opens_a_browser(self):
        with patch("webbrowser.open") as opener:
            self.run_job(FakeFimboxApi(), cells=("authentication",))
        opener.assert_not_called()

    def test_authentication_says_which_api_it_is_using(self):
        _, output = self.run_job(FakeFimboxApi(), cells=("authentication",))
        self.assertIn("FIMBox API: https://api.example.org", output)

    def test_streaming_2024_is_also_accepted(self):
        namespace = self.namespace([("EXECUTION_MODE = HandFimJobRequestExecutionMode.STREAMING_2026",
                                     "EXECUTION_MODE = HandFimJobRequestExecutionMode.STREAMING_2024")])
        self.assertEqual(namespace["EXECUTION_MODE"].value, "streaming-2024")

    def test_non_streaming_modes_are_rejected_because_the_reaches_were_filtered_for_streaming(self):
        for mode in ("FIMSERV_2024", "FIMSERV_2026"):
            with self.subTest(mode=mode):
                with self.assertRaisesRegex(ValueError, "streaming"):
                    self.namespace([("EXECUTION_MODE = HandFimJobRequestExecutionMode.STREAMING_2026",
                                     f"EXECUTION_MODE = HandFimJobRequestExecutionMode.{mode}")])

    def test_streaming_jobs_allow_only_one_process(self):
        with self.assertRaisesRegex(ValueError, "MAX_PROCS = 1"):
            self.namespace([("MAX_PROCS = 1\nRESUME_JOB_ID", "MAX_PROCS = 4\nRESUME_JOB_ID")])

    def test_the_workspace_must_be_an_s3_location(self):
        with self.assertRaisesRegex(ValueError, "S3 workspace location"):
            self.namespace([("f's3://resource/", "f'https://resource/")])

    def test_one_scenario_applies_the_peak_flow_to_every_mappable_reach(self):
        namespace = self.namespace(hand_fim_reaches=self.reaches(), peak_flow_cms=3171.4868)
        output = io.StringIO()
        with redirect_stdout(output):
            exec(self.sources["scenario"], namespace)
        scenarios = namespace["scenarios"]
        self.assertEqual(len(scenarios), 1)
        self.assertEqual(scenarios[0].scenario_id, "oroville-spillway-failure-observed-peak")
        self.assertEqual(
            [(reach.huc, reach.reach_id, reach.streamflow) for reach in scenarios[0].reaches],
            [("18020159", "7968063", 3171.4868), ("18020159", "7968113", 3171.4868), ("18020160", "7000001", 3171.4868)])
        self.assertIn("3 reaches in 2 HUC-8 watershed(s), each at 3,171 cms", output.getvalue())

    def test_the_scenario_payload_is_valid_for_the_server_schema(self):
        from schemas.hand_fim_schema import Scenario as ServerScenario

        namespace = self.namespace(hand_fim_reaches=self.reaches(), peak_flow_cms=3171.4868)
        with redirect_stdout(io.StringIO()):
            exec(self.sources["scenario"], namespace)
        ServerScenario.model_validate(namespace["scenarios"][0].to_dict())

    def test_the_scenario_helper_sends_only_the_reaches_it_is_given_and_leaves_room_for_more_scenarios(self):
        namespace = self.namespace(hand_fim_reaches=self.reaches().iloc[:1], peak_flow_cms=10)
        with redirect_stdout(io.StringIO()):
            exec(self.sources["scenario"], namespace)
        self.assertEqual([reach.reach_id for reach in namespace["scenarios"][0].reaches], ["7968063"])
        self.assertIsInstance(namespace["scenarios"], list)

    def run_job(self, api, resume_job_id="", cells=("authentication", "connect", "submission", "monitoring"), env_token="notebook-test-token", login=None, **extra):
        """Runs the cloud cells against the fake API; returns the namespace and what was printed."""
        from fimbox_sdk import AuthenticatedClient, Client

        namespace = self.namespace(hand_fim_reaches=self.reaches(), peak_flow_cms=3171.4868)
        namespace.update({"RESUME_JOB_ID": resume_job_id, "POLL_SECONDS": 0, "WAIT_SECONDS": 60,
                          "WORKSPACE_LOCATION": WORKSPACE_LOCATION, **extra})
        namespace["begin_login"] = login or MagicMock()
        transport = httpx.MockTransport(api.respond)
        public_http = httpx.Client(transport=transport, base_url=namespace["API_URL"])
        self.addCleanup(public_http.close)
        output = io.StringIO()
        with httpx.Client(transport=transport, base_url=namespace["API_URL"], headers={"Authorization": "Bearer notebook-test-token"}) as authenticated_http, \
                patch.object(Client, "get_httpx_client", return_value=public_http), \
                patch.object(AuthenticatedClient, "get_httpx_client", autospec=True,
                             side_effect=lambda client: authenticated_http.headers.update(client._headers) or authenticated_http), \
                patch.dict("os.environ", {"FIMBOX_SESSION_TOKEN": env_token}), redirect_stdout(output):
            exec(self.sources["scenario"], namespace)
            for cell in cells:
                exec(self.sources[cell], namespace)
        return namespace, output.getvalue()

    def test_submission_sends_one_streaming_2026_job_with_the_scenario(self):
        api = FakeFimboxApi()
        namespace, output = self.run_job(api, cells=("authentication", "connect", "submission"))
        self.assertEqual(len(api.submissions()), 1)
        request = api.submissions()[0]
        self.assertEqual(request.headers["X-FIMBox-Workspace"], WORKSPACE_LOCATION)
        body = json.loads(request.content)
        self.assertEqual(body["execution_mode"], "streaming-2026")
        self.assertEqual(body["max_procs"], 1)
        for server_assigned in ("output_bucket", "output_prefix", "overwrite"):
            self.assertNotIn(server_assigned, body)
        self.assertEqual(len(body["scenarios"]), 1)
        self.assertEqual(len(body["scenarios"][0]["Reaches"]), 3)
        self.assertEqual({reach["Streamflow"] for reach in body["scenarios"][0]["Reaches"]}, {3171.4868})
        self.assertEqual(namespace["job_id"], JOB_ID)
        self.assertIn(f"Job {JOB_ID} submitted in streaming-2026 mode.", output)
        begin = namespace["begin_login"]
        begin.assert_not_called()  # the environment token bypasses the browser login

    def test_monitoring_lists_each_scenarios_manifest_and_the_output_files(self):
        namespace, output = self.run_job(FakeFimboxApi())
        self.assertIn("success", output)
        self.assertIn("oroville-spillway-failure-observed-peak: 12 tiles, resolution 10", output)
        self.assertIn("manifest: s3://resource/rid/data/contents/study/jobs/j/outputs/oroville/manifest.json", output)
        self.assertIn("bounds (west, south, east, north): -121.6000, 38.9000, -121.4000, 39.5000", output)
        self.assertIn("file: scenarios.json (321 bytes)", output)
        self.assertEqual([manifest.scenario_id for manifest in namespace["scenario_manifests"]], ["oroville-spillway-failure-observed-peak"])
        self.assertEqual(namespace["output_bucket"], "resource")

    def test_a_failed_job_raises_and_is_not_resubmitted(self):
        api = FakeFimboxApi(states=("queued", "failure"))
        with self.assertRaisesRegex(RuntimeError, "Job ended with failure; do not automatically resubmit"):
            self.run_job(api)
        self.assertEqual(len(api.submissions()), 1)

    def test_a_revoked_job_raises_and_is_not_resubmitted(self):
        api = FakeFimboxApi(states=("revoked",))
        with self.assertRaisesRegex(RuntimeError, "Job ended with revoked"):
            self.run_job(api)
        self.assertEqual(len(api.submissions()), 1)

    def test_running_out_of_time_tells_you_to_rerun_monitoring_not_submission(self):
        api = FakeFimboxApi(states=iter(lambda: "running", None))
        with self.assertRaisesRegex(TimeoutError, "rerun this monitoring cell, not submission"):
            self.run_job(api, WAIT_SECONDS=0)
        self.assertEqual(len(api.submissions()), 1)

    def test_a_successful_job_without_a_manifest_is_an_error_that_says_not_to_resubmit(self):
        api = FakeFimboxApi(manifests=[])
        with self.assertRaisesRegex(RuntimeError, "published no scenario manifest.*Do not resubmit"):
            self.run_job(api)

    def test_resuming_a_job_never_submits_a_new_one(self):
        api = FakeFimboxApi()
        namespace, output = self.run_job(api, resume_job_id=JOB_ID)
        self.assertEqual(api.submissions(), [])
        self.assertEqual(namespace["job_id"], JOB_ID)
        self.assertIn(f"Monitoring job {JOB_ID}.", output)
        self.assertIn("manifest: s3://", output)

    def test_the_session_token_is_never_printed_or_put_in_a_url(self):
        api = FakeFimboxApi()
        _, output = self.run_job(api)
        self.assertNotIn("notebook-test-token", output)
        self.assertTrue(all("notebook-test-token" not in str(request.url) for request in api.requests))

    def test_a_non_uuid_resume_id_is_rejected_before_any_request(self):
        api = FakeFimboxApi()
        with self.assertRaises(ValueError):
            self.run_job(api, resume_job_id="not-a-job", cells=("authentication", "connect", "submission"))
        self.assertEqual(api.submissions(), [])

    def test_the_markdown_warns_against_resubmitting_after_a_monitoring_failure(self):
        notebook = json.loads(NOTEBOOK.read_text())
        text = "".join("".join(cell["source"]) for cell in notebook["cells"] if cell["id"] in ("cloud-md", "submission-md", "monitoring-md")).lower()
        for phrase in ("never rerun the submission cell", "resume_job_id", "streaming-2026", "cost"):
            self.assertIn(phrase, text)

    def test_credentials_widgets_and_the_session_token_are_not_saved_in_the_notebook(self):
        self.assertNotIn("token_input", self.sources["authentication"])
        self.assertNotIn("print(session_token", "".join(self.sources.values()))


if __name__ == "__main__":
    unittest.main()
