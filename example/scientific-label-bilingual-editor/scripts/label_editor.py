#!/usr/bin/env python3
"""Core label correction / bilingual typography helpers.

The editor keeps the source image as the base and changes only target label
regions.  New text is rendered with real fonts, never by a text-to-image model;
an image-editing model (if available) is used only to reconstruct the
background behind old text before this deterministic text pass.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps
    PIL_AVAILABLE = True
except Exception:  # pragma: no cover
    Image = ImageDraw = ImageFilter = ImageFont = ImageOps = None
    PIL_AVAILABLE = False


class LabelEditError(RuntimeError):
    pass


def load_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path: str | Path, data: Any) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def has_cjk(text: str) -> bool:
    for ch in str(text or ""):
        code = ord(ch)
        if (0x3400 <= code <= 0x9FFF or 0xF900 <= code <= 0xFAFF
                or 0x3040 <= code <= 0x30FF or 0xAC00 <= code <= 0xD7AF):
            return True
    return False


def normalize_lang(value: Any) -> str:
    s = str(value or "").strip().lower().replace("_", "-")
    if s in {"zh", "zh-cn", "zh-hans", "zh-tw", "chinese", "cn", "中文", "汉语", "汉"}:
        return "zh"
    if s in {"en", "en-us", "en-gb", "english", "英文", "英语"}:
        return "en"
    if s in {"bilingual", "zh-en", "en-zh", "中英", "中英双语", "双语", "both", "zh+en"}:
        return "bilingual"
    if "bilingual" in s or ("zh" in s and "en" in s):
        return "bilingual"
    if s.startswith("zh"):
        return "zh"
    if s.startswith("en"):
        return "en"
    return s or "en"


def parse_color(value: Any, default: tuple[int, int, int, int] | None = None):
    if value is None:
        return default
    if isinstance(value, (list, tuple)):
        vals = list(value)
        if len(vals) == 3:
            vals.append(255)
    elif isinstance(value, str):
        s = value.strip()
        if s.startswith("#"):
            h = s[1:]
            if len(h) == 3:
                h = "".join(ch * 2 for ch in h)
            if len(h) == 8:
                vals = [int(h[i:i + 2], 16) for i in range(0, 8, 2)]
            elif len(h) == 6:
                vals = [int(h[i:i + 2], 16) for i in range(0, 6, 2)] + [255]
            else:
                return default
        elif s.lower() in {"white": "255,255,255", "black": "0,0,0"}.keys():
            vals = [255, 255, 255, 255] if s.lower() == "white" else [0, 0, 0, 255]
        else:
            return default
    else:
        return default
    try:
        return tuple(max(0, min(255, int(round(v)))) for v in vals[:4])  # type: ignore[return-value]
    except Exception:
        return default


def _box(value: Any) -> tuple[int, int, int, int] | None:
    if value is None:
        return None
    if isinstance(value, dict):
        for key in ("bbox", "box", "rect", "region"):
            if key in value:
                return _box(value[key])
        return None
    if isinstance(value, (list, tuple)) and len(value) >= 4:
        try:
            x, y, w, h = [float(v) for v in value[:4]]
            return (int(round(x)), int(round(y)), int(round(x + w)), int(round(y + h)))
        except Exception:
            return None
    return None


def _box_xywh(value: Any) -> tuple[int, int, int, int] | None:
    if value is None:
        return None
    if isinstance(value, dict):
        for key in ("bbox", "box", "rect", "region"):
            if key in value:
                return _box_xywh(value[key])
        if all(k in value for k in ("x", "y", "w", "h")):
            return (int(round(float(value["x"]))), int(round(float(value["y"]))),
                    int(round(float(value["w"]))), int(round(float(value["h"]))))
        if all(k in value for k in ("x", "y", "width", "height")):
            return (int(round(float(value["x"]))), int(round(float(value["y"]))),
                    int(round(float(value["width"]))), int(round(float(value["height"]))))
        if all(k in value for k in ("left", "top", "right", "bottom")):
            x0, y0, x1, y1 = (float(value[k]) for k in ("left", "top", "right", "bottom"))
            return (int(round(x0)), int(round(y0)), int(round(x1 - x0)), int(round(y1 - y0)))
        return None
    if isinstance(value, (list, tuple)) and len(value) >= 4:
        try:
            return tuple(int(round(float(v))) for v in value[:4])  # type: ignore[return-value]
        except Exception:
            return None
    return None


def _intersect_ok(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    """a is xyxy; b may be xyxy."""
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    return ax0 < bx1 and ax1 > bx0 and ay0 < by1 and ay1 > by0


def _clamp_box(box: tuple[int, int, int, int], width: int, height: int) -> tuple[int, int, int, int]:
    x0, y0, x1, y1 = box
    x0 = max(0, min(width, x0))
    y0 = max(0, min(height, y0))
    x1 = max(x0, min(width, x1))
    y1 = max(y0, min(height, y1))
    return (x0, y0, x1, y1)


def _resolve(value: Any, *dirs: Path) -> Path | None:
    if not value:
        return None
    p = Path(str(value)).expanduser()
    candidates = [p] if p.is_absolute() else [p]
    if not p.is_absolute():
        for d in dirs:
            candidates.append(Path(d) / p)
    for c in candidates:
        try:
            if c.exists() and c.is_file():
                return c.resolve()
        except Exception:
            continue
    return None


KNOWN_FONTS = {
    "latin_regular": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/calibri.ttf",
    ],
    "latin_bold": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/calibrib.ttf",
    ],
    "cjk_regular": [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/NotoSansSC-VF.ttf",
        "C:/Windows/Fonts/simsun.ttc",
    ],
    "cjk_bold": [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
        "C:/Windows/Fonts/msyhbd.ttc",
        "C:/Windows/Fonts/NotoSansSC-VF.ttf",
    ],
}

GLYPH_FALLBACK_FONTS = [
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialuni.ttf",
    "C:/Windows/Fonts/ARIALUNI.TTF",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
]


def _font_supports(font: Any, text: str) -> bool:
    """Approximate glyph coverage by comparing each glyph with the .notdef mask."""
    try:
        missing = font.getmask("\u0378", mode="L")
    except Exception:
        return True
    missing_key = (missing.size, bytes(missing))
    for ch in str(text or ""):
        if ch in "\r\n\t" or ch.isspace():
            continue
        try:
            mask = font.getmask(ch, mode="L")
        except Exception:
            return False
        if (mask.size, bytes(mask)) == missing_key:
            return False
    return True


class FontManager:
    def __init__(self, plan: dict[str, Any], plan_dir: Path, extra_dirs: list[Path] | None = None):
        self.plan = plan
        self.plan_dir = plan_dir
        self.extra_dirs = extra_dirs or []
        self.defaults = plan.get("font_defaults") or {}
        self.cache: dict[tuple[str, int], Any] = {}
        self.warnings: list[str] = []

    def _cfg(self, target: dict[str, Any]) -> dict[str, Any]:
        cfg = dict(self.defaults)
        font = target.get("font")
        if isinstance(font, dict):
            cfg.update(font)
        elif isinstance(font, str):
            cfg["file"] = font
        return cfg

    def _paths(self, cfg: dict[str, Any], key: str) -> list[str]:
        vals = cfg.get(key)
        if isinstance(vals, (str, Path)):
            vals = [str(vals)]
        if not isinstance(vals, list):
            vals = []
        result = []
        for v in vals:
            p = _resolve(v, self.plan_dir, self.plan_dir.parent, Path("/input"), Path.cwd(), *self.extra_dirs)
            if p:
                result.append(str(p))
        return result

    def _candidate_files(self, cfg: dict[str, Any], text: str, bold: bool) -> list[str]:
        cjk = has_cjk(text)
        explicit = []
        if cjk:
            explicit += self._paths(cfg, "cjk_file") + self._paths(cfg, "cjk_files")
            explicit += self._paths(cfg, "cjk_bold_file") + self._paths(cfg, "cjk_bold_files") if bold else []
        else:
            explicit += self._paths(cfg, "file") + self._paths(cfg, "files")
            explicit += self._paths(cfg, "latin_file") + self._paths(cfg, "latin_files")
            if bold:
                explicit += self._paths(cfg, "bold_file") + self._paths(cfg, "bold_files")
        if explicit:
            return [p for p in explicit if Path(p).exists()] + (KNOWN_FONTS["cjk_regular"] if cjk else KNOWN_FONTS["latin_regular"])
        if cjk:
            return (KNOWN_FONTS["cjk_bold"] if bold else KNOWN_FONTS["cjk_regular"]) + KNOWN_FONTS["cjk_regular"]
        return (KNOWN_FONTS["latin_bold"] if bold else KNOWN_FONTS["latin_regular"]) + KNOWN_FONTS["latin_regular"]

    def load(self, cfg: dict[str, Any], text: str, size: float, weight: str | None = None):
        if isinstance(cfg, str):
            cfg = {"file": cfg}
        if not isinstance(cfg, dict):
            cfg = {}
        size = max(1, int(round(float(size))))
        bold = str(weight or cfg.get("weight") or "normal").lower() in {"bold", "semibold", "600", "700", "800", "900"}
        files = self._candidate_files(cfg, text, bold)
        file = next((f for f in files if Path(f).exists()), None)
        if file is None:
            key = ("__default__", size)
            if key not in self.cache:
                self.cache[key] = ImageFont.load_default()
                self.warnings.append("No usable font file found; Pillow default font used.")
            return self.cache[key], None
        key = (file, size)
        if key not in self.cache:
            try:
                self.cache[key] = ImageFont.truetype(file, size)
            except Exception:
                self.cache[key] = ImageFont.load_default()
                return self.cache[key], None
        primary = self.cache[key]
        if _font_supports(primary, text):
            return primary, file
        # Prefer one coherent fallback font for the whole block so mixed symbols
        # do not produce tofu; keep the original font's size and weight where possible.
        for fallback in self._candidate_files({"files": GLYPH_FALLBACK_FONTS}, text, bold):
            if fallback == file:
                continue
            fkey = (fallback, size)
            try:
                if fkey not in self.cache:
                    self.cache[fkey] = ImageFont.truetype(fallback, size)
                fobj = self.cache[fkey]
                if _font_supports(fobj, text):
                    note = f"font glyph fallback: {Path(file).name} -> {Path(fallback).name} for '{text[:40]}'"
                    if note not in self.warnings:
                        self.warnings.append(note)
                    return fobj, fallback
            except Exception:
                continue
        return primary, file


def _wrap(text: str, font: Any, max_width: float) -> list[str]:
    raw = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    if not raw:
        return []
    max_width = max(1.0, float(max_width))
    lines: list[str] = []
    for para in raw.split("\n"):
        if not para:
            lines.append("")
            continue
        # Group ASCII words but break CJK per character.
        tokens: list[str] = []
        buf = ""
        for ch in para:
            if ch.isspace():
                if buf:
                    tokens.append(buf)
                    buf = ""
                tokens.append(ch)
            elif ch.isascii() and (ch.isalnum() or ch in "_-.,/()[]%+×°'\"·"):
                buf += ch
            else:
                if buf:
                    tokens.append(buf)
                    buf = ""
                tokens.append(ch)
        if buf:
            tokens.append(buf)
        current = ""
        for token in tokens:
            if token.isspace():
                if current and not current.endswith(" "):
                    current += " "
                continue
            candidate = current + token
            try:
                fits = font.getlength(candidate) <= max_width
            except Exception:
                fits = len(candidate) * 0.6 <= max_width
            if fits:
                current = candidate
                continue
            if current.strip():
                lines.append(current.rstrip())
            # A single overlong token: break by characters.
            try:
                token_fits = font.getlength(token) <= max_width
            except Exception:
                token_fits = False
            if token_fits:
                current = token
            else:
                part = ""
                for ch in token:
                    try:
                        ok = font.getlength(part + ch) <= max_width
                    except Exception:
                        ok = True
                    if ok or not part:
                        part += ch
                    else:
                        if part:
                            lines.append(part)
                        part = ch
                current = part
        if current.strip() or not lines:
            lines.append(current.rstrip())
    return lines


def _find_text_value(texts: dict[str, Any], lang: str) -> Any:
    keys = {
        "zh": ["zh", "zh-cn", "zh_cn", "chinese", "cn", "中文"],
        "en": ["en", "en-us", "en_us", "english", "英文"],
        "bilingual": ["bilingual", "zh-en", "en-zh", "both", "中英", "双语", "中英双语"],
    }.get(lang, [lang])
    for key in keys:
        if key in texts:
            return texts[key]
    # Case-insensitive fallback.
    lowered = {str(k).lower(): v for k, v in texts.items()}
    for key in keys:
        if key.lower() in lowered:
            return lowered[key.lower()]
    return None


def _blocks_from_value(value: Any, target: dict[str, Any], lang: str) -> list[dict[str, Any]]:
    """Return text blocks; never translates or synthesizes missing languages."""
    target_font = dict(target.get("font") or {}) if isinstance(target.get("font"), dict) else {}
    base_size = target_font.get("size") or target.get("font_size") or 20
    color = target_font.get("color") or target.get("color") or "#000000"
    if isinstance(value, str):
        return [{"text": value, "size": base_size, "color": color, "font": target_font, "weight": target_font.get("weight")}]
    if not isinstance(value, dict):
        raise LabelEditError(f"{target.get('id')}: no usable text for language '{lang}'")
    if "parts" in value and isinstance(value["parts"], list):
        parts = []
        for p in value["parts"]:
            if not isinstance(p, dict) or "text" not in p:
                continue
            parts.append({
                "text": str(p["text"]),
                "size": p.get("size") or p.get("font_size") or base_size,
                "color": p.get("color") or color,
                "font": {**target_font, **(p.get("font") if isinstance(p.get("font"), dict) else {})},
                "weight": p.get("weight") or target_font.get("weight"),
            })
        if parts:
            return parts
    if "text" in value:
        return [{"text": str(value["text"]), "size": value.get("size") or base_size,
                 "color": value.get("color") or color, "font": target_font, "weight": target_font.get("weight")}]
    # zh/en components -> stacked default for bilingual.
    parts = []
    for key, alias in (("zh", "zh"), ("en", "en")):
        if key in value and isinstance(value[key], str):
            parts.append({"text": value[key], "size": value.get(f"{key}_size") or base_size,
                          "color": color, "font": target_font, "weight": target_font.get("weight")})
    if parts:
        return parts
    raise LabelEditError(f"{target.get('id')}: no usable text for language '{lang}'")


def _text_spec(target: dict[str, Any], lang: str) -> dict[str, Any]:
    texts = target.get("texts")
    if not isinstance(texts, dict):
        texts = {}
        for k in ("text", "new_text", "replacement", "corrected_text"):
            if target.get(k) is not None:
                texts[lang] = target.get(k)
                break
    value = _find_text_value(texts, lang)
    if value is None:
        for key in ("text", "new_text", "replacement", "corrected_text", "display_text"):
            if key in texts:
                value = texts[key]
                break
    if value is None and lang == "bilingual":
        zh = _find_text_value(texts, "zh")
        en = _find_text_value(texts, "en")
        if zh is not None and en is not None:
            value = {"zh": zh if isinstance(zh, str) else zh.get("text", ""),
                     "en": en if isinstance(en, str) else en.get("text", ""),
                     "layout": target.get("bilingual_layout") or "zh_above_en"}
    if value is None:
        raise LabelEditError(f"{target.get('id')}: missing text for requested language '{lang}'")
    layout = str(target.get("bilingual_layout") or target.get("layout") or "zh_above_en")
    if isinstance(value, dict):
        layout = str(value.get("layout") or layout)
    inline = layout in {"inline", "same_line", "zh_en_inline", "en_zh_inline"}
    blocks = _blocks_from_value(value, target, lang)
    if inline:
        separator = target.get("bilingual_separator") or " "
        if isinstance(value, dict):
            separator = value.get("separator", separator)
        combined = str(separator).join(b["text"] for b in blocks)
        return {"kind": "inline", "blocks": [{**blocks[0], "text": combined}], "layout": "inline", "gap": 2.0}
    return {"kind": "stacked" if len(blocks) > 1 else "single", "blocks": blocks, "layout": layout, "gap": 0.0}


@dataclass
class BlockLayout:
    text: str
    font: Any
    file: str | None
    size: float
    color: tuple[int, int, int, int]
    lines: list[str]
    line_height: float
    weight: str | None
    width: float
    height: float


def _measure_layout(spec: dict[str, Any], target: dict[str, Any], fontmgr: FontManager,
                    width: float, scale: float, rotation: int = 0) -> tuple[list[BlockLayout], float, float] | None:
    padding = float(target.get("padding", 2.0))
    max_w = max(1.0, width - 2 * padding)
    lh_mult = float(target.get("line_spacing", 1.15))
    layouts: list[BlockLayout] = []
    total_h = 0.0
    max_line_w = 0.0
    for b in spec["blocks"]:
        size = float(b.get("size") or target.get("font_size") or 20) * scale
        font, file = fontmgr.load(b.get("font") or target.get("font") or {}, b["text"], size, b.get("weight"))
        lines = _wrap(b["text"], font, max_w)
        line_h = size * lh_mult
        # height of this block; empty strings still consume a small line
        h = max(line_h, len(lines) * line_h)
        try:
            w = max([font.getlength(line) for line in lines] or [0.0])
        except Exception:
            w = max(len(line) for line in lines) * size * 0.6 if lines else 0.0
        layouts.append(BlockLayout(
            text=b["text"], font=font, file=file, size=size,
            color=parse_color(b.get("color") or target.get("color"), (0, 0, 0, 255)) or (0, 0, 0, 255),
            lines=lines, line_height=line_h, weight=b.get("weight"), width=w, height=h,
        ))
        total_h += h
        max_line_w = max(max_line_w, w)
    if spec["kind"] == "stacked":
        gap = float(target.get("bilingual_gap", 4.0))
        total_h += gap * max(0, len(layouts) - 1)
    else:
        gap = 0.0
    return layouts, total_h + 2 * padding, max_line_w + 2 * padding


def _box_for_target(target: dict[str, Any]) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int], bool]:
    desired_xywh = _box_xywh(target.get("text_box") or target.get("new_box") or target.get("box") or
                             target.get("old_bbox") or target.get("bbox"))
    if desired_xywh is None:
        raise LabelEditError(f"{target.get('id')}: text_box/old_bbox missing")
    dx, dy, dw, dh = desired_xywh
    desired = (dx, dy, dx + dw, dy + dh)
    allowed_xywh = _box_xywh(target.get("allowed_box") or target.get("max_box"))
    explicit_allowed = allowed_xywh is not None
    if allowed_xywh is None:
        allowed = desired
    else:
        ax, ay, aw, ah = allowed_xywh
        allowed = (ax, ay, ax + aw, ay + ah)
    return desired, allowed, explicit_allowed


def fit_text(target: dict[str, Any], lang: str, fontmgr: FontManager,
             image_size: tuple[int, int]) -> dict[str, Any]:
    spec = _text_spec(target, lang)
    desired, allowed, explicit_allowed = _box_for_target(target)
    desired = _clamp_box(desired, image_size[0], image_size[1])
    allowed = _clamp_box(allowed, image_size[0], image_size[1])
    font_cfg = target.get("font") if isinstance(target.get("font"), dict) else {}
    base_size = float(target.get("font_size") or font_cfg.get("size") or 20.0)
    min_size = float(target.get("min_font_size") or font_cfg.get("min_size") or max(6.0, base_size * 0.5))
    rotation = int(round(float(target.get("rotation", 0) or 0)))
    align = str(target.get("align") or "center").lower()
    valign = str(target.get("valign") or "center").lower()
    # For 90-degree text the text flows along the box height; fit in swapped dims.
    rotated_90 = rotation % 180 == 90
    def dims(box):
        x0, y0, x1, y1 = box
        return (max(1.0, (y1 - y0) if rotated_90 else (x1 - x0)),
                max(1.0, (x1 - x0) if rotated_90 else (y1 - y0)))

    def fits_in(box, scale):
        w, h = dims(box)
        measured = _measure_layout(spec, target, fontmgr, w, scale, rotation)
        if measured is None:
            return None
        layouts, total_h, max_w = measured
        return (layouts, total_h, max_w) if total_h <= h + 0.5 and max_w <= w + 0.5 else None

    def expand_around(desired_box, limit_box, required_w, required_h, align, valign):
        """Grow the target box from its original anchor, within a limit box."""
        dx0, dy0, dx1, dy1 = desired_box
        lx0, ly0, lx1, ly1 = limit_box
        dw, dh = dx1 - dx0, dy1 - dy0
        lw, lh = lx1 - lx0, ly1 - ly0
        fw = min(lw, max(dw, required_w))
        fh = min(lh, max(dh, required_h))
        if align == "left":
            fx0 = dx0
        elif align == "right":
            fx0 = dx1 - fw
        else:
            fx0 = (dx0 + dx1) / 2.0 - fw / 2.0
        if valign == "top":
            fy0 = dy0
        elif valign == "bottom":
            fy0 = dy1 - fh
        else:
            fy0 = (dy0 + dy1) / 2.0 - fh / 2.0
        fx0 = max(lx0, min(fx0, lx1 - fw))
        fy0 = max(ly0, min(fy0, ly1 - fh))
        return (int(round(fx0)), int(round(fy0)), int(round(fx0 + fw)), int(round(fy0 + fh)))

    candidates = []
    if desired != (0, 0, 0, 0):
        candidates.append(desired)
    if allowed != desired:
        candidates.append(allowed)
    # Last-resort image bounds only when the plan did not explicitly cap the box.
    if not explicit_allowed:
        candidates.append((2, 2, image_size[0] - 2, image_size[1] - 2))
    # Larger allowed boxes are tried at the base size before shrinking.
    min_scale = max(0.1, min(1.0, min_size / max(base_size, 1.0)))
    scales = [1.0] + [max(min_scale, 1.0 - i * 0.04) for i in range(1, 22)]
    for scale in [s for s in scales if s >= min_scale - 1e-9]:
        for box in candidates:
            hit = fits_in(box, scale)
            if hit:
                layouts, total_h, max_w = hit
                final_box = box
                if box == allowed and box != desired:
                    final_box = expand_around(desired, allowed, max_w, total_h, align, valign)
                elif not explicit_allowed and box != desired:
                    final_box = expand_around(desired, box, max_w, total_h, align, valign)
                return {
                    "spec": spec, "layouts": layouts, "box": final_box, "total_h": total_h,
                    "max_w": max_w, "scale": scale, "rotation": rotation, "fits": True,
                    "expanded": final_box != desired,
                }
    # Honest failure: use the smallest size and report overflow rather than hiding text.
    hit = fits_in(candidates[-1], max(0.1, min_size / max(base_size, 1.0)))
    layouts, total_h, max_w = hit if hit else _measure_layout(spec, target, fontmgr, dims(candidates[-1])[0], min_size / max(base_size, 1.0), rotation)[:3]
    return {
        "spec": spec, "layouts": layouts, "box": candidates[-1], "total_h": total_h,
        "max_w": max_w, "scale": max(0.1, min_size / max(base_size, 1.0)),
        "rotation": rotation, "fits": False, "expanded": candidates[-1] != desired,
    }


def sample_background(image: Any, box: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    x0, y0, x1, y1 = box
    w, h = image.size
    pixels = []
    for y in range(max(0, y0 - 3), min(h, y0)):
        for x in range(max(0, x0), min(w, x1)):
            pixels.append(image.getpixel((x, y)))
    for y in range(min(h, y1), min(h, y1 + 3)):
        for x in range(max(0, x0), min(w, x1)):
            pixels.append(image.getpixel((x, y)))
    for x in range(max(0, x0 - 3), min(w, x0)):
        for y in range(max(0, y0), min(h, y1)):
            pixels.append(image.getpixel((x, y)))
    for x in range(min(w, x1), min(w, x1 + 3)):
        for y in range(max(0, y0), min(h, y1)):
            pixels.append(image.getpixel((x, y)))
    if not pixels:
        return (255, 255, 255, 255)
    # Use RGBA-aware median per channel; ignore fully transparent pixels for colour.
    rgba = []
    for px in pixels:
        if isinstance(px, tuple):
            if len(px) >= 4 and px[3] == 0:
                continue
            rgba.append(tuple(px[:4]) if len(px) >= 4 else (px[0], px[1], px[2], 255))
    if not rgba:
        return (0, 0, 0, 0)
    chans = []
    for i in range(4):
        vals = sorted(p[i] for p in rgba)
        chans.append(vals[len(vals) // 2])
    return tuple(chans)  # type: ignore[return-value]


def erase_old_text(image: Any, target: dict[str, Any], plan_dir: Path, warnings: list[str]) -> None:
    erase = target.get("erase") if isinstance(target.get("erase"), dict) else {}
    if str(erase.get("mode") or target.get("erase_mode") or "box").lower() in {"clean", "none", "skip"}:
        return
    box = _box_xywh(erase.get("box") or target.get("erase_box") or target.get("old_bbox") or target.get("bbox"))
    if box is None:
        raise LabelEditError(f"{target.get('id')}: no erase bbox")
    x, y, w, h = box
    x0, y0, x1, y1 = _clamp_box((x, y, x + w, y + h), *image.size)
    if x1 <= x0 or y1 <= y0:
        return
    color = parse_color(target.get("background_color") or erase.get("color") or erase.get("fill"), None)
    if color is None:
        color = sample_background(image, (x0, y0, x1, y1))
    mode = str(erase.get("mode") or target.get("erase_mode") or "box").lower()
    fill = color if image.mode == "RGBA" else color[:3]
    if mode == "color" or mode == "mask":
        mask = None
        mask_path = _resolve(erase.get("mask"), plan_dir, plan_dir.parent, Path.cwd())
        if mode == "mask" and mask_path:
            mask = Image.open(mask_path).convert("L").crop((x0, y0, x1, y1))
        else:
            old_color = parse_color(erase.get("old_text_color") or target.get("old_text_color"), (0, 0, 0, 255)) or (0, 0, 0, 255)
            tol = int(erase.get("color_tolerance", target.get("color_tolerance", 60)) or 60)
            mask = Image.new("L", (x1 - x0, y1 - y0), 0)
            mp = mask.load()
            src = image.convert("RGB").load()
            for yy in range(y0, y1):
                for xx in range(x0, x1):
                    r, g, b = src[xx, yy]
                    if max(abs(r - old_color[0]), abs(g - old_color[1]), abs(b - old_color[2])) <= tol:
                        mp[xx - x0, yy - y0] = 255
            if erase.get("dilate", True):
                mask = mask.filter(ImageFilter.MaxFilter(3))
        if mask is not None:
            image.paste(fill, (x0, y0, x1, y1), mask)
        else:
            ImageDraw.Draw(image).rectangle([x0, y0, x1, y1], fill=fill)
    elif mode == "inpaint":
        # OpenCV inpainting is optional; without it fall back to a sampled fill.
        try:
            import cv2  # type: ignore
            import numpy as np
            mask = Image.new("L", image.size, 0)
            ImageDraw.Draw(mask).rectangle([x0, y0, x1, y1], fill=255)
            arr = np.asarray(image.convert("RGB"))
            out = cv2.inpaint(arr, np.asarray(mask), 3, cv2.INPAINT_TELEA)
            image.paste(Image.fromarray(out), (0, 0))
        except Exception:
            ImageDraw.Draw(image).rectangle([x0, y0, x1, y1], fill=fill)
            warnings.append(f"{target.get('id')}: inpainting tool unavailable; used sampled background fill.")
    else:
        ImageDraw.Draw(image).rectangle([x0, y0, x1, y1], fill=fill)


def draw_fitted_text(image: Any, target: dict[str, Any], lang: str, fit: dict[str, Any],
                     warnings: list[str]) -> dict[str, Any]:
    padding = float(target.get("padding", 2.0))
    box = fit["box"]
    x0, y0, x1, y1 = box
    box_w, box_h = x1 - x0, y1 - y0
    rotation = int(fit.get("rotation", 0) or 0)
    layout = fit["layouts"]
    align = str(target.get("align") or "center").lower()
    valign = str(target.get("valign") or "center").lower()
    stroke = int(target.get("stroke_width", 0) or 0)
    stroke_color = parse_color(target.get("stroke_color"), (255, 255, 255, 255)) or (255, 255, 255, 255)
    gap = float(target.get("bilingual_gap", 4.0))
    total_h = fit["total_h"] - 2 * padding
    if valign == "top":
        cy = padding
    elif valign == "bottom":
        cy = box_h - padding - total_h
    else:
        cy = (box_h - total_h) / 2.0
    cy = max(padding, cy)
    # Text is rendered into an RGBA temp if rotation is requested.
    use_rotation = rotation % 360 != 0
    if use_rotation and rotation % 180 == 90:
        temp_w, temp_h = box_h, box_w
        temp = Image.new("RGBA", (int(round(temp_w)), int(round(temp_h))), (0, 0, 0, 0))
        draw = ImageDraw.Draw(temp)
        # For 90-degree text, use the swapped internal dimensions.
        cy_rot = ((temp_h - total_h) / 2.0) if valign == "center" else (
            padding if valign == "top" else temp_h - padding - total_h)
        cy_rot = max(padding, cy_rot)
        draw_cy = cy_rot
        for i, block in enumerate(layout):
            text_w = block.width
            for j, line in enumerate(block.lines):
                tx = padding if align == "left" else (temp_w - padding - text_w if align == "right" else (temp_w - text_w) / 2.0)
                ty = draw_cy + j * block.line_height
                try:
                    draw.text((tx, ty), line, font=block.font, fill=block.color, anchor="la",
                              stroke_width=stroke, stroke_fill=stroke_color)
                except Exception:
                    draw.text((tx, ty), line, font=block.font, fill=block.color[:3], anchor="la")
            draw_cy += block.height + (gap if i < len(layout) - 1 else 0.0)
        # PIL's positive angle is counter-clockwise; use that convention for
        # the plan's rotation field as well.
        angle = 90 if rotation % 360 == 90 else -90
        rotated = temp.rotate(angle, expand=True)
        image.paste(rotated, (int(round(x0)), int(round(y0))), rotated)
        return {"box": [x0, y0, x1, y1], "rotation": rotation}
    if use_rotation:
        temp = Image.new("RGBA", (int(round(box_w)), int(round(box_h))), (0, 0, 0, 0))
        draw = ImageDraw.Draw(temp)
        draw_cy = cy
        for i, block in enumerate(layout):
            text_w = block.width
            for j, line in enumerate(block.lines):
                tx = padding if align == "left" else (box_w - padding - text_w if align == "right" else (box_w - text_w) / 2.0)
                ty = draw_cy + j * block.line_height
                try:
                    draw.text((tx, ty), line, font=block.font, fill=block.color, anchor="la",
                              stroke_width=stroke, stroke_fill=stroke_color)
                except Exception:
                    draw.text((tx, ty), line, font=block.font, fill=block.color[:3], anchor="la")
            draw_cy += block.height + (gap if i < len(layout) - 1 else 0.0)
        temp = temp.rotate(rotation, expand=rotation % 180 != 0)
        image.paste(temp, (int(round(x0 if rotation % 180 else x0)), int(round(y0 if rotation % 180 else y0))), temp)
        return {"box": [x0, y0, x1, y1], "rotation": rotation}
    draw = ImageDraw.Draw(image)
    draw_cy = y0 + cy
    for i, block in enumerate(layout):
        text_w = block.width
        for j, line in enumerate(block.lines):
            if align == "left":
                tx = x0 + padding
            elif align == "right":
                tx = x1 - padding - text_w
            else:
                tx = x0 + (box_w - text_w) / 2.0
            ty = draw_cy + j * block.line_height
            try:
                draw.text((tx, ty), line, font=block.font, fill=block.color, anchor="la",
                          stroke_width=stroke, stroke_fill=stroke_color)
            except Exception:
                draw.text((tx, ty), line, font=block.font, fill=block.color[:3], anchor="la")
        draw_cy += block.height + (gap if i < len(layout) - 1 else 0.0)
    return {"box": [x0, y0, x1, y1], "rotation": rotation}


def _resolve_box_paths(value: Any, plan_dir: Path, out_dir: Path) -> Path:
    p = Path(str(value)).expanduser()
    if not p.is_absolute():
        p = (out_dir / p) if not (plan_dir / p).exists() else (plan_dir / p)
    return p.resolve()


def render_plan(plan: dict[str, Any], plan_path: Path, case: dict[str, Any] | None,
                out_dir: Path, case_path: Path | None = None) -> dict[str, Any]:
    if not PIL_AVAILABLE:
        raise LabelEditError("Pillow is required")
    plan_dir = plan_path.parent
    case_dir = case_path.parent if case_path else plan_path.parent
    source_path = _resolve(plan.get("source_image") or plan.get("image") or plan.get("figure"),
                           plan_dir, case_dir, Path("/input"), Path.cwd())
    if source_path is None:
        raise LabelEditError("source_image not found; set an absolute or plan-relative path")
    source = ImageOps.exif_transpose(Image.open(source_path)).convert("RGBA")
    source_size = source.size
    fontmgr = FontManager(plan, plan_dir, [case_dir, Path("/input")])
    source_lang = normalize_lang(plan.get("source_language") or "en")
    outputs = plan.get("outputs") or []
    if isinstance(outputs, dict):
        outputs = list(outputs.values())
    if not outputs:
        outputs = [{"id": "output", "language": plan.get("target_language") or plan.get("language") or "en",
                    "path": f"{source_path.stem}_{plan.get('target_language') or plan.get('language') or 'en'}.png"}]
    targets = plan.get("targets") or plan.get("labels") or []
    if isinstance(targets, dict):
        targets = list(targets.values())
    targets = [t for t in targets if isinstance(t, dict)]
    if not targets:
        raise LabelEditError("plan has no targets/labels")
    # Inherit top-level font defaults so a plan can omit repeated font blocks.
    default_font = plan.get("font_defaults") if isinstance(plan.get("font_defaults"), dict) else {}
    for t in targets:
        tf = t.get("font")
        if isinstance(tf, dict):
            t["font"] = {**default_font, **tf}
        elif isinstance(tf, str):
            t["font"] = {**default_font, "file": tf}
        else:
            t["font"] = dict(default_font)
    warnings: list[str] = []
    render_outputs = []
    output_languages = []
    for out_spec in outputs:
        if not isinstance(out_spec, dict):
            continue
        language = normalize_lang(out_spec.get("language") or out_spec.get("lang") or out_spec.get("target_language"))
        output_languages.append(language)
        out_id = str(out_spec.get("id") or language)
        out_path = out_dir / str(out_spec.get("path") or out_spec.get("file") or f"outputs/{out_id}.png")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        base_value = out_spec.get("base_image") or plan.get("clean_base")
        base_path = _resolve(base_value, plan_dir, case_dir, Path("/input"), out_dir, Path.cwd()) if base_value else None
        base_mask_value = out_spec.get("base_mask") or plan.get("clean_mask")
        base_mask_path = _resolve(base_mask_value, plan_dir, case_dir, Path("/input"), out_dir, Path.cwd()) if base_mask_value else None
        if base_path:
            clean = Image.open(base_path).convert("RGBA")
            if clean.size != source_size:
                raise LabelEditError(f"base image for '{out_id}' is {clean.size}, expected source {source_size}")
            if base_mask_path:
                mask_image = Image.open(base_mask_path).convert("L")
                if mask_image.size != source_size:
                    raise LabelEditError(f"base mask for '{out_id}' is {mask_image.size}, expected source {source_size}")
                image = source.copy()
                image.paste(clean, (0, 0), mask_image)
            else:
                image = clean
        else:
            image = source.copy()
        output_warnings: list[str] = []
        # Erase old labels unless an externally cleaned base was supplied.
        if not base_path:
            for t in targets:
                try:
                    erase_old_text(image, t, plan_dir, output_warnings)
                except Exception as exc:
                    raise LabelEditError(f"{t.get('id')}: erasing old text failed: {exc}") from exc
        fitted_targets = []
        for t in targets:
            lang = language
            fit = fit_text(t, lang, fontmgr, source_size)
            if not fit["fits"]:
                output_warnings.append(
                    f"{t.get('id')}: text did not fit even at minimum font size / available boxes; "
                    "enlarge allowed_box or reduce text."
                )
            placed = draw_fitted_text(image, t, lang, fit, output_warnings)
            keepouts = t.get("keepouts") or t.get("protected_boxes") or []
            for ko in keepouts:
                kbox = _box(ko)
                if kbox and _intersect_ok(tuple(int(v) for v in placed["box"]), kbox):
                    output_warnings.append(f"{t.get('id')}: text box overlaps a protected graphic region {list(kbox)}.")
            fitted_targets.append({
                "id": t.get("id"),
                "old_text": t.get("old_text") or t.get("source_text") or "",
                "new_text": " ".join(b.text for b in fit["layouts"]),
                "language": lang,
                "font_size": round(float(fit["layouts"][0].size), 2) if fit["layouts"] else None,
                "font_size_scale": round(float(fit["scale"]), 3),
                "line_count": sum(len(b.lines) for b in fit["layouts"]),
                "box": [round(v, 2) for v in placed["box"]],
                "rotation": placed["rotation"],
                "fit": "ok" if fit["fits"] else "overflow",
            })
        if str(out_path.suffix).lower() in {".jpg", ".jpeg"}:
            image.convert("RGB").save(out_path, "JPEG", quality=95, subsampling=0)
        else:
            image.save(out_path, "PNG")
        render_outputs.append({
            "id": out_id, "language": language, "path": str(out_path), "targets": fitted_targets,
            "base_image_used": str(base_path) if base_path else None,
            "base_mask_used": str(base_mask_path) if base_mask_path else None,
            "warnings": output_warnings,
        })
        warnings.extend(output_warnings)
    language_set = sorted(set(output_languages))
    report = {
        "schema_version": "label-edit-render/v1",
        "case_id": plan.get("case_id") or (case or {}).get("case_id"),
        "source": str(source_path),
        "source_size": list(source_size),
        "source_language": source_lang,
        "targets": [
            {"id": t.get("id"), "old_text": t.get("old_text") or t.get("source_text") or "",
             "texts": t.get("texts") or {}}
            for t in targets
        ],
        "outputs": render_outputs,
        "target_languages": language_set,
        "warnings": list(dict.fromkeys(warnings)),
        "font_fallbacks": list(dict.fromkeys(fontmgr.warnings)),
    }
    write_json(out_dir / "render_report.json", report)
    return report
