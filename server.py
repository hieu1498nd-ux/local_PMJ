"""Offline HTTP API and static UI server for local_PMJ (bound strictly to 127.0.0.1)."""

from __future__ import annotations

import argparse
import errno
import html
import json
import mimetypes
import os
import sys
import traceback
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from pmj_engine.datastore import DataTable, FormulaError, TableStore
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

BASE_DIR = Path(__file__).resolve().parent
UI_DIR = BASE_DIR / "ui"
SAMPLE_DIR = BASE_DIR / "sample_data"

SAMPLE_DESCRIPTIONS = {
    "iris_classic.csv": "Iris Classic (150 rows) — Distribution, Fit Y by X, PCA & Clustering",
    "semiconductor_yield.csv": "Semiconductor Yield (120 rows) — Fit Model, Oneway ANOVA, Logistic",
    "manufacturing_spc.csv": "Manufacturing SPC (60 rows) — Xbar-R & I-MR Control Charts, Capability",
    "marketing_survey.csv": "Marketing Survey (100 rows) — Contingency, Tabulate, Graph Builder",
}


def create_app_state() -> TableStore:
    store = TableStore()
    default_sample = SAMPLE_DIR / "iris_classic.csv"
    if default_sample.exists():
        text = default_sample.read_text(encoding="utf-8")
        store.add(DataTable.from_csv_text("iris_classic", text))
    return store


class PMJRequestHandler(BaseHTTPRequestHandler):
    store: TableStore

    def log_message(self, format: str, *args: Any) -> None:
        # Suppress noisy per-request stderr logs when launched inside macOS .app
        if os.environ.get("PMJ_VERBOSE") == "1":
            super().log_message(format, *args)

    def _send_json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_text(self, text: str, content_type: str = "text/plain; charset=utf-8", status: int = 200, filename: str | None = None) -> None:
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path == "/api/health":
                self._send_json({"status": "ok", "app": "local_PMJ", "tables_count": len(self.store.tables)})
                return

            if path == "/api/samples":
                items = []
                if SAMPLE_DIR.exists():
                    for p in sorted(SAMPLE_DIR.glob("*.csv")):
                        items.append({
                            "filename": p.name,
                            "description": SAMPLE_DESCRIPTIONS.get(p.name, p.name),
                        })
                self._send_json({"samples": items})
                return

            if path == "/api/tables":
                self._send_json({"tables": self.store.list_summaries()})
                return

            if path.startswith("/api/tables/"):
                parts = [unquote(x) for x in path.split("/") if x]
                if len(parts) == 3:
                    tbl = self.store.get(parts[2])
                    self._send_json(tbl.to_pmj_dict())
                    return

            if path == "/api/journal":
                self._send_json({"entries": self.store.journal})
                return

            if path == "/api/journal/export_html":
                html_doc = self._render_journal_html()
                self._send_text(html_doc, content_type="text/html; charset=utf-8", filename="local_PMJ_Journal.html")
                return

            # Static files from ui/
            self._serve_static(path)
        except KeyError as exc:
            self._send_json({"error": str(exc)}, status=404)
        except Exception as exc:
            self._send_json({"error": str(exc), "trace": traceback.format_exc()}, status=500)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            body = self._read_json()

            if path == "/api/samples/load":
                fname = os.path.basename(str(body.get("filename", "")))
                target = SAMPLE_DIR / fname
                if not target.exists():
                    self._send_json({"error": f"Sample not found: {fname}"}, status=404)
                    return
                tbl = DataTable.from_csv_text(target.stem, target.read_text(encoding="utf-8"))
                self.store.add(tbl)
                self._send_json(tbl.to_pmj_dict(), status=201)
                return

            if path == "/api/tables/import":
                name = str(body.get("name", "Imported Table")).strip() or "Imported Table"
                fmt = str(body.get("format", "csv")).lower()
                content = str(body.get("content", ""))
                if fmt in ("csv", "txt"):
                    tbl = DataTable.from_csv_text(name, content, delimiter=",")
                elif fmt == "tsv":
                    tbl = DataTable.from_csv_text(name, content, delimiter="\t")
                elif fmt in ("json", "pmj"):
                    tbl = DataTable.from_json_text(name, content)
                else:
                    self._send_json({"error": f"Unsupported format: {fmt}"}, status=400)
                    return
                self.store.add(tbl)
                self._send_json(tbl.to_pmj_dict(), status=201)
                return

            if path.startswith("/api/tables/"):
                parts = [unquote(x) for x in path.split("/") if x]
                if len(parts) == 4:
                    tbl = self.store.get(parts[2])
                    action = parts[3]

                    if action == "export":
                        fmt = str(body.get("format", "csv")).lower()
                        if fmt == "csv":
                            self._send_json({"filename": f"{tbl.name}.csv", "content": tbl.to_csv_text(",")})
                        elif fmt == "tsv":
                            self._send_json({"filename": f"{tbl.name}.tsv", "content": tbl.to_csv_text("\t")})
                        else:
                            self._send_json({"filename": f"{tbl.name}.pmj", "content": json.dumps(tbl.to_pmj_dict(), indent=2)})
                        return

                    if action == "column_meta":
                        if "formula" in body and body.get("formula"):
                            meta = tbl.add_formula_column(
                                col_name=str(body["col_name"]),
                                formula=str(body["formula"]),
                                modeling_type=str(body.get("modeling_type", "continuous")),
                            )
                        else:
                            meta = tbl.set_column_meta(
                                name=str(body["col_name"]),
                                modeling_type=body.get("modeling_type"),
                                data_type=body.get("data_type"),
                            )
                        self._send_json({"column": meta.to_dict(), "table": tbl.to_pmj_dict()})
                        return

                    if action == "cell":
                        tbl.update_cell(int(body["row_idx"]), str(body["col_name"]), body.get("value"))
                        self._send_json(tbl.to_pmj_dict())
                        return

                    if action == "row_states":
                        tbl.set_row_states(
                            row_indices=[int(i) for i in body.get("row_indices", [])],
                            action=str(body["action"]),
                            value=bool(body.get("value", True)),
                        )
                        self._send_json(tbl.to_pmj_dict())
                        return

                    if action == "transform":
                        op = str(body.get("op", ""))
                        if op == "summary":
                            new_tbl = tbl.summary_table(
                                group_cols=list(body.get("group_cols", [])),
                                stat_cols=list(body.get("stat_cols", [])),
                                stats=list(body.get("stats", ["n", "mean", "std"])),
                            )
                        elif op == "subset":
                            new_tbl = tbl.subset_table(
                                selected_only=bool(body.get("selected_only", False)),
                                exclude_excluded=bool(body.get("exclude_excluded", True)),
                                col_names=body.get("col_names"),
                            )
                        elif op == "sort":
                            new_tbl = tbl.sort_table(
                                by_cols=list(body.get("by_cols", [])),
                                ascending=bool(body.get("ascending", True)),
                            )
                        elif op == "stack":
                            new_tbl = tbl.stack_table(
                                stack_cols=list(body.get("stack_cols", [])),
                                label_col=str(body.get("label_col", "Label")),
                                data_col=str(body.get("data_col", "Data")),
                            )
                        elif op == "split":
                            new_tbl = tbl.split_table(
                                split_by_col=str(body["split_by_col"]),
                                value_col=str(body["value_col"]),
                                group_cols=list(body.get("group_cols", [])),
                            )
                        elif op == "transpose":
                            new_tbl = tbl.transpose_table(label_col=body.get("label_col"))
                        elif op == "join":
                            right_tbl = self.store.get(str(body["right_table_id"]))
                            new_tbl = DataTable.join(
                                left=tbl,
                                right=right_tbl,
                                key_col=str(body["key_col"]),
                                how=str(body.get("how", "inner")),
                            )
                        elif op == "concatenate":
                            other_tbl = self.store.get(str(body["other_table_id"]))
                            new_tbl = DataTable.concatenate([tbl, other_tbl], name=f"{tbl.name} + {other_tbl.name}")
                        else:
                            self._send_json({"error": f"Unknown transform op: {op}"}, status=400)
                            return
                        self.store.add(new_tbl)
                        self._send_json(new_tbl.to_pmj_dict(), status=201)
                        return

            # Analytical platforms
            if path == "/api/analyze/distribution":
                tbl = self.store.get(str(body["table_id"]))
                res = run_distribution(
                    tbl,
                    cols=list(body.get("cols", [])),
                    lsl=body.get("lsl"),
                    target=body.get("target"),
                    usl=body.get("usl"),
                )
                self._send_json(res)
                return

            if path == "/api/analyze/fit_y_by_x":
                tbl = self.store.get(str(body["table_id"]))
                res = run_fit_y_by_x(
                    tbl,
                    y_col=str(body["y_col"]),
                    x_col=str(body["x_col"]),
                    poly_degree=int(body.get("poly_degree", 1)),
                )
                self._send_json(res)
                return

            if path == "/api/analyze/fit_model":
                tbl = self.store.get(str(body["table_id"]))
                res = run_fit_model(tbl, y_col=str(body["y_col"]), x_cols=list(body.get("x_cols", [])))
                self._send_json(res)
                return

            if path == "/api/analyze/multivariate":
                tbl = self.store.get(str(body["table_id"]))
                res = run_multivariate(
                    tbl,
                    cols=list(body.get("cols", [])),
                    n_clusters=int(body.get("n_clusters", 3)),
                )
                self._send_json(res)
                return

            if path == "/api/analyze/control_chart":
                tbl = self.store.get(str(body["table_id"]))
                res = run_control_chart(
                    tbl,
                    y_col=str(body["y_col"]),
                    subgroup_col=body.get("subgroup_col") or None,
                    chart_type=str(body.get("chart_type", "imr")),
                )
                self._send_json(res)
                return

            if path == "/api/analyze/tabulate":
                tbl = self.store.get(str(body["table_id"]))
                res = run_tabulate(
                    tbl,
                    group_cols=list(body.get("group_cols", [])),
                    value_cols=list(body.get("value_cols", [])),
                    agg_funcs=list(body.get("agg_funcs", ["n", "mean", "std"])),
                )
                self._send_json(res)
                return

            if path == "/api/analyze/doe":
                new_tbl = run_doe(
                    design_type=str(body.get("design_type", "full_factorial")),
                    factors=list(body.get("factors", [])),
                )
                self.store.add(new_tbl)
                self._send_json(new_tbl.to_pmj_dict(), status=201)
                return

            if path == "/api/analyze/graph_builder":
                tbl = self.store.get(str(body["table_id"]))
                res = run_graph_builder(
                    tbl,
                    x_col=body.get("x_col") or None,
                    y_col=body.get("y_col") or None,
                    color_col=body.get("color_col") or None,
                    chart_type=str(body.get("chart_type", "scatter")),
                )
                self._send_json(res)
                return

            if path == "/api/journal/add":
                entry = {
                    "title": str(body.get("title", "Analysis")),
                    "platform": str(body.get("platform", "")),
                    "command": str(body.get("command", "")),
                    "summary_html": str(body.get("summary_html", "")),
                }
                self.store.journal.append(entry)
                self._send_json({"entries": self.store.journal}, status=201)
                return

            self._send_json({"error": f"Unknown endpoint: {path}"}, status=404)
        except (KeyError, ValueError, FormulaError) as exc:
            self._send_json({"error": str(exc)}, status=400)
        except Exception as exc:
            self._send_json({"error": str(exc), "trace": traceback.format_exc()}, status=500)

    def _serve_static(self, path: str) -> None:
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        target = (UI_DIR / rel).resolve()
        if not str(target).startswith(str(UI_DIR.resolve())) or not target.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "File not found")
            return
        ctype, _ = mimetypes.guess_type(str(target))
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _render_journal_html(self) -> str:
        sections = []
        for idx, e in enumerate(self.store.journal, start=1):
            sections.append(
                f"<section style='margin-bottom:24px;padding:16px;border:1px solid #d1d5db;border-radius:8px;'>"
                f"<h2>{idx}. {html.escape(e.get('title', 'Report'))}</h2>"
                f"<pre style='background:#f3f4f6;padding:8px;border-radius:4px;overflow:auto;'>{html.escape(e.get('command', ''))}</pre>"
                f"<div>{e.get('summary_html', '')}</div>"
                f"</section>"
            )
        body = "\n".join(sections) if sections else "<p>No pinned journal entries yet.</p>"
        return (
            "<!DOCTYPE html><html><head><meta charset='utf-8'>"
            "<title>local_PMJ Offline Journal</title>"
            "<style>body{font-family:-apple-system,BlinkMacSystemFont,sans-serif;max-width:980px;margin:32px auto;color:#111827;}"
            "table{border-collapse:collapse;width:100%;margin:8px 0;}th,td{border:1px solid #e5e7eb;padding:6px 8px;text-align:left;font-size:13px;}"
            "th{background:#f9fafb;}</style></head>"
            f"<body><h1>local_PMJ — Offline Analysis Journal</h1>{body}</body></html>"
        )


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


def start_server(port: int = 8765, print_port: bool = False) -> tuple[ThreadingHTTPServer, int]:
    store = create_app_state()

    class BoundHandler(PMJRequestHandler):
        pass

    BoundHandler.store = store
    try:
        httpd = ReusableThreadingHTTPServer(("127.0.0.1", port), BoundHandler)
    except OSError as exc:
        if exc.errno == errno.EADDRINUSE and port != 0:
            if not print_port:
                print(
                    f"Port {port} is already in use; falling back to a free localhost port.",
                    file=sys.stderr,
                    flush=True,
                )
            httpd = ReusableThreadingHTTPServer(("127.0.0.1", 0), BoundHandler)
        else:
            raise
    actual_port = httpd.server_address[1]
    if print_port:
        print(f"PORT:{actual_port}", flush=True)
    return httpd, actual_port


def main() -> None:
    parser = argparse.ArgumentParser(description="local_PMJ offline statistical server")
    parser.add_argument("--port", type=int, default=8765, help="Port to bind on 127.0.0.1 (0 for ephemeral)")
    parser.add_argument("--print-port", action="store_true", help="Print PORT:<num> on startup")
    args = parser.parse_args()

    httpd, actual_port = start_server(port=args.port, print_port=args.print_port)
    if not args.print_port:
        print(f"local_PMJ running offline at http://127.0.0.1:{actual_port}/", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
