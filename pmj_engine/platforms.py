"""Statistical analysis platforms modeled on JMP's Analyze, Graph, and DOE menus."""

from __future__ import annotations

import itertools
import math
import statistics
from typing import Any

import numpy as np

from .datastore import ColumnMeta, DataTable, _is_missing, _try_float
from .stats_math import chi2_sf, f_sf, normal_cdf, normal_ppf, t_ppf, t_sf


def _r(val: float | None, digits: int = 6) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if math.isnan(val) or math.isinf(val):
        return None
    return round(float(val), digits)


def _rank_array(arr: np.ndarray) -> np.ndarray:
    """Compute average ranks for ties (1-based)."""
    n = len(arr)
    order = np.argsort(arr, kind="mergesort")
    ranks = np.empty(n, dtype=float)
    i = 0
    while i < n:
        j = i
        while j + 1 < n and arr[order[j + 1]] == arr[order[i]]:
            j += 1
        avg_rank = 0.5 * (i + j) + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg_rank
        i = j + 1
    return ranks


# ---------------------------------------------------------------------------
# 1. Distribution (Univariate + Process Capability)
# ---------------------------------------------------------------------------

def run_distribution(
    table: DataTable,
    cols: list[str],
    lsl: float | None = None,
    target: float | None = None,
    usl: float | None = None,
) -> dict[str, Any]:
    reports = []
    for col in cols:
        meta = table.get_column_meta(col)
        raw_vals = table.column_values(col, active_only=True)
        n_total = len(raw_vals)
        if meta.modeling_type == "continuous" and meta.data_type == "numeric":
            nums = [v for v in (_try_float(x) for x in raw_vals) if v is not None]
            n_valid = len(nums)
            n_missing = n_total - n_valid
            if n_valid == 0:
                reports.append({"column": col, "modeling_type": meta.modeling_type, "error": "No valid numeric observations."})
                continue
            arr = np.array(nums, dtype=float)
            mean_v = float(np.mean(arr))
            std_v = float(np.std(arr, ddof=1)) if n_valid > 1 else 0.0
            se_v = std_v / math.sqrt(n_valid) if n_valid > 0 else 0.0
            t_crit = t_ppf(0.975, n_valid - 1) if n_valid > 1 else 0.0
            ci_low = mean_v - t_crit * se_v
            ci_high = mean_v + t_crit * se_v

            q_probs = [0.0, 0.005, 0.025, 0.10, 0.25, 0.50, 0.75, 0.90, 0.975, 0.995, 1.0]
            q_labels = ["Minimum", "0.5%", "2.5%", "10%", "25% (Q1)", "50% (Median)", "75% (Q3)", "90%", "97.5%", "99.5%", "Maximum"]
            q_vals = np.quantile(arr, q_probs)
            quantiles = [{"label": lbl, "value": _r(float(qv))} for lbl, qv in zip(q_labels, q_vals)]

            q1, med, q3 = float(q_vals[4]), float(q_vals[5]), float(q_vals[6])
            iqr = q3 - q1
            whisker_low = float(np.min(arr[arr >= q1 - 1.5 * iqr])) if n_valid > 0 else q1
            whisker_high = float(np.max(arr[arr <= q3 + 1.5 * iqr])) if n_valid > 0 else q3
            outliers = [float(x) for x in arr if x < q1 - 1.5 * iqr or x > q3 + 1.5 * iqr]

            # Skewness, Kurtosis & Jarque-Bera normality test
            skew = None
            kurt = None
            jb_stat = None
            jb_p = None
            if n_valid >= 3 and std_v > 0:
                m2 = float(np.mean((arr - mean_v) ** 2))
                m3 = float(np.mean((arr - mean_v) ** 3))
                m4 = float(np.mean((arr - mean_v) ** 4))
                skew = m3 / (m2 ** 1.5)
                kurt = m4 / (m2 ** 2) - 3.0
                jb_stat = (n_valid / 6.0) * (skew ** 2 + 0.25 * (kurt ** 2))
                jb_p = chi2_sf(jb_stat, 2.0)

            # Histogram bins (Freedman-Diaconis fallback to Sturges)
            if iqr > 0 and n_valid > 1:
                bw = 2.0 * iqr * (n_valid ** (-1.0 / 3.0))
                n_bins = int(max(5, min(30, math.ceil((float(arr.max()) - float(arr.min())) / max(bw, 1e-12)))))
            else:
                n_bins = max(5, min(20, int(math.ceil(math.log2(max(n_valid, 2)) + 1))))
            counts, edges = np.histogram(arr, bins=n_bins)
            bins = [
                {"x0": _r(float(edges[i])), "x1": _r(float(edges[i + 1])), "count": int(counts[i])}
                for i in range(len(counts))
            ]

            capability = None
            if lsl is not None or usl is not None:
                # Within sigma via moving range average / d2 (d2=1.128 for n=2)
                if n_valid > 1:
                    mr = np.abs(np.diff(arr))
                    sigma_within = float(np.mean(mr)) / 1.128 if len(mr) > 0 else std_v
                else:
                    sigma_within = std_v
                cp = None
                cpk = None
                pp = None
                ppk = None
                if lsl is not None and usl is not None and usl > lsl:
                    if sigma_within > 0:
                        cp = (usl - lsl) / (6.0 * sigma_within)
                    if std_v > 0:
                        pp = (usl - lsl) / (6.0 * std_v)
                cpl_w = (mean_v - lsl) / (3.0 * sigma_within) if (lsl is not None and sigma_within > 0) else None
                cpu_w = (usl - mean_v) / (3.0 * sigma_within) if (usl is not None and sigma_within > 0) else None
                cpl_o = (mean_v - lsl) / (3.0 * std_v) if (lsl is not None and std_v > 0) else None
                cpu_o = (usl - mean_v) / (3.0 * std_v) if (usl is not None and std_v > 0) else None
                w_candidates = [v for v in (cpl_w, cpu_w) if v is not None]
                o_candidates = [v for v in (cpl_o, cpu_o) if v is not None]
                cpk = min(w_candidates) if w_candidates else None
                ppk = min(o_candidates) if o_candidates else None
                pct_below = 100.0 * float(np.mean(arr < lsl)) if lsl is not None else 0.0
                pct_above = 100.0 * float(np.mean(arr > usl)) if usl is not None else 0.0
                capability = {
                    "lsl": lsl,
                    "target": target,
                    "usl": usl,
                    "sigma_within": _r(sigma_within),
                    "sigma_overall": _r(std_v),
                    "cp": _r(cp, 4),
                    "cpk": _r(cpk, 4),
                    "pp": _r(pp, 4),
                    "ppk": _r(ppk, 4),
                    "pct_below_lsl": _r(pct_below, 4),
                    "pct_above_usl": _r(pct_above, 4),
                }

            reports.append({
                "column": col,
                "modeling_type": "continuous",
                "n": n_valid,
                "n_missing": n_missing,
                "summary_stats": {
                    "mean": _r(mean_v),
                    "std_dev": _r(std_v),
                    "std_err": _r(se_v),
                    "upper_95_mean": _r(ci_high),
                    "lower_95_mean": _r(ci_low),
                    "variance": _r(std_v ** 2),
                    "skewness": _r(skew),
                    "kurtosis": _r(kurt),
                    "iqr": _r(iqr),
                },
                "quantiles": quantiles,
                "normality_test": {
                    "name": "Jarque-Bera",
                    "statistic": _r(jb_stat, 4),
                    "p_value": _r(jb_p, 6),
                },
                "histogram": bins,
                "boxplot": {
                    "min": _r(float(arr.min())),
                    "whisker_low": _r(whisker_low),
                    "q1": _r(q1),
                    "median": _r(med),
                    "q3": _r(q3),
                    "whisker_high": _r(whisker_high),
                    "max": _r(float(arr.max())),
                    "outliers": [_r(o) for o in outliers[:50]],
                },
                "capability": capability,
            })
        else:
            valid = [str(x) for x in raw_vals if not _is_missing(x)]
            n_valid = len(valid)
            n_missing = n_total - n_valid
            counts: dict[str, int] = {}
            for v in valid:
                counts[v] = counts.get(v, 0) + 1
            sorted_levels = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
            freqs = [
                {
                    "level": lvl,
                    "count": cnt,
                    "prob": _r(cnt / n_valid, 5) if n_valid > 0 else 0.0,
                    "pct": _r(100.0 * cnt / n_valid, 2) if n_valid > 0 else 0.0,
                }
                for lvl, cnt in sorted_levels
            ]
            reports.append({
                "column": col,
                "modeling_type": meta.modeling_type,
                "n": n_valid,
                "n_missing": n_missing,
                "n_levels": len(freqs),
                "mode": sorted_levels[0][0] if sorted_levels else None,
                "frequencies": freqs,
            })

    return {"platform": "Distribution", "reports": reports}


# ---------------------------------------------------------------------------
# 2. Fit Y by X (Bivariate, Oneway ANOVA, Contingency, Logistic)
# ---------------------------------------------------------------------------

def run_fit_y_by_x(
    table: DataTable,
    y_col: str,
    x_col: str,
    poly_degree: int = 1,
) -> dict[str, Any]:
    y_meta = table.get_column_meta(y_col)
    x_meta = table.get_column_meta(x_col)
    y_vals = table.column_values(y_col, active_only=True)
    x_vals = table.column_values(x_col, active_only=True)

    y_cont = y_meta.modeling_type == "continuous" and y_meta.data_type == "numeric"
    x_cont = x_meta.modeling_type == "continuous" and x_meta.data_type == "numeric"

    if y_cont and x_cont:
        return _bivariate_fit(y_col, x_col, y_vals, x_vals, degree=max(1, min(3, int(poly_degree))))
    if y_cont and not x_cont:
        return _oneway_anova(y_col, x_col, y_vals, x_vals)
    if not y_cont and not x_cont:
        return _contingency_analysis(y_col, x_col, y_vals, x_vals)
    return _logistic_fit(y_col, x_col, y_vals, x_vals)


def _bivariate_fit(
    y_col: str,
    x_col: str,
    y_raw: list[Any],
    x_raw: list[Any],
    degree: int = 1,
) -> dict[str, Any]:
    pairs = []
    for yv, xv in zip(y_raw, x_raw):
        yf, xf = _try_float(yv), _try_float(xv)
        if yf is not None and xf is not None:
            pairs.append((xf, yf))
    n = len(pairs)
    if n < degree + 2:
        return {"platform": "Fit Y by X", "mode": "Bivariate", "y_col": y_col, "x_col": x_col, "error": "Insufficient valid numeric pairs."}

    x = np.array([p[0] for p in pairs], dtype=float)
    y = np.array([p[1] for p in pairs], dtype=float)

    # Design matrix [1, x, x^2, ...]
    X = np.column_stack([x ** p for p in range(degree + 1)])
    beta, _, _, _ = np.linalg.lstsq(X, y, rcond=None)
    y_hat = X @ beta
    resid = y - y_hat
    ss_total = float(np.sum((y - np.mean(y)) ** 2))
    ss_res = float(np.sum(resid ** 2))
    ss_model = max(0.0, ss_total - ss_res)
    df_model = degree
    df_err = n - (degree + 1)
    ms_model = ss_model / df_model
    ms_err = ss_res / df_err if df_err > 0 else 0.0
    f_val = ms_model / ms_err if ms_err > 0 else float("inf")
    f_p = f_sf(f_val, df_model, df_err) if math.isfinite(f_val) else 0.0

    r2 = 1.0 - (ss_res / ss_total) if ss_total > 0 else 0.0
    adj_r2 = 1.0 - (1.0 - r2) * (n - 1) / df_err if df_err > 0 else r2
    rmse = math.sqrt(ms_err)

    XtX_inv = np.linalg.pinv(X.T @ X)
    se_beta = np.sqrt(np.maximum(0.0, np.diag(XtX_inv) * ms_err))

    param_names = ["Intercept"] + [x_col if p == 1 else f"{x_col}^{p}" for p in range(1, degree + 1)]
    params = []
    for name, b, se in zip(param_names, beta, se_beta):
        t_stat = float(b / se) if se > 0 else float("inf")
        p_val = t_sf(t_stat, df_err) if math.isfinite(t_stat) else 0.0
        params.append({
            "term": name,
            "estimate": _r(float(b)),
            "std_error": _r(float(se)),
            "t_ratio": _r(t_stat, 4),
            "p_value": _r(p_val, 6),
        })

    # Pearson & Spearman
    pearson_r = float(np.corrcoef(x, y)[0, 1]) if np.std(x) > 0 and np.std(y) > 0 else 0.0
    pearson_t = pearson_r * math.sqrt((n - 2) / max(1e-15, 1.0 - pearson_r ** 2)) if abs(pearson_r) < 1.0 else float("inf")
    pearson_p = t_sf(pearson_t, n - 2) if math.isfinite(pearson_t) else 0.0

    rx, ry = _rank_array(x), _rank_array(y)
    spearman_rho = float(np.corrcoef(rx, ry)[0, 1]) if np.std(rx) > 0 and np.std(ry) > 0 else 0.0
    spearman_t = spearman_rho * math.sqrt((n - 2) / max(1e-15, 1.0 - spearman_rho ** 2)) if abs(spearman_rho) < 1.0 else float("inf")
    spearman_p = t_sf(spearman_t, n - 2) if math.isfinite(spearman_t) else 0.0

    # Fit curve + 95% CI band
    grid_x = np.linspace(float(x.min()), float(x.max()), 60)
    grid_X = np.column_stack([grid_x ** p for p in range(degree + 1)])
    grid_y = grid_X @ beta
    t_crit = t_ppf(0.975, df_err) if df_err > 0 else 1.96
    ci_band = []
    for gx, gy, row_x in zip(grid_x, grid_y, grid_X):
        se_mean = math.sqrt(max(0.0, float(row_x @ XtX_inv @ row_x) * ms_err))
        ci_band.append({
            "x": _r(float(gx)),
            "y_hat": _r(float(gy)),
            "ci_low": _r(float(gy - t_crit * se_mean)),
            "ci_high": _r(float(gy + t_crit * se_mean)),
        })

    return {
        "platform": "Fit Y by X",
        "mode": "Bivariate",
        "y_col": y_col,
        "x_col": x_col,
        "degree": degree,
        "n": n,
        "summary_of_fit": {
            "r_square": _r(r2, 5),
            "adj_r_square": _r(adj_r2, 5),
            "rmse": _r(rmse, 5),
            "mean_of_response": _r(float(np.mean(y))),
            "pearson_r": _r(pearson_r, 5),
            "pearson_p": _r(pearson_p, 6),
            "spearman_rho": _r(spearman_rho, 5),
            "spearman_p": _r(spearman_p, 6),
        },
        "anova": [
            {"source": "Model", "df": df_model, "ss": _r(ss_model), "ms": _r(ms_model), "f_ratio": _r(f_val, 4), "p_value": _r(f_p, 6)},
            {"source": "Error", "df": df_err, "ss": _r(ss_res), "ms": _r(ms_err), "f_ratio": None, "p_value": None},
            {"source": "C. Total", "df": n - 1, "ss": _r(ss_total), "ms": None, "f_ratio": None, "p_value": None},
        ],
        "parameter_estimates": params,
        "points": [{"x": _r(float(xv)), "y": _r(float(yv))} for xv, yv in zip(x, y)],
        "fit_curve": ci_band,
    }


def _oneway_anova(
    y_col: str,
    x_col: str,
    y_raw: list[Any],
    x_raw: list[Any],
) -> dict[str, Any]:
    groups: dict[str, list[float]] = {}
    for yv, xv in zip(y_raw, x_raw):
        yf = _try_float(yv)
        if yf is not None and not _is_missing(xv):
            groups.setdefault(str(xv), []).append(yf)

    if len(groups) < 2:
        return {"platform": "Fit Y by X", "mode": "Oneway ANOVA", "y_col": y_col, "x_col": x_col, "error": "At least 2 groups are required."}

    all_y = [v for vals in groups.values() for v in vals]
    n_total = len(all_y)
    k = len(groups)
    grand_mean = statistics.fmean(all_y)

    ss_between = 0.0
    ss_within = 0.0
    for vals in groups.values():
        gm = statistics.fmean(vals)
        ss_between += len(vals) * ((gm - grand_mean) ** 2)
        ss_within += sum((v - gm) ** 2 for v in vals)

    df_between = k - 1
    df_within = n_total - k
    ms_between = ss_between / df_between if df_between > 0 else 0.0
    ms_within = ss_within / df_within if df_within > 0 else 0.0
    f_ratio = ms_between / ms_within if ms_within > 0 else float("inf")
    f_p = f_sf(f_ratio, df_between, df_within) if math.isfinite(f_ratio) else 0.0
    pooled_std = math.sqrt(ms_within)

    r2 = ss_between / (ss_between + ss_within) if (ss_between + ss_within) > 0 else 0.0
    t_crit = t_ppf(0.975, df_within) if df_within > 0 else 1.96

    group_stats = []
    for level in sorted(groups.keys()):
        vals = groups[level]
        n_g = len(vals)
        gm = statistics.fmean(vals)
        gs = statistics.stdev(vals) if n_g > 1 else 0.0
        se_pooled = pooled_std / math.sqrt(n_g)
        arr = np.array(vals, dtype=float)
        q1, med, q3 = np.quantile(arr, [0.25, 0.5, 0.75])
        group_stats.append({
            "level": level,
            "n": n_g,
            "mean": _r(gm),
            "std_dev": _r(gs),
            "std_err_pooled": _r(se_pooled),
            "ci_low": _r(gm - t_crit * se_pooled),
            "ci_high": _r(gm + t_crit * se_pooled),
            "min": _r(float(arr.min())),
            "q1": _r(float(q1)),
            "median": _r(float(med)),
            "q3": _r(float(q3)),
            "max": _r(float(arr.max())),
            "values": [_r(v) for v in vals],
        })

    # Pairwise Student's t comparisons
    pairwise = []
    levels_sorted = sorted(groups.keys())
    for i in range(len(levels_sorted)):
        for j in range(i + 1, len(levels_sorted)):
            l1, l2 = levels_sorted[i], levels_sorted[j]
            m1, m2 = statistics.fmean(groups[l1]), statistics.fmean(groups[l2])
            diff = m1 - m2
            se_diff = pooled_std * math.sqrt(1.0 / len(groups[l1]) + 1.0 / len(groups[l2]))
            t_val = diff / se_diff if se_diff > 0 else 0.0
            p_val = t_sf(t_val, df_within) if df_within > 0 else 1.0
            pairwise.append({
                "level_a": l1,
                "level_b": l2,
                "diff": _r(diff),
                "std_err": _r(se_diff),
                "t_ratio": _r(t_val, 4),
                "p_value": _r(p_val, 6),
                "significant": p_val < 0.05,
            })

    return {
        "platform": "Fit Y by X",
        "mode": "Oneway ANOVA",
        "y_col": y_col,
        "x_col": x_col,
        "n": n_total,
        "grand_mean": _r(grand_mean),
        "r_square": _r(r2, 5),
        "rmse": _r(pooled_std, 5),
        "anova": [
            {"source": x_col, "df": df_between, "ss": _r(ss_between), "ms": _r(ms_between), "f_ratio": _r(f_ratio, 4), "p_value": _r(f_p, 6)},
            {"source": "Error", "df": df_within, "ss": _r(ss_within), "ms": _r(ms_within), "f_ratio": None, "p_value": None},
            {"source": "C. Total", "df": n_total - 1, "ss": _r(ss_between + ss_within), "ms": None, "f_ratio": None, "p_value": None},
        ],
        "means_table": group_stats,
        "pairwise_comparisons": pairwise,
    }


def _contingency_analysis(
    y_col: str,
    x_col: str,
    y_raw: list[Any],
    x_raw: list[Any],
) -> dict[str, Any]:
    pairs = [(str(xv), str(yv)) for xv, yv in zip(x_raw, y_raw) if not _is_missing(xv) and not _is_missing(yv)]
    n = len(pairs)
    if n == 0:
        return {"platform": "Fit Y by X", "mode": "Contingency", "y_col": y_col, "x_col": x_col, "error": "No valid pairs."}

    x_levels = sorted({p[0] for p in pairs})
    y_levels = sorted({p[1] for p in pairs})
    if len(x_levels) < 2 or len(y_levels) < 2:
        return {"platform": "Fit Y by X", "mode": "Contingency", "y_col": y_col, "x_col": x_col, "error": "Need at least 2 levels in both X and Y."}

    x_map = {v: i for i, v in enumerate(x_levels)}
    y_map = {v: j for j, v in enumerate(y_levels)}
    obs = np.zeros((len(x_levels), len(y_levels)), dtype=float)
    for xv, yv in pairs:
        obs[x_map[xv], y_map[yv]] += 1.0

    row_sums = obs.sum(axis=1, keepdims=True)
    col_sums = obs.sum(axis=0, keepdims=True)
    exp = (row_sums @ col_sums) / n

    with np.errstate(divide="ignore", invalid="ignore"):
        pearson_chi2 = float(np.sum(np.where(exp > 0, ((obs - exp) ** 2) / exp, 0.0)))
        ratio = np.where((obs > 0) & (exp > 0), obs / exp, 1.0)
        g2 = float(2.0 * np.sum(np.where(obs > 0, obs * np.log(ratio), 0.0)))

    df = (len(x_levels) - 1) * (len(y_levels) - 1)
    pearson_p = chi2_sf(pearson_chi2, df)
    lr_p = chi2_sf(g2, df)

    cells = []
    for i, xl in enumerate(x_levels):
        for j, yl in enumerate(y_levels):
            c = int(obs[i, j])
            cells.append({
                "x": xl,
                "y": yl,
                "count": c,
                "total_pct": _r(100.0 * c / n, 2),
                "row_pct": _r(100.0 * c / row_sums[i, 0], 2) if row_sums[i, 0] > 0 else 0.0,
                "col_pct": _r(100.0 * c / col_sums[0, j], 2) if col_sums[0, j] > 0 else 0.0,
            })

    return {
        "platform": "Fit Y by X",
        "mode": "Contingency",
        "y_col": y_col,
        "x_col": x_col,
        "n": n,
        "x_levels": x_levels,
        "y_levels": y_levels,
        "row_totals": [int(v) for v in row_sums.flatten()],
        "col_totals": [int(v) for v in col_sums.flatten()],
        "cells": cells,
        "tests": [
            {"test": "Likelihood Ratio", "chi_square": _r(g2, 4), "df": df, "p_value": _r(lr_p, 6)},
            {"test": "Pearson", "chi_square": _r(pearson_chi2, 4), "df": df, "p_value": _r(pearson_p, 6)},
        ],
    }


def _logistic_fit(
    y_col: str,
    x_col: str,
    y_raw: list[Any],
    x_raw: list[Any],
) -> dict[str, Any]:
    pairs = []
    for yv, xv in zip(y_raw, x_raw):
        xf = _try_float(xv)
        if xf is not None and not _is_missing(yv):
            pairs.append((xf, str(yv)))
    if not pairs:
        return {"platform": "Fit Y by X", "mode": "Logistic", "y_col": y_col, "x_col": x_col, "error": "No valid pairs."}

    y_levels = sorted({p[1] for p in pairs})
    if len(y_levels) != 2:
        return {"platform": "Fit Y by X", "mode": "Logistic", "y_col": y_col, "x_col": x_col, "error": f"Logistic fit currently requires 2 Y levels (found {len(y_levels)})."}

    target_level = y_levels[1]
    x = np.array([p[0] for p in pairs], dtype=float)
    y = np.array([1.0 if p[1] == target_level else 0.0 for p in pairs], dtype=float)
    n = len(y)
    X = np.column_stack([np.ones(n), x])

    # IRLS (Newton-Raphson)
    beta = np.zeros(2, dtype=float)
    for _ in range(30):
        eta = np.clip(X @ beta, -30.0, 30.0)
        p = 1.0 / (1.0 + np.exp(-eta))
        w = np.maximum(1e-9, p * (1.0 - p))
        XtWX = X.T @ (w[:, None] * X)
        grad = X.T @ (y - p)
        try:
            step = np.linalg.solve(XtWX + 1e-8 * np.eye(2), grad)
        except np.linalg.LinAlgError:
            break
        beta += step
        if np.max(np.abs(step)) < 1e-8:
            break

    eta = np.clip(X @ beta, -30.0, 30.0)
    p = np.clip(1.0 / (1.0 + np.exp(-eta)), 1e-12, 1.0 - 1e-12)
    ll_full = float(np.sum(y * np.log(p) + (1.0 - y) * np.log(1.0 - p)))
    p0 = np.clip(float(np.mean(y)), 1e-12, 1.0 - 1e-12)
    ll_null = float(n * (p0 * math.log(p0) + (1.0 - p0) * math.log(1.0 - p0)))
    lr_chi2 = max(0.0, 2.0 * (ll_full - ll_null))
    lr_p = chi2_sf(lr_chi2, 1.0)
    r2_u = 1.0 - (ll_full / ll_null) if ll_null != 0 else 0.0

    w = np.maximum(1e-9, p * (1.0 - p))
    cov = np.linalg.pinv(X.T @ (w[:, None] * X))
    se = np.sqrt(np.maximum(0.0, np.diag(cov)))

    params = []
    for name, b, s in zip(["Intercept", x_col], beta, se):
        chi2_w = (float(b / s) ** 2) if s > 0 else 0.0
        params.append({
            "term": name,
            "estimate": _r(float(b)),
            "std_error": _r(float(s)),
            "wald_chi2": _r(chi2_w, 4),
            "p_value": _r(chi2_sf(chi2_w, 1.0), 6),
        })

    # ROC AUC via Mann-Whitney U
    pos_scores = p[y == 1.0]
    neg_scores = p[y == 0.0]
    auc = None
    if len(pos_scores) > 0 and len(neg_scores) > 0:
        wins = 0.0
        for ps in pos_scores:
            wins += float(np.sum(ps > neg_scores)) + 0.5 * float(np.sum(ps == neg_scores))
        auc = wins / (len(pos_scores) * len(neg_scores))

    grid_x = np.linspace(float(x.min()), float(x.max()), 60)
    grid_p = 1.0 / (1.0 + np.exp(-np.clip(beta[0] + beta[1] * grid_x, -30.0, 30.0)))

    return {
        "platform": "Fit Y by X",
        "mode": "Logistic",
        "y_col": y_col,
        "x_col": x_col,
        "target_level": target_level,
        "n": n,
        "whole_model_test": {
            "neg_log_likelihood_full": _r(-ll_full, 4),
            "neg_log_likelihood_reduced": _r(-ll_null, 4),
            "chi_square": _r(lr_chi2, 4),
            "df": 1,
            "p_value": _r(lr_p, 6),
            "r_square_u": _r(r2_u, 5),
            "auc": _r(auc, 4),
        },
        "parameter_estimates": params,
        "points": [{"x": _r(float(xv)), "y": int(yv)} for xv, yv in zip(x, y)],
        "curve": [{"x": _r(float(gx)), "prob": _r(float(gp), 5)} for gx, gp in zip(grid_x, grid_p)],
    }


# ---------------------------------------------------------------------------
# 3. Fit Model (Multiple Linear Regression / Standard Least Squares)
# ---------------------------------------------------------------------------

def run_fit_model(table: DataTable, y_col: str, x_cols: list[str]) -> dict[str, Any]:
    y_meta = table.get_column_meta(y_col)
    if y_meta.data_type != "numeric":
        return {"platform": "Fit Model", "error": f"Response '{y_col}' must be numeric."}

    active = table.active_row_indices()
    valid_rows: list[int] = []
    for r_i in active:
        yv = _try_float(table.rows[r_i][table.col_index(y_col)])
        if yv is None:
            continue
        ok = True
        for xc in x_cols:
            val = table.rows[r_i][table.col_index(xc)]
            if table.get_column_meta(xc).modeling_type == "continuous":
                if _try_float(val) is None:
                    ok = False
                    break
            else:
                if _is_missing(val):
                    ok = False
                    break
        if ok:
            valid_rows.append(r_i)

    n = len(valid_rows)
    if n < 3:
        return {"platform": "Fit Model", "error": "Insufficient valid rows for Fit Model."}

    y = np.array([_try_float(table.rows[r_i][table.col_index(y_col)]) for r_i in valid_rows], dtype=float)
    design_cols = [np.ones(n, dtype=float)]
    term_names = ["Intercept"]

    for xc in x_cols:
        meta = table.get_column_meta(xc)
        c_idx = table.col_index(xc)
        if meta.modeling_type == "continuous" and meta.data_type == "numeric":
            design_cols.append(np.array([_try_float(table.rows[r_i][c_idx]) for r_i in valid_rows], dtype=float))
            term_names.append(xc)
        else:
            raw_levels = [str(table.rows[r_i][c_idx]) for r_i in valid_rows]
            levels = sorted(set(raw_levels))
            if len(levels) > 1:
                for lv in levels[1:]:
                    design_cols.append(np.array([1.0 if v == lv else 0.0 for v in raw_levels], dtype=float))
                    term_names.append(f"{xc}[{lv}]")

    X = np.column_stack(design_cols)
    p = X.shape[1]
    if n <= p:
        return {"platform": "Fit Model", "error": f"Need more rows ({n}) than model parameters ({p})."}

    beta, _, _, _ = np.linalg.lstsq(X, y, rcond=None)
    y_hat = X @ beta
    resid = y - y_hat
    ss_total = float(np.sum((y - np.mean(y)) ** 2))
    ss_res = float(np.sum(resid ** 2))
    ss_model = max(0.0, ss_total - ss_res)
    df_model = p - 1
    df_err = n - p
    ms_model = ss_model / df_model if df_model > 0 else 0.0
    ms_err = ss_res / df_err
    f_val = ms_model / ms_err if ms_err > 0 else float("inf")
    f_p = f_sf(f_val, df_model, df_err) if df_model > 0 and math.isfinite(f_val) else 0.0

    r2 = 1.0 - (ss_res / ss_total) if ss_total > 0 else 0.0
    adj_r2 = 1.0 - (1.0 - r2) * (n - 1) / df_err
    rmse = math.sqrt(ms_err)

    XtX_inv = np.linalg.pinv(X.T @ X)
    se_beta = np.sqrt(np.maximum(0.0, np.diag(XtX_inv) * ms_err))

    # VIF for non-intercept predictors
    vifs: list[float | None] = [None]
    if p > 2:
        X_no_int = X[:, 1:]
        corr_x = np.corrcoef(X_no_int, rowvar=False)
        try:
            inv_corr = np.linalg.pinv(corr_x)
            for idx_p in range(X_no_int.shape[1]):
                vifs.append(float(inv_corr[idx_p, idx_p]))
        except Exception:
            vifs.extend([None] * X_no_int.shape[1])
    elif p == 2:
        vifs.append(1.0)

    params = []
    for name, b, se, vif in zip(term_names, beta, se_beta, vifs):
        t_val = float(b / se) if se > 0 else float("inf")
        p_val = t_sf(t_val, df_err) if math.isfinite(t_val) else 0.0
        params.append({
            "term": name,
            "estimate": _r(float(b)),
            "std_error": _r(float(se)),
            "t_ratio": _r(t_val, 4),
            "p_value": _r(p_val, 6),
            "vif": _r(vif, 3),
        })

    return {
        "platform": "Fit Model",
        "y_col": y_col,
        "x_cols": x_cols,
        "n": n,
        "summary_of_fit": {
            "r_square": _r(r2, 5),
            "adj_r_square": _r(adj_r2, 5),
            "rmse": _r(rmse, 5),
            "mean_of_response": _r(float(np.mean(y))),
            "n": n,
        },
        "anova": [
            {"source": "Model", "df": df_model, "ss": _r(ss_model), "ms": _r(ms_model), "f_ratio": _r(f_val, 4), "p_value": _r(f_p, 6)},
            {"source": "Error", "df": df_err, "ss": _r(ss_res), "ms": _r(ms_err), "f_ratio": None, "p_value": None},
            {"source": "C. Total", "df": n - 1, "ss": _r(ss_total), "ms": None, "f_ratio": None, "p_value": None},
        ],
        "parameter_estimates": params,
        "diagnostics": [
            {"actual": _r(float(a)), "predicted": _r(float(yh)), "residual": _r(float(res))}
            for a, yh, res in zip(y, y_hat, resid)
        ],
    }


# ---------------------------------------------------------------------------
# 4. Multivariate (Correlation, PCA, K-Means Clustering)
# ---------------------------------------------------------------------------

def run_multivariate(table: DataTable, cols: list[str], n_clusters: int = 3) -> dict[str, Any]:
    if len(cols) < 2:
        return {"platform": "Multivariate", "error": "Select at least 2 numeric columns."}

    active = table.active_row_indices()
    matrix_rows: list[list[float]] = []
    for r_i in active:
        vals = [_try_float(table.rows[r_i][table.col_index(c)]) for c in cols]
        if all(v is not None for v in vals):
            matrix_rows.append([float(v) for v in vals])  # type: ignore[arg-type]

    n = len(matrix_rows)
    if n < 3:
        return {"platform": "Multivariate", "error": "Insufficient complete numeric rows."}

    M = np.array(matrix_rows, dtype=float)
    corr = np.corrcoef(M, rowvar=False)
    cov = np.cov(M, rowvar=False)

    p_cols = len(cols)
    p_matrix = [[0.0 if i == j else 1.0 for j in range(p_cols)] for i in range(p_cols)]
    for i in range(p_cols):
        for j in range(i + 1, p_cols):
            r_ij = float(corr[i, j])
            if abs(r_ij) >= 1.0:
                pv = 0.0
            else:
                t_val = r_ij * math.sqrt((n - 2) / max(1e-15, 1.0 - r_ij ** 2))
                pv = t_sf(t_val, n - 2)
            p_matrix[i][j] = _r(pv, 6) or 0.0
            p_matrix[j][i] = p_matrix[i][j]

    # PCA via SVD on standardized data
    means = np.mean(M, axis=0)
    stds = np.std(M, axis=0, ddof=1)
    stds_safe = np.where(stds > 0, stds, 1.0)
    Z = (M - means) / stds_safe
    _, s_vals, vt = np.linalg.svd(Z, full_matrices=False)
    eigenvalues = (s_vals ** 2) / (n - 1)
    total_var = float(np.sum(eigenvalues))
    cum_pct = 0.0
    pca_summary = []
    for idx_pc, eig in enumerate(eigenvalues):
        pct = (float(eig) / total_var * 100.0) if total_var > 0 else 0.0
        cum_pct += pct
        pca_summary.append({
            "component": f"PC{idx_pc + 1}",
            "eigenvalue": _r(float(eig), 4),
            "pct_variance": _r(pct, 2),
            "cum_pct": _r(cum_pct, 2),
        })

    scores = Z @ vt.T
    pc_scores = [
        {"pc1": _r(float(scores[i, 0]), 4), "pc2": _r(float(scores[i, 1]), 4) if scores.shape[1] > 1 else 0.0}
        for i in range(n)
    ]

    # Deterministic K-Means on standardized Z
    k = max(2, min(int(n_clusters), n))
    # Farthest-point deterministic initialization starting from row 0
    centroids = [Z[0].copy()]
    for _ in range(1, k):
        dists = np.min([np.sum((Z - c) ** 2, axis=1) for c in centroids], axis=0)
        centroids.append(Z[int(np.argmax(dists))].copy())
    C = np.array(centroids, dtype=float)
    labels = np.zeros(n, dtype=int)
    for _ in range(50):
        dist_mat = np.sum((Z[:, None, :] - C[None, :, :]) ** 2, axis=2)
        new_labels = np.argmin(dist_mat, axis=1)
        if np.array_equal(new_labels, labels):
            break
        labels = new_labels
        for c_i in range(k):
            mask = labels == c_i
            if np.any(mask):
                C[c_i] = np.mean(Z[mask], axis=0)

    cluster_counts = [int(np.sum(labels == c_i)) for c_i in range(k)]
    cluster_means = []
    for c_i in range(k):
        mask = labels == c_i
        if np.any(mask):
            cm = np.mean(M[mask], axis=0)
            cluster_means.append({
                "cluster": c_i + 1,
                "count": int(np.sum(mask)),
                "means": {col: _r(float(val), 4) for col, val in zip(cols, cm)},
            })

    return {
        "platform": "Multivariate",
        "cols": cols,
        "n": n,
        "correlation_matrix": [[_r(float(corr[i, j]), 4) for j in range(p_cols)] for i in range(p_cols)],
        "p_value_matrix": p_matrix,
        "covariance_matrix": [[_r(float(cov[i, j]), 4) for j in range(p_cols)] for i in range(p_cols)],
        "pca": {
            "summary": pca_summary,
            "loadings": [[_r(float(vt[r, c]), 4) for c in range(p_cols)] for r in range(len(eigenvalues))],
            "scores": pc_scores,
        },
        "clustering": {
            "n_clusters": k,
            "counts": cluster_counts,
            "labels": [int(x) + 1 for x in labels],
            "cluster_means": cluster_means,
        },
    }


# ---------------------------------------------------------------------------
# 5. Control Chart (I-MR & Xbar-R)
# ---------------------------------------------------------------------------

_SPC_CONSTANTS = {
    2: (1.880, 0.0, 3.267, 1.128),
    3: (1.023, 0.0, 2.574, 1.693),
    4: (0.729, 0.0, 2.282, 2.059),
    5: (0.577, 0.0, 2.114, 2.326),
    6: (0.483, 0.0, 2.004, 2.534),
    7: (0.419, 0.076, 1.924, 2.704),
    8: (0.373, 0.136, 1.864, 2.847),
    9: (0.337, 0.184, 1.816, 2.970),
    10: (0.308, 0.223, 1.777, 3.078),
}


def _flag_ooc(values: list[float], cl: float, ucl: float, lcl: float) -> list[dict[str, Any]]:
    ooc = []
    same_side = 0
    prev_side = 0
    for idx, v in enumerate(values):
        reasons = []
        if v > ucl or v < lcl:
            reasons.append("Rule 1: Beyond 3σ limit")
        side = 1 if v > cl else (-1 if v < cl else 0)
        if side != 0 and side == prev_side:
            same_side += 1
        elif side != 0:
            same_side = 1
            prev_side = side
        else:
            same_side = 0
            prev_side = 0
        if same_side >= 9:
            reasons.append("Rule 2: 9+ points on same side of CL")
        if reasons:
            ooc.append({"index": idx + 1, "value": _r(v), "reasons": reasons})
    return ooc


def run_control_chart(
    table: DataTable,
    y_col: str,
    subgroup_col: str | None = None,
    chart_type: str = "imr",
) -> dict[str, Any]:
    active = table.active_row_indices()
    if chart_type == "xbar_r" and subgroup_col:
        subgroups: dict[str, list[float]] = {}
        order: list[str] = []
        for r_i in active:
            yv = _try_float(table.rows[r_i][table.col_index(y_col)])
            sg = table.rows[r_i][table.col_index(subgroup_col)]
            if yv is not None and not _is_missing(sg):
                key = str(sg)
                if key not in subgroups:
                    subgroups[key] = []
                    order.append(key)
                subgroups[key].append(yv)
        valid_groups = [(k, subgroups[k]) for k in order if len(subgroups[k]) >= 2]
        if len(valid_groups) < 2:
            return {"platform": "Control Chart", "error": "Need at least 2 subgroups with >=2 observations for Xbar-R."}

        n_sub = min(10, max(2, int(round(statistics.fmean(len(g[1]) for g in valid_groups)))))
        a2, d3, d4, _ = _SPC_CONSTANTS[n_sub]
        xbars = [statistics.fmean(vals) for _, vals in valid_groups]
        ranges = [max(vals) - min(vals) for _, vals in valid_groups]
        x_dbar = statistics.fmean(xbars)
        r_bar = statistics.fmean(ranges)

        x_ucl, x_lcl = x_dbar + a2 * r_bar, x_dbar - a2 * r_bar
        r_ucl, r_lcl = d4 * r_bar, d3 * r_bar

        return {
            "platform": "Control Chart",
            "chart_type": "Xbar-R",
            "y_col": y_col,
            "subgroup_col": subgroup_col,
            "subgroup_size": n_sub,
            "primary": {
                "name": "XBar Chart",
                "labels": [k for k, _ in valid_groups],
                "values": [_r(v) for v in xbars],
                "cl": _r(x_dbar),
                "ucl": _r(x_ucl),
                "lcl": _r(x_lcl),
                "ooc": _flag_ooc(xbars, x_dbar, x_ucl, x_lcl),
            },
            "secondary": {
                "name": "R Chart",
                "labels": [k for k, _ in valid_groups],
                "values": [_r(v) for v in ranges],
                "cl": _r(r_bar),
                "ucl": _r(r_ucl),
                "lcl": _r(r_lcl),
                "ooc": _flag_ooc(ranges, r_bar, r_ucl, r_lcl),
            },
        }

    # I-MR Chart
    vals = [v for v in (_try_float(table.rows[r_i][table.col_index(y_col)]) for r_i in active) if v is not None]
    if len(vals) < 3:
        return {"platform": "Control Chart", "error": "Need at least 3 valid observations for I-MR chart."}
    mr = [abs(vals[i] - vals[i - 1]) for i in range(1, len(vals))]
    x_bar = statistics.fmean(vals)
    mr_bar = statistics.fmean(mr)
    sigma_hat = mr_bar / 1.128
    i_ucl, i_lcl = x_bar + 3.0 * sigma_hat, x_bar - 3.0 * sigma_hat
    mr_ucl, mr_lcl = 3.267 * mr_bar, 0.0

    return {
        "platform": "Control Chart",
        "chart_type": "I-MR",
        "y_col": y_col,
        "primary": {
            "name": "Individual Measurement",
            "labels": [str(i + 1) for i in range(len(vals))],
            "values": [_r(v) for v in vals],
            "cl": _r(x_bar),
            "ucl": _r(i_ucl),
            "lcl": _r(i_lcl),
            "ooc": _flag_ooc(vals, x_bar, i_ucl, i_lcl),
        },
        "secondary": {
            "name": "Moving Range",
            "labels": [str(i + 2) for i in range(len(mr))],
            "values": [_r(v) for v in mr],
            "cl": _r(mr_bar),
            "ucl": _r(mr_ucl),
            "lcl": _r(mr_lcl),
            "ooc": _flag_ooc(mr, mr_bar, mr_ucl, mr_lcl),
        },
    }


# ---------------------------------------------------------------------------
# 6. Tabulate
# ---------------------------------------------------------------------------

def run_tabulate(
    table: DataTable,
    group_cols: list[str],
    value_cols: list[str],
    agg_funcs: list[str] | None = None,
) -> dict[str, Any]:
    agg_funcs = agg_funcs or ["n", "mean", "std"]
    summary = table.summary_table(group_cols=group_cols, stat_cols=value_cols, stats=agg_funcs)
    return {
        "platform": "Tabulate",
        "columns": [c.name for c in summary.columns],
        "rows": summary.rows,
    }


# ---------------------------------------------------------------------------
# 7. DOE (Design of Experiments)
# ---------------------------------------------------------------------------

def run_doe(design_type: str, factors: list[dict[str, Any]]) -> DataTable:
    """Generate Full Factorial, Screening, or Response Surface (CCD) DataTable."""
    if not factors:
        raise ValueError("At least 1 factor is required.")
    names = [f["name"] for f in factors]
    lows = [float(f.get("low", -1.0)) for f in factors]
    highs = [float(f.get("high", 1.0)) for f in factors]

    def _scale(coded: list[float]) -> list[float]:
        out = []
        for c, lo, hi in zip(coded, lows, highs):
            mid = 0.5 * (lo + hi)
            half = 0.5 * (hi - lo)
            out.append(round(mid + c * half, 6))
        return out

    coded_runs: list[list[float]] = []
    if design_type == "full_factorial":
        for combo in itertools.product([-1.0, 1.0], repeat=len(factors)):
            coded_runs.append(list(combo))
    elif design_type == "screening":
        # 2-level resolution-style screening subset (up to 16 runs)
        k = len(factors)
        if k <= 3:
            coded_runs = [list(c) for c in itertools.product([-1.0, 1.0], repeat=k)]
        else:
            # Hadamard / Plackett-Burman-like balanced orthogonal rows
            base_n = 8 if k <= 7 else 16
            for r in range(base_n):
                row = []
                for c in range(k):
                    bit = bin(r & (c + 1)).count("1") % 2
                    row.append(1.0 if bit == 0 else -1.0)
                coded_runs.append(row)
    elif design_type == "response_surface":
        k = len(factors)
        # Factorial points + axial star points + 3 center points
        for combo in itertools.product([-1.0, 1.0], repeat=k):
            coded_runs.append(list(combo))
        alpha = round((2 ** k) ** 0.25, 4)
        for i in range(k):
            for sign in (-1.0, 1.0):
                pt = [0.0] * k
                pt[i] = sign * alpha
                coded_runs.append(pt)
        for _ in range(3):
            coded_runs.append([0.0] * k)
    else:
        raise ValueError(f"Unknown DOE design_type: {design_type}")

    cols = [ColumnMeta(name="Run", data_type="numeric", modeling_type="ordinal")]
    for n_f in names:
        cols.append(ColumnMeta(name=n_f, data_type="numeric", modeling_type="continuous"))
    cols.append(ColumnMeta(name="Response", data_type="numeric", modeling_type="continuous"))

    rows: list[list[Any]] = []
    for idx, cr in enumerate(coded_runs, start=1):
        rows.append([idx] + _scale(cr) + [None])

    return DataTable(name=f"DOE - {design_type}", columns=cols, rows=rows)


# ---------------------------------------------------------------------------
# 8. Graph Builder
# ---------------------------------------------------------------------------

def run_graph_builder(
    table: DataTable,
    x_col: str | None = None,
    y_col: str | None = None,
    color_col: str | None = None,
    chart_type: str = "scatter",
) -> dict[str, Any]:
    active = table.active_row_indices(include_hidden=False)
    records = []
    for r_i in active:
        xv = table.rows[r_i][table.col_index(x_col)] if x_col else None
        yv = table.rows[r_i][table.col_index(y_col)] if y_col else None
        cv = table.rows[r_i][table.col_index(color_col)] if color_col else "All"
        records.append({
            "x": xv,
            "y": _try_float(yv) if y_col else None,
            "color": "Missing" if _is_missing(cv) else str(cv),
        })

    return {
        "platform": "Graph Builder",
        "chart_type": chart_type,
        "x_col": x_col,
        "y_col": y_col,
        "color_col": color_col,
        "records": records,
    }
