#!/usr/bin/env python3
"""Validate generated figures, content preservation, style lock and deliverables."""

from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

try:
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from figureseries import (  # noqa: E402
    FigureSeriesError,
    load_json,
    write_json,
)


def _norm(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().casefold()


def _figures(plan: dict[str, Any]) -> list[dict[str, Any]]:
    figures = plan.get("figures")
    if isinstance(figures, dict):
        figures = list(figures.values())
    if not isinstance(figures, list):
        return []
    return [f for f in figures if isinstance(f, dict)]


def _fig_nodes(figure: dict[str, Any]) -> list[dict[str, Any]]:
    if isinstance(figure.get("panels"), list) and figure["panels"]:
        nodes = []
        for panel in figure["panels"]:
            if isinstance(panel, dict):
                nodes.extend(n for n in (panel.get("nodes") or []) if isinstance(n, dict))
        return nodes
    return [n for n in (figure.get("nodes") or []) if isinstance(n, dict)]


def _fig_edges(figure: dict[str, Any]) -> list[dict[str, Any]]:
    if isinstance(figure.get("panels"), list) and figure["panels"]:
        edges = []
        for panel in figure["panels"]:
            if isinstance(panel, dict):
                edges.extend(e for e in (panel.get("edges") or []) if isinstance(e, dict))
        return edges
    return [e for e in (figure.get("edges") or []) if isinstance(e, dict)]


def _all_text(figure: dict[str, Any]) -> list[str]:
    texts: list[str] = []
    for key in ("title", "subtitle"):
        if figure.get(key):
            texts.append(str(figure[key]))
    for node in _fig_nodes(figure):
        for key in ("label", "subtitle", "text"):
            if node.get(key):
                texts.append(str(node[key]))
        for child in node.get("labels") or []:
            texts.append(str(child))
    for panel in figure.get("panels") or []:
        if isinstance(panel, dict):
            for key in ("label", "title"):
                if panel.get(key):
                    texts.append(str(panel[key]))
            for spec in panel.get("texts") or []:
                if isinstance(spec, dict) and spec.get("text"):
                    texts.append(str(spec["text"]))
    for spec in figure.get("texts") or []:
        if isinstance(spec, dict) and spec.get("text"):
            texts.append(str(spec["text"]))
    legends = [figure.get("legend")]
    for panel in figure.get("panels") or []:
        if isinstance(panel, dict):
            legends.append(panel.get("legend"))
    for legend in legends:
        if isinstance(legend, list):
            legend = {"items": legend}
        if isinstance(legend, dict):
            if legend.get("title"):
                texts.append(str(legend["title"]))
            for item in legend.get("items") or []:
                if isinstance(item, dict) and (item.get("label") or item.get("text")):
                    texts.append(str(item.get("label") or item.get("text")))
    for edge in _fig_edges(figure):
        if edge.get("label"):
            texts.append(str(edge["label"]))
    return texts


def _object_counts(figures: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    aliases: dict[str, int] = {}
    for figure in figures:
        for node in _fig_nodes(figure):
            count = max(1, int(round(float(node.get("count", 1) or 1))))
            values = {str(node.get(key)) for key in ("object_id", "asset_id", "label") if node.get(key)}
            for value in values:
                aliases[value] = aliases.get(value, 0) + count
    for key, value in aliases.items():
        if key in counts:
            # Do not double count; prefer the explicit object_id key if present.
            continue
        counts[key] = value
    return counts


def _output_path(out: Path, value: Any) -> Path:
    p = Path(str(value))
    return p.resolve() if p.is_absolute() else (out / p).resolve()


def _contract_fields(case: dict[str, Any]) -> tuple[list[str], Any]:
    contract = case.get("output_contract") if isinstance(case, dict) else None
    fields: list[str] = []
    if isinstance(contract, dict):
        fields = [str(k) for k in contract.keys()]
        # Some cases wrap required fields.
        for key in ("required_fields", "fields", "required"):
            value = contract.get(key)
            if isinstance(value, list):
                fields += [str(v.get("name") if isinstance(v, dict) else v) for v in value]
            elif isinstance(value, dict):
                fields += [str(k) for k in value.keys()]
    elif isinstance(contract, list):
        fields = [str(v.get("name") if isinstance(v, dict) else v) for v in contract]
    return sorted(set(fields)), contract


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case", help="optional case.json")
    ap.add_argument("--plan", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--require-result", action="store_true")
    args = ap.parse_args()
    plan_path = Path(args.plan).resolve()
    out = Path(args.out).resolve()
    plan = load_json(plan_path)
    figures = _figures(plan)
    case = load_json(args.case) if args.case else {}
    if not isinstance(case, dict):
        case = {}
    case_id = case.get("case_id") or plan.get("case_id")
    errors: list[str] = []
    warnings: list[str] = []
    checks: dict[str, Any] = {}

    style = load_json(out / "style_config.json") if (out / "style_config.json").exists() else {}
    asset_map = load_json(out / "asset_map.json") if (out / "asset_map.json").exists() else {}
    if not style:
        errors.append("style_config.json is missing from output")
    if not asset_map:
        errors.append("asset_map.json is missing from output")
    style_id = style.get("style_id") if isinstance(style, dict) else None
    style_canvas = (style.get("canvas") or {}) if isinstance(style, dict) else {}
    preview_scale = float(style_canvas.get("preview_scale", 2.0) or 2.0)
    if isinstance(asset_map, dict) and asset_map.get("style_id") and asset_map.get("style_id") != style_id:
        errors.append(f"asset_map style_id ({asset_map.get('style_id')}) != style_config style_id ({style_id})")
    if style and not style.get("locked"):
        warnings.append("style_config.locked is not true; style reuse is less explicit")
    for key in ("palette", "typography", "canvas", "node", "connectors"):
        if style and not style.get(key):
            errors.append(f"style_config is missing the '{key}' section")
    # Asset map shape
    raw_assets = asset_map.get("assets") if isinstance(asset_map, dict) else None
    if isinstance(raw_assets, list):
        assets = {str(a.get("id") or a.get("asset_id") or i): a for i, a in enumerate(raw_assets) if isinstance(a, dict)}
    elif isinstance(raw_assets, dict):
        assets = raw_assets
    else:
        raw_assets = asset_map.get("objects") if isinstance(asset_map, dict) else None
        assets = raw_assets if isinstance(raw_assets, dict) else {}
    if not assets:
        errors.append("asset_map has no assets")

    # Figures / deliverables
    if not figures:
        errors.append("plan has no figures")
    figure_summaries = []
    all_style_ids = {style_id} if style_id else set()
    object_to_assets: dict[str, set[str]] = {}
    canvases = set()
    fonts_in_svg = set()
    for figure in figures:
        fid = str(figure.get("id") or "")
        if not fid:
            errors.append("A figure has no id")
        nodes = _fig_nodes(figure)
        edges = _fig_edges(figure)
        svg_value = figure.get("output_svg") or figure.get("svg") or (figure.get("outputs") or {}).get("svg")
        png_value = figure.get("output_png") or figure.get("png") or (figure.get("outputs") or {}).get("png")
        if not svg_value:
            svg_value = f"figures/{fid}.svg"
        if not png_value:
            png_value = f"figures/{fid}.png"
        svg_path = _output_path(out, svg_value)
        png_path = _output_path(out, png_value)
        if not svg_path.exists():
            errors.append(f"{fid}: SVG missing at {svg_path}")
        else:
            try:
                root = ET.parse(svg_path).getroot()
                if not root.tag.endswith("svg"):
                    errors.append(f"{fid}: {svg_path.name} root is not <svg>")
                fonts_in_svg.update(el.attrib.get("font-family") for el in root.iter() if el.attrib.get("font-family"))
            except Exception as exc:
                errors.append(f"{fid}: SVG is not well-formed XML ({exc})")
        png_size = None
        if not png_path.exists():
            errors.append(f"{fid}: PNG missing at {png_path}")
        elif Image is not None:
            try:
                with Image.open(png_path) as im:
                    png_size = im.size
                    im.verify()
            except Exception as exc:
                errors.append(f"{fid}: PNG cannot be opened ({exc})")
        else:
            warnings.append("Pillow not available; PNG integrity was not checked")
        eff_w = figure.get("width") or style_canvas.get("width")
        eff_h = figure.get("height") or style_canvas.get("height")
        if png_size and eff_w and eff_h and preview_scale > 0:
            expected = (round(float(eff_w) * preview_scale), round(float(eff_h) * preview_scale))
            if abs(png_size[0] - expected[0]) > 2 or abs(png_size[1] - expected[1]) > 2:
                warnings.append(f"{fid}: PNG size {png_size} differs from expected {expected}")
        # Canvas / style uniformity
        canvases.add((eff_w, eff_h))
        # Content preservation checks
        content_check = figure.get("content_check") if isinstance(figure.get("content_check"), dict) else {}
        if not content_check and isinstance(figure.get("preservation"), dict):
            content_check = figure["preservation"]
        required_node_count = content_check.get("required_node_count")
        if required_node_count is not None and len(nodes) != int(required_node_count):
            errors.append(f"{fid}: node count {len(nodes)} != required {required_node_count}")
        required_edge_count = content_check.get("required_edge_count")
        if required_edge_count is not None and len(edges) != int(required_edge_count):
            errors.append(f"{fid}: edge count {len(edges)} != required {required_edge_count}")
        required_panels = content_check.get("required_panels")
        actual_panels = len(figure.get("panels") or []) if isinstance(figure.get("panels"), list) else (1 if nodes else 0)
        if required_panels is not None and actual_panels != int(required_panels):
            errors.append(f"{fid}: panel count {actual_panels} != required {required_panels}")
        req_labels = content_check.get("required_labels") or []
        if isinstance(req_labels, str):
            req_labels = [req_labels]
        texts_norm = {_norm(t) for t in _all_text(figure)}
        for label in req_labels:
            if _norm(label) not in texts_norm:
                errors.append(f"{fid}: required label not found: {label!r}")
        req_orientation = content_check.get("required_orientation")
        actual_orientation = figure.get("orientation")
        if not actual_orientation and isinstance(figure.get("panels"), list) and figure["panels"]:
            actual_orientation = figure["panels"][0].get("orientation")
        if req_orientation and str(req_orientation).upper() != str(actual_orientation).upper():
            warnings.append(f"{fid}: orientation {actual_orientation!r} != requested {req_orientation!r}")
        # Object counts by object_id/asset_id/label
        req_obj_counts = content_check.get("required_object_counts") or {}
        local_alias: dict[str, int] = {}
        for node in nodes:
            c = max(1, int(round(float(node.get("count", 1) or 1))))
            values = {str(node.get(key)) for key in ("object_id", "asset_id", "label") if node.get(key)}
            for value in values:
                local_alias[value] = local_alias.get(value, 0) + c
        if isinstance(req_obj_counts, dict):
            for key, expected in req_obj_counts.items():
                if key in local_alias and local_alias[key] != int(expected):
                    errors.append(f"{fid}: object count for {key} = {local_alias[key]} != required {expected}")
                elif key not in local_alias:
                    errors.append(f"{fid}: required object {key} is absent")
        # Must-preserve labels from the case itself are attached by the agent in
        # the plan.  Also accept a top-level must_preserve list.
        if isinstance(content_check.get("must_preserve"), list):
            for item in content_check["must_preserve"]:
                if _norm(item) not in texts_norm:
                    errors.append(f"{fid}: must-preserve text missing: {item!r}")
        # Asset existence and consistency
        for node in nodes:
            aid = node.get("asset_id")
            if not aid:
                if str(node.get("kind") or "") not in {"text", "badge"}:
                    warnings.append(f"{fid}: node {node.get('id')} has no asset_id (text-only or unresolved object)")
                continue
            if str(aid) not in assets:
                errors.append(f"{fid}: node {node.get('id')} uses missing asset '{aid}'")
            obj = str(node.get("object_id") or aid)
            object_to_assets.setdefault(obj, set()).add(str(aid))
        for asset_id, entry in assets.items():
            if not isinstance(entry, dict):
                continue
            path_val = entry.get("file") or entry.get("svg_file")
            if path_val:
                p = Path(str(path_val))
                p = p if p.is_absolute() else out / p
                if not p.exists():
                    errors.append(f"asset '{asset_id}' file missing in output: {p}")
        figure_summaries.append({
            "id": fid,
            "node_count": len(nodes),
            "edge_count": len(edges),
            "panel_count": actual_panels,
            "nodes": len(nodes),
            "mode": figure.get("mode") or "unchanged",
            "has_svg": svg_path.exists(),
            "has_png": png_path.exists(),
            "text_labels": len(_all_text(figure)),
        })
    # Same logical object must use one canonical asset across the series.
    for obj, used in object_to_assets.items():
        if len(used) > 1:
            errors.append(f"object '{obj}' uses multiple canonical asset_ids across the series: {sorted(used)}")
    if len(canvases) > 1:
        warnings.append(f"figures use mixed canvas sizes: {sorted(str(c) for c in canvases)}")
    if len(fonts_in_svg) > 1:
        warnings.append(f"multiple SVG font-family values found: {sorted(str(f) for f in fonts_in_svg)}")
    # Build summary / overflow
    summary_path = out / "build_summary.json"
    if summary_path.exists():
        build_summary = load_json(summary_path)
        for item in build_summary.get("figures") or []:
            if item.get("label_overflow"):
                for message in item["label_overflow"]:
                    errors.append(f"label overflow: {message}")
        checks["build_warnings"] = build_summary.get("warnings") or []
    else:
        warnings.append("build_summary.json not found; label overflow results unavailable")
    # Output contract and result
    contract_fields, contract = _contract_fields(case)
    result_path = out / "result.json"
    result = None
    if result_path.exists():
        try:
            result = load_json(result_path)
        except Exception as exc:
            errors.append(f"result.json is not valid JSON: {exc}")
    else:
        message = "result.json is missing"
        if args.require_result:
            errors.append(message)
        else:
            warnings.append(message)
    if isinstance(result, dict):
        if case_id and str(result.get("case_id") or "") != str(case_id):
            errors.append(f"result.case_id {result.get('case_id')!r} != {case_id!r}")
        missing_fields = [f for f in contract_fields if f not in result]
        if missing_fields:
            errors.append("result.json is missing output_contract fields: " + ", ".join(missing_fields))
        checks["contract_fields"] = contract_fields
        checks["contract_present"] = sorted(k for k in result.keys())
    elif args.require_result:
        errors.append("result.json is not an object")
    # Source-label audit (when a source SVG / OCR / labels sidecar was available).
    audit_path = out / "content_audit_report.json"
    if audit_path.exists():
        try:
            audit = load_json(audit_path)
            if isinstance(audit, dict):
                checks["content_audit"] = {
                    "status": audit.get("status"),
                    "summary": audit.get("summary") or {},
                }
                status_audit = audit.get("status")
                if status_audit == "fail":
                    errors.append("Source-label content audit failed: one or more source labels are missing from the output.")
                    for item in audit.get("figures") or []:
                        for label in item.get("missing") or []:
                            errors.append(f"content audit: missing source label in {item.get('figure_id')}: {label!r}")
                elif status_audit == "warn":
                    warnings.append("Source-label content audit has warnings; inspect missing OCR/extra labels.")
                elif status_audit == "unavailable":
                    warnings.append("Source-label content audit is unavailable (no source figure / OCR / labels sidecar).")
        except Exception as exc:
            errors.append(f"content_audit_report.json cannot be read: {exc}")
    else:
        warnings.append("content_audit_report.json not found; source-label comparison was not performed")
    # basic style lock checks
    checks.update({
        "style_id": style_id,
        "style_locked": bool(style.get("locked")) if style else None,
        "assets": len(assets),
        "asset_files": sorted(assets.keys()),
        "canvases": sorted(str(c) for c in canvases),
        "figure_count": len(figures),
        "contract_fields_expected": contract_fields,
        "case_id": case_id,
        "object_asset_consistency": {k: sorted(v) for k, v in object_to_assets.items()},
        "font_families_seen": sorted(str(f) for f in fonts_in_svg),
    })
    status = "fail" if errors else ("warn" if warnings else "pass")
    report = {
        "schema_version": "figure-series-validation/v1",
        "status": status,
        "case_id": case_id,
        "plan": str(plan_path),
        "output": str(out),
        "checks": checks,
        "figures": figure_summaries,
        "errors": errors,
        "warnings": warnings,
        "limitations": [
            "Validation checks structure, content labels/counts, asset reuse, style lock, PNG/SVG presence and contract fields.",
            "Validation does not replace visual inspection by the agent, and does not judge scientific truth beyond the supplied case.",
            "The hidden organizer cases were not available in this environment; local tests are synthetic.",
        ],
    }
    write_json(out / "validation_report.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.strict and warnings:
        return 2
    return 0 if status != "fail" else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except FigureSeriesError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
