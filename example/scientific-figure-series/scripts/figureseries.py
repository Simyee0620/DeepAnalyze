#!/usr/bin/env python3
"""Core helpers for the scientific-figure-series Skill.

The renderer deliberately keeps exact scientific text, node counts, orientation
and graph topology in editable SVG/vector layout.  Raster image assets (for
example assets made by a text-to-image model) are only used as object artwork.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import math
import mimetypes
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

try:
    from PIL import Image, ImageDraw, ImageFont, ImageOps
    PIL_AVAILABLE = True
except Exception:  # pragma: no cover - the runtime usually has Pillow
    Image = ImageDraw = ImageFont = ImageOps = None
    PIL_AVAILABLE = False

try:
    import cairosvg
    CAIROSVG_AVAILABLE = True
except Exception:  # pragma: no cover
    cairosvg = None
    CAIROSVG_AVAILABLE = False

try:
    import numpy as np
    NUMPY_AVAILABLE = True
except Exception:  # pragma: no cover
    np = None
    NUMPY_AVAILABLE = False


class FigureSeriesError(RuntimeError):
    pass


IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff", ".svg"}
SVG_EXTS = {".svg"}
MIME_BY_EXT = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".gif": "image/gif",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".svg": "image/svg+xml",
}


def load_json(path: str | Path) -> Any:
    p = Path(path)
    # Tolerate a UTF-8 BOM from Windows tools / exported task files.
    return json.loads(p.read_text(encoding="utf-8-sig"))


def write_json(path: str | Path, data: Any) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def deep_copy(obj: Any) -> Any:
    return json.loads(json.dumps(obj, ensure_ascii=False))


def as_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except Exception:
        return default


def as_int(value: Any, default: int = 0) -> int:
    try:
        return int(round(float(value)))
    except Exception:
        return default


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _safe_name(value: str) -> str:
    value = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value))
    value = value.strip("._")
    return value or "asset"


def _has_cjk(text: str) -> bool:
    for ch in str(text or ""):
        code = ord(ch)
        if 0x3400 <= code <= 0x9FFF or 0xF900 <= code <= 0xFAFF or 0x3040 <= code <= 0x30FF:
            return True
    return False


def _xml(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _fmt(value: float) -> str:
    if abs(value - round(value)) < 1e-6:
        return str(int(round(value)))
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _mime_for(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in MIME_BY_EXT:
        return MIME_BY_EXT[ext]
    return mimetypes.guess_type(str(path))[0] or "application/octet-stream"


def _sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _resolve_file(value: str | Path, *search_dirs: Path) -> Path | None:
    p = Path(str(value)).expanduser()
    candidates = []
    if p.is_absolute():
        candidates.append(p)
    else:
        candidates.append(p)
        for d in search_dirs:
            candidates.append(Path(d) / p)
    for c in candidates:
        try:
            if c.exists() and c.is_file():
                return c.resolve()
        except Exception:
            continue
    return None


@dataclass
class FontChoice:
    font: Any
    file: str | None
    fallback: bool = False


class Style:
    """A resolved style configuration and its font resolver."""

    def __init__(self, config: dict[str, Any], style_dir: str | Path):
        if not isinstance(config, dict):
            raise FigureSeriesError("style_config must be a JSON object")
        self.config = config
        self.dir = Path(style_dir).resolve()
        self.palette = config.get("palette") or {}
        self.typography = config.get("typography") or {}
        self.node_style = config.get("node") or {}
        self.panel_style = config.get("panel") or {}
        self.connector_style = config.get("connectors") or {}
        self.layout_style = config.get("layout") or {}
        self.canvas = config.get("canvas") or {}
        self.font_files = self._resolve_font_list(self.typography.get("font_files") or [])
        self.bold_font_files = self._resolve_font_list(self.typography.get("bold_font_files") or [])
        self.cjk_font_files = self._resolve_font_list(self.typography.get("cjk_font_files") or [])
        self.cjk_bold_font_files = self._resolve_font_list(self.typography.get("cjk_bold_font_files") or [])
        # Add safe, common fallbacks when a case's style only names a family.
        self.font_files.extend([p for p in [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
            "C:/Windows/Fonts/arial.ttf",
            "C:/Windows/Fonts/msyh.ttc",
        ] if Path(p).exists() and p not in self.font_files])
        self.bold_font_files.extend([p for p in [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "C:/Windows/Fonts/msyhbd.ttc",
        ] if Path(p).exists() and p not in self.bold_font_files])
        self.cjk_font_files.extend([p for p in [
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
            "C:/Windows/Fonts/msyh.ttc",
            "C:/Windows/Fonts/NotoSansSC-VF.ttf",
        ] if Path(p).exists() and p not in self.cjk_font_files])
        self.cjk_bold_font_files.extend([p for p in [
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
            "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
            "C:/Windows/Fonts/msyhbd.ttc",
        ] if Path(p).exists() and p not in self.cjk_bold_font_files])
        self._font_cache: dict[tuple[str, int], Any] = {}
        self.font_warnings: list[str] = []
        self.svg_font_family = (
            self.typography.get("svg_font_family")
            or self.typography.get("font_family")
            or "Arial, Helvetica, sans-serif"
        )

    def _resolve_font_list(self, values: Iterable[Any]) -> list[str]:
        result = []
        for value in values:
            if not value:
                continue
            p = Path(str(value)).expanduser()
            if not p.is_absolute():
                p = self.dir / p
            if p.exists() and p.is_file():
                result.append(str(p.resolve()))
        return result

    def color(self, value: Any, default: str | None = None) -> str | None:
        if value is None:
            return default
        s = str(value)
        if not s:
            return default
        if s.lower() in {"none", "transparent"}:
            return "none"
        if s.startswith("#"):
            return s
        if s in self.palette:
            return str(self.palette[s])
        named = {"white": "#FFFFFF", "black": "#000000"}
        if s.lower() in named:
            return named[s.lower()]
        return s

    def role(self, name: str) -> dict[str, Any]:
        roles = self.typography.get("roles") or {}
        return roles.get(name) or roles.get("body") or {"size": 20, "weight": "normal"}

    def role_size(self, name: str) -> float:
        return as_float(self.role(name).get("size"), 20.0)

    def role_weight(self, name: str) -> str:
        return str(self.role(name).get("weight") or "normal")

    def line_height(self, role: str) -> float:
        lh = as_float(self.typography.get("line_height"), 1.25)
        return max(1.0, self.role_size(role)) * max(0.9, lh)

    def _is_bold(self, role: str, weight: str | None) -> bool:
        w = str(weight or self.role_weight(role)).lower()
        return w in {"bold", "semibold", "600", "700", "800", "900"}

    def _pick_font_file(self, text: str, bold: bool) -> str | None:
        cjk = _has_cjk(text)
        if cjk:
            lists = [self.cjk_bold_font_files if bold else self.cjk_font_files,
                     self.cjk_font_files, self.bold_font_files if bold else self.font_files]
        else:
            lists = [self.bold_font_files if bold else self.font_files,
                     self.cjk_bold_font_files if bold else self.cjk_font_files,
                     self.font_files]
        for entries in lists:
            for entry in entries or []:
                if Path(entry).exists():
                    return entry
        return None

    def load_font(self, role: str, text: str = "", weight: str | None = None, scale: float = 1.0):
        if not PIL_AVAILABLE:
            raise FigureSeriesError("Pillow is required to render PNG previews and measure fonts")
        bold = self._is_bold(role, weight)
        file = self._pick_font_file(text, bold)
        size = max(1, int(round(self.role_size(role) * scale)))
        key = (file or "__default__", size)
        if key in self._font_cache:
            font = self._font_cache[key]
            return FontChoice(font=font, file=file, fallback=file is None)
        if file:
            try:
                font = ImageFont.truetype(file, size)
            except Exception:
                font = ImageFont.load_default()
                file = None
        else:
            font = ImageFont.load_default()
        self._font_cache[key] = font
        if file is None and "No usable font file" not in self.font_warnings:
            self.font_warnings.append("No usable font file was found; Pillow's default font was used.")
        return FontChoice(font=font, file=file, fallback=file is None)

    def measure(self, role: str, text: str, scale: float = 1.0) -> float:
        if not text:
            return 0.0
        choice = self.load_font(role, text, scale=scale)
        try:
            return float(choice.font.getlength(str(text)))
        except Exception:
            return len(str(text)) * self.role_size(role) * 0.55 * scale

    def _tokens(self, text: str) -> list[str]:
        tokens: list[str] = []
        buf = ""
        for ch in str(text):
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
        return tokens

    def wrap(self, role: str, text: str, max_width: float) -> list[str]:
        """Wrap text into lines, preserving explicit newlines.

        Line breaks are computed once and reused for both SVG and PNG, so the
        two outputs have the same visible labels even when their fonts differ.
        """
        raw = str(text if text is not None else "").replace("\r\n", "\n").replace("\r", "\n")
        if not raw:
            return []
        max_width = max(1.0, float(max_width))
        result: list[str] = []
        for paragraph in raw.split("\n"):
            if paragraph == "":
                result.append("")
                continue
            current = ""
            for token in self._tokens(paragraph):
                if token.isspace():
                    if current and not current.endswith(" "):
                        current += " "
                    continue
                candidate = current + token
                if self.measure(role, candidate, scale=1.0) <= max_width or not current:
                    if self.measure(role, token, scale=1.0) <= max_width:
                        current = candidate
                    else:
                        # a single token is wider than the available line
                        part = ""
                        for ch in token:
                            test = part + ch
                            if self.measure(role, test, scale=1.0) <= max_width or not part:
                                part = test
                            else:
                                if part:
                                    result.append(part)
                                part = ch
                        current = part
                else:
                    if current.strip():
                        result.append(current.rstrip())
                    current = token
            if current.strip() or not result:
                result.append(current.rstrip())
        return result

    def text_primitive(self, role: str, lines: list[str], x: float, y: float,
                       align: str = "left", color: str | None = None,
                       weight: str | None = None, line_height: float | None = None) -> dict[str, Any]:
        size = self.role_size(role)
        return {
            "type": "text",
            "role": role,
            "x": x,
            "y": y,
            "lines": list(lines),
            "size": size,
            "weight": weight or self.role_weight(role),
            "color": self.color(color if color is not None else "ink", "#1F2937"),
            "align": align,
            "line_height": line_height if line_height is not None else self.line_height(role),
        }


def _normalize_asset_map(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    raw = data.get("assets")
    if raw is None:
        raw = data.get("objects")
    if raw is None:
        raw = {}
    if isinstance(raw, list):
        result = {}
        for i, entry in enumerate(raw):
            if not isinstance(entry, dict):
                continue
            ident = str(entry.get("id") or entry.get("asset_id") or entry.get("object_id") or f"asset-{i + 1}")
            result[ident] = entry
        return result
    if not isinstance(raw, dict):
        return {}
    return {str(k): (v if isinstance(v, dict) else {"file": str(v)}) for k, v in raw.items()}


def prepare_asset_map(asset_data: dict[str, Any], asset_map_dir: Path, plan_dir: Path,
                      out_dir: Path) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Copy raster/svg assets to the output and return a portable map.

    Rendering uses the original resolved paths; the returned output map points
    at portable ``assets/<filename>`` copies.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    assets_dir = out_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    out_map = deep_copy(asset_data)
    assets = _normalize_asset_map(asset_data)
    output_assets = _normalize_asset_map(out_map)
    used_names: set[str] = set()
    for ident, entry in assets.items():
        entry_out = output_assets.get(ident)
        if entry_out is None:
            entry_out = {}
            output_assets[ident] = entry_out
        for key in ("file", "svg_file", "image", "path"):
            value = entry.get(key)
            if not value:
                continue
            source = _resolve_file(str(value), asset_map_dir, plan_dir)
            if source is None:
                raise FigureSeriesError(f"Asset '{ident}' file not found: {value}")
            ext = source.suffix.lower() or ".png"
            base = _safe_name(ident) + "__" + _safe_name(source.stem) + ext
            candidate = base
            idx = 2
            while candidate in used_names:
                candidate = f"{_safe_name(ident)}__{_safe_name(source.stem)}_{idx}{ext}"
                idx += 1
            used_names.add(candidate)
            target = assets_dir / candidate
            if source.resolve() != target.resolve():
                shutil.copy2(source, target)
            entry_out[key] = f"assets/{candidate}"
            entry_out.setdefault("source_file", str(source))
            entry_out.setdefault("source_sha256", _sha256_file(source))
    if "assets" in out_map or "objects" not in out_map:
        out_map["assets"] = output_assets
    else:
        out_map["objects"] = output_assets
    return out_map, assets


@dataclass
class AssetInfo:
    id: str
    meta: dict[str, Any]
    file: Path | None = None
    svg_file: Path | None = None
    vector: dict[str, Any] | None = None

    @property
    def kind(self) -> str:
        if self.vector is not None:
            return "vector"
        if self.svg_file is not None:
            return "svg"
        if self.file is not None:
            return "raster"
        return "missing"


def resolve_assets(asset_data: dict[str, Any], asset_map_dir: Path, plan_dir: Path) -> dict[str, AssetInfo]:
    assets = _normalize_asset_map(asset_data)
    result: dict[str, AssetInfo] = {}
    for ident, entry in assets.items():
        vector = entry.get("vector") if isinstance(entry.get("vector"), dict) else None
        raster = None
        svg = None
        for key in ("file", "image", "path"):
            value = entry.get(key)
            if value:
                raster = _resolve_file(str(value), asset_map_dir, plan_dir)
                if raster is not None:
                    break
        for key in ("svg_file",):
            value = entry.get(key)
            if value:
                svg = _resolve_file(str(value), asset_map_dir, plan_dir)
                if svg is not None:
                    break
        if raster is not None and raster.suffix.lower() in SVG_EXTS:
            svg = raster
            rgb = None
        result[ident] = AssetInfo(id=ident, meta=entry, file=raster, svg_file=svg, vector=vector)
    return result


class SceneBuilder:
    def __init__(self, figure: dict[str, Any], style: Style, assets: dict[str, AssetInfo],
                 warnings: list[str]):
        self.figure = figure
        self.style = style
        self.assets = assets
        self.warnings = warnings
        self.primitives: list[dict[str, Any]] = []
        self.node_records: list[dict[str, Any]] = []
        self.edge_records: list[dict[str, Any]] = []
        self.overflow: list[str] = []
        self.width = as_float(figure.get("width"), as_float(style.canvas.get("width"), 1600.0))
        self.height = as_float(figure.get("height"), as_float(style.canvas.get("height"), 1000.0))
        if self.width <= 0 or self.height <= 0:
            raise FigureSeriesError("Figure width/height must be positive")
        self.margin = as_float(style.layout_style.get("canvas_padding"), 36.0)
        self.bg = style.color(style.canvas.get("background"), "#FFFFFF") or "#FFFFFF"

    # ---------- primitive helpers ----------
    def _add(self, primitive: dict[str, Any]) -> None:
        self.primitives.append(primitive)

    def _add_rect(self, x: float, y: float, w: float, h: float, fill: Any = None,
                  stroke: Any = None, sw: float = 1.0, radius: float = 0.0) -> None:
        self._add({
            "type": "rect", "x": x, "y": y, "w": max(0.0, w), "h": max(0.0, h),
            "fill": self.style.color(fill) if fill is not None else None,
            "stroke": self.style.color(stroke) if stroke is not None else None,
            "sw": sw, "radius": radius,
        })

    def _add_text(self, text: str, role: str, x: float, y: float, max_width: float,
                  align: str = "left", color: Any = None, weight: str | None = None,
                  line_height: float | None = None) -> list[str]:
        lines = self.style.wrap(role, str(text or ""), max_width)
        if lines:
            self._add(self.style.text_primitive(role, lines, x, y, align=align,
                                                color=color, weight=weight, line_height=line_height))
        return lines

    def _add_image(self, path: Path, x: float, y: float, w: float, h: float) -> None:
        self._add({"type": "image", "path": str(path), "x": x, "y": y, "w": max(0.0, w), "h": max(0.0, h),
                   "mime": _mime_for(path)})

    def _add_vector(self, asset: AssetInfo, x: float, y: float, w: float, h: float) -> None:
        if asset.vector is None:
            return
        self._add({"type": "vector", "asset_id": asset.id, "vector": asset.vector,
                   "x": x, "y": y, "w": max(0.0, w), "h": max(0.0, h)})

    def _add_icon(self, asset: AssetInfo, x: float, y: float, w: float, h: float) -> None:
        if w <= 0 or h <= 0:
            return
        if asset.kind == "vector":
            self._add_vector(asset, x, y, w, h)
        elif asset.kind == "svg":
            if asset.svg_file is not None:
                self._add_image(asset.svg_file, x, y, w, h)
        elif asset.kind == "raster":
            if asset.file is not None:
                self._add_image(asset.file, x, y, w, h)
        else:
            raise FigureSeriesError(f"Asset '{asset.id}' has no usable file or vector drawing")

    def _add_count_badge(self, node_x: float, node_y: float, node_w: float, padding: float, count: int) -> None:
        text = f"×{count}"
        role = "badge"
        size = self.style.role_size(role)
        tw = self.style.measure(role, text)
        bw = max(32.0, tw + 14.0)
        bh = max(24.0, size + 8.0)
        bx = node_x + node_w - padding - bw
        by = node_y + padding - 2.0
        self._add_rect(bx, by, bw, bh, fill=self.style.color("accent"), stroke=None, sw=0, radius=8)
        self._add_text(text, role, bx + bw / 2.0, by + 2.0, bw - 6.0, align="center", color="ink")

    # ---------- panel/layout ----------
    def build(self) -> dict[str, Any]:
        title = self.figure.get("title")
        title_band = 0.0
        title_lines: list[str] = []
        if title:
            title_lines = self.style.wrap("title", str(title), max(1.0, self.width - 2 * self.margin))
            title_h = len(title_lines) * self.style.line_height("title")
            title_band = max(as_float(self.style.layout_style.get("title_band"), 82.0), title_h + 18.0)
        content_x = self.margin
        content_y = self.margin + title_band
        content_w = max(1.0, self.width - 2 * self.margin)
        content_h = max(1.0, self.height - content_y - self.margin)

        panels = self._prepare_panels(content_x, content_y, content_w, content_h)
        if title_lines:
            self._add_text(str(title), "title", self.width / 2.0, self.margin, self.width - 2 * self.margin,
                           align="center", color="ink")
        for panel in panels:
            self._build_panel(panel)
        self._build_legend(self.figure.get("legend"), content_x, content_y, content_w, content_h)

        # Figure-level text blocks are in canvas coordinates.
        for idx, spec in enumerate(self.figure.get("texts") or []):
            if not isinstance(spec, dict):
                continue
            text = str(spec.get("text") or spec.get("label") or "")
            if not text:
                continue
            role = str(spec.get("role") or spec.get("style") or "caption")
            x = as_float(spec.get("x"), self.margin)
            y = as_float(spec.get("y"), self.margin)
            max_width = as_float(spec.get("width") or spec.get("max_width"), self.width - 2 * self.margin)
            align = str(spec.get("align") or "left")
            color = spec.get("color") or "ink"
            self._add_text(text, role, x, y, max_width, align=align, color=color)

        summary = {
            "figure_id": self.figure.get("id"),
            "width": self.width,
            "height": self.height,
            "title": title or "",
            "nodes": self.node_records,
            "edges": self.edge_records,
            "node_count": len(self.node_records),
            "edge_count": len(self.edge_records),
            "label_overflow": self.overflow,
            "title_lines": title_lines,
        }
        return {
            "width": self.width,
            "height": self.height,
            "background": self.bg,
            "primitives": self.primitives,
            "summary": summary,
        }

    def _prepare_panels(self, content_x: float, content_y: float,
                        content_w: float, content_h: float) -> list[dict[str, Any]]:
        raw_panels = self.figure.get("panels")
        if not raw_panels:
            return [{
                "id": "main",
                "chrome": False,
                "nodes": self.figure.get("nodes") or [],
                "edges": self.figure.get("edges") or [],
                "texts": self.figure.get("texts") or [],
                "x": content_x, "y": content_y, "w": content_w, "h": content_h,
                "label": "", "title": "",
            }]
        panels = []
        for i, p in enumerate(raw_panels):
            if not isinstance(p, dict):
                p = {}
            q = deep_copy(p)
            q.setdefault("id", f"panel-{i + 1}")
            q.setdefault("chrome", True)
            q.setdefault("nodes", [])
            q.setdefault("edges", [])
            q.setdefault("texts", [])
            panels.append(q)
        complete = all(all(k in p for k in ("x", "y", "w", "h")) for p in panels)
        if complete:
            return panels
        n = len(panels)
        if n == 0:
            return []
        panel_layout = str(self.figure.get("panel_layout") or "").lower()
        explicit_cols = self.figure.get("panel_cols")
        explicit_rows = self.figure.get("panel_rows")
        if explicit_cols is not None:
            cols = as_int(explicit_cols, 2 if n > 1 else 1)
        elif panel_layout == "horizontal":
            cols = n
        elif panel_layout == "vertical":
            cols = 1
        elif explicit_rows is not None:
            rows_hint = max(1, as_int(explicit_rows, 1))
            cols = max(1, int(math.ceil(n / rows_hint)))
        else:
            cols = as_int(self.style.layout_style.get("panel_cols"), 2 if n > 1 else 1)
        cols = max(1, min(n, cols))
        rows = int(math.ceil(n / cols))
        gap = as_float(self.style.layout_style.get("panel_gap"), 28.0)
        pw = max(1.0, (content_w - gap * (cols - 1)) / cols)
        ph = max(1.0, (content_h - gap * (rows - 1)) / rows)
        for i, p in enumerate(panels):
            r, c = divmod(i, cols)
            p["x"] = content_x + c * (pw + gap)
            p["y"] = content_y + r * (ph + gap)
            p["w"] = pw
            p["h"] = ph
        return panels

    def _build_panel(self, panel: dict[str, Any]) -> None:
        x, y, w, h = (as_float(panel.get(k)) for k in ("x", "y", "w", "h"))
        if w <= 0 or h <= 0:
            return
        chrome = bool(panel.get("chrome", True))
        panel_padding = as_float(self.style.panel_style.get("padding"), 20.0)
        label = str(panel.get("label") or "")
        title = str(panel.get("title") or "")
        header_h = 0.0
        label_lines: list[str] = []
        title_lines: list[str] = []
        label_width = 0.0
        if label or title:
            label_lines = self.style.wrap("panel_label", label, max(1.0, w - 2 * panel_padding)) if label else []
            label_width = max([self.style.measure("panel_label", ln) for ln in label_lines] or [0.0])
            title_width = max(1.0, w - 2 * panel_padding - (label_width + 12.0 if label else 0.0))
            title_lines = self.style.wrap("panel_title", title, title_width) if title else []
            max_lines_h = max(
                (len(label_lines) * self.style.line_height("panel_label")) if label_lines else 0.0,
                (len(title_lines) * self.style.line_height("panel_title")) if title_lines else 0.0,
            )
            header_h = max(as_float(self.style.layout_style.get("panel_header_height"), 46.0),
                           max_lines_h + 10.0) if (label_lines or title_lines) else 0.0
        if chrome:
            self._add_rect(x, y, w, h,
                           fill=panel.get("fill") or self.style.panel_style.get("fill"),
                           stroke=panel.get("stroke") or self.style.panel_style.get("stroke"),
                           sw=as_float(panel.get("stroke_width"), as_float(self.style.panel_style.get("stroke_width"), 1.5)),
                           radius=as_float(panel.get("radius"), as_float(self.style.panel_style.get("radius"), 16.0)))
        if label_lines:
            self._add_text(label, "panel_label", x + panel_padding, y + panel_padding,
                           max(1.0, w - 2 * panel_padding), color=panel.get("label_color") or self.style.panel_style.get("label_color") or "primary",
                           weight=None)
        if title_lines:
            tx = x + panel_padding + label_width + (12.0 if label else 0.0)
            self._add_text(title, "panel_title", tx, y + panel_padding,
                           max(1.0, w - 2 * panel_padding - label_width - (12.0 if label else 0.0)),
                           color=panel.get("title_color") or self.style.panel_style.get("title_color") or "ink")
        inner = {
            "x": x + panel_padding,
            "y": y + panel_padding + header_h,
            "w": max(1.0, w - 2 * panel_padding),
            "h": max(1.0, h - 2 * panel_padding - header_h),
        }
        nodes = panel.get("nodes") or []
        if isinstance(nodes, dict):
            nodes = list(nodes.values())
        nodes = [deep_copy(n) if isinstance(n, dict) else {} for n in nodes]
        if not nodes:
            # still render standalone texts in an empty panel
            self._build_panel_texts(panel, inner)
            return
        # Assign stable IDs before auto-layout and edges.
        seen_ids: set[str] = set()
        for i, node in enumerate(nodes):
            if not node.get("id"):
                node["id"] = f"{panel.get('id', 'panel')}-n{i + 1}"
            nid = str(node["id"])
            while nid in seen_ids:
                nid = nid + "-b"
            seen_ids.add(nid)
            node["id"] = nid
            node["_panel_id"] = str(panel.get("id"))
        node_infos = self._place_nodes(nodes, panel, inner)
        edges = panel.get("edges") or []
        if isinstance(edges, dict):
            edges = list(edges.values())
        self._build_edges(node_infos, edges, inner, str(panel.get("id")))
        for info in node_infos:
            self._build_node(info, panel, inner)
        self._build_panel_texts(panel, inner)
        self._build_legend(panel.get("legend"), inner["x"], inner["y"], inner["w"], inner["h"])

    def _build_panel_texts(self, panel: dict[str, Any], inner: dict[str, float]) -> None:
        for spec in panel.get("texts") or []:
            if not isinstance(spec, dict):
                continue
            text = str(spec.get("text") or spec.get("label") or "")
            if not text:
                continue
            role = str(spec.get("role") or spec.get("style") or "caption")
            x = as_float(spec.get("x"), 0.0)
            y = as_float(spec.get("y"), 0.0)
            max_width = as_float(spec.get("width") or spec.get("max_width"), inner["w"] - x)
            self._add_text(text, role, inner["x"] + x, inner["y"] + y, max(1.0, max_width),
                           align=str(spec.get("align") or "left"),
                           color=spec.get("color") or "ink")

    def _build_legend(self, spec: Any, area_x: float, area_y: float,
                      area_w: float, area_h: float) -> None:
        """Draw an optional figure/panel legend without making it a content node."""
        if not spec:
            return
        if isinstance(spec, list):
            spec = {"items": spec}
        if not isinstance(spec, dict):
            return
        items = [i for i in (spec.get("items") or []) if isinstance(i, dict)]
        if not items:
            return
        padding = 12.0
        icon_size = 24.0
        icon_gap = 10.0
        label_role = "caption"
        label_lh = self.style.line_height(label_role)
        label_size = self.style.role_size(label_role)
        row_h = max(30.0, label_size * 1.45)
        title = str(spec.get("title") or "")
        title_lines = self.style.wrap("body", title, max(1.0, area_w - 2 * padding)) if title else []
        title_lh = self.style.line_height("body")
        title_h = (len(title_lines) * title_lh + 6.0) if title_lines else 0.0
        # Estimate a box from labels when the scene did not dictate geometry.
        max_label_w = 0.0
        for item in items:
            label = str(item.get("label") or item.get("text") or "")
            if label:
                max_label_w = max(max_label_w, self.style.measure(label_role, label))
        min_w = max(110.0, padding * 2 + icon_size + icon_gap + max_label_w)
        title_w = max([self.style.measure("body", ln) for ln in title_lines] or [0.0])
        min_w = max(min_w, padding * 2 + title_w)
        need_h = padding * 2 + title_h + row_h * len(items)
        has_geometry = all(spec.get(k) is not None for k in ("x", "y", "w", "h"))
        if has_geometry:
            lx = area_x + as_float(spec.get("x"))
            ly = area_y + as_float(spec.get("y"))
            lw = max(1.0, as_float(spec.get("w")))
            lh = max(1.0, as_float(spec.get("h")))
        elif spec.get("x") is not None and spec.get("y") is not None:
            lx = area_x + as_float(spec.get("x"))
            ly = area_y + as_float(spec.get("y"))
            lw = as_float(spec.get("w"), min(area_w, min_w))
            lh = as_float(spec.get("h"), need_h)
        else:
            lw = min(area_w, min_w)
            lh = min(area_h, need_h)
            lx = area_x + area_w - lw - 10.0
            ly = area_y + area_h - lh - 10.0
        if lw <= 0 or lh <= 0:
            return
        for rec in self.node_records:
            try:
                rx, ry, rw, rh = float(rec["x"]), float(rec["y"]), float(rec["w"]), float(rec["h"])
            except Exception:
                continue
            if lx < rx + rw and lx + lw > rx and ly < ry + rh and ly + lh > ry:
                self.warnings.append(
                    f"Legend '{title or 'legend'}' overlaps node '{rec.get('id')}'; reposition it explicitly."
                )
                break
        self._add_rect(lx, ly, lw, lh, fill=spec.get("fill") or "surface",
                       stroke=spec.get("stroke") or "border", sw=1.2, radius=8)
        cy = ly + padding
        if title_lines:
            self._add_text(title, "body", lx + padding, cy, lw - 2 * padding, color="ink")
            cy += title_h
        for item in items:
            if cy + row_h > ly + lh + 1.0:
                self.overflow.append(f"Legend runs past its box at '{title or 'legend'}'.")
                break
            label = str(item.get("label") or item.get("text") or "")
            ix = lx + padding
            iy = cy + (row_h - icon_size) / 2.0
            aid = item.get("asset_id")
            if aid and str(aid) in self.assets:
                self._add_icon(self.assets[str(aid)], ix, iy, icon_size, icon_size)
            elif item.get("fill") or item.get("color"):
                self._add_rect(ix, iy, icon_size, icon_size, fill=item.get("fill") or item.get("color"),
                               stroke=item.get("stroke") or "border", sw=1.0, radius=5)
            else:
                self._add_rect(ix, iy, icon_size, icon_size, fill=item.get("fill") or "light",
                               stroke=item.get("stroke") or "border", sw=1.0, radius=5)
            tx = ix + icon_size + icon_gap
            self._add_text(label, label_role, tx, cy + (row_h - label_lh) / 2.0,
                           max(1.0, lx + lw - padding - tx), color="ink")
            cy += row_h

    def _place_nodes(self, nodes: list[dict[str, Any]], panel: dict[str, Any],
                     inner: dict[str, float]) -> list[dict[str, Any]]:
        for n in nodes:
            n["_w"] = as_float(n.get("w"), as_float(self.style.node_style.get("width"), 230.0))
            n["_h"] = as_float(n.get("h"), as_float(self.style.node_style.get("height"), 216.0))
            n["_count"] = max(1, as_int(n.get("count", 1), 1))
            n["_kind"] = str(n.get("kind") or self.style.node_style.get("default_kind") or "card")
            n["_asset_id"] = n.get("asset_id")
            if n["_asset_id"] not in (None, "") and str(n["_asset_id"]) not in self.assets:
                raise FigureSeriesError(
                    f"Node '{n.get('id')}' references unknown asset_id '{n['_asset_id']}'. "
                    "Add it to asset_map.json first."
                )
        complete = all(n.get("x") is not None and n.get("y") is not None for n in nodes)
        if complete:
            for n in nodes:
                n["_x"] = inner["x"] + as_float(n.get("x"))
                n["_y"] = inner["y"] + as_float(n.get("y"))
        else:
            self._auto_place(nodes, panel, inner)
        # Geometry + labels
        node_infos = []
        for n in nodes:
            info = self._node_geometry(n, inner)
            node_infos.append(info)
            self.node_records.append({
                "panel_id": n.get("_panel_id"),
                "id": n.get("id"),
                "object_id": n.get("object_id") or n.get("asset_id") or n.get("label"),
                "asset_id": n.get("asset_id"),
                "label": n.get("label") or "",
                "count": n.get("_count"),
                "kind": n.get("_kind"),
                "x": round(info["x"], 3),
                "y": round(info["y"], 3),
                "w": round(info["w"], 3),
                "h": round(info["h"], 3),
                "wrapped_label_lines": len(info["label_lines"]),
                "label_overflow": info["overflow"],
            })
        return node_infos

    def _auto_place(self, nodes: list[dict[str, Any]], panel: dict[str, Any],
                    inner: dict[str, float]) -> None:
        if not nodes:
            return
        gap_x = as_float(self.style.layout_style.get("column_gap"), 74.0)
        gap_y = as_float(self.style.layout_style.get("row_gap"), 54.0)
        max_w = max(n["_w"] for n in nodes)
        max_h = max(n["_h"] for n in nodes)
        orientation = str(panel.get("orientation") or self.figure.get("orientation")
                          or self.style.layout_style.get("orientation") or "LR").upper()
        edges = panel.get("edges") or []
        if isinstance(edges, dict):
            edges = list(edges.values())
        # Reserve enough gap for edge-label text in the flow direction for
        # automatic layout.  Manual x/y coordinates remain exactly honored.
        for edge in edges:
            if not isinstance(edge, dict):
                continue
            label = str(edge.get("label") or edge.get("text") or "")
            if not label:
                continue
            if orientation == "TB":
                gap_y = max(gap_y, min(210.0, self.style.measure("edge_label", label) * 0.55 + 34.0))
            else:
                gap_x = max(gap_x, min(210.0, self.style.measure("edge_label", label) + 28.0))
        # Explicit col/row values are honoured as a grid.
        if any(n.get("col") is not None or n.get("row") is not None for n in nodes):
            cols = as_int(panel.get("cols") or self.style.layout_style.get("grid_cols"), 3)
            cols = max(1, cols)
            for i, n in enumerate(nodes):
                col = as_int(n.get("col"), i % cols)
                row = as_int(n.get("row"), i // cols)
                n["_x"] = inner["x"] + col * (max_w + gap_x)
                n["_y"] = inner["y"] + row * (max_h + gap_y)
        elif edges:
            ids = [n["id"] for n in nodes]
            level = {i: 0 for i in ids}
            for _ in range(len(nodes)):
                changed = False
                for edge in edges:
                    if not isinstance(edge, dict):
                        continue
                    a, b = str(edge.get("from")), str(edge.get("to"))
                    if a in level and b in level:
                        candidate = level[a] + 1
                        if candidate > level[b] and candidate <= len(nodes):
                            level[b] = candidate
                            changed = True
                if not changed:
                    break
            rows: dict[int, int] = {}
            for n in nodes:
                lv = level.get(n["id"], 0)
                r = as_int(n.get("row"), rows.get(lv, 0))
                rows[lv] = max(rows.get(lv, 0), r + 1)
                if orientation == "TB":
                    n["_x"] = inner["x"] + r * (max_w + gap_x)
                    n["_y"] = inner["y"] + lv * (max_h + gap_y)
                else:
                    n["_x"] = inner["x"] + lv * (max_w + gap_x)
                    n["_y"] = inner["y"] + r * (max_h + gap_y)
        else:
            cols = as_int(panel.get("cols") or self.style.layout_style.get("grid_cols"), 3)
            cols = max(1, cols)
            for i, n in enumerate(nodes):
                col = i % cols
                row = i // cols
                n["_x"] = inner["x"] + col * (max_w + gap_x)
                n["_y"] = inner["y"] + row * (max_h + gap_y)
        # Centre the generated graph in the available panel area when there is
        # spare room.  This function is only called for automatic placement;
        # explicit coordinates from the plan are preserved.
        min_x = min(n["_x"] for n in nodes)
        min_y = min(n["_y"] for n in nodes)
        max_x = max(n["_x"] + n["_w"] for n in nodes)
        max_y = max(n["_y"] + n["_h"] for n in nodes)
        used_w, used_h = max_x - min_x, max_y - min_y
        shift_x = 0.0
        shift_y = 0.0
        if used_w <= inner["w"]:
            shift_x = inner["x"] + (inner["w"] - used_w) / 2.0 - min_x
        if used_h <= inner["h"]:
            shift_y = inner["y"] + (inner["h"] - used_h) / 2.0 - min_y
        if abs(shift_x) > 0.01 or abs(shift_y) > 0.01:
            for n in nodes:
                n["_x"] += shift_x
                n["_y"] += shift_y
        for n in nodes:
            if n["_x"] + n["_w"] > inner["x"] + inner["w"] + 0.5 or n["_y"] + n["_h"] > inner["y"] + inner["h"] + 0.5:
                self.warnings.append(
                    f"Node '{n.get('id')}' exceeds the layout area; reduce node size/count or enlarge the canvas/panel."
                )

    def _node_geometry(self, n: dict[str, Any], inner: dict[str, float]) -> dict[str, Any]:
        padding = as_float(self.style.node_style.get("padding"), 14.0)
        w, h = n["_w"], n["_h"]
        x, y = n["_x"], n["_y"]
        kind = n["_kind"]
        asset = self.assets.get(str(n["_asset_id"])) if n.get("_asset_id") else None
        label = str(n.get("label") or "")
        subtitle = str(n.get("subtitle") or "")
        label_lines = self.style.wrap("node_label", label, max(1.0, w - 2 * padding)) if label else []
        sub_lines = self.style.wrap("node_subtitle", subtitle, max(1.0, w - 2 * padding)) if subtitle else []
        icon_size = as_float(self.style.node_style.get("icon_size"), 96.0)
        gap = as_float(self.style.node_style.get("label_gap"), 10.0)
        show_icon = asset is not None and kind not in {"text", "badge"}
        if show_icon:
            icon_size = min(icon_size, max(0.0, w - 2 * padding), max(0.0, h - 2 * padding))
            icon_top = padding
            label_top = padding + icon_size + gap
        else:
            icon_size = 0.0
            icon_top = None
            label_top = padding
        label_lh = self.style.line_height("node_label")
        sub_lh = self.style.line_height("node_subtitle")
        label_total = len(label_lines) * label_lh + len(sub_lines) * sub_lh
        if not show_icon and kind in {"text", "badge"}:
            label_top = max(padding, (h - label_total) / 2.0)
        available = h - label_top - padding
        overflow = label_total > available + 1.0
        if overflow:
            self.overflow.append(f"Node '{n.get('id')}' label/subtitle overflows its node box ({label_total:.1f} > {available:.1f}).")
            self.warnings.append(f"Node '{n.get('id')}' label/subtitle overflows its node box.")
        return {
            "node": n,
            "id": n.get("id"),
            "x": x, "y": y, "w": w, "h": h,
            "kind": kind,
            "asset": asset,
            "asset_id": n.get("asset_id"),
            "count": n["_count"],
            "label": label,
            "subtitle": subtitle,
            "label_lines": label_lines,
            "subtitle_lines": sub_lines,
            "label_top": label_top,
            "icon_size": icon_size,
            "icon_top": icon_top,
            "overflow": overflow,
            "padding": padding,
        }

    def _build_node(self, info: dict[str, Any], panel: dict[str, Any], inner: dict[str, float]) -> None:
        n = info["node"]
        x, y, w, h = info["x"], info["y"], info["w"], info["h"]
        padding = info["padding"]
        kind = info["kind"]
        fill = n.get("fill") or (self.style.node_style.get("fill") if kind not in {"bare"} else None)
        stroke = n.get("stroke") or (self.style.node_style.get("stroke") if kind not in {"bare"} else None)
        if kind == "badge":
            fill = n.get("fill") or self.style.color("light")
        radius = as_float(n.get("radius"), as_float(self.style.node_style.get("radius"), 18.0))
        if kind not in {"bare"}:
            self._add_rect(x, y, w, h, fill=fill, stroke=stroke,
                           sw=as_float(n.get("stroke_width"), as_float(self.style.node_style.get("stroke_width"), 2.5)),
                           radius=radius)
        asset = info["asset"]
        if info["icon_top"] is not None and asset is not None:
            icon_time = info["icon_top"]
            icon_size = info["icon_size"]
            count = info["count"]
            cols = max(1, int(math.ceil(math.sqrt(count))))
            rows = max(1, int(math.ceil(count / cols)))
            cell = icon_size / max(cols, rows)
            total_w = cols * cell
            total_h = rows * cell
            bx = x + (w - total_w) / 2.0
            by = y + icon_time + (icon_size - total_h) / 2.0
            for i in range(count):
                r, c = divmod(i, cols)
                self._add_icon(asset, bx + c * cell, by + r * cell, cell, cell)
            if count > 1 and (n.get("show_count_badge") or self.style.node_style.get("show_count_badge")):
                self._add_count_badge(x, y, w, padding, count)
        # Labels
        label_color = n.get("label_color") or self.style.node_style.get("label_color") or "ink"
        sub_color = n.get("subtitle_color") or self.style.node_style.get("subtitle_color") or "muted"
        ty = y + info["label_top"]
        if info["label_lines"]:
            self._add_text(info["label"], "node_label", x + w / 2.0, ty, max(1.0, w - 2 * padding),
                           align="center", color=label_color)
            ty += len(info["label_lines"]) * self.style.line_height("node_label")
        if info["subtitle_lines"]:
            self._add_text(info["subtitle"], "node_subtitle", x + w / 2.0, ty, max(1.0, w - 2 * padding),
                           align="center", color=sub_color)

    # ---------- edges ----------
    def _build_edges(self, node_infos: list[dict[str, Any]], edges: list[Any],
                     inner: dict[str, float], panel_id: str) -> None:
        by_id = {i["id"]: i for i in node_infos}
        for spec in edges:
            if not isinstance(spec, dict):
                continue
            src = str(spec.get("from") or spec.get("source") or "")
            dst = str(spec.get("to") or spec.get("target") or "")
            if src not in by_id or dst not in by_id:
                raise FigureSeriesError(f"Edge '{src}->{dst}' refers to a missing node in panel '{panel_id}'")
            if src == dst:
                self.warnings.append(f"Self edge '{src}' skipped.")
                continue
            a, b = by_id[src], by_id[dst]
            from_side, to_side = self._choose_sides(a, b, spec)
            p0 = self._anchor(a, from_side)
            p1 = self._anchor(b, to_side)
            points = self._orthogonal_path(p0, p1, from_side, to_side)
            kind = str(spec.get("kind") or "arrow").lower()
            dashed = bool(spec.get("dashed")) or kind == "dashed"
            arrow_start = bool(spec.get("arrow_start")) or kind == "bidirectional"
            arrow_end = bool(spec.get("arrow_end")) or kind in {"arrow", "dashed", "bidirectional"}
            inhibit_end = kind == "inhibit" or bool(spec.get("inhibit_end"))
            if kind == "line":
                arrow_start = arrow_end = False
            stroke = spec.get("stroke") or self.style.connector_style.get("stroke") or "connector"
            width = as_float(spec.get("width"), as_float(self.style.connector_style.get("width"), 3.0))
            self._add({
                "type": "line",
                "points": [(float(px), float(py)) for px, py in points],
                "stroke": self.style.color(stroke),
                "width": width,
                "dash": (spec.get("dash") or self.style.connector_style.get("dash")) if dashed else None,
                "arrow_start": arrow_start,
                "arrow_end": arrow_end,
                "inhibit_end": inhibit_end,
            })
            label = str(spec.get("label") or spec.get("text") or "")
            if label:
                label_max_width = None
                if from_side in {"left", "right"} and to_side in {"left", "right"}:
                    gap = abs(p1[0] - p0[0])
                    if gap > 0:
                        label_max_width = max(50.0, min(220.0, gap - 16.0))
                self._edge_label(label, points, inner, max_width=label_max_width)
            self.edge_records.append({
                "panel_id": panel_id, "from": src, "to": dst, "kind": kind,
                "label": label, "dashed": dashed,
            })

    def _choose_sides(self, a: dict[str, Any], b: dict[str, Any], spec: dict[str, Any]):
        fs = spec.get("from_side") or spec.get("source_side")
        ts = spec.get("to_side") or spec.get("target_side")
        valid = {"left", "right", "top", "bottom"}
        if fs in valid and ts in valid:
            return fs, ts
        acx, acy = a["x"] + a["w"] / 2.0, a["y"] + a["h"] / 2.0
        bcx, bcy = b["x"] + b["w"] / 2.0, b["y"] + b["h"] / 2.0
        dx, dy = bcx - acx, bcy - acy
        if abs(dx) >= abs(dy):
            return ("right", "left") if dx >= 0 else ("left", "right")
        return ("bottom", "top") if dy >= 0 else ("top", "bottom")

    @staticmethod
    def _anchor(node: dict[str, Any], side: str) -> tuple[float, float]:
        x, y, w, h = node["x"], node["y"], node["w"], node["h"]
        if side == "left":
            return x, y + h / 2.0
        if side == "right":
            return x + w, y + h / 2.0
        if side == "top":
            return x + w / 2.0, y
        return x + w / 2.0, y + h

    @staticmethod
    def _orthogonal_path(p0: tuple[float, float], p1: tuple[float, float],
                         from_side: str, to_side: str) -> list[tuple[float, float]]:
        (sx, sy), (ex, ey) = p0, p1
        horizontal_from = from_side in {"left", "right"}
        horizontal_to = to_side in {"left", "right"}
        if horizontal_from and horizontal_to:
            if abs(sy - ey) < 1e-3:
                return [p0, p1]
            mx = (sx + ex) / 2.0
            return [p0, (mx, sy), (mx, ey), p1]
        if not horizontal_from and not horizontal_to:
            if abs(sx - ex) < 1e-3:
                return [p0, p1]
            my = (sy + ey) / 2.0
            return [p0, (sx, my), (ex, my), p1]
        if horizontal_from:
            return [p0, (ex, sy), p1]
        return [p0, (sx, ey), p1]

    def _edge_label(self, text: str, points: list[tuple[float, float]], inner: dict[str, float],
                    max_width: float | None = None) -> None:
        role = "edge_label"
        if max_width is None:
            max_width = min(220.0, max(60.0, inner["w"] * 0.38))
        max_width = max(50.0, min(220.0, float(max_width)))
        lines = self.style.wrap(role, text, max_width)
        if not lines:
            return
        line_h = self.style.line_height(role)
        tw = max(self.style.measure(role, ln) for ln in lines)
        padding = as_float(self.style.connector_style.get("label_padding"), 6.0)
        bw = tw + 2 * padding
        bh = len(lines) * line_h + 2 * padding
        mx, my = self._point_at_fraction(points, 0.5)
        bx, by = mx - bw / 2.0, my - bh / 2.0
        bg = self.style.connector_style.get("label_background") or "surface"
        self._add_rect(bx, by, bw, bh, fill=bg, stroke=None, sw=0,
                       radius=as_float(self.style.connector_style.get("label_radius"), 6.0))
        self._add_text(text, role, mx, by + padding, max(1.0, bw - 2 * padding),
                       align="center", color=self.style.connector_style.get("label_color") or "ink")

    @staticmethod
    def _point_at_fraction(points: list[tuple[float, float]], fraction: float) -> tuple[float, float]:
        if len(points) == 1:
            return points[0]
        lengths = []
        total = 0.0
        for i in range(len(points) - 1):
            dx = points[i + 1][0] - points[i][0]
            dy = points[i + 1][1] - points[i][1]
            seg = math.hypot(dx, dy)
            lengths.append(seg)
            total += seg
        if total <= 1e-6:
            return points[0]
        target = max(0.0, min(1.0, fraction)) * total
        accum = 0.0
        for i, seg in enumerate(lengths):
            if accum + seg >= target or i == len(lengths) - 1:
                t = 0.0 if seg <= 1e-9 else (target - accum) / seg
                return (points[i][0] + (points[i + 1][0] - points[i][0]) * t,
                        points[i][1] + (points[i + 1][1] - points[i][1]) * t)
            accum += seg
        return points[-1]


def build_scene(figure: dict[str, Any], style: Style, assets: dict[str, AssetInfo],
                warnings: list[str]) -> dict[str, Any]:
    return SceneBuilder(figure, style, assets, warnings).build()


# ---------- SVG output ----------

def _svg_rect(p: dict[str, Any]) -> str:
    fill = p.get("fill") or "none"
    stroke = p.get("stroke")
    attrs = [f'x="{_fmt(p["x"])}"', f'y="{_fmt(p["y"])}"',
             f'width="{_fmt(p["w"])}"', f'height="{_fmt(p["h"])}"',
             f'fill="{_xml(fill)}"']
    radius = p.get("radius") or 0.0
    if radius:
        attrs.append(f'rx="{_fmt(radius)}"')
    if stroke and stroke != "none":
        attrs += [f'stroke="{_xml(stroke)}"', f'stroke-width="{_fmt(p.get("sw", 1.0))}"']
    return "<rect " + " ".join(attrs) + "/>"


def _svg_text(p: dict[str, Any], style: Style) -> str:
    lines = p.get("lines") or []
    if not lines:
        return ""
    size = float(p.get("size") or 20.0)
    lh = float(p.get("line_height") or size * 1.2)
    align = p.get("align") or "left"
    anchor = {"left": "start", "center": "middle", "right": "end"}.get(align, "start")
    x = float(p.get("x") or 0.0)
    y = float(p.get("y") or 0.0) + size * 0.82
    weight = str(p.get("weight") or "normal")
    weight_num = {"normal": "400", "semibold": "600", "bold": "700"}.get(weight.lower(), weight)
    color = p.get("color") or "#1F2937"
    attrs = [
        f'x="{_fmt(x)}"', f'y="{_fmt(y)}"', f'text-anchor="{anchor}"',
        f'font-size="{_fmt(size)}"', f'font-weight="{_xml(weight_num)}"',
        f'fill="{_xml(color)}"',
        f'font-family="{_xml(style.svg_font_family)}"',
    ]
    tspans = []
    for i, line in enumerate(lines):
        dy = 0 if i == 0 else lh
        tspans.append(f'<tspan x="{_fmt(x)}" dy="{_fmt(dy)}">{_xml(line)}</tspan>')
    return "<text " + " ".join(attrs) + ">" + "".join(tspans) + "</text>"


def _svg_dash(dash: Any) -> str:
    if not dash:
        return ""
    if isinstance(dash, (int, float)):
        return f'stroke-dasharray="{_fmt(float(dash))}"'
    if isinstance(dash, (list, tuple)):
        return 'stroke-dasharray="' + " ".join(_fmt(float(v)) for v in dash) + '"'
    return f'stroke-dasharray="{_xml(dash)}"'


def _svg_line(p: dict[str, Any]) -> str:
    pts = p.get("points") or []
    if len(pts) < 2:
        return ""
    points = " ".join(f"{_fmt(x)},{_fmt(y)}" for x, y in pts)
    attrs = [f'points="{points}"', 'fill="none"',
             f'stroke="{_xml(p.get("stroke") or "#334155")}"',
             f'stroke-width="{_fmt(p.get("width", 3.0))}"',
             'stroke-linecap="round"', 'stroke-linejoin="round"']
    dash = _svg_dash(p.get("dash"))
    if dash:
        attrs.append(dash)
    if p.get("arrow_end"):
        attrs.append('marker-end="url(#fig-arrow)"')
    if p.get("arrow_start"):
        attrs.append('marker-start="url(#fig-arrow)"')
    result = "<polyline " + " ".join(attrs) + "/>"
    if p.get("inhibit_end"):
        # A short T-bar across the last segment at the target.
        (x0, y0), (x1, y1) = pts[-2], pts[-1]
        dx, dy = x1 - x0, y1 - y0
        length = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / length, dx / length
        half = max(5.0, float(p.get("width") or 3.0) * 2.4)
        result += ("<line " + f'x1="{_fmt(x1 - nx * half)}" y1="{_fmt(y1 - ny * half)}" '
                   + f'x2="{_fmt(x1 + nx * half)}" y2="{_fmt(y1 + ny * half)}" '
                   + f'stroke="{_xml(p.get("stroke") or "#334155")}" '
                   + f'stroke-width="{_fmt(float(p.get("width") or 3.0))}" stroke-linecap="round"/>')
    return result


def _svg_image(p: dict[str, Any]) -> str:
    path = Path(str(p.get("path")))
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    mime = p.get("mime") or _mime_for(path)
    return ("<image " + f'x="{_fmt(p["x"])}" y="{_fmt(p["y"])}" width="{_fmt(p["w"])}" height="{_fmt(p["h"])}" '
            + f'preserveAspectRatio="xMidYMid meet" href="data:{mime};base64,{data}" '
            + f'xlink:href="data:{mime};base64,{data}"/>')


def _svg_shape(shape: dict[str, Any], style: Style) -> str:
    typ = str(shape.get("type") or "").lower()
    fill = style.color(shape.get("fill")) or "none"
    stroke = style.color(shape.get("stroke")) or "none"
    sw = float(shape.get("stroke_width") or shape.get("stroke-width") or 0.0)
    attrs = [f'fill="{_xml(fill)}"']
    if stroke != "none":
        attrs += [f'stroke="{_xml(stroke)}"', f'stroke-width="{_fmt(sw)}"',
                  'stroke-linejoin="round"', 'stroke-linecap="round"']
    if typ == "rect":
        x = float(shape.get("x") or 0.0)
        y = float(shape.get("y") or 0.0)
        w = float(shape.get("w") or shape.get("width") or 0.0)
        h = float(shape.get("h") or shape.get("height") or 0.0)
        rx = shape.get("rx") or shape.get("radius")
        if rx is not None:
            attrs.append(f'rx="{_fmt(float(rx))}"')
        return "<rect x=" + '"' + _fmt(x) + '" y="' + _fmt(y) + '" width="' + _fmt(w) + '" height="' + _fmt(h) + '" ' + " ".join(attrs) + "/>"
    if typ == "circle":
        return "<circle cx=" + '"' + _fmt(float(shape.get("cx") or 0.0)) + '" cy="' + _fmt(float(shape.get("cy") or 0.0)) + '" r="' + _fmt(float(shape.get("r") or 0.0)) + '" ' + " ".join(attrs) + "/>"
    if typ == "ellipse":
        return "<ellipse cx=" + '"' + _fmt(float(shape.get("cx") or 0.0)) + '" cy="' + _fmt(float(shape.get("cy") or 0.0)) + '" rx="' + _fmt(float(shape.get("rx") or 0.0)) + '" ry="' + _fmt(float(shape.get("ry") or 0.0)) + '" ' + " ".join(attrs) + "/>"
    if typ == "line":
        return "<line x1=" + '"' + _fmt(float(shape.get("x1") or 0.0)) + '" y1="' + _fmt(float(shape.get("y1") or 0.0)) + '" x2="' + _fmt(float(shape.get("x2") or 0.0)) + '" y2="' + _fmt(float(shape.get("y2") or 0.0)) + '" ' + " ".join(attrs) + "/>"
    if typ in {"polyline", "polygon"}:
        pts = shape.get("points") or []
        if isinstance(pts, str):
            point_text = pts
        else:
            point_text = " ".join(f"{_fmt(float(p[0]))},{_fmt(float(p[1]))}" for p in pts if isinstance(p, (list, tuple)) and len(p) >= 2)
        return f'<{typ} points="{_xml(point_text)}" ' + " ".join(attrs) + "/>"
    if typ == "path":
        d = str(shape.get("d") or "")
        if d:
            return f'<path d="{_xml(d)}" ' + " ".join(attrs) + "/>"
    return ""


def render_svg(scene: dict[str, Any], style: Style) -> str:
    w, h = scene["width"], scene["height"]
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'width="{_fmt(w)}" height="{_fmt(h)}" viewBox="0 0 {_fmt(w)} {_fmt(h)}">',
        "<defs>",
        '<marker id="fig-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse">'
        f'<path d="M0,0 L10,5 L0,10 z" fill="{_xml(style.color(style.connector_style.get("stroke"), "#334155"))}"/></marker>',
        "</defs>",
        f'<rect x="0" y="0" width="{_fmt(w)}" height="{_fmt(h)}" fill="{_xml(scene["background"])}"/>',
    ]
    for p in scene["primitives"]:
        typ = p.get("type")
        if typ == "rect":
            out.append(_svg_rect(p))
        elif typ == "text":
            out.append(_svg_text(p, style))
        elif typ == "image":
            out.append(_svg_image(p))
        elif typ == "line":
            out.append(_svg_line(p))
        elif typ == "vector":
            vector = p.get("vector") or {}
            vb = vector.get("viewBox") or [0, 0, 100, 100]
            try:
                vx, vy, vw, vh = (float(vb[i]) for i in range(4))
            except Exception:
                vx, vy, vw, vh = 0.0, 0.0, 100.0, 100.0
            vw = vw or 100.0
            vh = vh or 100.0
            scale = min(p["w"] / vw, p["h"] / vh)
            tx = p["x"] + (p["w"] - vw * scale) / 2.0
            ty = p["y"] + (p["h"] - vh * scale) / 2.0
            out.append(f'<g transform="translate({_fmt(tx)},{_fmt(ty)}) scale({_fmt(scale)})">')
            for shape in vector.get("shapes") or []:
                if isinstance(shape, dict):
                    out.append(_svg_shape(shape, style))
            out.append("</g>")
    out.append("</svg>")
    return "\n".join(out) + "\n"


# ---------- PNG output ----------

def _pil_color(value: Any, style: Style, default: Any = None):
    c = style.color(value, default)
    if c is None or c == "none":
        return None
    if isinstance(c, str) and c.startswith("#"):
        if len(c) == 4:
            return (int(c[1] * 2, 16), int(c[2] * 2, 16), int(c[3] * 2, 16), 255)
        if len(c) == 7:
            return (int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16), 255)
    if c.lower() in {"white", "black"}:
        return (255, 255, 255, 255) if c.lower() == "white" else (0, 0, 0, 255)
    return default


def _load_raster(path: Path, style: Style) -> Image.Image:
    if path.suffix.lower() == ".svg":
        if not CAIROSVG_AVAILABLE:
            raise FigureSeriesError(
                f"SVG asset '{path}' needs rasterization to render the PNG preview. "
                "Convert it to PNG with cairosvg/rsvg-convert/Inkscape or use a PNG asset."
            )
        import io
        png_bytes = cairosvg.svg2png(url=str(path))
        return Image.open(io.BytesIO(png_bytes)).convert("RGBA")
    return Image.open(path).convert("RGBA")


def _draw_arrow(draw: ImageDraw.ImageDraw, start: tuple[float, float], end: tuple[float, float],
                color, size: float) -> None:
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = math.hypot(dx, dy) or 1.0
    ux, uy = dx / length, dy / length
    px, py = -uy, ux
    p1 = (end[0], end[1])
    p2 = (end[0] - ux * size + px * size * 0.45, end[1] - uy * size + py * size * 0.45)
    p3 = (end[0] - ux * size - px * size * 0.45, end[1] - uy * size - py * size * 0.45)
    draw.polygon([p1, p2, p3], fill=color)


def _draw_line_primitive(draw: ImageDraw.ImageDraw, p: dict[str, Any], style: Style, scale: float,
                         arrow_size: float) -> None:
    pts = [(float(x) * scale, float(y) * scale) for x, y in (p.get("points") or [])]
    if len(pts) < 2:
        return
    color = _pil_color(p.get("stroke"), style, (51, 65, 85, 255)) or (51, 65, 85, 255)
    width = max(1, int(round(float(p.get("width") or 3.0) * scale)))
    dash = p.get("dash")
    if dash:
        if isinstance(dash, (int, float)):
            dash_list = [float(dash), float(dash)]
        elif isinstance(dash, (list, tuple)):
            dash_list = [float(v) for v in dash]
        else:
            dash_list = []
        if dash_list:
            on, off = max(1.0, dash_list[0] * scale), max(1.0, (dash_list[1] if len(dash_list) > 1 else dash_list[0]) * scale)
            for i in range(len(pts) - 1):
                x0, y0 = pts[i]
                x1, y1 = pts[i + 1]
                seg_len = math.hypot(x1 - x0, y1 - y0)
                if seg_len <= 1e-6:
                    continue
                ux, uy = (x1 - x0) / seg_len, (y1 - y0) / seg_len
                pos = 0.0
                while pos < seg_len:
                    end = min(seg_len, pos + on)
                    draw.line([(x0 + ux * pos, y0 + uy * pos), (x0 + ux * end, y0 + uy * end)],
                              fill=color, width=width)
                    pos += on + off
    else:
        draw.line(pts, fill=color, width=width, joint="curve")
    if p.get("arrow_end"):
        _draw_arrow(draw, pts[-2], pts[-1], color, arrow_size * scale)
    if p.get("arrow_start"):
        _draw_arrow(draw, pts[1], pts[0], color, arrow_size * scale)
    if p.get("inhibit_end"):
        (x0, y0), (x1, y1) = pts[-2], pts[-1]
        dx, dy = x1 - x0, y1 - y0
        length = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / length, dx / length
        half = max(5.0 * scale, width * 2.4)
        draw.line([(x1 - nx * half, y1 - ny * half), (x1 + nx * half, y1 + ny * half)],
                  fill=color, width=width)


def _draw_vector(draw: ImageDraw.ImageDraw, p: dict[str, Any], style: Style, scale: float) -> None:
    vector = p.get("vector") or {}
    vb = vector.get("viewBox") or [0, 0, 100, 100]
    try:
        vx, vy, vw, vh = (float(vb[i]) for i in range(4))
    except Exception:
        vx, vy, vw, vh = 0.0, 0.0, 100.0, 100.0
    vw, vh = vw or 100.0, vh or 100.0
    base_scale = min((float(p["w"]) * scale) / vw, (float(p["h"]) * scale) / vh)
    tx = float(p["x"]) * scale + (float(p["w"]) * scale - vw * base_scale) / 2.0
    ty = float(p["y"]) * scale + (float(p["h"]) * scale - vh * base_scale) / 2.0
    for shape in vector.get("shapes") or []:
        if not isinstance(shape, dict):
            continue
        typ = str(shape.get("type") or "").lower()
        fill = _pil_color(shape.get("fill"), style, None)
        stroke = _pil_color(shape.get("stroke"), style, None)
        sw = max(1, int(round(float(shape.get("stroke_width") or shape.get("stroke-width") or 1.0) * base_scale)))
        if typ == "rect":
            x = tx + (float(shape.get("x") or 0.0) - vx) * base_scale
            y = ty + (float(shape.get("y") or 0.0) - vy) * base_scale
            w = float(shape.get("w") or shape.get("width") or 0.0) * base_scale
            h = float(shape.get("h") or shape.get("height") or 0.0) * base_scale
            rx = float(shape.get("rx") or shape.get("radius") or 0.0) * base_scale
            draw.rounded_rectangle([x, y, x + w, y + h], radius=rx, fill=fill, outline=stroke, width=sw if stroke else 1)
        elif typ == "circle":
            cx = tx + (float(shape.get("cx") or 0.0) - vx) * base_scale
            cy = ty + (float(shape.get("cy") or 0.0) - vy) * base_scale
            r = float(shape.get("r") or 0.0) * base_scale
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fill, outline=stroke, width=sw if stroke else 1)
        elif typ == "ellipse":
            cx = tx + (float(shape.get("cx") or 0.0) - vx) * base_scale
            cy = ty + (float(shape.get("cy") or 0.0) - vy) * base_scale
            rx = float(shape.get("rx") or 0.0) * base_scale
            ry = float(shape.get("ry") or 0.0) * base_scale
            draw.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=fill, outline=stroke, width=sw if stroke else 1)
        elif typ == "line":
            x1 = tx + (float(shape.get("x1") or 0.0) - vx) * base_scale
            y1 = ty + (float(shape.get("y1") or 0.0) - vy) * base_scale
            x2 = tx + (float(shape.get("x2") or 0.0) - vx) * base_scale
            y2 = ty + (float(shape.get("y2") or 0.0) - vy) * base_scale
            if stroke:
                draw.line([(x1, y1), (x2, y2)], fill=stroke, width=sw)
        elif typ in {"polyline", "polygon"}:
            pts_raw = shape.get("points") or []
            if isinstance(pts_raw, str):
                pts = []
                for token in pts_raw.replace(",", " ").split():
                    try:
                        pts.append(float(token))
                    except Exception:
                        pass
                pts = [(pts[i], pts[i + 1]) for i in range(0, len(pts) - 1, 2)]
            else:
                pts = []
                for pt in pts_raw:
                    if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                        pts.append((float(pt[0]), float(pt[1])))
            pts = [(tx + (x - vx) * base_scale, ty + (y - vy) * base_scale) for x, y in pts]
            if len(pts) >= 2:
                if typ == "polygon":
                    draw.polygon(pts, fill=fill)
                if stroke:
                    draw.line(pts + ([pts[0]] if typ == "polygon" else []), fill=stroke, width=sw)
        elif typ == "path":
            # The vector fallback does not parse arbitrary SVG path commands.
            # Use provided raster assets for complex artwork; this is documented.
            continue


def _draw_text_png(draw: ImageDraw.ImageDraw, p: dict[str, Any], style: Style, scale: float) -> None:
    lines = p.get("lines") or []
    if not lines:
        return
    role = p.get("role") or "body"
    size = float(p.get("size") or style.role_size(role))
    font_choice = style.load_font(role, "\n".join(str(x) for x in lines),
                                  weight=str(p.get("weight") or "") or None, scale=scale)
    font = font_choice.font
    color = _pil_color(p.get("color"), style, (31, 41, 55, 255)) or (31, 41, 55, 255)
    align = p.get("align") or "left"
    anchor = {"left": "la", "center": "ma", "right": "ra"}.get(align, "la")
    x = float(p.get("x") or 0.0) * scale
    y = float(p.get("y") or 0.0) * scale
    lh = float(p.get("line_height") or size * style.typography.get("line_height", 1.25)) * scale
    for i, line in enumerate(lines):
        draw.text((x, y + i * lh), str(line), font=font, fill=color, anchor=anchor)


def render_png(scene: dict[str, Any], style: Style) -> Any:
    if not PIL_AVAILABLE:
        raise FigureSeriesError("Pillow is required for PNG previews")
    scale = float(as_float(style.canvas.get("preview_scale"), 2.0))
    scale = max(1.0, scale)
    w = int(round(scene["width"] * scale))
    h = int(round(scene["height"] * scale))
    bgc = _pil_color(scene.get("background") or "#FFFFFF", style, (255, 255, 255, 255)) or (255, 255, 255, 255)
    img = Image.new("RGB", (w, h), bgc[:3])
    draw = ImageDraw.Draw(img)
    arrow_size = float(as_float(style.connector_style.get("arrow_size"), 14.0))
    for p in scene["primitives"]:
        typ = p.get("type")
        if typ == "rect":
            fill = _pil_color(p.get("fill"), style, None)
            stroke = _pil_color(p.get("stroke"), style, None)
            x, y = float(p["x"]) * scale, float(p["y"]) * scale
            ww, hh = float(p["w"]) * scale, float(p["h"]) * scale
            radius = float(p.get("radius") or 0.0) * scale
            sw = max(1, int(round(float(p.get("sw") or 1.0) * scale)))
            if fill is not None or stroke is not None:
                draw.rounded_rectangle([x, y, x + ww, y + hh], radius=radius, fill=fill, outline=stroke,
                                       width=sw if stroke is not None else 1)
        elif typ == "image":
            path = Path(str(p.get("path")))
            try:
                im = _load_raster(path, style)
            except Exception as exc:
                raise FigureSeriesError(str(exc)) from exc
            box_w = max(1, int(round(float(p["w"]) * scale)))
            box_h = max(1, int(round(float(p["h"]) * scale)))
            im.thumbnail((box_w, box_h), Image.Resampling.LANCZOS)
            px = int(round(float(p["x"]) * scale + (box_w - im.width) / 2.0))
            py = int(round(float(p["y"]) * scale + (box_h - im.height) / 2.0))
            if im.mode == "RGBA":
                img.paste(im, (px, py), im)
            else:
                img.paste(im, (px, py))
        elif typ == "vector":
            _draw_vector(draw, p, style, scale)
        elif typ == "line":
            _draw_line_primitive(draw, p, style, scale, arrow_size)
        elif typ == "text":
            _draw_text_png(draw, p, style, scale)
    return img
