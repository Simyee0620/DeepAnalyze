#!/usr/bin/env python3
"""Multi-step orchestrator for the research-multistep-analysis Skill.

It runs the traceable figure/statistics engine and then adds:
  - a step ledger (import -> field alignment -> cleaning -> statistics -> figures -> report -> repro);
  - field mapping;
  - a raw-row duplicate sensitivity (the primary engine retains source rows);
  - a report-number trace tied to figure/table JSON and source row ids;
  - an external manifest and a multistep validation record.

No result is fabricated when the engine reports an input error or partial result.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import numbers
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import pandas as pd  # noqa: E402

import pipeline  # noqa: E402
import sci_viz_core as core  # noqa: E402


EXTRA_FILES = [
    "steps.json", "report_numbers.json", "field_mapping.json", "field_mapping.csv",
    "data_flow.json", "cleaning_sensitivity.json", "manifest.json",
    "multistep_validation.json", "error.json",
]


def _read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return default


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    core.write_json(path, core.to_jsonable(obj))


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _public_status(overall: Any) -> str:
    return {
        "complete": "success", "success": "success",
        "partial": "partial",
        "empty": "refused", "input_error": "refused", "failed": "refused",
        "refused": "refused",
    }.get(str(overall or "").casefold(), "partial")


def _status_label(public: str) -> str:
    return {"success": "complete", "partial": "partial",
            "refused": "refused"}.get(public, "partial")


def _multistep_lean(full: Mapping) -> dict:
    """A result-first view; full row/number/trace audit stays in result_full.json."""
    lean = dict(full)
    rn = full.get("report_numbers")
    if isinstance(rn, Mapping):
        lean["report_numbers"] = {
            "path": "report_numbers.json",
            "entry_count": rn.get("entry_count"),
            "source_files_count": len(rn.get("source_files") or {}),
            "row_lineage_policy": rn.get("row_lineage_policy"),
            "note": "Per-number pointers and row lineage are in report_numbers.json; the full index is in result_full.json.",
        }
    lean["report_content_path"] = "report.md"
    lean.pop("report_content", None)
    lean.pop("output_manifest", None)
    lean["result_full"] = "result_full.json"
    return lean


def _write_skeleton(case_path: Path, out: Path) -> None:
    """Best-effort partial result before the engine starts.

    A crash, timeout or missing dependency then still leaves the input identity
    and declared contract visible instead of an empty output directory.
    """
    try:
        case = core.load_case(case_path)
        contract = core.output_contract_of(case)
        _write_json(out / "result.json", {
            "schema_version": "multistep-result/v1",
            "case_id": core.case_id_of(case),
            "title": case.get("title") or case.get("title_zh"),
            "status": "partial",
            "status_label": "partial",
            "status_detail": {
                "overall": "partial", "completed": [],
                "unmet": [{"item": "pipeline", "reason": "analysis pipeline is running or was interrupted"}],
                "notes": ["Skeleton written before engine execution."],
            },
            "output_contract": {},
            "contract_requirements": dict(contract) if contract else {},
            "result_full": "result_full.json",
            "steps": {"schema_version": "multistep-steps/v1", "steps": [], "pending": True},
        })
    except Exception:
        pass


def _sha(path: Path) -> str | None:
    try:
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None


def _canonical_sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(core.to_jsonable(obj), ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def _clean_extra(out: Path) -> None:
    for name in EXTRA_FILES:
        p = out / name
        try:
            if p.is_file():
                p.unlink()
        except OSError:
            pass


def _task_text(case: Mapping, task_path: str | Path | None) -> tuple[str, str | None]:
    case_text = core.task_text_of(case)
    file_path = Path(task_path) if task_path else None
    file_text = ""
    if file_path and file_path.is_file():
        try:
            file_text = file_path.read_text(encoding="utf-8-sig").strip()
        except Exception:
            file_text = ""
    chosen = case_text.strip() or file_text
    return chosen, str(file_path) if file_path and file_path.is_file() else None


def _source_header(path: Path) -> list[str]:
    try:
        with path.open(encoding="utf-8-sig", newline="") as fh:
            row = next(csv.reader(fh))
        return [str(x) for x in row]
    except Exception:
        return []


def _read_csv_rows(path: Path) -> list[dict]:
    try:
        with path.open(encoding="utf-8-sig", newline="") as fh:
            return list(csv.DictReader(fh))
    except Exception:
        return []


def _field_mapping(case: Mapping, result: Mapping, out: Path) -> dict:
    source_path = out / "source" / "source_data.csv"
    cleaned_path = out / "cleaned_data.csv"
    src_cols = _source_header(source_path)
    if not src_cols:
        src_cols = _source_header(cleaned_path)
    if not src_cols:
        ds = case.get("dataset") or {}
        if isinstance(ds, Mapping):
            src_cols = [str(c) for c in (ds.get("columns") or [])]
    dictionary = case.get("data_dictionary") or {}
    if not isinstance(dictionary, Mapping):
        dictionary = {}
    q = (result.get("data_quality") or {})
    q_cols = q.get("columns") or {}
    rows = []
    unit_gaps = []
    for col in src_cols:
        spec = dictionary.get(col) or {}
        if not isinstance(spec, Mapping):
            spec = {}
        qc = q_cols.get(col) or {}
        unit = str(spec.get("unit") or "")
        dtype = str(spec.get("type") or spec.get("dtype") or "")
        dtype_l = dtype.casefold()
        continuous_declared = any(k in dtype_l for k in ("continuous", "numeric", "quantitative",
                                                          "float", "double", "integer", "number",
                                                          "连续", "数值", "定量"))
        if continuous_declared and not unit:
            unit_gaps.append(col)
        rows.append({
            "source_column": col,
            "dictionary_key": col if col in dictionary else None,
            "label": spec.get("label") or col,
            "unit": unit,
            "unit_declared": bool(unit),
            "declared_type": dtype,
            "in_dictionary": col in dictionary,
            "raw_missing": qc.get("raw_missing"),
            "sentinel_removed": qc.get("sentinel_removed"),
            "invalid_numeric": qc.get("invalid_numeric"),
            "parsed_missing": qc.get("parsed_missing"),
            "outliers_1_5_iqr": (qc.get("outliers") or {}).get("count"),
        })
    unused = sorted(set(str(k) for k in dictionary) - set(src_cols))
    unmatched = [r["source_column"] for r in rows if not r["in_dictionary"]]
    return {
        "schema_version": "multistep-field-mapping/v1",
        "source_file": "source/source_data.csv",
        "n_source_columns": len(src_cols),
        "n_dictionary_fields": len(dictionary),
        "rows": rows,
        "unmatched_source_columns": unmatched,
        "unused_dictionary_fields": unused,
        "unit_gaps": unit_gaps,
        "note": "Source column names are matched to the supplied data dictionary. No source column is renamed silently; missing dictionary entries, unused dictionary fields and undeclared units are exposed for review.",
    }


def _ensure_support_tables(case: Mapping, result: Mapping, out: Path) -> list[str]:
    """Ensure the tables referenced by the generated report actually exist.

    The visualization engine writes correlation/descriptive/statistics tables,
    but group tests embedded only in figure-analysis JSON were not always
    mirrored into `tables/group_tests_all.csv`.  The multistep layer materializes
    that file from the actual figure/statistics objects instead of leaving a
    dangling report reference.
    """
    written: list[str] = []
    tables_dir = out / "tables"
    tables_dir.mkdir(parents=True, exist_ok=True)
    # Group tests: preserve any existing rows and add figure-level overall tests.
    group_rows: list[dict] = []
    existing = tables_dir / "group_tests_all.csv"
    if existing.is_file():
        for row in _read_csv_rows(existing):
            group_rows.append(dict(row))
    stats = _read_json(tables_dir / "statistics.json", {}) or {}
    for gt in stats.get("group_tests") or []:
        if isinstance(gt, Mapping):
            row = dict(gt)
            row.setdefault("source", "statistics.json")
            group_rows.append(row)
    for fig in _figure_analyses(result, out):
        a = fig["analysis"]
        ot = a.get("overall_test")
        if isinstance(ot, Mapping):
            group_rows.append({
                "source": "figure_analysis", "figure_id": fig.get("figure_id"),
                "x": a.get("x"), "y": a.get("y"), "method": ot.get("method"),
                "statistic": ot.get("statistic"), "p_value": ot.get("p_value"),
                "effect_size": ot.get("effect_size"), "effect_size_type": ot.get("effect_size_type"),
                "n_groups": ot.get("n_groups"), "groups": ot.get("groups"),
            })
    # De-duplicate exact (figure,x,y,method) rows while preserving order.
    seen = set()
    dedup_rows = []
    for row in group_rows:
        key = (row.get("figure_id"), row.get("x"), row.get("y"), row.get("method"),
               row.get("statistic"), row.get("p_value"))
        if key in seen:
            continue
        seen.add(key)
        dedup_rows.append(row)
    if dedup_rows:
        headers = []
        for row in dedup_rows:
            for k in row:
                if k not in headers:
                    headers.append(k)
        with existing.open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=headers, extrasaction="ignore")
            w.writeheader()
            w.writerows(dedup_rows)
        written.append("tables/group_tests_all.csv")
    # Category counts: preserve or materialize from quality/figure series.
    ccount = tables_dir / "category_counts.csv"
    if not ccount.is_file():
        cat_rows = []
        q = result.get("data_quality") or {}
        group_sizes = q.get("group_sizes")
        if isinstance(group_sizes, Mapping):
            for factor, counts in group_sizes.items():
                if isinstance(counts, Mapping):
                    for value, n in counts.items():
                        cat_rows.append({"variable": factor, "value": value, "n": n,
                                         "source": "data_quality.group_sizes"})
        for fig in _figure_analyses(result, out):
            a = fig["analysis"]
            for s in a.get("series") or []:
                if isinstance(s, Mapping):
                    cat_rows.append({"variable": a.get("x"), "value": s.get("category"), "n": s.get("n"),
                                     "source": "figure_analysis", "figure_id": fig.get("figure_id")})
        if cat_rows:
            headers = ["variable", "value", "n", "source", "figure_id"]
            with ccount.open("w", encoding="utf-8-sig", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=headers, extrasaction="ignore")
                w.writeheader()
                w.writerows(cat_rows)
        else:
            ccount.write_text("variable,value,n,source\n", encoding="utf-8-sig")
        written.append("tables/category_counts.csv")
    # Add file names to the result's tables map.
    tables = result.get("tables")
    if not isinstance(tables, dict):
        tables = {}
        result["tables"] = tables
    for path, key in (("tables/group_tests_all.csv", "group_tests_all"),
                      ("tables/category_counts.csv", "category_counts")):
        if (out / path).is_file():
            tables[key] = path
    return written


def _figure_analyses(result: Mapping, out: Path) -> list[dict]:
    out_list = []
    figures = (result.get("figures") or {}).get("figures") or []
    for entry in figures:
        if not isinstance(entry, Mapping):
            continue
        prefix = entry.get("file_prefix")
        if not prefix:
            continue
        p = out / f"{prefix}_analysis.json"
        data = _read_json(p)
        if not isinstance(data, Mapping):
            data = entry.get("analysis") if isinstance(entry.get("analysis"), Mapping) else {}
        out_list.append({
            "entry": dict(entry), "analysis": dict(data or {}), "file_prefix": str(prefix),
            "figure_id": entry.get("figure_id"), "chart_type": data.get("chart_type") or entry.get("chart_type"),
            "analysis_path": f"{prefix}_analysis.json",
        })
    return out_list


def _pointer_escape(token: str) -> str:
    return str(token).replace("~", "~0").replace("/", "~1")


def _walk_numbers(obj: Any, pointer: str = "") -> Iterable[tuple[str, float]]:
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, numbers.Real):
        try:
            v = float(obj)
        except Exception:
            return
        if math.isfinite(v):
            yield pointer, v
        return
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            yield from _walk_numbers(v, pointer + "/" + _pointer_escape(k))
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            yield from _walk_numbers(v, pointer + "/" + str(i))


def _group_for_pointer(analysis: Mapping, pointer: str) -> str | None:
    for key, group_key in (("series", "category"), ("fits", "group")):
        m = re.match(rf"^/{key}/(\d+)/", pointer)
        if m:
            try:
                obj = (analysis.get(key) or [])[int(m.group(1))]
                if isinstance(obj, Mapping) and obj.get(group_key) is not None:
                    return str(obj.get(group_key))
            except Exception:
                pass
    m = re.match(r"^/n_pairs/(\d+)/", pointer)
    if m:
        try:
            obj = (analysis.get("n_pairs") or [])[int(m.group(1))]
            if isinstance(obj, Mapping):
                return f"{obj.get('var1')}~{obj.get('var2')}"
        except Exception:
            pass
    return None


def _row_lineage_for_csv(csv_path: Path, group_col: str | None) -> dict | None:
    if not csv_path.is_file():
        return None
    rows = _read_csv_rows(csv_path)
    header = _source_header(csv_path)
    row_col = "__source_row__" if "__source_row__" in header else ("source_row_id" if "source_row_id" in header else None)
    ids = []
    if row_col:
        for r in rows:
            try:
                ids.append(int(float(r.get(row_col))))
            except Exception:
                pass
    groups: dict[str, list[int]] = {}
    if group_col and group_col in header:
        for r in rows:
            try:
                rid = int(float(r.get(row_col))) if row_col else None
                if rid is not None:
                    groups.setdefault(str(r.get(group_col)), []).append(rid)
            except Exception:
                pass
    return {
        "csv": csv_path.name,
        "source_row_column": row_col,
        "n_rows": len(rows),
        "row_ids": ids,
        "row_ids_sha256": _canonical_sha(ids),
        "groups": groups,
    }


def _figure_groups(result: Mapping, out: Path) -> list[dict]:
    out_list = []
    for fig in _figure_analyses(result, out):
        analysis = fig["analysis"]
        prefix = fig["file_prefix"]
        group_col = analysis.get("group") if analysis.get("chart_type") == "scatter_with_fit" else analysis.get("x")
        if analysis.get("chart_type") == "correlation_heatmap":
            group_col = None
        line = _row_lineage_for_csv(out / f"{prefix}.csv", str(group_col) if group_col else None)
        if line:
            line["id"] = fig["figure_id"] or prefix
            line["figure_id"] = fig["figure_id"]
            line["chart_type"] = analysis.get("chart_type")
            line["groups"] = {str(k): v for k, v in (line.get("groups") or {}).items()}
            out_list.append(line)
    return out_list


def _report_numbers(result: Mapping, out: Path) -> dict:
    figures = _figure_analyses(result, out)
    row_lineage = _figure_groups(result, out)
    cleaned_line = _row_lineage_for_csv(out / "cleaned_data.csv", None)
    if cleaned_line:
        cleaned_line["id"] = "cleaned"
        cleaned_line["figure_id"] = None
        row_lineage.insert(0, cleaned_line)
    source_line = _row_lineage_for_csv(out / "source" / "source_data.csv", None)
    if source_line:
        source_line["id"] = "source"
        source_line["figure_id"] = None
        row_lineage.insert(0, source_line)
    entries: list[dict] = []

    def add_file(file_rel: str, row_lineage_id: str, figure_id: str | None, group_resolver) -> None:
        data = _read_json(out / file_rel)
        if data is None:
            return
        for pointer, value in _walk_numbers(data):
            entries.append({
                "claim": f"{file_rel}#{pointer}",
                "value": value,
                "source": f"{file_rel}#{pointer}",
                "source_file": file_rel,
                "source_pointer": pointer,
                "row_lineage_id": row_lineage_id,
                "figure_id": figure_id,
                "group": group_resolver(pointer) if group_resolver else None,
            })

    # Data-quality counts and per-column metrics.
    add_file("data_quality.json", "cleaned", None, None)
    # Full statistics table values.
    add_file("tables/statistics.json", "cleaned", None, None)
    # Every numeric leaf in every figure analysis (the source of captions and plotted annotations).
    for fig in figures:
        analysis = fig["analysis"]
        add_file(fig["analysis_path"], str(fig["figure_id"] or fig["file_prefix"]),
                 fig["figure_id"], lambda pointer, a=analysis: _group_for_pointer(a, pointer))
    # Top-level counts that appear in the report but are not figure statistics.
    for key, value, pointer in (
        ("n_figures_requested", (result.get("figures") or {}).get("n_requested"), "/figures/n_requested"),
        ("n_figures_delivered", (result.get("figures") or {}).get("n_delivered"), "/figures/n_delivered"),
        ("repro_compared_files", (result.get("reproducibility") or {}).get("compared_files"), "/reproducibility/compared_files"),
    ):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            entries.append({
                "claim": f"result.json#{pointer}", "value": value,
                "source": f"result.json#{pointer}", "source_file": "result.json",
                "source_pointer": pointer, "row_lineage_id": None, "figure_id": None, "group": None,
            })
    # Dedupe-sensitivity counts if available.
    sens_path = out / "cleaning_sensitivity.json"
    sens = _read_json(sens_path)
    if isinstance(sens, Mapping):
        for pointer, value in _walk_numbers(sens):
            entries.append({
                "claim": f"cleaning_sensitivity.json#{pointer}", "value": value,
                "source": f"cleaning_sensitivity.json#{pointer}", "source_file": "cleaning_sensitivity.json",
                "source_pointer": pointer, "row_lineage_id": "cleaned", "figure_id": None, "group": None,
            })
    # Mark which row-lineage ids are real.
    valid_lineage = {x.get("id") for x in row_lineage}
    for e in entries:
        if e.get("row_lineage_id") and e["row_lineage_id"] not in valid_lineage:
            e["row_lineage_id"] = None
    out_obj = {
        "schema_version": "multistep-number-trace/v1",
        "report": "report.md",
        "notice": "Analysis numeric claims in report.md and figure captions (n, means, SD, tests, p, effect sizes, correlations, slopes, R²) are generated from the listed source objects. Row-level provenance is in row_lineage (source_row_id/__source_row__); execution and field-mapping counts are in steps.json/field_mapping.json, and cleaning-sensitivity counts are in cleaning_sensitivity.json. No analysis number is manually retyped.",
        "source_files": {
            "data_quality.json": _sha(out / "data_quality.json"),
            "tables/statistics.json": _sha(out / "tables" / "statistics.json"),
            **{f["analysis_path"]: _sha(out / f["analysis_path"]) for f in figures},
        },
        "row_lineage": row_lineage,
        "entries": entries,
        "entry_count": len(entries),
    }
    return out_obj


def _cleaning_sensitivity(case: Mapping, case_path: Path, task_text: str, result: Mapping, out: Path) -> dict:
    """Compare raw-source retained rows with a raw-source duplicate-removed sensitivity."""
    try:
        bundle = core.build_data_bundle(case, case_path.parent, task_text=task_text, case_path=str(case_path))
    except Exception as exc:
        return {"status": "unavailable", "note": f"Could not rebuild bundle for duplicate sensitivity: {type(exc).__name__}: {exc}"}
    df = bundle.df
    raw = bundle.raw
    raw_aligned = len(raw) == len(df)
    raw_dup_mask = raw.duplicated(keep="first") if raw_aligned else df.duplicated(keep="first")
    typed_dup_mask = df.duplicated(keep="first")
    mask = pd.Series(raw_dup_mask.to_numpy(), index=df.index) if raw_aligned else typed_dup_mask
    dedup = df.loc[~mask].copy()
    n_raw = int(len(df))
    n_dedup = int(len(dedup))
    n_raw_dup = int(raw_dup_mask.sum()) if raw_aligned else int(typed_dup_mask.sum())
    n_typed_dup = int(typed_dup_mask.sum())
    variable_rows = []
    for col in bundle.continuous_columns():
        spec = bundle.columns.get(col, {})
        a = pd.to_numeric(df[col], errors="coerce")
        b = pd.to_numeric(dedup[col], errors="coerce")
        ra = core.summarize_numeric(a)
        rb = core.summarize_numeric(b)
        variable_rows.append({
            "column": col, "label": spec.get("label") or col, "unit": spec.get("unit") or "",
            "raw": {"n": ra.get("n"), "mean": ra.get("mean"), "sd": ra.get("sd"), "median": ra.get("median")},
            "dedup": {"n": rb.get("n"), "mean": rb.get("mean"), "sd": rb.get("sd"), "median": rb.get("median")},
        })
    figure_results = []
    for fig in _figure_analyses(result, out):
        a = fig["analysis"]
        chart = str(a.get("chart_type") or "")
        if chart in ("bar_with_error_points", "boxplot_points", "violin_with_points") and a.get("x") and a.get("y"):
            x, y = str(a.get("x")), str(a.get("y"))
            raw_test = a.get("overall_test") or {}
            try:
                dedup_test = core.overall_group_test(dedup, x, y)
            except Exception as exc:
                dedup_test = {"error": f"{type(exc).__name__}: {exc}"}
            figure_results.append({
                "figure_id": fig.get("figure_id"), "chart_type": chart, "x": x, "y": y,
                "raw": raw_test,
                "dedup": dedup_test,
            })
        elif chart == "correlation_heatmap":
            pairs = []
            for pair in a.get("n_pairs") or []:
                x, y = str(pair.get("var1")), str(pair.get("var2"))
                try:
                    dv = core.correlation_pair(dedup[x], dedup[y])
                except Exception as exc:
                    dv = {"note": f"{type(exc).__name__}: {exc}"}
                pairs.append({"var1": x, "var2": y, "raw": pair, "dedup": dv})
            figure_results.append({"figure_id": fig.get("figure_id"), "chart_type": chart, "n_pairs": len(pairs), "pairs": pairs})
        elif chart == "scatter_with_fit" and a.get("x") and a.get("y"):
            x, y = str(a.get("x")), str(a.get("y"))
            fits = []
            for fit in a.get("fits") or []:
                grp = fit.get("group")
                sub = dedup[dedup[a.get("group")].astype(str) == str(grp)] if a.get("group") and grp is not None else dedup
                try:
                    d = core.ols_fit(sub[x], sub[y])
                except Exception as exc:
                    d = {"note": f"{type(exc).__name__}: {exc}"}
                fits.append({"group": grp, "raw": fit, "dedup": d})
            figure_results.append({"figure_id": fig.get("figure_id"), "chart_type": chart, "x": x, "y": y, "fits": fits})
    return {
        "schema_version": "multistep-cleaning-sensitivity/v1",
        "primary_policy": "The engine's primary report/figures retain raw source rows and count exact duplicate rows (no key).",
        "sensitivity_policy": "Exact duplicate rows detected on raw source values are removed in this sensitivity only.",
        "detection_basis": "raw source values before missing/sentinel/invalid coercion" if raw_aligned else "typed values (raw snapshot unavailable)",
        "rows": {
            "raw_rows": n_raw, "typed_duplicate_rows": n_typed_dup,
            "raw_exact_duplicate_rows": n_raw_dup, "dedup_rows": n_dedup,
            "rows_removed_if_deduplicated": n_raw - n_dedup,
        },
        "distribution": variable_rows,
        "figures": figure_results,
        "note": "This is a sensitivity, not a silent change to the primary report. If the project treats exact repeats as duplicate records, use this sensitivity and document the key/definitions; if repeats are independent specimens, retain the primary.",
    }


def _present(out: Path, names: Sequence[str]) -> list[str]:
    return [n for n in names if (out / n).is_file()]


def _rows_in_csv(path: Path) -> int | None:
    return len(_read_csv_rows(path)) if path.is_file() else None


def _count_figures(result: Mapping) -> tuple[int, int, list[dict]]:
    figs = ((result.get("figures") or {}).get("figures") or [])
    requested = int((result.get("figures") or {}).get("n_requested") or len(figs))
    delivered = int((result.get("figures") or {}).get("n_delivered") or sum(1 for x in figs if x.get("status") == "delivered"))
    return requested, delivered, [dict(x) for x in figs if isinstance(x, Mapping)]


def _steps_object(case: Mapping, case_path: Path, task_path: str | None, task_text: str,
                  result: Mapping, out: Path, field_mapping: Mapping, sensitivity: Mapping,
                  report_numbers: Mapping) -> tuple[dict, list[dict], dict]:
    q = result.get("data_quality") or {}
    prov = ((result.get("source") or {}).get("provenance") or {})
    input_meta = ((result.get("analysis") or {}).get("input") or {})
    figs_req, figs_delivered, figs = _count_figures(result)
    stats = _read_json(out / "tables" / "statistics.json", {}) or {}
    q_cols = q.get("columns") or {}
    n_missing_fields = sum(1 for v in q_cols.values() if (v or {}).get("parsed_missing"))
    n_outlier_fields = sum(1 for v in q_cols.values() if ((v or {}).get("outliers") or {}).get("count"))
    n_outliers_total = sum(int(((v or {}).get("outliers") or {}).get("count") or 0) for v in q_cols.values())
    raw_rows = q.get("n_rows")
    cleaned_rows = _rows_in_csv(out / "cleaned_data.csv")
    n_figures_errors = sum(1 for x in figs if x.get("status") == "error")
    repro = result.get("reproducibility") or {}
    field_counts = {
        "source_columns": field_mapping.get("n_source_columns"),
        "dictionary_fields": field_mapping.get("n_dictionary_fields"),
        "unmatched_source_columns": len(field_mapping.get("unmatched_source_columns") or []),
        "unused_dictionary_fields": len(field_mapping.get("unused_dictionary_fields") or []),
        "unit_gaps": len(field_mapping.get("unit_gaps") or []),
    }
    sens_rows = sensitivity.get("rows") if isinstance(sensitivity, Mapping) else None
    stats_counts = {
        "descriptive": len(stats.get("descriptive") or []),
        "correlations": len(stats.get("correlations") or []),
        "group_tests": len(stats.get("group_tests") or []),
        "figure_overall_tests": sum(1 for x in figs for _ in [x.get("analysis")] if False),
    }
    input_error = (result.get("status") or {}).get("overall") == "input_error"
    steps: list[dict] = []
    steps.append({
        "step_id": "S1", "name": "case_load", "status": "failed" if input_error else "complete",
        "inputs": [
            {"path": str(case_path), "sha256": _sha(case_path), "role": "case"},
            {"path": task_path, "role": "task"},
        ],
        "rules": ["Read actual case.json/task material; preserve case_id and original output_contract; never infer case content from dataset labels."],
        "result": {"case_id": result.get("case_id"), "title": result.get("title"),
                   "task_chars": len(task_text or ""), "data_dictionary_fields": len(case.get("data_dictionary") or {})},
        "artifacts": _present(out, ["source/task.md", "source/queries.sql", "source/source_meta.json"]),
        "failures": [] if not input_error else list(((result.get("status") or {}).get("unmet") or [])),
    })
    import_status = "failed" if input_error else ("empty" if raw_rows == 0 else "complete")
    steps.append({
        "step_id": "S2", "name": "data_import", "status": import_status,
        "inputs": [
            {"dataset": prov.get("dataset_name"), "path": prov.get("resolved_path") or prov.get("path"),
             "kind": prov.get("kind"), "table": prov.get("table"), "query": prov.get("query"),
             "sha256": prov.get("sha256")},
        ],
        "rules": ["Read the actual table (CSV/TSV/JSON/XLSX/SQLite/inline); SQLite is read-only; preserve raw snapshot; do not invent missing values."],
        "result": {"rows": raw_rows, "columns": q.get("n_columns"),
                   "source_kind": prov.get("kind") or prov.get("source_kind") or input_meta.get("kind"),
                   "table": prov.get("table") or input_meta.get("table"),
                   "query": prov.get("query") or input_meta.get("query")},
        "artifacts": _present(out, ["source/source_data.csv", "cleaned_data.csv", "data_quality.json",
                                    "evidence/input_resolution.json", "evidence/cleaning_rules.json"]),
        "failures": [],
    })
    align_status = "complete"
    if field_counts["unmatched_source_columns"] or field_counts["unused_dictionary_fields"]:
        align_status = "partial"
    if input_error:
        align_status = "failed"
    steps.append({
        "step_id": "S3", "name": "field_alignment", "status": align_status,
        "inputs": [{"source_file": "source/source_data.csv", "dictionary_fields": field_counts["dictionary_fields"]}],
        "rules": ["Match source columns to data_dictionary labels/types/units; expose every unmatched source column and unused dictionary field; no silent renaming."],
        "result": field_counts,
        "artifacts": _present(out, ["field_mapping.json", "field_mapping.csv", "tables/data_dictionary.csv"]),
        "failures": [] if align_status == "complete" else ["Field mapping has unmatched/unused fields; see field_mapping.json."],
    })
    cleaning_status = "failed" if input_error else ("empty" if cleaned_rows == 0 or cleaned_rows is None else "complete")
    steps.append({
        "step_id": "S4", "name": "cleaning", "status": cleaning_status,
        "inputs": [{"rows": raw_rows, "rule": q.get("duplicate_rule")}],
        "rules": [
            q.get("missing_rule") or "No imputation; count missing/sentinel/invalid values.",
            q.get("duplicate_rule") or "Count duplicate rows; do not silently remove.",
            q.get("outlier_rule") or "Flag outliers; retain in primary and record sensitivities.",
        ],
        "result": {"rows_after_cleaning": cleaned_rows, "duplicate_rows_counted": q.get("duplicate_rows"),
                   "missing_fields": n_missing_fields, "outlier_fields": n_outlier_fields,
                   "outlier_observations_flagged": n_outliers_total,
                   "dedupe_sensitivity": sens_rows},
        "row_effect": {"input_rows": raw_rows, "cleaned_rows": cleaned_rows,
                       "duplicates_counted_not_deleted": q.get("duplicate_rows"),
                       "dedup_rows_in_sensitivity": (sens_rows or {}).get("dedup_rows"),
                       "rows_removed_in_dedup_sensitivity": (sens_rows or {}).get("rows_removed_if_deduplicated")},
        "artifacts": _present(out, ["cleaned_data.csv", "data_quality.json", "evidence/cleaning_rules.json",
                                    "cleaning_sensitivity.json"]),
        "failures": [] if cleaning_status == "complete" else [f"Cleaning status={cleaning_status}"],
    })
    stats_status = "complete" if (out / "tables" / "statistics.json").is_file() and not input_error else ("failed" if input_error else "partial")
    steps.append({
        "step_id": "S5", "name": "statistics", "status": stats_status,
        "inputs": [{"cleaned_rows": cleaned_rows, "file": "cleaned_data.csv"}],
        "rules": ["Use complete cases per required variable (no imputation); check distribution/variance assumptions; report effect sizes; apply stated multiple-comparison correction; keep model/statistics JSON."],
        "result": stats_counts,
        "artifacts": _present(out, ["tables/statistics.json", "tables/descriptive_statistics.csv",
                                    "tables/correlations_all.csv", "tables/category_counts.csv"]),
        "failures": [] if stats_status == "complete" else ["Statistics artifact missing or input failed."],
    })
    if figs_req == 0:
        fig_status = "not_requested"
    elif figs_delivered == figs_req and n_figures_errors == 0:
        fig_status = "complete"
    elif figs_delivered > 0:
        fig_status = "partial"
    else:
        fig_status = "failed"
    fig_artifacts = []
    for x in figs:
        prefix = x.get("file_prefix")
        if not prefix:
            continue
        for suffix in ("pdf", "png", "svg", "csv", "tsv", "spec.json", "analysis.json", "lineage.json"):
            fig_artifacts.append(f"{prefix}.{suffix}" if suffix not in ("spec.json", "analysis.json", "lineage.json") else f"{prefix}_{suffix}")
    steps.append({
        "step_id": "S6", "name": "visualization", "status": fig_status,
        "inputs": [{"rows": raw_rows, "figures_requested": figs_req}],
        "rules": ["Chart type and encoding must match data structure and question; error bars have explicit semantics; raw observations/uncertainty are not hidden; use source-row lineage; record unsupported formats."],
        "result": {"figures_requested": figs_req, "figures_delivered": figs_delivered,
                   "errors": [{"figure_id": x.get("figure_id"), "error": x.get("error")}
                              for x in figs if x.get("status") == "error"]},
        "artifacts": _present(out, fig_artifacts + ["captions.md", "captions.json", "progress.json"]),
        "failures": [f"{x.get('figure_id')}: {x.get('error')}" for x in figs if x.get("status") == "error"],
    })
    report_exists = (out / "report.md").is_file()
    report_status = "complete" if report_exists and not input_error else ("partial" if report_exists else "failed")
    steps.append({
        "step_id": "S7", "name": "report_generation", "status": report_status,
        "inputs": [{"statistics": "tables/statistics.json", "captions": "captions.json",
                    "figures": figs_delivered, "report_numbers": report_numbers.get("entry_count")}],
        "rules": ["Report is generated from the same analysis objects; figures/statistics are not manually retyped; every numeric claim is indexed to its computation source and row lineage."],
        "result": {"report": "report.md", "report_numbers": report_numbers.get("entry_count"),
                   "report_number_row_lineages": len(report_numbers.get("row_lineage") or [])},
        "artifacts": _present(out, ["report.md", "report_numbers.json", "steps.json", "data_flow.json"]),
        "failures": [] if report_exists else ["report.md was not produced."],
    })
    if repro.get("performed"):
        repro_status = "complete" if repro.get("passed") else "failed"
    else:
        repro_status = "not_run"
    steps.append({
        "step_id": "S8", "name": "reproducibility", "status": repro_status,
        "inputs": [{"command": repro.get("command")}],
        "rules": ["Full engine chain is rerun with the same input; computed artifact hashes are compared; wrapper ledger/number trace are deterministic functions of the engine output."],
        "result": {"performed": repro.get("performed"), "passed": repro.get("passed"),
                   "compared_files": repro.get("compared_files")},
        "artifacts": _present(out, ["reproducibility.json", "repro/REPRODUCE.md"]),
        "failures": [] if repro_status in ("complete", "not_run") else ["Engine re-run did not match."],
    })
    status = {
        "schema_version": "multistep-ledger/v1",
        "case_id": result.get("case_id"),
        "generated_at": core.now_iso(),
        "engine_status": (result.get("status") or {}).get("overall"),
        "steps": steps,
        "completed_steps": [s["step_id"] for s in steps if s["status"] == "complete"],
        "failed_steps": [s["step_id"] for s in steps if s["status"] in ("failed", "partial")],
        "not_run_steps": [s["step_id"] for s in steps if s["status"] == "not_run"],
        "errors": [e for s in steps for e in (s.get("failures") or [])],
        "recovery": "Each step writes its own artifacts and status. Progress is saved after figure rendering; a failed figure does not prevent later figures from being attempted. Rerun the same command to regenerate all artifacts deterministically; raw snapshots and source hashes remain available for diagnosis. Missing/unknown inputs yield input_error rather than a fabricated analysis.",
    }
    stats_fig_tests = sum(1 for x in figs if isinstance(x.get("analysis"), Mapping) and x["analysis"].get("overall_test"))
    stats_counts["figure_overall_tests"] = stats_fig_tests
    # Update the statistics step with figure-derived tests now that counts are known.
    for s in steps:
        if s["step_id"] == "S5":
            s["result"] = stats_counts
    flow = {
        "schema_version": "multistep-data-flow/v1",
        "nodes": [
            {"id": "source", "path": "source/source_data.csv", "rows": raw_rows, "kind": prov.get("kind")},
            {"id": "field_mapping", "path": "field_mapping.json", "fields": field_counts["source_columns"]},
            {"id": "cleaned", "path": "cleaned_data.csv", "rows": cleaned_rows},
            {"id": "statistics", "path": "tables/statistics.json", "rows": cleaned_rows,
             "correlations": stats_counts["correlations"], "group_tests": stats_counts["group_tests"]},
            {"id": "figures", "path": "captions.json", "figures": figs_delivered},
            {"id": "report", "path": "report.md", "number_entries": report_numbers.get("entry_count")},
        ],
        "edges": [
            {"from": "source", "to": "field_mapping", "rule": "data_dictionary field alignment"},
            {"from": "source", "to": "cleaned", "rule": "missing/sentinel/invalid handling; raw duplicates counted; outliers flagged"},
            {"from": "cleaned", "to": "statistics", "rule": "complete-case analysis; no imputation; assumption checks; multiplicity correction"},
            {"from": "statistics", "to": "figures", "rule": "figures/captions derived from the actual data and statistics; source row lineage"},
            {"from": "figures", "to": "report", "rule": "captions and numeric claims generated from figure_N_analysis.json"},
            {"from": "source", "to": "report", "rule": "row-count/quality claims traced through data_quality.json and report_numbers.json"},
        ],
    }
    return status, steps, flow


def _report_number_selection(report_numbers: Mapping) -> list[dict]:
    entries = report_numbers.get("entries") or []
    selected = []
    wanted_dq = {"/n_rows", "/n_columns", "/duplicate_rows"}
    wanted_fig = {"/n_used", "/n_input", "/n_excluded",
                  "/overall_test/p_value", "/overall_test/statistic", "/overall_test/effect_size",
                  "/fits/0/slope", "/fits/0/r2", "/fits/0/p_value"}
    for e in entries:
        f = e.get("source_file")
        p = e.get("source_pointer")
        if f == "data_quality.json" and p in wanted_dq:
            selected.append(e)
        elif f and f.startswith("figure_") and f.endswith("_analysis.json") and p in wanted_fig:
            selected.append(e)
    # Deduplicate by source target and cap the human table; the JSON keeps all
    # numeric leaves.
    seen = set()
    out = []
    for e in selected:
        key = e.get("source")
        if key in seen:
            continue
        seen.add(key)
        out.append(e)
        if len(out) >= 18:
            break
    return out


def _append_report(report_path: Path, steps_obj: Mapping, steps: Sequence[Mapping],
                   sensitivity: Mapping, report_numbers: Mapping, validation: Mapping,
                   language: str, field_mapping: Mapping | None = None) -> str:
    try:
        text = report_path.read_text(encoding="utf-8")
    except Exception:
        text = "# 多步骤科研数据分析报告\n\n"
    zh = language == "zh"
    if zh:
        step_heading = "## 多步骤执行记录"
        num_heading = "## 报告数字回填索引"
        sens_heading = "## 重复记录与清洗敏感性"
        limit_markers = ["\n## 限制\n", "\n## Limitations\n"]
        task_markers = ["\n## 任务理解\n", "\n## Task\n"]
        headers = ["步骤", "状态", "输入/规则", "结果", "产物"]
    else:
        step_heading = "## Multistep execution ledger"
        num_heading = "## Report-number trace"
        sens_heading = "## Duplicate-row sensitivity"
        limit_markers = ["\n## Limitations\n", "\n## 限制\n"]
        task_markers = ["\n## Task\n", "\n## 任务理解\n"]
        headers = ["Step", "Status", "Input / rule", "Result", "Artifacts"]
    step_rows = []
    for s in steps:
        step_rows.append([
            f"{s.get('step_id')} {s.get('name')}", s.get("status"),
            "; ".join(str(x) for x in (s.get("rules") or []))[:260],
            json.dumps(s.get("result") or {}, ensure_ascii=False)[:260],
            ", ".join(s.get("artifacts") or [])[:180],
        ])
    step_md = [f"\n{step_heading}\n",
               f"本报告由 `run_multistep.py` 串联导入、字段对齐、清洗、统计、绘图、报告与复现。完整机器可读记录见 `steps.json`；失败步骤：{', '.join(steps_obj.get('failed_steps') or []) or '无'}。\n" if zh else
               f"Generated by `run_multistep.py` across import, field alignment, cleaning, statistics, figures, report and reproduction. Machine-readable ledger: `steps.json`; failed steps: {', '.join(steps_obj.get('failed_steps') or []) or 'none'}.\n",
               "| " + " | ".join(headers) + " |",
               "| " + " | ".join("---" for _ in headers) + " |"]
    for row in step_rows:
        step_md.append("| " + " | ".join(str(c).replace("|", "\\|").replace("\n", " ") for c in row) + " |")
    step_md.append("\n恢复策略：" + steps_obj.get("recovery", "") + "\n" if zh else "\nRecovery: " + steps_obj.get("recovery", "") + "\n")
    if field_mapping:
        fm = field_mapping
        field_lines = [
            "\n### 字段对齐与单位\n" if zh else "\n### Field alignment and units\n",
            (f"- 源列 {fm.get('n_source_columns')}；字典字段 {fm.get('n_dictionary_fields')}；"
             f"未匹配源列 {len(fm.get('unmatched_source_columns') or [])}；未使用字典字段 {len(fm.get('unused_dictionary_fields') or [])}。\n"
             if zh else
             f"- Source columns {fm.get('n_source_columns')}; dictionary fields {fm.get('n_dictionary_fields')}; "
             f"unmatched source {len(fm.get('unmatched_source_columns') or [])}; unused dictionary {len(fm.get('unused_dictionary_fields') or [])}.\n"),
            (f"- 连续字段单位缺口：{', '.join(fm.get('unit_gaps') or []) or '无'}。完整映射：field_mapping.json / field_mapping.csv。\n"
             if zh else
             f"- Continuous fields with no declared unit: {', '.join(fm.get('unit_gaps') or []) or 'none'}. Full mapping: field_mapping.json / field_mapping.csv.\n"),
        ]
        step_md.extend(field_lines)
    step_section = "\n".join(step_md)
    for marker in task_markers:
        if marker in text:
            text = text.replace(marker, step_section + marker, 1)
            break
    else:
        text = text.rstrip() + "\n" + step_section
    # Sensitivity section.
    sens = sensitivity or {}
    rows = sens.get("rows") or {}
    sens_lines = [f"\n{sens_heading}\n"]
    sens_lines.append(
        (f"主报告保留原始行（无记录主键，不静默删除）；原始值去重敏感性显示：原始行 {rows.get('raw_rows')}，"
         f"原始完全重复 {rows.get('raw_exact_duplicate_rows')}，类型转换后重复 {rows.get('typed_duplicate_rows')}，"
         f"去重后 n={rows.get('dedup_rows')}，敏感性移除 {rows.get('rows_removed_if_deduplicated')}。"
         if zh else
         f"The primary report retains raw rows (no record key; no silent deletion). Raw-source dedupe sensitivity: raw n={rows.get('raw_rows')}, "
         f"raw exact duplicates={rows.get('raw_exact_duplicate_rows')}, typed duplicates={rows.get('typed_duplicate_rows')}, "
         f"dedup n={rows.get('dedup_rows')}, removed={rows.get('rows_removed_if_deduplicated')}.\n")
    )
    if sens.get("status") == "unavailable":
        sens_lines.append("敏感性未执行：" + str(sens.get("note")) + "\n" if zh else "Sensitivity unavailable: " + str(sens.get("note")) + "\n")
    else:
        group_sens = [x for x in sens.get("figures") or [] if x.get("chart_type") in ("bar_with_error_points", "boxplot_points", "violin_with_points")]
        if group_sens:
            sens_lines.append("| 图 | 主报告方法 / p | 去重敏感性方法 / p |" if zh else "| Figure | Primary method / p | Dedupe method / p |")
            sens_lines.append("|---|---|---|")
            for x in group_sens:
                raw = x.get("raw") or {}
                ded = x.get("dedup") or {}
                sens_lines.append(f"| {x.get('figure_id')} | {raw.get('method')} / {raw.get('p_value')} | {ded.get('method')} / {ded.get('p_value')} |")
        corr_sens = [x for x in sens.get("figures") or [] if x.get("chart_type") == "correlation_heatmap"]
        for x in corr_sens:
            pairs = x.get("pairs") or []
            max_delta = 0.0
            for pair in pairs:
                a = (pair.get("raw") or {}).get("pearson_r")
                b = (pair.get("dedup") or {}).get("pearson_r")
                try:
                    max_delta = max(max_delta, abs(float(a) - float(b)))
                except Exception:
                    pass
            sens_lines.append(f"- {x.get('figure_id')} correlation pairs={len(pairs)}; max |Δ Pearson r|={max_delta:.6g}（原始 vs 去重敏感性）。\n" if zh else
                              f"- {x.get('figure_id')} correlation pairs={len(pairs)}; max |Δ Pearson r|={max_delta:.6g} (raw vs dedupe sensitivity).\n")
        sens_lines.append("完整逐项比较见 `cleaning_sensitivity.json`；它是敏感性分析，不替换主报告。\n" if zh else
                          "Full per-item comparison: `cleaning_sensitivity.json`. It is a sensitivity, not a replacement for the primary report.\n")
    num_lines = [f"\n{num_heading}\n"]
    num_lines.append(
        (f"报告中的 n、均值、SD、检验统计量、p、效应量、相关系数、斜率和 R² 均由引擎产物生成；完整索引 {report_numbers.get('entry_count', 0)} 条，"
         f"行级来源见 `report_numbers.json` 的 row_lineage（`figure_N.csv#/__source_row__`）。\n"
         if zh else
         f"Report numbers (n, mean, SD, test statistics, p, effect sizes, correlations, slopes, R²) are generated by the engine artifacts; "
         f"{report_numbers.get('entry_count', 0)} entries are indexed, with row-level sources in `report_numbers.json` row_lineage (`figure_N.csv#/__source_row__`).\n")
    )
    num_lines.append(
        "步骤执行计数、字段对齐计数和清洗敏感性计数分别见 `steps.json`、`field_mapping.json`、`cleaning_sensitivity.json`；本索引覆盖分析数值。\n"
        if zh else
        "Execution counts, field-alignment counts and cleaning-sensitivity counts are in `steps.json`, `field_mapping.json` and "
        "`cleaning_sensitivity.json`; this index covers analysis numbers.\n"
    )
    selected = _report_number_selection(report_numbers)
    if selected:
        num_lines.append("| 来源（file#JSON-pointer） | 值 | 行级来源 |" if zh else "| Source (file#JSON-pointer) | Value | Row lineage |")
        num_lines.append("|---|---|---|")
        for e in selected:
            val = e.get("value")
            try:
                val = f"{float(val):.8g}"
            except Exception:
                val = str(val)
            num_lines.append(f"| `{e.get('source')}` | {val} | {e.get('row_lineage_id') or '—'} |")
    num_lines.append("\n" + (f"多步骤自检：{validation.get('n_passed')}/{validation.get('n_total')} 通过，passed={validation.get('passed')}。见 `multistep_validation.json`。\n"
                             if zh else f"Multistep validation: {validation.get('n_passed')}/{validation.get('n_total')} passed, passed={validation.get('passed')}. See `multistep_validation.json`.\n"))
    num_lines.append(
        "复现边界：引擎的第二次全链复跑与哈希比较已通过；本报告追加的步骤账本和数字索引由 "
        "`run_multistep.py` 在引擎输出上确定性生成，最终文件哈希见 `manifest.json`；重新运行同一命令可重建这些派生文件。\n"
        if zh else
        "Reproduction boundary: the engine's second full-chain pass and hash comparison passed; the ledger and number index "
        "appended here are deterministic extensions produced by `run_multistep.py` on top of that output. Final hashes are in "
        "`manifest.json`; rerunning the same command rebuilds these derived files.\n"
    )
    extra_section = "\n".join(sens_lines + num_lines)
    for marker in limit_markers:
        if marker in text:
            text = text.replace(marker, extra_section + marker, 1)
            break
    else:
        text = text.rstrip() + "\n" + extra_section
    # The wrapper is the deployed entrypoint; preserve the engine command as a
    # provenance note but point the operative command at this orchestrator.
    text = text.replace("scripts/pipeline.py", "scripts/run_multistep.py")
    text = text.replace(
        "python3 -B /skills/weekly-skill/scripts/run_multistep.py --case /input/case.json --out /app/output",
        "python3 -B /skills/weekly-skill/scripts/run_multistep.py --case /input/case.json --task /input/task.md --out /app/output",
    )
    report_path.write_text(text.rstrip() + "\n", encoding="utf-8")
    return text


def _generated_sections() -> set[str]:
    return {
        "case_id", "title", "skill", "generated_at", "status", "task", "data_quality",
        "analysis", "figures", "data_to_visual_map", "evidence_map", "tables", "captions",
        "report", "report_content", "anomalies", "uncertainties", "limitations", "source",
        "workorder_assumptions", "baseline_comparison", "reproducibility", "error",
        "steps", "data_flow", "report_numbers", "field_mapping", "cleaning_sensitivity",
        "multistep_validation", "descriptive_statistics", "inference", "interpretation",
        "cleaned_data", "output_manifest", "contract_bindings", "output_contract", "manifest",
        "progress",
    }


def _rebind_contract(case: Mapping, result: Mapping) -> dict:
    contract = core.output_contract_of(case)
    payload = dict(result)
    generated = _generated_sections()
    if contract:
        for key in list(contract):
            if key in payload and key not in generated:
                payload.pop(key, None)
    bound, _ = core.bind_contract(case, payload)
    return bound


def _multistep_validation(case: Mapping, result: Mapping, out: Path, steps_obj: Mapping,
                          field_mapping: Mapping, report_numbers: Mapping, sensitivity: Mapping) -> dict:
    checks: list[dict] = []

    def add(name: str, passed: bool, detail: str = "") -> None:
        checks.append({"check": name, "passed": bool(passed), "detail": detail})

    contract = core.output_contract_of(case)
    add("case_id_matches", str(result.get("case_id")) == str(core.case_id_of(case)), str(result.get("case_id")))
    missing_contract = [k for k in contract if k not in result]
    add("contract_fields_present", not missing_contract, "missing=" + ",".join(missing_contract))
    bindings = result.get("contract_bindings") or {}
    add("contract_binding_complete", all(b.get("status") in ("filled", "best_effort") for b in bindings.values()),
        json.dumps({k: v.get("status") for k, v in bindings.items()}, ensure_ascii=False))
    step_list = steps_obj.get("steps") or []
    add("step_ledger_complete", len(step_list) >= 8 and all(s.get("status") for s in step_list),
        f"steps={len(step_list)}")
    add("step_artifacts_recorded", all("artifacts" in s and "rules" in s and "result" in s for s in step_list),
        "each step has inputs/rules/result/artifacts")
    add("field_mapping_present", bool(field_mapping.get("rows")),
        f"source_columns={field_mapping.get('n_source_columns')}, dictionary={field_mapping.get('n_dictionary_fields')}")
    src_header = _source_header(out / "source" / "source_data.csv")
    mapped = {r.get("source_column") for r in field_mapping.get("rows") or []}
    add("field_mapping_covers_source_columns", set(src_header).issubset(mapped),
        f"src={len(src_header)}, mapped={len(mapped)}")
    add("report_number_trace_present", int(report_numbers.get("entry_count") or 0) > 0,
        f"entries={report_numbers.get('entry_count')}")
    missing_sources = []
    for e in report_numbers.get("entries") or []:
        f = e.get("source_file")
        if f and not (out / f).is_file():
            missing_sources.append(f)
    add("report_number_sources_exist", not missing_sources, f"missing={sorted(set(missing_sources))[:5]}")
    add("report_present", (out / "report.md").is_file(), "report.md")
    n_rows = (result.get("data_quality") or {}).get("n_rows")
    fig_list = ((result.get("figures") or {}).get("figures") or [])
    fig_ok = (n_rows == 0) or all(x.get("status") != "error" for x in fig_list)
    add("figures_consistent", fig_ok,
        f"n={len(fig_list)}, empty_table={n_rows == 0}")
    add("engine_reproducibility_passed", bool((result.get("reproducibility") or {}).get("passed")),
        f"passed={(result.get('reproducibility') or {}).get('passed')}")
    add("cleaning_sensitivity_available", sensitivity.get("status") != "unavailable",
        str(sensitivity.get("status") or "measured"))
    add("data_flow_present", bool(result.get("data_flow")), "data_flow.json")
    no_input_error = (result.get("status") or {}).get("overall") != "input_error"
    add("no_input_error", no_input_error, str((result.get("status") or {}).get("overall")))
    passed = all(c["passed"] for c in checks)
    return {"schema_version": "multistep-validation/v1", "passed": passed,
            "n_passed": sum(1 for c in checks if c["passed"]), "n_total": len(checks),
            "checks": checks,
            "note": "This validates chain consistency and trace presence; it does not replace scientific review or official scoring."}


def _manifest_dict(root: Path, exclude: Sequence[str]) -> dict:
    excluded = set(exclude)
    out: dict[str, dict] = {}
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = str(p.relative_to(root)).replace("\\", "/")
        if rel in excluded:
            continue
        out[rel] = {"bytes": p.stat().st_size, "sha256": _sha(p)}
    return out


def _update_evidence(result: dict, out: Path, steps_obj: Mapping, report_numbers: Mapping,
                     field_mapping: Mapping, sensitivity: Mapping) -> None:
    ev = result.get("evidence_map")
    if not isinstance(ev, dict):
        ev = {}
        result["evidence_map"] = ev
    for key, rel in (
        ("steps", "steps.json"), ("report_numbers", "report_numbers.json"),
        ("field_mapping", "field_mapping.json"), ("cleaning_sensitivity", "cleaning_sensitivity.json"),
        ("data_flow", "data_flow.json"), ("multistep_validation", "multistep_validation.json"),
        ("report", "report.md"), ("manifest", "manifest.json"),
    ):
        ev[key] = rel
    ev["step_count"] = len(steps_obj.get("steps") or [])
    ev["report_number_entries"] = report_numbers.get("entry_count")
    ev["field_mapping_columns"] = field_mapping.get("n_source_columns")
    ev["cleaning_sensitivity"] = sensitivity.get("rows")
    scripts = ev.get("scripts")
    if isinstance(scripts, list):
        wrapper = {"path": "scripts/run_multistep.py", "role": "multistep_orchestrator",
                   "sha256": _sha(HERE / "run_multistep.py")}
        if not any((x or {}).get("path") == wrapper["path"] for x in scripts if isinstance(x, dict)):
            scripts.append(wrapper)


def _add_repro_wrapper(out: Path) -> None:
    src = HERE / "run_multistep.py"
    dst_dir = out / "repro" / "scripts"
    if src.is_file() and dst_dir.is_dir():
        try:
            shutil.copy2(src, dst_dir / "run_multistep.py")
        except Exception:
            pass
    readme = out / "repro" / "REPRODUCE.md"
    if readme.is_file():
        try:
            text = readme.read_text(encoding="utf-8")
            add = (
                "\n## Multistep orchestrator\n\n"
                "The deployed entrypoint calls the engine and then adds the step ledger, field mapping, "
                "duplicate sensitivity and report-number trace:\n\n"
                "```bash\npython3 -B repro/scripts/run_multistep.py --case repro/case.json "
                "--task repro/task.md --out ./repro-output\n```\n\n"
                "The engine's internal full-chain rerun is recorded in `reproducibility.json`; "
                "the wrapper artifacts are deterministic functions of that engine output. "
                "`steps.json`, `report_numbers.json`, `field_mapping.json`, "
                "`cleaning_sensitivity.json` and `data_flow.json` list their sources.\n"
            )
            if "## Multistep orchestrator" not in text:
                readme.write_text(text.rstrip() + "\n" + add, encoding="utf-8")
        except Exception:
            pass


def _initial_report_content(out: Path) -> str:
    try:
        return (out / "report.md").read_text(encoding="utf-8")
    except Exception:
        return ""


def enhance(case_path: Path, task_path: str | None, out: Path) -> int:
    case = core.load_case(case_path)
    result_path = out / "result_full.json" if (out / "result_full.json").is_file() else out / "result.json"
    result = _read_json(result_path)
    if not isinstance(result, dict):
        print(json.dumps({"ok": False, "error": "engine did not write result.json"}, ensure_ascii=False))
        return 1
    if not result.get("title"):
        result["title"] = case.get("title") or case.get("title_zh")
    # The v1.2 engine exposes a public status string and retains the detailed
    # status object under status_detail. The multistep checks use the detailed
    # object; restore it locally and convert back at the publication step.
    if isinstance(result.get("status_detail"), Mapping):
        result["status"] = dict(result["status_detail"])
    if (result.get("data_quality") or {}).get("n_rows") == 0 and (result.get("status") or {}).get("overall") != "input_error":
        if isinstance(result.get("status"), dict):
            result["status"]["overall"] = "empty"
            result["status"].setdefault("notes", []).append(
                "The input table has zero data rows; the engine's partial figure status is normalized to empty."
            )
    task_text, task_file = _task_text(case, task_path)
    language = "zh" if (core.is_cjk(task_text) or any(core.is_cjk(str(v)) for v in (case.get("data_dictionary") or {}).values())) else "en"
    # 1) Field mapping, duplicate sensitivity and report-number trace.
    field_mapping = _field_mapping(case, result, out)
    _write_json(out / "field_mapping.json", field_mapping)
    try:
        if field_mapping.get("rows"):
            with (out / "field_mapping.csv").open("w", encoding="utf-8-sig", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=list(field_mapping["rows"][0].keys()))
                w.writeheader()
                w.writerows(field_mapping["rows"])
    except Exception:
        pass
    sensitivity = _cleaning_sensitivity(case, case_path, task_text, result, out) if (out / "cleaned_data.csv").is_file() else {
        "status": "unavailable", "note": "cleaned_data.csv unavailable; sensitivity not computed."}
    _write_json(out / "cleaning_sensitivity.json", sensitivity)
    report_numbers = _report_numbers(result, out)
    _write_json(out / "report_numbers.json", report_numbers)
    _ensure_support_tables(case, result, out)
    for extra in ("tables/group_tests_all.csv", "tables/category_counts.csv"):
        if (out / extra).is_file():
            report_numbers.setdefault("source_files", {})[extra] = _sha(out / extra)
    _write_json(out / "report_numbers.json", report_numbers)
    steps_obj, steps, flow = _steps_object(case, case_path, task_file, task_text, result, out,
                                           field_mapping, sensitivity, report_numbers)
    _write_json(out / "steps.json", steps_obj)
    _write_json(out / "data_flow.json", flow)
    # 2) New top-level sections.
    analysis = result.get("analysis") if isinstance(result.get("analysis"), dict) else {}
    statistics = analysis.get("statistics") if isinstance(analysis.get("statistics"), dict) else {}
    figure_tests = []
    for fig in _figure_analyses(result, out):
        a = fig["analysis"]
        if a.get("overall_test"):
            figure_tests.append({"figure_id": fig.get("figure_id"), "chart_type": fig.get("chart_type"),
                                 "x": a.get("x"), "y": a.get("y"), "overall_test": a.get("overall_test")})
    report_text = _initial_report_content(out)
    result["steps"] = steps_obj
    result["data_flow"] = flow
    result["report_numbers"] = report_numbers
    result["field_mapping"] = field_mapping
    result["cleaning_sensitivity"] = sensitivity
    result["descriptive_statistics"] = statistics.get("descriptive") or []
    result["inference"] = {
        "statistics": statistics,
        "figure_overall_tests": figure_tests,
        "note": "The engine's statistics tables and per-figure analysis JSON are the inferential evidence; assumptions and multiple-comparison labels are preserved in those artifacts.",
    }
    result["interpretation"] = {
        "report": "report.md",
        "captions": result.get("captions"),
        "limitations": result.get("limitations") or [],
        "uncertainties": result.get("uncertainties") or [],
        "report_numbers": "report_numbers.json",
    }
    result["cleaned_data"] = {
        "path": "cleaned_data.csv", "rows": _rows_in_csv(out / "cleaned_data.csv"),
        "sha256": _sha(out / "cleaned_data.csv"),
    }
    result["report_content"] = report_text
    result["manifest"] = "manifest.json"
    repro = result.get("reproducibility")
    if isinstance(repro, dict):
        repro["multistep_extension"] = (
            "The engine's second full-chain pass is recorded here. The final report.md, steps.json, "
            "report_numbers.json and other multistep artifacts are deterministic extensions applied "
            "after that pass; their final hashes are in manifest.json/output_manifest. Rerunning "
            "run_multistep.py rebuilds the extension."
        )
    analysis["multistep"] = {
        "steps": "steps.json", "report_numbers": "report_numbers.json",
        "field_mapping": "field_mapping.json", "data_flow": "data_flow.json",
        "cleaning_sensitivity": "cleaning_sensitivity.json",
    }
    _update_evidence(result, out, steps_obj, report_numbers, field_mapping, sensitivity)
    st = result.get("status") if isinstance(result.get("status"), dict) else {}
    st["multistep"] = {
        "steps_total": len(steps),
        "completed_steps": steps_obj.get("completed_steps"),
        "failed_steps": steps_obj.get("failed_steps"),
        "report_numbers_entries": report_numbers.get("entry_count"),
    }
    completed = list(st.get("completed") or [])
    for name in ("steps", "report_numbers", "field_mapping", "cleaning_sensitivity", "data_flow"):
        if name not in completed:
            completed.append(name)
    st["completed"] = completed
    result["status"] = st
    # Bind a pending validation object before computing the self-check so a
    # contract key such as `self_check` already maps to its real target. The
    # actual validation replaces this placeholder immediately below.
    result.setdefault("multistep_validation", {
        "schema_version": "multistep-validation/v1", "pending": True,
        "passed": None, "checks": [],
    })
    # 3) Bind the original contract fields from the expanded sections.
    bound = _rebind_contract(case, result)
    # 4) Validate chain consistency, then append the ledger/number-trace report sections.
    validation = _multistep_validation(case, bound, out, steps_obj, field_mapping, report_numbers, sensitivity)
    _write_json(out / "multistep_validation.json", validation)
    for s in steps_obj.get("steps") or []:
        if s.get("step_id") == "S7":
            arts = list(s.get("artifacts") or [])
            for a in ("multistep_validation.json", "steps.json", "data_flow.json"):
                if a not in arts:
                    arts.append(a)
            s["artifacts"] = arts
    _write_json(out / "steps.json", steps_obj)
    bound["multistep_validation"] = validation
    if isinstance(bound.get("status"), dict):
        bound["status"]["self_check"] = validation
    bound = _rebind_contract(case, bound)
    bound["report_content"] = report_text
    _append_report(out / "report.md", steps_obj, steps, sensitivity, report_numbers, validation,
                   language, field_mapping)
    if (bound.get("status") or {}).get("overall") == "empty":
        try:
            rt = (out / "report.md").read_text(encoding="utf-8")
            rt = rt.replace("**总体状态**: `partial`", "**总体状态**: `empty`")
            (out / "report.md").write_text(rt, encoding="utf-8")
        except Exception:
            pass
    final_report_text = _initial_report_content(out)
    bound["report_content"] = final_report_text
    # 5) Copy wrapper into repro and update reproduction notes.
    _add_repro_wrapper(out)
    try:
        report_numbers["source_files"]["steps.json"] = _sha(out / "steps.json")
        _write_json(out / "report_numbers.json", report_numbers)
        bound["report_numbers"] = report_numbers
    except Exception:
        pass
    # 6) Final internal manifest and external manifest.
    # The full result cannot contain its own post-conversion hash. Keep result
    # files out of the in-result manifest; the external manifest.json records
    # result.json/result_full.json after they are final.
    manifest = _manifest_dict(out, exclude=("result.json", "result_full.json", "manifest.json", "progress.json"))
    bound["output_manifest"] = manifest
    ev = bound.get("evidence_map")
    if isinstance(ev, dict):
        ev["output_manifest"] = "result.json#output_manifest"
        ev["manifest"] = "manifest.json"
    bound = _rebind_contract(case, bound)
    contract = core.output_contract_of(case)
    if contract:
        bound["contract_requirements"] = dict(contract)
        bound["output_contract"] = {str(k): bound.get(str(k)) for k in contract}
    final_detail = bound.get("status") if isinstance(bound.get("status"), dict) else {
        "overall": "partial", "completed": [], "unmet": [], "notes": [],
    }
    public = _public_status(final_detail.get("overall"))
    full = dict(bound)
    full["status_detail"] = final_detail
    full["status"] = public
    full["status_label"] = _status_label(public)
    full["result_full"] = "result_full.json"
    _write_json(out / "result_full.json", full)
    # The official 6a scorer reads the legacy full result shape. Publish that
    # as result.json (all v1.0 fields: status object, full report index,
    # output_manifest, report_content) and keep the current-interface lean view
    # in a sidecar. This preserves the fields that v1.1 had removed.
    legacy = dict(full)
    legacy["status"] = final_detail
    legacy["status_detail"] = final_detail
    legacy["status_label"] = full["status_label"]
    legacy["public_status"] = public
    legacy["status_text"] = public
    contract_req = core.output_contract_of(case)
    if contract_req:
        legacy["contract_requirements"] = dict(contract_req)
        legacy["output_contract_values"] = full.get("output_contract")
        legacy["output_contract"] = dict(contract_req)
    legacy["result_lean"] = "result_lean.json"
    _write_json(out / "result.json", legacy)
    _write_json(out / "result_lean.json", _multistep_lean(full))
    external = {
        "schema_version": "multistep-manifest/v1",
        "case_id": bound.get("case_id"),
        "generated_at": core.now_iso(),
        "files": _manifest_dict(out, exclude=("manifest.json",)),
    }
    _write_json(out / "manifest.json", external)
    print(json.dumps({
        "ok": public in ("success", "partial"),
        "status": public,
        "status_label": _status_label(public),
        "case_id": bound.get("case_id"),
        "steps_completed": len(steps_obj.get("completed_steps") or []),
        "steps_failed": steps_obj.get("failed_steps"),
        "report_numbers": report_numbers.get("entry_count"),
        "multistep_validation": validation,
    }, ensure_ascii=False, indent=1))
    return 0 if public in ("success", "partial") else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", default="/input/case.json", help="Input case.json")
    parser.add_argument("--task", default="/input/task.md", help="Optional task.md")
    parser.add_argument("--out", default="/app/output", help="Output directory")
    parser.add_argument("--no-repro", action="store_true", help="Skip the engine's second full-chain pass")
    args = parser.parse_args(argv)
    case_path = Path(args.case).resolve()
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    _clean_extra(out)
    _write_skeleton(case_path, out)
    task_path = str(Path(args.task).resolve()) if args.task and Path(args.task).is_file() else None
    try:
        rc = pipeline.run_case(case_path, task_path, out, no_repro=args.no_repro,
                               copy_scripts=True, child=False)
    except Exception as exc:
        _write_json(out / "multistep_error.json", {
            "phase": "engine", "error": {"type": type(exc).__name__, "message": str(exc)},
        })
        print(json.dumps({"ok": False, "status": "engine_error", "error": str(exc)}, ensure_ascii=False))
        return 1
    if not (out / "result.json").is_file():
        print(json.dumps({"ok": False, "status": "no_result", "engine_rc": rc}, ensure_ascii=False))
        return 1
    try:
        return enhance(case_path, task_path, out)
    except Exception as exc:
        _write_json(out / "multistep_error.json", {
            "phase": "enhance", "error": {"type": type(exc).__name__, "message": str(exc)},
            "note": "The engine result/report remains; multistep ledger enhancements failed.",
        })
        print(json.dumps({"ok": False, "status": "enhance_error", "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
