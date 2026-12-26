#!/usr/bin/env python3
"""Deterministic natural-language task -> figure work-order suggester.

Use this only when case.json has no figure_requests.  It preserves the original
case_id, dataset reference, data_dictionary, venue and output_contract, and adds
structured figure requests plus an explicit list of assumptions.  The agent must
review the generated work order before trusting it.  This is a planning aid, not a
source of data or conclusions.
"""
from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path
from typing import Any, Mapping, Sequence

import sci_viz_core as core


def _has(text: str, words: Sequence[str]) -> bool:
    low = text.casefold()
    return any(w.casefold() in low for w in words)


def _mentioned_bundle_columns(bundle: core.DataBundle, text: str) -> tuple[list[str], dict[str, str]]:
    mentioned = core.find_mentioned_columns(bundle, text)
    columns = [m["column"] for m in mentioned]
    aliases = {m["column"]: m["alias"] for m in mentioned}
    return columns, aliases


def _target_column(bundle: core.DataBundle, mentioned_cont: Sequence[str]) -> str | None:
    if mentioned_cont:
        return mentioned_cont[0]
    cont = [c for c in bundle.continuous_columns() if bundle.kind(c) == "continuous"]
    if not cont:
        return None
    target_words = (
        "strength", "compressive", "yield", "response", "outcome", "target", "value",
        "measurement", "expression", "concentration", "rate", "score", "index", "amount",
        "抗压", "强度", "产量", "响应", "结果", "测量", "表达", "浓度", "速率", "得分", "指标", "含量",
    )
    for col in cont:
        label = (col + " " + bundle.label(col)).casefold()
        if any(w in label for w in target_words):
            return col
    return cont[0]


def _group_column(bundle: core.DataBundle, text: str, mentioned_cols: Sequence[str]) -> str | None:
    cats = [c for c in bundle.categorical_columns() if bundle.kind(c) in ("categorical", "ordinal")]
    # A mentioned categorical is the strongest signal.
    for col in mentioned_cols:
        if col in cats:
            return col
    if len(cats) == 1:
        return cats[0]
    # If several categoricals exist, prefer a mentioned one in a group phrase,
    # otherwise use the first with a reasonable number of levels.
    group_words = ("按", "分组", "分色", "各", "不同", "组别", "group", "by ", "class", "species", "variety", "cultivar")
    if _has(text, group_words) and cats:
        return cats[0]
    for c in cats:
        if bundle.quality["columns"].get(c, {}).get("unique", 0) <= 15:
            return c
    return None


def _chart_preference_for_distribution(text: str) -> str:
    if _has(text, ["小提琴", "violin"]):
        return "violin"
    if _has(text, ["箱线", "箱形", "box"]):
        return "box"
    # "分布差异" is best read as a distribution comparison.
    if _has(text, ["分布", "distribution"]):
        return "box"
    return "box"


def _error_type(text: str) -> tuple[str, list[str]]:
    if _has(text, ["标准误", "standard error", "±se", "± se", "sem"]):
        return "se", ["Error bars were explicitly set to ±1 SE from the task wording."]
    if _has(text, ["95%", "置信区间", "confidence interval", "ci95", "95 % ci"]):
        return "ci95", ["Error bars were explicitly set to the 95% confidence interval of the mean from the task wording."]
    if _has(text, ["标准差", "standard deviation", "±sd", "± sd", "sd"]):
        return "sd", ["Error bars were explicitly set to ±1 SD from the task wording."]
    return "sd", ["The task did not define an error-bar convention; defaulted to ±1 SD (not SE or 95% CI). Review before reuse."]


def _label_unit(bundle: core.DataBundle, col: str) -> tuple[str, str]:
    return bundle.label(col), bundle.unit(col)


def _title(bundle: core.DataBundle, kind: str, cols: Mapping[str, str | None], list_var: Sequence[str], zh: bool) -> str:
    def lab(c):
        return bundle.label(c) if c else ""

    if kind == "box":
        return f"{lab(cols.get('x'))}各组{lab(cols.get('y'))}的分布比较" if zh else f"Distribution of {lab(cols.get('y'))} by {lab(cols.get('x'))}"
    if kind == "bar":
        return f"{lab(cols.get('x'))}各组{lab(cols.get('y'))}的均值比较" if zh else f"Mean {lab(cols.get('y'))} by {lab(cols.get('x'))}"
    if kind == "scatter":
        g = cols.get("group")
        base = f"{lab(cols.get('x'))}与{lab(cols.get('y'))}的关联" if zh else f"{lab(cols.get('y'))} versus {lab(cols.get('x'))}"
        return (base + (f"（按{lab(g)}着色）" if zh and g else (f" (coloured by {lab(g)})" if g else "")))
    if kind == "heatmap":
        return "连续变量的 Pearson 相关矩阵" if zh else "Pearson correlation matrix of continuous variables"
    if kind == "histogram":
        return f"{lab(cols.get('x'))}的分布" if zh else f"Distribution of {lab(cols.get('x'))}"
    if kind == "line":
        return f"{lab(cols.get('y'))}随{lab(cols.get('x'))}的变化" if zh else f"{lab(cols.get('y'))} over {lab(cols.get('x'))}"
    if kind == "count":
        return f"{lab(cols.get('x'))}的类别计数" if zh else f"Counts of {lab(cols.get('x'))}"
    if kind == "stacked":
        return f"{lab(cols.get('x'))}按{lab(cols.get('group'))}的构成" if zh else f"Composition of {lab(cols.get('x'))} by {lab(cols.get('group'))}"
    if kind == "pca":
        g = cols.get("group")
        return ("主成分分析（PCA）" + (f"，按{lab(g)}着色" if zh and g else (f" coloured by {lab(g)}" if g else ""))) if zh else ("PCA scores" + (f" coloured by {lab(g)}" if g else ""))
    return ""


def _request(kind: str, bundle: core.DataBundle, *, x: str | None = None, y: str | None = None,
             group: str | None = None, variables: Sequence[str] | None = None,
             error_bar: str | None = None, fit_group: bool | None = None,
             title: str = "", panel: str | None = None, extra: Mapping | None = None) -> dict:
    req: dict[str, Any] = {
        "figure_id": "",
        "purpose": {"box": "distribution", "bar": "comparison", "scatter": "correlation", "heatmap": "correlation",
                    "histogram": "distribution", "line": "trend", "count": "composition", "stacked": "composition",
                    "pca": "multivariate"}.get(kind, kind),
        "chart_hint": {"box": "box", "bar": "bar", "scatter": "scatter", "heatmap": "heatmap",
                       "histogram": "histogram", "line": "line", "count": "count", "stacked": "stacked_bar",
                       "pca": "pca"}.get(kind, kind),
        "x": x, "y": y, "group": group,
    }
    if variables:
        req["variables"] = list(variables)
    if error_bar:
        req["error_bar"] = error_bar
    if fit_group is not None:
        req["fit_group"] = bool(fit_group)
    if x:
        req["x_label"] = bundle.label(x)
        req["x_unit"] = bundle.unit(x)
    if y:
        req["y_label"] = bundle.label(y)
        req["y_unit"] = bundle.unit(y)
        req["unit"] = bundle.unit(y)
    if group:
        req["group_label"] = bundle.label(group)
    req["title"] = title
    if panel:
        req["panel"] = panel
    if extra:
        req.update(dict(extra))
    return req


def suggest_requests(case: dict, case_dir: Path, task_text: str = "") -> tuple[list[dict], list[str], dict]:
    """Return (figure_requests, assumptions, metadata).  Deterministic for a given input."""
    bundle = core.build_data_bundle(case, case_dir, task_text=task_text)
    zh = core.is_cjk(task_text) or any(core.is_cjk(bundle.label(c)) for c in bundle.columns)
    text = task_text or ""
    mentioned_cols, aliases = _mentioned_bundle_columns(bundle, text)
    continuous = [c for c in bundle.continuous_columns() if bundle.kind(c) == "continuous"]
    categorical = [c for c in bundle.categorical_columns() if bundle.kind(c) in ("categorical", "ordinal")]
    temporal = bundle.temporal_columns()
    mentioned_cont = [c for c in mentioned_cols if c in continuous]
    group = _group_column(bundle, text, mentioned_cols)
    assumptions: list[str] = []
    requests: list[dict] = []
    if not text.strip():
        assumptions.append("No task text was supplied; generated an exploratory work order from the data dictionary and variable types.")

    # --- Intent flags -----------------------------------------------------------------
    compare = _has(text, ["比较", "差异", "对比", "compare", "comparison", "difference", "versus", " vs ", "高于", "低于", "组间", "difference between"])
    distribute = _has(text, ["分布", "直方", "频数", "distribution", "histogram", "spread", "shape"])
    correlate = _has(text, ["相关", "关联", "关系", "相关结构", "correlation", "correlate", "association", "relationship"])
    fit = _has(text, ["拟合", "回归", "置信带", "置信区间线", "散点", "分色", "着色", "regression", "fit", "confidence band", "scatter", "colour by", "colored by", "coloured by"])
    trend = _has(text, ["趋势", "随时间", "时间变化", "随日期", "逐日", "纵向", "trend", "over time", "longitudinal", "time series"])
    composition = _has(text, ["构成", "占比", "组成", "composition", "proportion", "share", "parts of whole"])
    multivariate = _has(text, ["主成分", "pca", "降维", "聚类", "分类", "判别", "cluster", "classify", "discriminant", "principal component", "ordination"])
    matrix_words = _has(text, ["相关结构", "相关矩阵", "correlation matrix", "各变量", "所有变量", "全部变量", "四个测量维度", "各维度", "多变量", "multiple variables", "among all", "变量间"])
    bar_words = _has(text, ["柱状", "柱形", "条形图", "bar chart", "bar plot", "mean bar"])
    error_words = _has(text, ["误差线", "误差棒", "standard error", "标准误", "标准差", "standard deviation", "95%", "置信区间", "error bar", "error-bar", "±sd", "±se", "sem"])
    grouped_fit_words = _has(text, ["按", "分色", "着色", "分组", "各组", "不同组", "grouped fit", "by group", "colour by", "colour by", "colored by", "by species", "by class"])

    # --- Target / group ---------------------------------------------------------------
    y_target = _target_column(bundle, mentioned_cont)
    if group:
        assumptions.append(f"Grouping column selected: {group} ({bundle.label(group)})." + (" It was found from the task text or the only categorical column." if group not in mentioned_cols else " It was named in the task text."))
    if mentioned_cont:
        assumptions.append("Continuous columns recognised in the task text: " + ", ".join(mentioned_cont) + ".")
    if not mentioned_cols and text:
        assumptions.append("No column label was matched in the task text; variable choice falls back to the data dictionary's types and labels.")

    used_pairs: list[tuple[str, str]] = []

    # --- Comparison / distribution ---------------------------------------------------
    if compare or distribute:
        chosen_y = y_target
        x_for_comparison = group
        # If a categorical x was explicitly named even without a separate group field.
        if not x_for_comparison:
            explicit_cat = next((c for c in mentioned_cols if c in categorical), None)
            x_for_comparison = explicit_cat
        if chosen_y and x_for_comparison:
            kind = "bar" if (compare and (bar_words or error_words) and not (distribute and not bar_words)) else "box"
            if bar_words:
                kind = "bar"
            # A task such as "differences in distribution" is displayed as a distribution
            # comparison, not a bar of means.
            if distribute and not bar_words:
                kind = "box"
            if kind == "bar":
                err, err_assumptions = _error_type(text)
                assumptions.extend(err_assumptions)
                r = _request(kind, bundle, x=x_for_comparison, y=chosen_y, error_bar=err,
                             title=_title(bundle, kind, {"x": x_for_comparison, "y": chosen_y}, [], zh))
            else:
                r = _request(kind, bundle, x=x_for_comparison, y=chosen_y,
                             title=_title(bundle, kind, {"x": x_for_comparison, "y": chosen_y}, [], zh))
                assumptions.append("Distribution comparison is encoded as a boxplot with raw observations (not a mean bar), because the task asks about distributions/differences and no bar/error-bar convention was specified.")
            requests.append(r)
            used_pairs.append((x_for_comparison, chosen_y))
        elif distribute and chosen_y:
            r = _request("histogram", bundle, x=chosen_y, title=_title(bundle, "histogram", {"x": chosen_y}, [], zh))
            requests.append(r)
            assumptions.append("No usable grouping column was found; the distribution intent was routed to a histogram.")
        elif compare:
            assumptions.append("Comparison intent was recognised but no categorical grouping and continuous outcome pair was available; no comparison figure was generated.")

    # --- Correlation ------------------------------------------------------------------
    corr_scatter_index: int | None = None
    if correlate:
        # Named pair first.
        if len(mentioned_cont) >= 2 and not matrix_words:
            x_c, y_c = mentioned_cont[0], mentioned_cont[1]
            use_group = group if grouped_fit_words else None
            r = _request("scatter", bundle, x=x_c, y=y_c, group=use_group,
                         title=_title(bundle, "scatter", {"x": x_c, "y": y_c, "group": use_group}, [], zh))
            r["purpose"] = "correlation"
            r["fit"] = True
            if use_group and grouped_fit_words:
                r["fit_group"] = True
            requests.append(r)
            used_pairs.append((x_c, y_c))
            corr_scatter_index = len(requests) - 1
            assumptions.append(f"Association task routed to a scatter plot of {x_c} vs {y_c}" + (" with an overall OLS line." if not use_group else f", coloured by {use_group}; grouped fits follow the task wording."))
        else:
            vars_for_heat = list(mentioned_cont) if len(mentioned_cont) >= 3 else continuous
            if len(vars_for_heat) < 2:
                vars_for_heat = continuous
            if len(vars_for_heat) >= 2:
                r = _request("heatmap", bundle, variables=vars_for_heat,
                             title=_title(bundle, "heatmap", {}, vars_for_heat, zh))
                if not mentioned_cont:
                    assumptions.append("No variable pair was named; the correlation task was routed to a heatmap over all continuous columns (pairwise-complete).")
                else:
                    assumptions.append("Because the task asks for a correlation structure among several variables, a heatmap is used instead of many separate scatter plots.")
                requests.append(r)
            else:
                assumptions.append("Correlation intent was recognised but fewer than two continuous variables were available.")

    # --- Fit (may merge into the correlation scatter) --------------------------------
    if fit:
        if len(continuous) >= 2:
            if len(mentioned_cont) >= 2:
                x_f, y_f = mentioned_cont[0], mentioned_cont[1]
            else:
                # Prefer the task target on y, and another continuous predictor on x.
                y_f = y_target or continuous[-1]
                x_f = next((c for c in continuous if c != y_f), continuous[0])
            use_group = group if (group and grouped_fit_words) else (group if group and len(text) < 1 else None)
            # Merge into an existing scatter on the same pair.
            merged = False
            for idx, req in enumerate(requests):
                if req.get("chart_hint") == "scatter" and req.get("x") == x_f and req.get("y") == y_f:
                    req["fit"] = True
                    req["quality"] = req.get("quality") or {}
                    if use_group:
                        req["group"] = use_group
                        req["fit_group"] = bool(grouped_fit_words)
                    merged = True
                    if idx != corr_scatter_index:
                        assumptions.append("A fit request on the same pair was merged into the existing scatter figure.")
                    break
            if not merged:
                r = _request("scatter", bundle, x=x_f, y=y_f, group=use_group,
                             title=_title(bundle, "scatter", {"x": x_f, "y": y_f, "group": use_group}, [], zh),
                             fit_group=bool(use_group and grouped_fit_words))
                r["purpose"] = "correlation"
                r["fit"] = True
                requests.append(r)
                assumptions.append(f"Fit/trend intent routed to a scatter with OLS and a 95% mean-response confidence band for {x_f} vs {y_f}.")
            if use_group:
                assumptions.append(f"Fits are drawn per group for {use_group} because the task wording indicates a grouped/coloured fit; otherwise the OLS line is overall only.")
        else:
            assumptions.append("Fit intent was recognised but fewer than two continuous variables were available.")

    # --- Trend ------------------------------------------------------------------------
    if trend:
        y_t = y_target
        if y_t:
            x_t = (temporal[0] if temporal else (next((c for c in continuous if c != y_t), None) or (continuous[0] if continuous else None)))
            if x_t:
                r = _request("line", bundle, x=x_t, y=y_t, group=group,
                             title=_title(bundle, "line", {"x": x_t, "y": y_t}, [], zh))
                requests.append(r)
                assumptions.append("Trend intent routed to a line plot on the ordered x; parallel bars were rejected because they would discard the order/slope.")
            else:
                assumptions.append("Trend intent was recognised but no ordered x column was available.")
        else:
            assumptions.append("Trend intent was recognised but no continuous outcome was available.")

    # --- Composition ------------------------------------------------------------------
    if composition:
        if categorical:
            x_cat = next((c for c in mentioned_cols if c in categorical), categorical[0])
            parts = [c for c in categorical if c != x_cat]
            if parts:
                r = _request("stacked", bundle, x=x_cat, group=parts[0],
                             title=_title(bundle, "stacked", {"x": x_cat, "group": parts[0]}, [], zh))
                assumptions.append("Composition intent routed to stacked bars using an explicit second categorical variable; each segment is a raw count, and the task can convert counts to percentages if required.")
            else:
                r = _request("count", bundle, x=x_cat,
                             title=_title(bundle, "count", {"x": x_cat}, [], zh))
                assumptions.append("Composition intent routed to category counts because no part/group column was available.")
            requests.append(r)
        else:
            assumptions.append("Composition intent was recognised but no categorical variable was available.")

    # --- Multivariate / PCA ------------------------------------------------------------
    if multivariate and len(continuous) >= 2:
        vars_pca = list(continuous)
        r = _request("pca", bundle, variables=vars_pca, group=group,
                     title=_title(bundle, "pca", {"group": group}, vars_pca, zh))
        requests.append(r)
        assumptions.append("Multivariate intent routed to PCA on standardized continuous columns; PCA is an exploratory ordination, not a formal classifier.")

    # --- Fallback if nothing matched ------------------------------------------------
    if not requests:
        if group and categorical:
            if y_target:
                r = _request("box", bundle, x=group, y=y_target,
                             title=_title(bundle, "box", {"x": group, "y": y_target}, [], zh))
                requests.append(r)
                assumptions.append("No explicit chart request was recognised; generated a default grouped distribution comparison.")
            else:
                r = _request("count", bundle, x=group,
                             title=_title(bundle, "count", {"x": group}, [], zh))
                requests.append(r)
                assumptions.append("No continuous outcome was available; generated a category count.")
        elif len(continuous) >= 2:
            x_c, y_c = continuous[0], continuous[-1]
            r = _request("scatter", bundle, x=x_c, y=y_c, group=group,
                         title=_title(bundle, "scatter", {"x": x_c, "y": y_c, "group": group}, [], zh), fit_group=bool(group and grouped_fit_words))
            r["purpose"] = "correlation"
            r["fit"] = True
            requests.append(r)
            assumptions.append("No explicit intent was recognised; generated a default scatter of the first and last continuous columns with OLS.")
        elif continuous:
            r = _request("histogram", bundle, x=continuous[0],
                         title=_title(bundle, "histogram", {"x": continuous[0]}, [], zh))
            requests.append(r)
            assumptions.append("No explicit intent was recognised; generated a default univariate histogram.")
        elif categorical:
            r = _request("count", bundle, x=categorical[0],
                         title=_title(bundle, "count", {"x": categorical[0]}, [], zh))
            requests.append(r)
            assumptions.append("No continuous variable was available; generated a default category count.")
        else:
            assumptions.append("The dataset has no recognizable numeric or categorical variable to plot.")

    # Deduplicate identical requests (except variable-list order differences).
    deduped: list[dict] = []
    seen: set[str] = set()
    for req in requests:
        key = json.dumps({k: req.get(k) for k in ("chart_hint", "x", "y", "group", "variables")}, sort_keys=True, ensure_ascii=False)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(req)
    requests = deduped
    for i, req in enumerate(requests):
        req["figure_id"] = f"F{i+1}"
        req["panel"] = chr(ord("A") + i) if len(requests) <= 26 else ""
        # Remove placeholder-null fields from the work order for readability.
        for k in ("x", "y", "group", "x_label", "x_unit", "y_label", "y_unit", "unit", "group_label"):
            if req.get(k) in (None, ""):
                req.pop(k, None)
    metadata = {
        "language": "zh" if zh else "en",
        "task_text_chars": len(text),
        "mentioned_columns": mentioned_cols,
        "continuous_columns": continuous,
        "categorical_columns": categorical,
        "temporal_columns": temporal,
        "selected_group": group,
        "selected_target": y_target,
        "n_requests": len(requests),
        "parser": "scripts/suggest_workorder.py (deterministic; review before reuse)",
    }
    return requests, list(dict.fromkeys(assumptions)), metadata


def resolve_dataset_reference(case: dict, case_dir: Path) -> dict:
    """Rewrite a relative dataset path to an absolute path in the generated work case."""
    fixed = dict(case)
    dataset = fixed.get("dataset")
    if isinstance(dataset, str):
        path = Path(dataset)
        if not path.is_absolute():
            path = case_dir / path
        if path.is_file():
            fixed["dataset"] = str(path.resolve())
    elif isinstance(dataset, dict):
        for key in ("path", "file", "csv_path", "tsv_path", "json_path", "sqlite_path", "database_path", "db_path"):
            ref = dataset.get(key)
            if isinstance(ref, str) and ref and not Path(ref).is_absolute():
                p = case_dir / ref
                if p.is_file():
                    dataset = dict(dataset)
                    dataset[key] = str(p.resolve())
                    fixed["dataset"] = dataset
                    break
    return fixed


def build_work_case(case: dict, case_dir: Path, task_text: str = "") -> tuple[dict, list[str], dict]:
    requests, assumptions, meta = suggest_requests(case, case_dir, task_text)
    work = resolve_dataset_reference(case, case_dir)
    work["figure_requests"] = requests
    work["workorder_assumptions"] = assumptions
    work["workorder_source"] = meta
    return work, assumptions, meta


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True, help="Input case.json")
    parser.add_argument("--task", default=None, help="Optional task.md; only used when the case has no task text")
    parser.add_argument("--out", required=True, help="Output working case.json")
    args = parser.parse_args(argv)
    case_path = Path(args.case)
    case = core.load_case(case_path)
    task_text = core.task_text_of(case, args.task)
    if case.get("figure_requests"):
        work = resolve_dataset_reference(case, case_path.parent)
        status = {"ok": True, "already_present": True, "n_requests": len(case.get("figure_requests") or []),
                  "message": "Case already contains figure_requests; preserved them and only resolved the dataset path."}
        assumptions = []
    else:
        work, assumptions, meta = build_work_case(case, case_path.parent, task_text)
        status = {"ok": bool(work.get("figure_requests")), "already_present": False,
                  "n_requests": len(work.get("figure_requests") or []), "message": "Generated a deterministic work order. Review before reuse."}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(core.to_jsonable(work), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    status["out"] = str(Path(args.out).resolve())
    status["assumptions"] = assumptions
    print(json.dumps(core.to_jsonable(status), ensure_ascii=False, indent=1))
    return 0 if status["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
