#!/usr/bin/env python3
"""Build a fixed style prompt pack for one canonical asset per object.

Only object artwork is generated.  Labels, node counts, arrows, panel titles and
layout remain in the editable vector scene, so a text-to-image model cannot
change the scientific graph while redrawing it.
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

from figureseries import FigureSeriesError, Style, load_json, write_json  # noqa: E402


def _asset_map(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    raw = data.get("assets") if isinstance(data.get("assets"), dict) else data.get("objects")
    if raw is None:
        raw = data
    if isinstance(raw, list):
        out = {}
        for i, entry in enumerate(raw):
            if isinstance(entry, dict):
                ident = str(entry.get("id") or entry.get("asset_id") or f"asset-{i + 1}")
                out[ident] = entry
        return out
    if not isinstance(raw, dict):
        return {}
    return {str(k): (v if isinstance(v, dict) else {"file": str(v)}) for k, v in raw.items()}


def _needs_generation(asset: dict[str, Any]) -> bool:
    if asset.get("needs_generation") is True or asset.get("generate") is True:
        return True
    if asset.get("vector"):
        return False
    if asset.get("file") or asset.get("image") or asset.get("path") or asset.get("svg_file"):
        return False
    return asset.get("source") in {"generate", "generated", "missing", "image_model"} or bool(asset.get("description"))


def _palette_text(style: Style) -> str:
    blocks = []
    for key, value in (style.palette or {}).items():
        blocks.append(f"{key}={value}")
    return ", ".join(blocks)


def _prompt(style: Style, ident: str, asset: dict[str, Any]) -> str:
    prompt_cfg = style.config.get("prompt") or {}
    prefix = str(prompt_cfg.get("style_anchor") or "").strip()
    object_prefix = str(prompt_cfg.get("object_prefix") or "Draw exactly one isolated scientific object:").strip()
    suffix = str(prompt_cfg.get("object_suffix") or "").strip()
    bits = []
    if asset.get("label") or asset.get("name"):
        bits.append(f"Object: {asset.get('label') or asset.get('name')}.")
    if asset.get("scientific_meaning"):
        bits.append(f"Scientific meaning: {asset.get('scientific_meaning')}.")
    if asset.get("description"):
        bits.append(f"Depict: {asset.get('description')}.")
    if asset.get("appearance"):
        bits.append(f"Appearance constraints: {asset.get('appearance')}.")
    if asset.get("components"):
        bits.append(f"Required components: {asset.get('components')}.")
    if asset.get("must_include"):
        bits.append(f"Must include: {asset.get('must_include')}.")
    if asset.get("view"):
        bits.append(f"Viewpoint: {asset.get('view')}.")
    bits.append("Use only the locked style palette: " + _palette_text(style) + ".")
    if asset.get("must_not_include"):
        bits.append(f"Must not include: {asset.get('must_not_include')}.")
    body = " ".join(bits)
    return "\n".join(part for part in [prefix, object_prefix + " " + body, suffix] if part)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--asset-map", required=True)
    ap.add_argument("--style-config", required=True)
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args()
    asset_path = Path(args.asset_map).resolve()
    style_path = Path(args.style_config).resolve()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    asset_data = load_json(asset_path)
    style_data = load_json(style_path)
    style = Style(style_data, style_path.parent)
    assets = _asset_map(asset_data)
    selected = {k: v for k, v in assets.items() if _needs_generation(v)}
    prompt_cfg = style.config.get("prompt") or {}
    common = {
        "style_id": style.config.get("style_id"),
        "style_anchor": prompt_cfg.get("style_anchor"),
        "negative": prompt_cfg.get("negative"),
        "aspect_ratio": prompt_cfg.get("aspect_ratio"),
        "seed": prompt_cfg.get("seed"),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "asset_map": str(asset_path),
        "style_config": str(style_path),
    }
    prompts = []
    md = [
        "# Canonical object prompt pack",
        "",
        f"- style_id: `{style.config.get('style_id')}`",
        f"- aspect: `{common['aspect_ratio']}`",
        f"- seed (use if supported): `{common['seed']}`",
        "",
        "Use **one** image generation call per listed object.  Do not ask the model to draw the whole figure: labels, counts, panels, arrows and positions are rendered by the vector scene builder.  Use the original asset files or these prompts, normalize each output, and use the normalized image for every occurrence of the object in the series.",
        "",
        "Save generated raw files under `/app/work/assets/` and normalize them with `/skills/weekly-skill/scripts/normalize_asset.py`.  Update the object's `asset_map.json` entry to point at the normalized file before building the series.",
        "",
    ]
    for ident, asset in selected.items():
        prompt = _prompt(style, ident, asset)
        rec = {
            "asset_id": ident,
            "label": asset.get("label") or asset.get("name") or ident,
            "prompt": prompt,
            "negative": common["negative"],
            "aspect_ratio": common["aspect_ratio"],
            "seed": common["seed"],
            "references": asset.get("reference_images") or asset.get("reference_image") or asset.get("provided_variants") or [],
            "description": asset.get("description") or "",
            "output": f"assets/{ident}.png",
            "next_command": f"python3 -B /skills/weekly-skill/scripts/normalize_asset.py --input /app/work/assets/{ident}.raw.png --out /app/work/assets/{ident}.png",
        }
        prompts.append(rec)
        md += [
            f"## {ident} — {rec['label']}",
            "",
            f"**Save as:** `{rec['output']}`",
            "",
            f"**Prompt**",
            "",
            "```text",
            prompt,
            "```",
            "",
            f"**Negative:** `{rec['negative']}`",
            "",
            f"**Reference images (attach when the tool supports image references):** {rec['references']}",
            "",
        ]
    if not selected:
        md += ["No asset needs image generation.  Use the provided or vector assets already in the asset map.", ""]
    pack = {**common, "items": prompts}
    write_json(out_dir / "asset_prompts.json", pack)
    (out_dir / "asset_prompts.md").write_text("\n".join(md), encoding="utf-8")
    print(json.dumps({"status": "ok", "selected": len(prompts), "prompt_pack": str(out_dir / "asset_prompts.md")}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except FigureSeriesError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
