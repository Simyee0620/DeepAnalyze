#!/usr/bin/env python3
"""Create a synthetic G04 source figure, case.json and label_plan.json.

The generated PNG is intentionally not committed; this script keeps the example
text-only and exercises the exact same plan schema as a real case.
"""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "source.png"


def _font(paths, size):
    for p in paths:
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            continue
    return ImageFont.load_default()


def bbox_for(draw, xy, text, font):
    b = draw.textbbox(xy, text, font=font, anchor="la")
    return [int(b[0]), int(b[1]), int(b[2] - b[0]), int(b[3] - b[1])]


def main():
    im = Image.new("RGB", (1400, 820), "white")
    d = ImageDraw.Draw(im)
    title_font = _font(["C:/Windows/Fonts/arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"], 34)
    label_font = _font(["C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"], 32)
    d.text((80, 40), "Synthetic label-correction figure", font=title_font, fill=(31, 41, 55))
    # A few non-target graphics that the editor must preserve.
    d.rounded_rectangle([70, 260, 1330, 500], radius=24, fill=(234, 242, 248), outline=(36, 91, 138), width=4)
    for cx in (260, 700, 1120):
        d.ellipse([cx - 70, 330, cx + 70, 470], fill=(255, 255, 255), outline=(36, 91, 138), width=5)
        d.ellipse([cx - 22, 378, cx + 22, 422], fill=(42, 157, 143))
    for x0, x1 in ((330, 630), (770, 1050)):
        d.line([(x0, 400), (x1, 400)], fill=(51, 65, 85), width=7)
        d.polygon([(x1, 400), (x1 - 22, 386), (x1 - 22, 414)], fill=(51, 65, 85))
    # Old labels with typos / symbols / a longer bilingual target.
    old_labels = [
        ("L1", "10 um", (110, 150)),
        ("L2", "H2O", (500, 150)),
        ("L3", "Enrgy", (880, 150)),
        ("L4", "Cathode material", (930, 590)),
    ]
    labels = []
    for ident, old, (x, y) in old_labels:
        d.text((x, y), old, font=label_font, fill=(17, 24, 39), anchor="la")
        bb = bbox_for(d, (x, y), old, label_font)
        labels.append((ident, old, bb))
    im.save(SOURCE, "PNG")
    text_table = {
        "L1": {"en": "10 μm", "zh": "10 微米", "bilingual": {"zh": "10 微米", "en": "10 μm", "layout": "zh_above_en"}},
        "L2": {"en": "H₂O", "zh": "水", "bilingual": {"zh": "水", "en": "H₂O", "layout": "zh_above_en"}},
        "L3": {"en": "Energy", "zh": "能量", "bilingual": {"zh": "能量", "en": "Energy", "layout": "zh_above_en"}},
        "L4": {"en": "Cathode material", "zh": "正极材料", "bilingual": {"zh": "正极材料", "en": "Cathode material", "layout": "zh_above_en"}},
    }
    targets = []
    case_labels = []
    for ident, old, bb in labels:
        x, y, w, h = bb
        center_x = x + w / 2.0
        allowed_w = min(700, 2 * (center_x - 20), 2 * (im.width - 20 - center_x))
        ax = int(round(center_x - allowed_w / 2.0))
        allowed = [
            ax, max(20, int(round(y + h / 2.0 - 55))),
            min(max(180, allowed_w), im.width - ax - 20),
            110,
        ]
        t = {
            "id": ident,
            "old_text": old,
            "old_bbox": bb,
            # Use the original label rectangle as the layout anchor; the
            # renderer expands symmetrically inside allowed_box when bilingual
            # text needs more room.
            "text_box": [x, y, max(120, w), max(48, h)],
            "allowed_box": allowed,
            "texts": text_table[ident],
            "font": {},
            "erase": {"mode": "box", "color": "#FFFFFF", "box": bb},
            "align": "center",
            "valign": "center",
            "line_spacing": 1.1,
            "min_font_size": 16,
            "keepouts": [],
        }
        targets.append(t)
        case_labels.append({
            "id": ident, "old_text": old, "bbox": bb, "texts": text_table[ident],
            "font": {"family": "Arial", "size": 32},
        })
    plan = {
        "schema_version": "label-edit-plan/v1",
        "case_id": "SYNTHETIC-G04-EXAMPLE",
        "source_image": "source.png",
        "source_language": "en",
        "requested_languages": ["en", "zh", "bilingual"],
        "font_defaults": {
            "family": "Arial", "size": 32, "color": "#111111", "weight": "normal", "min_size": 16,
            "latin_file": "C:/Windows/Fonts/arial.ttf",
            "cjk_file": "C:/Windows/Fonts/msyh.ttc",
        },
        "outputs": [
            {"id": "en", "language": "en", "path": "outputs/en.png"},
            {"id": "zh", "language": "zh", "path": "outputs/zh.png"},
            {"id": "bilingual", "language": "bilingual", "path": "outputs/bilingual.png"},
        ],
        "targets": targets,
    }
    case = {
        "case_id": "SYNTHETIC-G04-EXAMPLE",
        "title": "Synthetic label-correction and bilingual example",
        "source_image": "source.png",
        "target_languages": ["en", "zh", "bilingual"],
        "labels": case_labels,
        "output_contract": {
            "images": "Updated images with corrected labels",
            "label_audit": "Label correction/version audit",
            "case_id": "Case identifier",
        },
    }
    (ROOT / "label_plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (ROOT / "case.json").write_text(json.dumps(case, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": "ok", "source": str(SOURCE), "size": list(im.size),
        "labels": [{"id": i, "old_text": o, "bbox": b} for i, o, b in labels],
        "plan": str(ROOT / "label_plan.json"), "case": str(ROOT / "case.json"),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
