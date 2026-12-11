"""Unit and integration tests for local_PMJ."""

import json
import threading
import unittest
import urllib.request
from pathlib import Path

from pmj_engine.datastore import DataTable, FormulaError
from pmj_engine.platforms import (
    run_control_chart,
    run_distribution,
    run_doe,
    run_fit_model,
    run_fit_y_by_x,
    run_graph_builder,
    run_multivariate,
    run_tabulate,
)
from pmj_engine.stats_math import chi2_sf, f_sf, normal_cdf, normal_ppf, t_ppf, t_sf
from server import start_server

SAMPLE_DIR = Path(__file__).resolve().parent.parent / "sample_data"


class TestStatsMath(unittest.TestCase):
    def test_normal_cdf_and_ppf(self) -> None:
        self.assertAlmostEqual(normal_cdf(0.0), 0.5, places=6)
        self.assertAlmostEqual(normal_cdf(1.95996398), 0.975, places=5)
        self.assertAlmostEqual(normal_ppf(0.975), 1.959964, places=4)
        self.assertAlmostEqual(normal_ppf(0.025), -1.959964, places=4)

    def test_t_distribution(self) -> None:
        # Two-sided p-value for t=2.228139, df=10 is ~0.05
        self.assertAlmostEqual(t_sf(2.228139, 10), 0.05, places=4)
        self.assertAlmostEqual(t_ppf(0.975, 10), 2.228139, places=4)

    def test_f_and_chi2(self) -> None:
        # F(2, 12) critical value at alpha=0.05 is ~3.8853
        self.assertAlmostEqual(f_sf(3.88529, 2, 12), 0.05, places=4)
        # Chi2(df=2) at 5.99146 is ~0.05
        self.assertAlmostEqual(chi2_sf(5.99146, 2), 0.05, places=4)


class TestDataStore(unittest.TestCase):
    def test_csv_formula_exclusion_and_transforms(self) -> None:
        csv_text = "Group,X,Y\nA,1,10\nA,2,20\nB,3,30\nB,4,40\n"
        tbl = DataTable.from_csv_text("test", csv_text)
        self.assertEqual(len(tbl.rows), 4)
        self.assertEqual(tbl.get_column_meta("X").modeling_type, "continuous")
        self.assertEqual(tbl.get_column_meta("Group").modeling_type, "nominal")

        tbl.add_formula_column("XY", "X * Y + 1")
        self.assertEqual([r[3] for r in tbl.rows], [11.0, 41.0, 91.0, 161.0])

        with self.assertRaises(FormulaError):
            tbl.evaluate_formula("__import__('os').system('echo nope')")

        tbl.set_row_states([3], "excluded", True)
        self.assertEqual(len(tbl.active_row_indices()), 3)

        summ = tbl.summary_table(["Group"], ["Y"], ["n", "mean"])
        self.assertEqual(len(summ.rows), 2)

        sub = tbl.subset_table(exclude_excluded=True)
        self.assertEqual(len(sub.rows), 3)

        srt = tbl.sort_table(["Y"], ascending=False)
        self.assertEqual(srt.rows[0][2], 40.0)

        stk = tbl.stack_table(["X", "Y"])
        self.assertEqual(len(stk.rows), 8)

        tr = tbl.transpose_table()
        self.assertEqual(len(tr.rows), 4)

        joined = DataTable.join(tbl, DataTable.from_csv_text("r", "Group,Tag\nA,Alpha\n"), "Group", how="inner")
        self.assertEqual(len(joined.rows), 2)


class TestPlatforms(unittest.TestCase):
    def setUp(self) -> None:
        self.iris = DataTable.from_csv_text("iris", (SAMPLE_DIR / "iris_classic.csv").read_text())
        self.semi = DataTable.from_csv_text("semi", (SAMPLE_DIR / "semiconductor_yield.csv").read_text())
        self.spc = DataTable.from_csv_text("spc", (SAMPLE_DIR / "manufacturing_spc.csv").read_text())
        self.mkt = DataTable.from_csv_text("mkt", (SAMPLE_DIR / "marketing_survey.csv").read_text())

    def test_distribution_and_capability(self) -> None:
        res = run_distribution(self.spc, ["Measurement"], lsl=8.5, target=10.0, usl=11.5)
        rep = res["reports"][0]
        self.assertEqual(rep["n"], 60)
        self.assertIsNotNone(rep["capability"]["cpk"])

    def test_fit_y_by_x_all_modes(self) -> None:
        biv = run_fit_y_by_x(self.iris, "Petal Length", "Sepal Length")
        self.assertEqual(biv["mode"], "Bivariate")
        self.assertGreater(biv["summary_of_fit"]["r_square"], 0.4)

        ow = run_fit_y_by_x(self.iris, "Petal Length", "Species")
        self.assertEqual(ow["mode"], "Oneway ANOVA")
        self.assertLess(ow["anova"][0]["p_value"], 0.001)

        self.mkt.set_column_meta("Converted", modeling_type="nominal")
        self.mkt.set_column_meta("Channel", modeling_type="nominal")
        cont = run_fit_y_by_x(self.mkt, "Converted", "Channel")
        self.assertEqual(cont["mode"], "Contingency")
        self.assertEqual(len(cont["tests"]), 2)

        self.semi.set_column_meta("PassFail", modeling_type="nominal")
        logi = run_fit_y_by_x(self.semi, "PassFail", "Temperature")
        self.assertEqual(logi["mode"], "Logistic")
        self.assertIsNotNone(logi["whole_model_test"]["auc"])

    def test_fit_model_and_multivariate(self) -> None:
        fm = run_fit_model(self.semi, "Yield", ["Temperature", "Pressure", "EtchTime", "Tool"])
        self.assertGreater(fm["summary_of_fit"]["r_square"], 0.5)

        mv = run_multivariate(self.iris, ["Sepal Length", "Sepal Width", "Petal Length", "Petal Width"], n_clusters=3)
        self.assertEqual(len(mv["pca"]["summary"]), 4)
        self.assertEqual(sum(mv["clustering"]["counts"]), 150)

    def test_control_chart_tabulate_doe_graph(self) -> None:
        cc_xbar = run_control_chart(self.spc, "Measurement", subgroup_col="Subgroup", chart_type="xbar_r")
        self.assertEqual(cc_xbar["chart_type"], "Xbar-R")
        self.assertTrue(len(cc_xbar["primary"]["ooc"]) >= 1)

        cc_imr = run_control_chart(self.spc, "Measurement", chart_type="imr")
        self.assertEqual(cc_imr["chart_type"], "I-MR")

        tab = run_tabulate(self.mkt, ["Segment"], ["Spend"], ["n", "mean"])
        self.assertEqual(len(tab["rows"]), 3)

        doe_tbl = run_doe("response_surface", [{"name": "Temp", "low": 300, "high": 400}, {"name": "Pres", "low": 30, "high": 60}])
        self.assertEqual(len(doe_tbl.rows), 11)

        gb = run_graph_builder(self.iris, x_col="Sepal Length", y_col="Petal Length", color_col="Species", chart_type="scatter")
        self.assertEqual(len(gb["records"]), 150)


class TestHTTPServer(unittest.TestCase):
    def test_api_end_to_end(self) -> None:
        import io
        from server import PMJRequestHandler, create_app_state

        class MockRequest:
            def __init__(self, raw: bytes) -> None:
                self._in = io.BytesIO(raw)
                self._out = io.BytesIO()

            def makefile(self, mode: str, *args, **kwargs):
                return self._in if "r" in mode else self._out

            def sendall(self, data: bytes) -> None:
                self._out.write(data)

        class BoundHandler(PMJRequestHandler):
            store = create_app_state()

        def call_handler(raw_req: bytes) -> dict:
            req = MockRequest(raw_req)
            BoundHandler(req, ("127.0.0.1", 0), None)
            resp_text = req._out.getvalue().decode("utf-8")
            _, body = resp_text.split("\r\n\r\n", 1)
            return json.loads(body)

        health = call_handler(b"GET /api/health HTTP/1.1\r\nHost: localhost\r\n\r\n")
        self.assertEqual(health["status"], "ok")

        tables = call_handler(b"GET /api/tables HTTP/1.1\r\nHost: localhost\r\n\r\n")["tables"]
        self.assertGreaterEqual(len(tables), 1)
        tid = tables[0]["id"]

        payload = json.dumps({"table_id": tid, "cols": ["Sepal Length"]}).encode("utf-8")
        post_req = (
            f"POST /api/analyze/distribution HTTP/1.1\r\nHost: localhost\r\n"
            f"Content-Type: application/json\r\nContent-Length: {len(payload)}\r\n\r\n"
        ).encode("utf-8") + payload
        dist = call_handler(post_req)
        self.assertEqual(dist["platform"], "Distribution")
        self.assertEqual(dist["reports"][0]["n"], 150)

    def test_port_in_use_fallback(self) -> None:
        import errno
        from unittest.mock import MagicMock, patch

        fake_server = MagicMock()
        fake_server.server_address = ("127.0.0.1", 54321)

        with patch("server.ReusableThreadingHTTPServer") as mock_srv:
            mock_srv.side_effect = [OSError(errno.EADDRINUSE, "Address already in use"), fake_server]
            httpd, actual_port = start_server(port=8765, print_port=False)
            self.assertIs(httpd, fake_server)
            self.assertEqual(actual_port, 54321)
            self.assertEqual(mock_srv.call_args_list[0].args[0], ("127.0.0.1", 8765))
            self.assertEqual(mock_srv.call_args_list[1].args[0], ("127.0.0.1", 0))


if __name__ == "__main__":
    unittest.main()
