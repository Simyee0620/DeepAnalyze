#!/usr/bin/env python3
"""Export inpainting masks for removing old label text before deterministic typesetting."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

try:
    from PIL import Image, ImageDraw
except Exception as exc:  # pragma: no cover
    raise SystemExit("Pillow is required") from exc

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from label_editor import (  # noqa: E402
    LabelEditError,
    _box_xywh,
    _resolve,
    load_json,
    parse_color,
    write_json,
)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--case", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    plan_path = Path(args.plan).resolve()
    case_path = Path(args.case).resolve()
    out = Path(args.out).resolve()
    masks = out / "masks"
    masks.mkdir(parents=True, exist_ok=True)
    plan = load_json(plan_path)
    case = load_json(case_path)
    source_path = _resolve(plan.get("source_image") or plan.get("image") or plan.get("figure"),
                           plan_path.parent, case_path.parent, Path("/input"), Path.cwd())
    if source_path is None:
        raise LabelEditError("source image not found")
    source = Image.open(source_path).convert("RGB")
    targets = plan.get("targets") or plan.get("labels") or []
    if isinstance(targets, dict):
        targets = list(targets.values())
    targets = [t for t in targets if isinstance(t, dict)]
    combined = Image.new("L", source.size, 0)
    items = []
    for t in targets:
        erase = t.get("erase") if isinstance(t.get("erase"), dict) else {}
        box = _box_xywh(erase.get("box") or t.get("erase_box") or t.get("old_bbox") or t.get("bbox"))
        if box is None:
            continue
        x, y, w, h = box
        x0, y0, x1, y1 = max(0, x), max(0, y), min(source.width, x + w), min(source.height, y + h)
        if x1 <= x0 or y1 <= y0:
            continue
        mask = Image.new("L", source.size, 0)
        md = ImageDraw.Draw(mask)
        mode = str(erase.get("mode") or t.get("erase_mode") or "box").lower()
        old_color = parse_color(erase.get("old_text_color") or t.get("old_text_color"), (0, 0, 0, 255)) or (0, 0, 0, 255)
        if mode == "color" and old_color:
            tol = int(erase.get("color_tolerance", 60) or 60)
            sp = source.load()
            mp = mask.load()
            for yy in range(y0, y1):
                for xx in range(x0, x1):
                    r, g, b = sp[xx, yy]
                    if max(abs(r - old_color[0]), abs(g - old_color[1]), abs(b - old_color[2])) <= tol:
                        mp[xx, yy] = 255
        elif mode == "mask" and erase.get("mask"):
            mp_path = _resolve(erase["mask"], plan_path.parent, case_path.parent, Path("/input"), Path.cwd())
            if mp_path:
                m = Image.open(mp_path).convert("L")
                mask.paste(m, (0, 0))
            else:
                md.rectangle([x0, y0, x1, y1], fill=255)
        else:
            md.rectangle([x0, y0, x1, y1], fill=255)
        # Anti-alias the mask boundary very slightly, then keep a binary-ish mask.
        mp = mask.load()
        cp = combined.load()
        for yy in range(y0, y1):
            for xx in range(x0, x1):
                if mp[xx, yy] > 127:
                    cp[xx, yy] = 255
        item_path = masks / f"target_{t.get('id', len(items) + 1)}.png"
        mask.save(item_path)
        items.append({
            "target_id": t.get("id"),
            "old_text": t.get("old_text") or t.get("source_text") or "",
            "mask": str(item_path),
            "bbox": [x0, y0, x1, y1],
            "mode": mode,
        })
    combined_path = masks / "mask_all.png"
    combined.save(combined_path)
    source_dir = _resolve(plan.get("source_image") or plan.get("image") or plan.get("figure"),
                          plan_path.parent, case_path.parent, Path("/input"), Path.cwd())
    prompt = f"""# Old-label removal prompt

Use this with an image-editing/inpainting tool that accepts a source image and a mask.

- Source image: `{source_dir}`
- Combined mask (white = remove): `{combined_path}`
- Output: an image of exactly the same size and format with **all old text inside the white mask removed**, its underlying background/graphics reconstructed, and **everything outside the mask pixel-identical**.
- Do not add new text or labels; the deterministic typesetter will add them afterward.
- Do not move, recolour, add or delete scientific objects, arrows, borders or other labels.
- Preserve anti-aliasing and background colour. If the tool cannot use a mask, restrict its edit to the listed boxes.

Target masks:

""" + "\n".join(
        f"- `{i['target_id']}` old='{i['old_text']}' mode={i['mode']} mask=`{i['mask']}` box={i['bbox']}"
        for i in items
    ) + """

After the edit, save the result as `/app/output/clean_base.png` (or per-output base files). Add
`"base_image": "<path>", "base_mask": "<combined mask path>"` to the relevant entries in
`plan.outputs`. The renderer composites only the masked region back onto the source, so
accidental changes outside the mask cannot leak into the result. Then run `render_labels.py`.
The deterministic renderer draws the exact supplied replacement text; the image model must not draw text.
"""
    (out / "inpaint_prompt.md").write_text(prompt, encoding="utf-8")
    info = {
        "schema_version": "label-edit-mask-export/v1",
        "source_image": str(source_dir),
        "source_size": list(source.size),
        "combined_mask": str(combined_path),
        "targets": items,
        "prompt_file": str(out / "inpaint_prompt.md"),
    }
    write_json(out / "mask_report.json", info)
    print(json.dumps({"status": "ok", "masks": len(items), "combined_mask": str(combined_path), "prompt": str(out / "inpaint_prompt.md")}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except LabelEditError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
