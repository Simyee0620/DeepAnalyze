#!/usr/bin/env python3
"""Render a series_plan.json into editable SVG and PNG previews.

The renderer never invents scientific content.  Text, nodes, edges, orientation,
counts and labels come from the plan; raster/vector assets provide object art.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from figureseries import (  # noqa: E402
    FigureSeriesError,
    Style,
    build_scene,
    deep_copy,
    load_json,
    prepare_asset_map,
    render_png,
    render_svg,
    resolve_assets,
    write_json,
)


def _figure_output_paths(figure: dict[str, Any], fig_id: str) -> tuple[Path, Path]:
    outputs = figure.get("outputs") if isinstance(figure.get("outputs"), dict) else {}
    svg = figure.get("output_svg") or figure.get("svg") or outputs.get("svg") or outputs.get("output_svg")
    png = figure.get("output_png") or figure.get("png") or outputs.get("png") or outputs.get("output_png")
    if not svg and png:
        svg = str(Path(str(png)).with_suffix(".svg"))
    if not png and svg:
        png = str(Path(str(svg)).with_suffix(".png"))
    if not svg:
        svg = f"figures/{fig_id}.svg"
    if not png:
        png = f"figures/{fig_id}.png"
    return Path(str(svg)), Path(str(png))


def _resolve_plan_ref(value: Any, plan_dir: Path, default: Path | None = None) -> tuple[Any, Path]:
    if isinstance(value, str):
        p = Path(value)
        if not p.is_absolute():
            p = plan_dir / p
        return load_json(p), p.resolve()
    if isinstance(value, dict):
        return value, plan_dir
    if default is not None:
        return load_json(default), default.resolve()
    raise FigureSeriesError("A style_config and asset_map are required (path or inline object)")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--plan", required=True, help="series_plan.json")
    ap.add_argument("--case", help="optional /input/case.json (for case_id / provenance)")
    ap.add_argument("--out", required=True, help="output directory")
    ap.add_argument("--strict", action="store_true", help="treat layout warnings as errors")
    args = ap.parse_args()

    plan_path = Path(args.plan).resolve()
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    plan = load_json(plan_path)
    if not isinstance(plan, dict):
        raise FigureSeriesError("Plan must be a JSON object")
    figures = plan.get("figures")
    if isinstance(figures, dict):
        figures = list(figures.values())
    if not isinstance(figures, list) or not figures:
        raise FigureSeriesError("Plan must contain a non-empty figures list")
    plan_dir = plan_path.parent

    if plan.get("style_config") is None:
        # Package default style is the last-resort fallback.
        default_style = SCRIPT_DIR.parent / "assets" / "default_style.json"
        style_data, style_path = _resolve_plan_ref(str(default_style), plan_dir)
    else:
        style_data, style_path = _resolve_plan_ref(plan.get("style_config"), plan_dir)
    asset_data, asset_path = _resolve_plan_ref(plan.get("asset_map"), plan_dir)
    style = Style(style_data, style_path.parent)

    # Portable copies in /app/output: style config, asset map and assets.
    write_json(out_dir / "style_config.json", style_data)
    output_asset_map, source_assets = prepare_asset_map(asset_data, asset_path.parent, plan_dir, out_dir)
    write_json(out_dir / "asset_map.json", output_asset_map)
    assets = resolve_assets(asset_data, asset_path.parent, plan_dir)

    case_id = plan.get("case_id")
    if args.case:
        try:
            case = load_json(args.case)
            if isinstance(case, dict) and case.get("case_id"):
                case_id = case.get("case_id")
        except Exception:
            pass

    warnings: list[str] = []
    built = []
    for idx, raw_figure in enumerate(figures):
        if not isinstance(raw_figure, dict):
            raise FigureSeriesError(f"Figure #{idx + 1} is not an object")
        figure = deep_copy(raw_figure)
        figure.setdefault("id", f"fig-{idx + 1}")
        fig_id = str(figure["id"]).strip() or f"fig-{idx + 1}"
        figure["id"] = fig_id
        svg_rel, png_rel = _figure_output_paths(figure, fig_id)
        svg_path = (out_dir / svg_rel).resolve() if not svg_rel.is_absolute() else svg_rel.resolve()
        png_path = (out_dir / png_rel).resolve() if not png_rel.is_absolute() else png_rel.resolve()
        svg_path.parent.mkdir(parents=True, exist_ok=True)
        png_path.parent.mkdir(parents=True, exist_ok=True)
        scene = build_scene(figure, style, assets, warnings)
        svg_text = render_svg(scene, style)
        svg_path.write_text(svg_text, encoding="utf-8")
        png_image = render_png(scene, style)
        png_image.save(png_path, optimize=True)
        built.append({
            "id": fig_id,
            "mode": figure.get("mode") or "unchanged",
            "svg": str(svg_rel).replace("\\", "/"),
            "png": str(png_rel).replace("\\", "/"),
            "node_count": scene["summary"]["node_count"],
            "edge_count": scene["summary"]["edge_count"],
            "assets_used": sorted({str(n.get("asset_id")) for n in scene["summary"].get("nodes") or [] if n.get("asset_id")}),
            "label_overflow": scene["summary"].get("label_overflow") or [],
        })
        print(f"rendered {fig_id}: {svg_rel} + {png_rel} ({scene['summary']['node_count']} nodes)")

    # Copy the working plan into output with portable config references.
    plan_out = deep_copy(plan)
    plan_out["style_config"] = "style_config.json"
    plan_out["asset_map"] = "asset_map.json"
    if not plan_out.get("case_id") and case_id:
        plan_out["case_id"] = case_id
    write_json(out_dir / "series_plan.json", plan_out)

    all_warnings = list(dict.fromkeys(warnings + list(style.font_warnings)))
    summary = {
        "schema_version": "figure-series-build/v1",
        "built_at": datetime.now(timezone.utc).isoformat(),
        "case_id": case_id,
        "style_id": style.config.get("style_id"),
        "style_config": "style_config.json",
        "asset_map": "asset_map.json",
        "series_plan": "series_plan.json",
        "figures": built,
        "asset_count": len(source_assets),
        "asset_files": sorted((output_asset_map.get("assets") or {}).keys()),
        "warnings": all_warnings,
        "errors": [],
    }
    write_json(out_dir / "build_summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.strict and all_warnings:
        print("strict mode: layout warnings were emitted", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except FigureSeriesError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
