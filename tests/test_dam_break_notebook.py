import builtins
import io
import json
import time
import unittest
from contextlib import redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import MagicMock, patch

NOTEBOOK = Path(__file__).resolve().parents[1] / "notebooks" / "dam-break" / "oroville_dam_break.ipynb"
NEEDS_NOTEBOOK_ENV = unittest.skipUnless(
    all(find_spec(name) for name in ("geopandas", "contextily", "matplotlib", "httpx", "shapely")),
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
# Reach 104 has no hydrotable rows, like the short reaches HAND-FIM cannot map.
HYDROTABLES = {
    "11111111": "HydroID,branch_id,feature_id,stage\n1,0,101,1.0\n2,0,102,1.0\n3,0,102,2.0\n",
    "22222222": "HydroID,branch_id,feature_id,stage\n4,0,103,1.0\n",
}


def flowline_features(comids):
    return [
        {"type": "Feature", "id": comid, "properties": {"nhdplus_comid": comid},
         "geometry": {"type": "LineString", "coordinates": REACH_COORDINATES[comid]}}
        for comid in comids
    ]


def watershed_features(hucs):
    return [
        {"type": "Feature", "properties": {"huc8": huc8},
         "geometry": {"type": "Polygon", "coordinates": [WATERSHEDS[huc8]]}}
        for huc8 in hucs
    ]


class Services:
    """Stands in for NLDI, the Watershed Boundary Dataset and the HAND-FIM bucket."""

    def __init__(self, comids=(101, 102, 103, 104), hucs=("11111111", "22222222"), position=101):
        self.comids = comids
        self.hucs = hucs
        self.position = position
        self.requests = []

    def handler(self, request):
        import httpx

        self.requests.append(request)
        path = request.url.path
        if path.endswith("/position"):
            if self.position is None:
                return httpx.Response(200, json={"type": "FeatureCollection", "features": []})
            return httpx.Response(200, json={"features": [{"properties": {"comid": self.position}}]})
        if path.endswith("/navigation/DM/flowlines"):
            return httpx.Response(200, json={"type": "FeatureCollection", "features": flowline_features(self.comids)})
        if request.url.host == "hydro.nationalmap.gov":
            return httpx.Response(200, json={"type": "FeatureCollection", "features": watershed_features(self.hucs)})
        if request.url.host.startswith("ciroh-owp-hand-fim"):
            huc8 = path.split("/")[-2]
            if huc8 in HYDROTABLES:
                return httpx.Response(200, text=HYDROTABLES[huc8])
            return httpx.Response(404, text="missing")
        return httpx.Response(500, text="unexpected request " + str(request.url))

    def client_factory(self):
        import httpx

        real_client = httpx.Client
        return lambda **kwargs: real_client(transport=httpx.MockTransport(self.handler), **kwargs)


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

    def namespace(self, **overrides):
        namespace = {}
        for cell_id in ("setup", "config", "helpers"):
            exec(self.sources[cell_id], namespace)
        namespace.update(overrides)
        return namespace

    def run_cells(self, services, cell_ids=("trace", "coverage"), **overrides):
        namespace = self.namespace(**overrides)
        output = io.StringIO()
        with patch("httpx.Client", services.client_factory()), redirect_stdout(output):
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

    def test_invalid_downstream_miles_are_rejected(self):
        namespace = {}
        exec(self.sources["setup"], namespace)
        for bad in (0, -5, "float('nan')", "float('inf')", "'40'", "None"):
            with self.subTest(value=bad):
                source = self.sources["config"].replace("DOWNSTREAM_MILES = 40", f"DOWNSTREAM_MILES = {bad}")
                with self.assertRaisesRegex(ValueError, "DOWNSTREAM_MILES"):
                    exec(source, dict(namespace))

    def test_get_json_retries_server_errors_then_succeeds(self):
        import httpx

        statuses = iter([504, 503, 200])
        calls = []

        def handler(request):
            calls.append(request)
            status = next(statuses)
            return httpx.Response(status, json={"ok": True}) if status == 200 else httpx.Response(status)

        namespace = self.namespace()
        with httpx.Client(transport=httpx.MockTransport(handler)) as client, patch.object(time, "sleep") as sleep:
            result = namespace["__get_json"](client, "https://example.test/x", {})
        self.assertEqual(result, {"ok": True})
        self.assertEqual(len(calls), 3)
        self.assertEqual(sleep.call_count, 2)

    def test_get_json_gives_up_with_the_last_problem(self):
        import httpx

        namespace = self.namespace()
        transport = httpx.MockTransport(lambda request: httpx.Response(504))
        with httpx.Client(transport=transport) as client, patch.object(time, "sleep"):
            with self.assertRaisesRegex(RuntimeError, "failed after 4 attempts.*HTTP 504"):
                namespace["__get_json"](client, "https://example.test/x", {})

    def test_get_json_does_not_retry_client_errors(self):
        import httpx

        calls = []

        def handler(request):
            calls.append(request)
            return httpx.Response(404)

        namespace = self.namespace()
        with httpx.Client(transport=httpx.MockTransport(handler)) as client, patch.object(time, "sleep"):
            with self.assertRaises(httpx.HTTPStatusError):
                namespace["__get_json"](client, "https://example.test/x", {})
        self.assertEqual(len(calls), 1)

    def test_get_json_retries_dropped_connections(self):
        import httpx

        attempts = []

        def handler(request):
            attempts.append(request)
            if len(attempts) == 1:
                raise httpx.ConnectError("dropped")
            return httpx.Response(200, json={"ok": 1})

        namespace = self.namespace()
        with httpx.Client(transport=httpx.MockTransport(handler)) as client, patch.object(time, "sleep"):
            self.assertEqual(namespace["__get_json"](client, "https://example.test/x", {}), {"ok": 1})

    def test_get_json_rejects_non_json(self):
        import httpx

        namespace = self.namespace()
        transport = httpx.MockTransport(lambda request: httpx.Response(200, text="<html>"))
        with httpx.Client(transport=transport) as client:
            with self.assertRaisesRegex(RuntimeError, "did not return JSON"):
                namespace["__get_json"](client, "https://example.test/x", {})

    def test_start_reach_is_found_and_returned_as_text(self):
        services = Services()
        namespace = self.namespace()
        with patch("httpx.Client", services.client_factory()):
            import httpx

            with httpx.Client() as client:
                self.assertEqual(namespace["__find_start_comid"](client, (-121.4876, 39.5383)), "101")
        self.assertEqual(services.requests[0].url.params["coords"], "POINT(-121.4876 39.5383)")

    def test_no_reach_at_the_point_is_an_explicit_error(self):
        services = Services(position=None)
        namespace = self.namespace()
        with patch("httpx.Client", services.client_factory()):
            import httpx

            with httpx.Client() as client:
                with self.assertRaisesRegex(RuntimeError, "No NHDPlus reach found"):
                    namespace["__find_start_comid"](client, (0.0, 0.0))

    def test_trace_requests_the_distance_in_km_without_trimming_and_keeps_whole_reaches(self):
        services = Services()
        namespace = self.namespace()
        with patch("httpx.Client", services.client_factory()):
            import httpx

            with httpx.Client() as client:
                reaches = namespace["__trace_downstream"](client, "101", 2)
        query = dict(services.requests[0].url.params)
        self.assertAlmostEqual(float(query["distance"]), 2 * 1.609344)
        self.assertEqual(query["trimStart"], "false")
        self.assertEqual(list(reaches["feature_id"]), ["101", "102", "103", "104"])
        self.assertTrue((reaches["length_km"].between(0.8, 0.9)).all())
        self.assertAlmostEqual(reaches["cumulative_km"].iloc[-1], reaches["length_km"].sum())
        self.assertTrue(reaches["cumulative_km"].is_monotonic_increasing)
        self.assertEqual(reaches.crs.to_epsg(), 4326)

    def test_trace_rejects_reaches_out_of_downstream_order(self):
        services = Services(comids=(101, 103, 102))
        namespace = self.namespace()
        with patch("httpx.Client", services.client_factory()):
            import httpx

            with httpx.Client() as client:
                with self.assertRaisesRegex(RuntimeError, "out of downstream order"):
                    namespace["__trace_downstream"](client, "101", 2)

    def test_trace_with_no_reaches_is_an_explicit_error(self):
        services = Services(comids=())
        namespace = self.namespace()
        with patch("httpx.Client", services.client_factory()):
            import httpx

            with httpx.Client() as client:
                with self.assertRaisesRegex(RuntimeError, "no reaches downstream"):
                    namespace["__trace_downstream"](client, "101", 2)

    def test_huc8_is_assigned_per_reach_midpoint_and_unmatched_reaches_are_empty(self):
        services = Services(hucs=("11111111",))
        namespace = self.namespace()
        with patch("httpx.Client", services.client_factory()):
            import httpx

            with httpx.Client() as client:
                reaches = namespace["__assign_huc8"](client, namespace["__trace_downstream"](client, "101", 2))
        self.assertEqual(list(reaches["huc8"].fillna("none")), ["11111111", "11111111", "none", "none"])
        self.assertEqual(len(reaches), 4)

    def test_hydrotable_ids_stream_the_feature_id_column(self):
        services = Services()
        namespace = self.namespace()
        with patch("httpx.Client", services.client_factory()):
            import httpx

            with httpx.Client() as client:
                self.assertEqual(namespace["__hand_fim_feature_ids"](client, "11111111"), {"101", "102"})
                self.assertEqual(namespace["__hand_fim_feature_ids"](client, "99999999"), set())
        self.assertIn("hand_fim_4_5_2_11/11111111/hydrotable.csv", str(services.requests[0].url))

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
            "2": "reach is not in the HUC-8 hydrotable",
            "3": "HUC-8 has no HAND-FIM data",
            "4": "no HUC-8 contains the reach",
        })
        self.assertIsInstance(dropped["reason"], pd.Series)

    def test_trace_and_coverage_cells_end_to_end_across_two_huc8s(self):
        services = Services()
        namespace, output = self.run_cells(services, DOWNSTREAM_MILES=2)
        self.assertEqual(list(namespace["hand_fim_reaches"]["feature_id"]), ["101", "102", "103"])
        self.assertEqual(list(namespace["hand_fim_reaches"]["huc8"]), ["11111111", "11111111", "22222222"])
        self.assertEqual(list(namespace["dropped"]["feature_id"]), ["104"])
        self.assertIn("traced 2.1 miles over 4 reaches", output)
        self.assertIn("3 of 4 reaches can be mapped; 1 dropped", output)
        self.assertIn("11111111, 22222222", output)
        self.assertNotIn("Warning", output)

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
        services = Services(comids=(104,), hucs=("22222222",), position=104)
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
        self.assertEqual(list(dropped_frame["reason"]), ["reach is not in the HUC-8 hydrotable"])


if __name__ == "__main__":
    unittest.main()
