"""Data table model, importers/exporters, safe AST formula evaluator, and Tables transforms."""

from __future__ import annotations

import ast
import csv
import io
import json
import math
import statistics
import uuid
from dataclasses import dataclass, field
from typing import Any


def _is_missing(val: Any) -> bool:
    if val is None:
        return True
    if isinstance(val, str) and val.strip() == "":
        return True
    if isinstance(val, float) and math.isnan(val):
        return True
    return False


def _try_float(val: Any) -> float | None:
    if _is_missing(val):
        return None
    if isinstance(val, bool):
        return 1.0 if val else 0.0
    if isinstance(val, (int, float)):
        f = float(val)
        return None if math.isnan(f) else f
    try:
        f = float(str(val).strip())
        return None if math.isnan(f) else f
    except (ValueError, TypeError):
        return None


def _infer_column_meta(name: str, values: list[Any]) -> ColumnMeta:
    non_missing = [v for v in values if not _is_missing(v)]
    if not non_missing:
        return ColumnMeta(name=name, data_type="character", modeling_type="nominal")
    parsed = [_try_float(v) for v in non_missing]
    if all(p is not None for p in parsed):
        unique_vals = set(parsed)
        # Heuristic: integer-like with <= 5 unique values could still be continuous,
        # but binary 0/1 or small codes with few unique values default to continuous unless named ID/Flag
        return ColumnMeta(name=name, data_type="numeric", modeling_type="continuous")
    return ColumnMeta(name=name, data_type="character", modeling_type="nominal")


@dataclass
class ColumnMeta:
    name: str
    data_type: str = "numeric"  # "numeric" | "character"
    modeling_type: str = "continuous"  # "continuous" | "ordinal" | "nominal"
    formula: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "data_type": self.data_type,
            "modeling_type": self.modeling_type,
            "formula": self.formula,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ColumnMeta":
        return cls(
            name=d["name"],
            data_type=d.get("data_type", "numeric"),
            modeling_type=d.get("modeling_type", "continuous"),
            formula=d.get("formula"),
        )


@dataclass
class RowState:
    excluded: bool = False
    hidden: bool = False
    selected: bool = False

    def to_dict(self) -> dict[str, bool]:
        return {
            "excluded": self.excluded,
            "hidden": self.hidden,
            "selected": self.selected,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "RowState":
        return cls(
            excluded=bool(d.get("excluded", False)),
            hidden=bool(d.get("hidden", False)),
            selected=bool(d.get("selected", False)),
        )


class FormulaError(ValueError):
    """Raised when a column formula cannot be parsed or evaluated safely."""


_ALLOWED_FUNCS = {
    "if_else",
    "log",
    "ln",
    "exp",
    "sqrt",
    "abs",
    "round",
    "sin",
    "cos",
    "col_mean",
    "col_std",
    "zscore",
    "col",
}


class DataTable:
    """In-memory JMP-style data table with modeling types, row states, and formulas."""

    def __init__(
        self,
        name: str,
        columns: list[ColumnMeta],
        rows: list[list[Any]],
        row_states: list[RowState] | None = None,
        table_id: str | None = None,
    ) -> None:
        self.id = table_id or uuid.uuid4().hex[:8]
        self.name = name
        self.columns = columns
        self.rows = rows
        if row_states is not None and len(row_states) == len(rows):
            self.row_states = row_states
        else:
            self.row_states = [RowState() for _ in range(len(rows))]

    @property
    def col_names(self) -> list[str]:
        return [c.name for c in self.columns]

    def col_index(self, name: str) -> int:
        for idx, c in enumerate(self.columns):
            if c.name == name:
                return idx
        raise KeyError(f"Column not found: {name}")

    def get_column_meta(self, name: str) -> ColumnMeta:
        return self.columns[self.col_index(name)]

    def active_row_indices(self, include_hidden: bool = True) -> list[int]:
        out = []
        for i, st in enumerate(self.row_states):
            if st.excluded:
                continue
            if not include_hidden and st.hidden:
                continue
            out.append(i)
        return out

    def column_values(self, name: str, active_only: bool = True, include_hidden: bool = True) -> list[Any]:
        idx = self.col_index(name)
        indices = self.active_row_indices(include_hidden=include_hidden) if active_only else range(len(self.rows))
        return [self.rows[i][idx] for i in indices]

    def numeric_values(self, name: str, active_only: bool = True) -> list[float | None]:
        vals = self.column_values(name, active_only=active_only)
        return [_try_float(v) for v in vals]

    def set_column_meta(self, name: str, modeling_type: str | None = None, data_type: str | None = None) -> ColumnMeta:
        meta = self.get_column_meta(name)
        if modeling_type is not None:
            if modeling_type not in ("continuous", "ordinal", "nominal"):
                raise ValueError(f"Invalid modeling_type: {modeling_type}")
            meta.modeling_type = modeling_type
        if data_type is not None:
            if data_type not in ("numeric", "character"):
                raise ValueError(f"Invalid data_type: {data_type}")
            meta.data_type = data_type
        return meta

    def update_cell(self, row_idx: int, col_name: str, value: Any) -> None:
        c_idx = self.col_index(col_name)
        meta = self.columns[c_idx]
        if meta.data_type == "numeric":
            num = _try_float(value)
            self.rows[row_idx][c_idx] = num if num is not None else (None if _is_missing(value) else value)
        else:
            self.rows[row_idx][c_idx] = None if _is_missing(value) else str(value)

    def set_row_states(self, row_indices: list[int], action: str, value: bool = True) -> None:
        if action not in ("excluded", "hidden", "selected"):
            raise ValueError(f"Invalid row state action: {action}")
        for idx in row_indices:
            if 0 <= idx < len(self.row_states):
                setattr(self.row_states[idx], action, bool(value))

    def add_formula_column(self, col_name: str, formula: str, modeling_type: str = "continuous") -> ColumnMeta:
        computed = self.evaluate_formula(formula)
        is_num = all(v is None or isinstance(v, (int, float)) for v in computed)
        data_type = "numeric" if is_num else "character"
        if data_type == "character" and modeling_type == "continuous":
            modeling_type = "nominal"

        try:
            idx = self.col_index(col_name)
            self.columns[idx].data_type = data_type
            self.columns[idx].modeling_type = modeling_type
            self.columns[idx].formula = formula
            for r_i, val in enumerate(computed):
                self.rows[r_i][idx] = val
            return self.columns[idx]
        except KeyError:
            meta = ColumnMeta(
                name=col_name,
                data_type=data_type,
                modeling_type=modeling_type,
                formula=formula,
            )
            self.columns.append(meta)
            for r_i, val in enumerate(computed):
                self.rows[r_i].append(val)
            return meta

    def evaluate_formula(self, formula: str) -> list[Any]:
        """Safely evaluate a formula expression across all rows using Python AST."""
        if not formula or not formula.strip():
            raise FormulaError("Formula cannot be empty.")
        try:
            tree = ast.parse(formula.strip(), mode="eval")
        except SyntaxError as exc:
            raise FormulaError(f"Syntax error in formula: {exc}") from exc

        col_stats_cache: dict[str, tuple[float, float]] = {}

        def _get_col_stats(cname: str) -> tuple[float, float]:
            if cname not in col_stats_cache:
                nums = [v for v in self.numeric_values(cname, active_only=True) if v is not None]
                if not nums:
                    col_stats_cache[cname] = (float("nan"), float("nan"))
                else:
                    mean_v = statistics.fmean(nums)
                    std_v = statistics.stdev(nums) if len(nums) > 1 else 0.0
                    col_stats_cache[cname] = (mean_v, std_v)
            return col_stats_cache[cname]

        def _resolve_col_name_from_arg(node: ast.AST) -> str:
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                return node.value
            if isinstance(node, ast.Name):
                return node.id
            raise FormulaError("Column argument must be a column name or string literal.")

        def _eval_node(node: ast.AST, row_idx: int) -> Any:
            if isinstance(node, ast.Expression):
                return _eval_node(node.body, row_idx)
            if isinstance(node, ast.Constant):
                if isinstance(node.value, (int, float, str, bool)) or node.value is None:
                    return node.value
                raise FormulaError("Unsupported constant type.")
            if isinstance(node, ast.Name):
                if node.id in self.col_names:
                    return self.rows[row_idx][self.col_index(node.id)]
                if node.id == "pi":
                    return math.pi
                if node.id == "e":
                    return math.e
                raise FormulaError(f"Unknown identifier or column: {node.id}")
            if isinstance(node, ast.UnaryOp):
                val = _eval_node(node.operand, row_idx)
                if val is None:
                    return None
                if isinstance(node.op, ast.USub):
                    return -float(val)
                if isinstance(node.op, ast.UAdd):
                    return +float(val)
                if isinstance(node.op, ast.Not):
                    return not bool(val)
                raise FormulaError("Unsupported unary operator.")
            if isinstance(node, ast.BinOp):
                left = _eval_node(node.left, row_idx)
                right = _eval_node(node.right, row_idx)
                if left is None or right is None:
                    return None
                lf, rf = float(left), float(right)
                if isinstance(node.op, ast.Add):
                    return lf + rf
                if isinstance(node.op, ast.Sub):
                    return lf - rf
                if isinstance(node.op, ast.Mult):
                    return lf * rf
                if isinstance(node.op, ast.Div):
                    return None if rf == 0.0 else lf / rf
                if isinstance(node.op, ast.Pow):
                    try:
                        return lf ** rf
                    except (OverflowError, ValueError):
                        return None
                if isinstance(node.op, ast.Mod):
                    return None if rf == 0.0 else lf % rf
                raise FormulaError("Unsupported binary operator.")
            if isinstance(node, ast.Compare):
                left = _eval_node(node.left, row_idx)
                if len(node.ops) != 1 or len(node.comparators) != 1:
                    raise FormulaError("Chained comparisons are not supported.")
                right = _eval_node(node.comparators[0], row_idx)
                if left is None or right is None:
                    return False
                op = node.ops[0]
                if isinstance(op, ast.Eq):
                    return left == right
                if isinstance(op, ast.NotEq):
                    return left != right
                if isinstance(op, ast.Lt):
                    return left < right
                if isinstance(op, ast.LtE):
                    return left <= right
                if isinstance(op, ast.Gt):
                    return left > right
                if isinstance(op, ast.GtE):
                    return left >= right
                raise FormulaError("Unsupported comparison operator.")
            if isinstance(node, ast.BoolOp):
                vals = [_eval_node(v, row_idx) for v in node.values]
                if isinstance(node.op, ast.And):
                    return all(bool(v) for v in vals)
                if isinstance(node.op, ast.Or):
                    return any(bool(v) for v in vals)
                raise FormulaError("Unsupported boolean operator.")
            if isinstance(node, ast.Call):
                if not isinstance(node.func, ast.Name) or node.func.id not in _ALLOWED_FUNCS:
                    fname = getattr(node.func, "id", "unknown")
                    raise FormulaError(f"Function '{fname}' is not allowed in formulas.")
                fname = node.func.id
                if fname == "col":
                    if len(node.args) != 1:
                        raise FormulaError("col() requires 1 argument.")
                    cname = _resolve_col_name_from_arg(node.args[0])
                    return self.rows[row_idx][self.col_index(cname)]
                if fname == "col_mean":
                    if len(node.args) != 1:
                        raise FormulaError("col_mean() requires 1 argument.")
                    cname = _resolve_col_name_from_arg(node.args[0])
                    m, _ = _get_col_stats(cname)
                    return None if math.isnan(m) else m
                if fname == "col_std":
                    if len(node.args) != 1:
                        raise FormulaError("col_std() requires 1 argument.")
                    cname = _resolve_col_name_from_arg(node.args[0])
                    _, s = _get_col_stats(cname)
                    return None if math.isnan(s) else s
                if fname == "zscore":
                    if len(node.args) != 1:
                        raise FormulaError("zscore() requires 1 argument.")
                    cname = _resolve_col_name_from_arg(node.args[0])
                    val = _try_float(self.rows[row_idx][self.col_index(cname)])
                    m, s = _get_col_stats(cname)
                    if val is None or math.isnan(m) or math.isnan(s) or s == 0.0:
                        return None
                    return (val - m) / s
                if fname == "if_else":
                    if len(node.args) != 3:
                        raise FormulaError("if_else(cond, a, b) requires 3 arguments.")
                    cond = _eval_node(node.args[0], row_idx)
                    return _eval_node(node.args[1] if cond else node.args[2], row_idx)

                args = [_eval_node(a, row_idx) for a in node.args]
                if any(a is None for a in args):
                    return None
                if fname in ("log", "ln"):
                    x = float(args[0])
                    return math.log(x) if x > 0 else None
                if fname == "exp":
                    try:
                        return math.exp(float(args[0]))
                    except OverflowError:
                        return None
                if fname == "sqrt":
                    x = float(args[0])
                    return math.sqrt(x) if x >= 0 else None
                if fname == "abs":
                    return abs(float(args[0]))
                if fname == "round":
                    ndigits = int(args[1]) if len(args) > 1 else 0
                    return round(float(args[0]), ndigits)
                if fname == "sin":
                    return math.sin(float(args[0]))
                if fname == "cos":
                    return math.cos(float(args[0]))

            raise FormulaError(f"Unsupported expression node: {type(node).__name__}")

        results: list[Any] = []
        for r_idx in range(len(self.rows)):
            val = _eval_node(tree, r_idx)
            if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
                val = None
            results.append(val)
        return results

    # --- Importers / Exporters ---
    @classmethod
    def from_csv_text(cls, name: str, text: str, delimiter: str = ",") -> "DataTable":
        reader = csv.reader(io.StringIO(text), delimiter=delimiter)
        all_rows = list(reader)
        if not all_rows:
            return cls(name=name, columns=[], rows=[])
        headers = [h.strip() or f"Col_{i+1}" for i, h in enumerate(all_rows[0])]
        raw_rows = all_rows[1:]
        n_cols = len(headers)
        norm_rows: list[list[Any]] = []
        for r in raw_rows:
            padded = (r + [""] * n_cols)[:n_cols]
            norm_rows.append(padded)

        columns: list[ColumnMeta] = []
        for c_i, h in enumerate(headers):
            col_vals = [r[c_i] for r in norm_rows]
            meta = _infer_column_meta(h, col_vals)
            columns.append(meta)
            if meta.data_type == "numeric":
                for r in norm_rows:
                    r[c_i] = _try_float(r[c_i])
            else:
                for r in norm_rows:
                    r[c_i] = None if _is_missing(r[c_i]) else str(r[c_i])

        return cls(name=name, columns=columns, rows=norm_rows)

    @classmethod
    def from_json_text(cls, name: str, text: str) -> "DataTable":
        data = json.loads(text)
        # .pmj project format
        if isinstance(data, dict) and "columns" in data and "rows" in data:
            cols = [ColumnMeta.from_dict(c) for c in data["columns"]]
            states = [RowState.from_dict(s) for s in data.get("row_states", [])]
            return cls(
                name=data.get("name", name),
                columns=cols,
                rows=data["rows"],
                row_states=states if len(states) == len(data["rows"]) else None,
            )
        # List of row objects
        if isinstance(data, list) and all(isinstance(r, dict) for r in data):
            headers: list[str] = []
            seen = set()
            for r in data:
                for k in r.keys():
                    if k not in seen:
                        seen.add(k)
                        headers.append(str(k))
            raw_rows = [[r.get(h) for h in headers] for r in data]
            cols = [_infer_column_meta(h, [row[i] for row in raw_rows]) for i, h in enumerate(headers)]
            for i, meta in enumerate(cols):
                if meta.data_type == "numeric":
                    for row in raw_rows:
                        row[i] = _try_float(row[i])
            return cls(name=name, columns=cols, rows=raw_rows)
        # Column-oriented dict
        if isinstance(data, dict) and all(isinstance(v, list) for v in data.values()):
            headers = list(data.keys())
            n_rows = max((len(v) for v in data.values()), default=0)
            raw_rows = [
                [data[h][r_i] if r_i < len(data[h]) else None for h in headers]
                for r_i in range(n_rows)
            ]
            cols = [_infer_column_meta(h, [row[i] for row in raw_rows]) for i, h in enumerate(headers)]
            return cls(name=name, columns=cols, rows=raw_rows)
        raise ValueError("Unsupported JSON structure for data table import.")

    def to_csv_text(self, delimiter: str = ",") -> str:
        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=delimiter)
        writer.writerow(self.col_names)
        for r in self.rows:
            writer.writerow(["" if v is None else v for v in r])
        return buf.getvalue()

    def to_pmj_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "columns": [c.to_dict() for c in self.columns],
            "rows": self.rows,
            "row_states": [s.to_dict() for s in self.row_states],
            "summary": {
                "n_rows": len(self.rows),
                "n_cols": len(self.columns),
                "n_excluded": sum(1 for s in self.row_states if s.excluded),
                "n_hidden": sum(1 for s in self.row_states if s.hidden),
                "n_selected": sum(1 for s in self.row_states if s.selected),
            },
        }

    # --- Tables Operations ---
    def summary_table(
        self,
        group_cols: list[str],
        stat_cols: list[str],
        stats: list[str] | None = None,
    ) -> "DataTable":
        stats = stats or ["n", "mean", "std"]
        active = self.active_row_indices()
        groups: dict[tuple[Any, ...], list[int]] = {}
        for r_i in active:
            key = tuple(self.rows[r_i][self.col_index(g)] for g in group_cols)
            groups.setdefault(key, []).append(r_i)

        out_cols: list[ColumnMeta] = [
            ColumnMeta(name=g, data_type=self.get_column_meta(g).data_type, modeling_type=self.get_column_meta(g).modeling_type)
            for g in group_cols
        ]
        out_cols.append(ColumnMeta(name="N Rows", data_type="numeric", modeling_type="continuous"))
        for sc in stat_cols:
            for st in stats:
                out_cols.append(ColumnMeta(name=f"{st.upper()}({sc})", data_type="numeric", modeling_type="continuous"))

        out_rows: list[list[Any]] = []
        for key, idxs in groups.items():
            row: list[Any] = list(key) + [len(idxs)]
            for sc in stat_cols:
                c_i = self.col_index(sc)
                vals = [v for v in (_try_float(self.rows[i][c_i]) for i in idxs) if v is not None]
                for st in stats:
                    if st == "n":
                        row.append(len(vals))
                    elif not vals:
                        row.append(None)
                    elif st == "mean":
                        row.append(round(statistics.fmean(vals), 6))
                    elif st == "std":
                        row.append(round(statistics.stdev(vals), 6) if len(vals) > 1 else 0.0)
                    elif st == "min":
                        row.append(min(vals))
                    elif st == "max":
                        row.append(max(vals))
                    elif st == "median":
                        row.append(statistics.median(vals))
                    elif st == "sum":
                        row.append(round(sum(vals), 6))
                    else:
                        row.append(None)
            out_rows.append(row)

        return DataTable(name=f"{self.name} - Summary", columns=out_cols, rows=out_rows)

    def subset_table(
        self,
        selected_only: bool = False,
        exclude_excluded: bool = True,
        col_names: list[str] | None = None,
    ) -> "DataTable":
        cols_to_keep = col_names if col_names else self.col_names
        c_idxs = [self.col_index(c) for c in cols_to_keep]
        out_cols = [
            ColumnMeta(
                name=self.columns[i].name,
                data_type=self.columns[i].data_type,
                modeling_type=self.columns[i].modeling_type,
            )
            for i in c_idxs
        ]
        out_rows: list[list[Any]] = []
        for r_i, row in enumerate(self.rows):
            st = self.row_states[r_i]
            if exclude_excluded and st.excluded:
                continue
            if selected_only and not st.selected:
                continue
            out_rows.append([row[i] for i in c_idxs])
        return DataTable(name=f"{self.name} - Subset", columns=out_cols, rows=out_rows)

    def sort_table(self, by_cols: list[str], ascending: bool = True) -> "DataTable":
        idxs = [self.col_index(c) for c in by_cols]

        def _sort_key(row: list[Any]) -> tuple[Any, ...]:
            parts = []
            for i in idxs:
                v = row[i]
                parts.append((1, "") if v is None else (0, v))
            return tuple(parts)

        paired = list(zip(self.rows, self.row_states))
        paired.sort(key=lambda pair: _sort_key(pair[0]), reverse=not ascending)
        new_rows = [list(r) for r, _ in paired]
        new_states = [RowState(s.excluded, s.hidden, s.selected) for _, s in paired]
        new_cols = [ColumnMeta.from_dict(c.to_dict()) for c in self.columns]
        return DataTable(name=f"{self.name} - Sorted", columns=new_cols, rows=new_rows, row_states=new_states)

    def stack_table(
        self,
        stack_cols: list[str],
        label_col: str = "Label",
        data_col: str = "Data",
    ) -> "DataTable":
        keep_cols = [c.name for c in self.columns if c.name not in stack_cols]
        keep_idxs = [self.col_index(c) for c in keep_cols]
        stack_idxs = [self.col_index(c) for c in stack_cols]

        out_cols = [ColumnMeta.from_dict(self.columns[i].to_dict()) for i in keep_idxs]
        out_cols.append(ColumnMeta(name=label_col, data_type="character", modeling_type="nominal"))
        data_is_num = all(self.columns[i].data_type == "numeric" for i in stack_idxs)
        out_cols.append(
            ColumnMeta(
                name=data_col,
                data_type="numeric" if data_is_num else "character",
                modeling_type="continuous" if data_is_num else "nominal",
            )
        )

        out_rows: list[list[Any]] = []
        for row in self.rows:
            base = [row[i] for i in keep_idxs]
            for s_name, s_i in zip(stack_cols, stack_idxs):
                out_rows.append(base + [s_name, row[s_i]])
        return DataTable(name=f"{self.name} - Stacked", columns=out_cols, rows=out_rows)

    def split_table(self, split_by_col: str, value_col: str, group_cols: list[str] | None = None) -> "DataTable":
        group_cols = group_cols or []
        sb_idx = self.col_index(split_by_col)
        v_idx = self.col_index(value_col)
        g_idxs = [self.col_index(g) for g in group_cols]

        levels: list[str] = []
        seen = set()
        for row in self.rows:
            lv = str(row[sb_idx]) if row[sb_idx] is not None else "Missing"
            if lv not in seen:
                seen.add(lv)
                levels.append(lv)

        grouped: dict[tuple[Any, ...], dict[str, Any]] = {}
        for row in self.rows:
            g_key = tuple(row[i] for i in g_idxs) if g_idxs else (0,)
            lv = str(row[sb_idx]) if row[sb_idx] is not None else "Missing"
            grouped.setdefault(g_key, {})[lv] = row[v_idx]

        v_meta = self.get_column_meta(value_col)
        out_cols = [ColumnMeta.from_dict(self.columns[i].to_dict()) for i in g_idxs]
        for lv in levels:
            out_cols.append(ColumnMeta(name=lv, data_type=v_meta.data_type, modeling_type=v_meta.modeling_type))

        out_rows: list[list[Any]] = []
        for g_key, lv_map in grouped.items():
            base = list(g_key) if g_idxs else []
            out_rows.append(base + [lv_map.get(lv) for lv in levels])
        return DataTable(name=f"{self.name} - Split", columns=out_cols, rows=out_rows)

    def transpose_table(self, label_col: str | None = None) -> "DataTable":
        if label_col and label_col in self.col_names:
            l_idx = self.col_index(label_col)
            col_headers = [str(r[l_idx]) if r[l_idx] is not None else f"Row_{i+1}" for i, r in enumerate(self.rows)]
            src_cols = [c for c in self.columns if c.name != label_col]
        else:
            col_headers = [f"Row_{i+1}" for i in range(len(self.rows))]
            src_cols = list(self.columns)

        out_cols = [ColumnMeta(name="Label", data_type="character", modeling_type="nominal")]
        for ch in col_headers:
            out_cols.append(ColumnMeta(name=ch, data_type="character", modeling_type="nominal"))

        out_rows: list[list[Any]] = []
        for c in src_cols:
            c_idx = self.col_index(c.name)
            out_rows.append([c.name] + [r[c_idx] for r in self.rows])

        # Infer numeric columns if applicable
        for j in range(1, len(out_cols)):
            col_vals = [r[j] for r in out_rows]
            inferred = _infer_column_meta(out_cols[j].name, col_vals)
            out_cols[j].data_type = inferred.data_type
            out_cols[j].modeling_type = inferred.modeling_type

        return DataTable(name=f"{self.name} - Transposed", columns=out_cols, rows=out_rows)

    @classmethod
    def concatenate(cls, tables: list["DataTable"], name: str = "Concatenated") -> "DataTable":
        if not tables:
            raise ValueError("At least one table is required to concatenate.")
        all_cols: list[ColumnMeta] = []
        seen = set()
        for t in tables:
            for c in t.columns:
                if c.name not in seen:
                    seen.add(c.name)
                    all_cols.append(ColumnMeta.from_dict(c.to_dict()))
        out_rows: list[list[Any]] = []
        for t in tables:
            name_to_idx = {c.name: i for i, c in enumerate(t.columns)}
            for r in t.rows:
                out_rows.append([r[name_to_idx[c.name]] if c.name in name_to_idx else None for c in all_cols])
        return cls(name=name, columns=all_cols, rows=out_rows)

    @classmethod
    def join(
        cls,
        left: "DataTable",
        right: "DataTable",
        key_col: str,
        how: str = "inner",
    ) -> "DataTable":
        if how not in ("inner", "left", "outer"):
            raise ValueError(f"Unsupported join type: {how}")
        l_key_idx = left.col_index(key_col)
        r_key_idx = right.col_index(key_col)

        right_other_cols = [c for c in right.columns if c.name != key_col]
        out_cols = [ColumnMeta.from_dict(c.to_dict()) for c in left.columns]
        existing = set(left.col_names)
        for c in right_other_cols:
            new_name = c.name if c.name not in existing else f"{c.name}_R"
            existing.add(new_name)
            out_cols.append(ColumnMeta(name=new_name, data_type=c.data_type, modeling_type=c.modeling_type))

        right_index: dict[Any, list[list[Any]]] = {}
        r_other_idxs = [right.col_index(c.name) for c in right_other_cols]
        for r in right.rows:
            k = r[r_key_idx]
            right_index.setdefault(k, []).append([r[i] for i in r_other_idxs])

        out_rows: list[list[Any]] = []
        matched_keys = set()
        for lr in left.rows:
            k = lr[l_key_idx]
            r_matches = right_index.get(k)
            if r_matches:
                matched_keys.add(k)
                for rm in r_matches:
                    out_rows.append(list(lr) + rm)
            elif how in ("left", "outer"):
                out_rows.append(list(lr) + [None] * len(right_other_cols))

        if how == "outer":
            for rr in right.rows:
                k = rr[r_key_idx]
                if k not in matched_keys:
                    left_blank = [None] * len(left.columns)
                    left_blank[l_key_idx] = k
                    out_rows.append(left_blank + [rr[i] for i in r_other_idxs])

        return cls(name=f"{left.name} + {right.name} ({how})", columns=out_cols, rows=out_rows)


class TableStore:
    """Thread-safe-friendly in-memory registry of open DataTables and Journal entries."""

    def __init__(self) -> None:
        self.tables: dict[str, DataTable] = {}
        self.journal: list[dict[str, Any]] = []

    def add(self, table: DataTable) -> DataTable:
        self.tables[table.id] = table
        return table

    def get(self, table_id: str) -> DataTable:
        if table_id not in self.tables:
            raise KeyError(f"Table not found: {table_id}")
        return self.tables[table_id]

    def list_summaries(self) -> list[dict[str, Any]]:
        return [
            {
                "id": t.id,
                "name": t.name,
                "n_rows": len(t.rows),
                "n_cols": len(t.columns),
                "columns": [c.to_dict() for c in t.columns],
            }
            for t in self.tables.values()
        ]
