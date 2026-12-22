#!/usr/bin/env python3
"""Assemble /app/output/result.json from the plan, assets and validation report."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from figureseries import FigureSeriesError, load_json, write_json  # noqa: E402


def _contract_fields(case: dict[str, Any]) -> list[str]:
    contract = case.get("output_contract")
    fields: list[str] = []
    if isinstance(contract, dict):
        fields = [str(k) for k in contract.keys()]
        for key in ("required_fields", "fields", "required"):
            value = contract.get(key)
            if isinstance(value, list):
                fields += [str(v.get("name") if isinstance(v, dict) else v) for v in value]
            elif isinstance(value, dict):
                fields += [str(k) for k in value.keys()]
    elif isinstance(contract, list):
        fields = [str(v.get("name") if isinstance(v, dict) else v) for v in contract]
    elif isinstance(contract, str):
        fields = [contract]
    return sorted(set(fields))


def _figures(plan: dict[str, Any]) -> list[dict[str, Any]]:
    figures = plan.get("figures")
    if isinstance(figures, dict):
        figures = list(figures.values())
    return [f for f in (figures or []) if isinstance(f, dict)]


def _node_count(figure: dict[str, Any]) -> int:
    if isinstance(figure.get("panels"), list) and figure["panels"]:
        return sum(len([n for n in (p.get("nodes") or []) if isinstance(n, dict)]) for p in figure["panels"] if isinstance(p, dict))
    return len([n for n in (figure.get("nodes") or []) if isinstance(n, dict)])


def _edge_count(figure: dict[str, Any]) -> int:
    if isinstance(figure.get("panels"), list) and figure["panels"]:
        return sum(len([e for e in (p.get("edges") or []) if isinstance(e, dict)]) for p in figure["panels"] if isinstance(p, dict))
    return len([e for e in (figure.get("edges") or []) if isinstance(e, dict)])


def _output_names(figure: dict[str, Any], fid: str) -> tuple[str, str]:
    svg = figure.get("output_svg") or figure.get("svg") or (figure.get("outputs") or {}).get("svg") or f"figures/{fid}.svg"
    png = figure.get("output_png") or figure.get("png") or (figure.get("outputs") or {}).get("png") or f"figures/{fid}.png"
    return str(svg), str(png)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case", required=True)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    case_path = Path(args.case).resolve()
    plan_path = Path(args.plan).resolve()
    out = Path(args.out).resolve()
    case = load_json(case_path)
    plan = load_json(plan_path)
    if not isinstance(case, dict):
        case = {}
    if not isinstance(plan, dict):
        plan = {}
    case_id = case.get("case_id") or plan.get("case_id")
    validation_path = out / "validation_report.json"
    validation = load_json(validation_path) if validation_path.exists() else {}
    vstatus = validation.get("status") if isinstance(validation, dict) else None
    errors = validation.get("errors") if isinstance(validation, dict) else []
    warnings = validation.get("warnings") if isinstance(validation, dict) else []
    # The pre-result validation necessarily warns that result.json is missing.
    # Do not persist that self-referential warning in the result we are writing.
    effective_warnings = [w for w in warnings if str(w) != "result.json is missing"]
    if errors:
        effective_status = "fail"
    elif effective_warnings:
        effective_status = "warn"
    else:
        effective_status = "pass"
    figures = _figures(plan)
    figure_entries = []
    for figure in figures:
        fid = str(figure.get("id") or "")
        svg, png = _output_names(figure, fid)
        figure_entries.append({
            "id": fid,
            "title": figure.get("title") or "",
            "mode": figure.get("mode") or "unchanged",
            "source_figure": figure.get("source_figure") or "",
            "svg": svg.replace("\\", "/"),
            "png": png.replace("\\", "/"),
            "node_count": _node_count(figure),
            "edge_count": _edge_count(figure),
        })
    asset_map = load_json(out / "asset_map.json") if (out / "asset_map.json").exists() else {}
    raw_assets = asset_map.get("assets") if isinstance(asset_map, dict) else None
    if isinstance(raw_assets, dict):
        asset_ids = sorted(raw_assets.keys())
    elif isinstance(raw_assets, list):
        asset_ids = sorted(str(a.get("id") or a.get("asset_id") or i) for i, a in enumerate(raw_assets) if isinstance(a, dict))
    else:
        asset_ids = []
    status = "complete" if not errors else "partial"
    if effective_status in {"warn", "pass"} and not errors:
        status = "complete"
    preserved = {
        "figure_count": len(figures),
        "node_count": sum(_node_count(f) for f in figures),
        "edge_count": sum(_edge_count(f) for f in figures),
        "figures": [
            {
                "id": str(f.get("id") or ""),
                "node_count": _node_count(f),
                "edge_count": _edge_count(f),
                "required_content": f.get("content_check") or {},
            }
            for f in figures
        ],
        "source_figures": sorted({str(f.get("source_figure")) for f in figures if f.get("source_figure")}),
    }
    result: dict[str, Any] = {
        "case_id": case_id,
        "status": status,
        "figures": figure_entries,
        "unified_figures": figure_entries,
        "style_config": "style_config.json",
        "style_config_path": "style_config.json",
        "asset_map": "asset_map.json",
        "asset_mapping": "asset_map.json",
        "asset_mapping_path": "asset_map.json",
        "series_plan": "series_plan.json",
        "validation_report": "validation_report.json",
        "assets": asset_ids,
        "outputs": {
            "figures": figure_entries,
            "style_config": "style_config.json",
            "asset_map": "asset_map.json",
            "asset_mapping": "asset_map.json",
            "series_plan": "series_plan.json",
            "validation_report": "validation_report.json",
        },
        "files": {
            "style_config": "style_config.json",
            "asset_map": "asset_map.json",
            "asset_mapping": "asset_map.json",
            "series_plan": "series_plan.json",
            "validation_report": "validation_report.json",
            "result": "result.json",
        },
        "content_preservation": preserved,
        "preserved_content": preserved,
        "validation": {
            "status": effective_status,
            "errors": errors,
            "warnings": effective_warnings,
        },
        "limitations": list((validation.get("limitations") if isinstance(validation, dict) else []) or []),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "generated_with": "scientific-figure-series Skill / figure-series style lock",
    }
    audit_path = out / "content_audit_report.json"
    if audit_path.exists():
        try:
            audit = load_json(audit_path)
            result["content_audit"] = {
                "path": "content_audit_report.json",
                "status": audit.get("status") if isinstance(audit, dict) else None,
                "summary": (audit.get("summary") if isinstance(audit, dict) else None),
            }
            result["files"]["content_audit"] = "content_audit_report.json"
            result["outputs"]["content_audit"] = "content_audit_report.json"
        except Exception:
            pass
    # Preserve a result template if the case provides one.
    template = case.get("result_template") if isinstance(case, dict) else None
    if isinstance(template, dict):
        merged = dict(template)
        merged.update({k: v for k, v in result.items() if v is not None})
        result = merged
    # Fill known output-contract fields with the most suitable actual value.
    contract_fields = _contract_fields(case)
    unresolved: list[str] = []
    for field in contract_fields:
        if field in result:
            continue
        lname = field.casefold()
        if "case" in lname:
            result[field] = case_id
        elif "style" in lname:
            result[field] = "style_config.json"
        elif "asset" in lname or "mapping" in lname:
            result[field] = "asset_map.json"
        elif "figure" in lname or "image" in lname:
            result[field] = figure_entries
        elif "audit" in lname:
            result[field] = result.get("content_audit") or "content_audit_report.json"
        elif "content" in lname or "preserv" in lname:
            result[field] = preserved
        elif "valid" in lname:
            result[field] = {"status": effective_status, "errors": errors, "warnings": effective_warnings}
        elif "output" in lname or "file" in lname:
            result[field] = result["outputs"]
        elif "status" in lname:
            result[field] = status
        elif "limitation" in lname:
            result[field] = result["limitations"]
        elif "plan" in lname:
            result[field] = "series_plan.json"
        else:
            result[field] = None
            unresolved.append(field)
    if unresolved:
        result["result_contract_unresolved"] = unresolved
    result["output_contract_fields"] = contract_fields
    result["contract_echo"] = case.get("output_contract")
    write_json(out / "result.json", result)
    print(json.dumps({
        "status": "ok",
        "result": str(out / "result.json"),
        "case_id": case_id,
        "figures": len(figure_entries),
        "resolved_contract_fields": [f for f in contract_fields if result.get(f) is not None],
        "unresolved_contract_fields": unresolved,
        "validation_status": effective_status,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except FigureSeriesError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
