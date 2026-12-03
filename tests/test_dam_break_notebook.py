import builtins
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import MagicMock, patch

NOTEBOOK = Path(__file__).resolve().parents[1] / "notebooks" / "dam-break" / "oroville_dam_break.ipynb"
NEEDS_NOTEBOOK_ENV = unittest.skipUnless(
    all(find_spec(name) for name in ("geopandas", "contextily", "matplotlib", "pynhd", "pygeohydro", "shapely")),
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


if __name__ == "__main__":
    unittest.main()
