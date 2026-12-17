#!/usr/bin/env python3
"""Normalize one object asset for a figure series.

Typical use:
  python3 normalize_asset.py --input raw.png --out assets/object.png

The output is RGBA, tightly cropped, optionally with the border-connected
white background removed, and resized to a consistent maximum edge.  The
result is one canonical drawing that can be reused by every figure in the
series instead of asking the image model to redraw the object for each page.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from PIL import Image, ImageChops
except Exception as exc:  # pragma: no cover
    raise SystemExit("Pillow is required: pip install Pillow") from exc

try:
    import numpy as np
    NUMPY_AVAILABLE = True
except Exception:  # pragma: no cover
    np = None
    NUMPY_AVAILABLE = False

try:
    import cairosvg
    CAIROSVG_AVAILABLE = True
except Exception:  # pragma: no cover
    cairosvg = None
    CAIROSVG_AVAILABLE = False


def _hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02X}{:02X}{:02X}".format(*rgb[:3])


def _connected_background_mask(arr, mask) -> Any:
    """Return a boolean mask of bg-coloured pixels connected to the border."""
    h, w = mask.shape
    visited = np.zeros((h, w), dtype=bool)
    queue: deque[tuple[int, int]] = deque()
    for x in range(w):
        if mask[0, x]:
            visited[0, x] = True
            queue.append((0, x))
        if mask[h - 1, x]:
            visited[h - 1, x] = True
            queue.append((h - 1, x))
    for y in range(h):
        if mask[y, 0]:
            visited[y, 0] = True
            queue.append((y, 0))
        if mask[y, w - 1]:
            visited[y, w - 1] = True
            queue.append((y, w - 1))
    while queue:
        y, x = queue.popleft()
        if y > 0 and mask[y - 1, x] and not visited[y - 1, x]:
            visited[y - 1, x] = True
            queue.append((y - 1, x))
        if y + 1 < h and mask[y + 1, x] and not visited[y + 1, x]:
            visited[y + 1, x] = True
            queue.append((y + 1, x))
        if x > 0 and mask[y, x - 1] and not visited[y, x - 1]:
            visited[y, x - 1] = True
            queue.append((y, x - 1))
        if x + 1 < w and mask[y, x + 1] and not visited[y, x + 1]:
            visited[y, x + 1] = True
            queue.append((y, x + 1))
    return visited


def _remove_border_background(img: Image.Image, tolerance: int = 18) -> tuple[Image.Image, dict[str, Any]]:
    rgba = img.convert("RGBA")
    alpha = rgba.getchannel("A")
    # Preserve an existing transparency mask if it is already meaningful.
    hist = alpha.histogram()
    transparent = sum(hist[:250])
    total = max(1, rgba.width * rgba.height)
    if transparent / total > 0.01:
        return rgba, {"removed": False, "reason": "image already has transparency"}
    rgb = rgba.convert("RGB")
    corners: list[tuple[int, int, int]] = []
    if NUMPY_AVAILABLE:
        arr = np.asarray(rgb).astype(np.int16)
        # median of small corner patches
        for y0 in (0, max(0, arr.shape[0] - 8)):
            for x0 in (0, max(0, arr.shape[1] - 8)):
                patch = arr[y0:y0 + 8, x0:x0 + 8]
                if patch.size:
                    med = np.median(patch.reshape(-1, 3), axis=0)
                    corners.append(tuple(int(round(v)) for v in med))
        if not corners:
            return rgba, {"removed": False, "reason": "no corner pixels"}
        bg = tuple(int(round(sum(c[i] for c in corners) / len(corners))) for i in range(3))
        # Only remove a reasonably uniform light background.
        spread = max(max(c[i] for c in corners) - min(c[i] for c in corners) for i in range(3))
        if spread > 42 or min(bg) < 180:
            return rgba, {"removed": False, "reason": "background is not uniform/light", "bg": _hex(bg)}
        diff = np.abs(arr - np.array(bg, dtype=np.int16))
        mask = np.max(diff, axis=2) <= tolerance
        if not mask.any():
            return rgba, {"removed": False, "reason": "no near-background pixels", "bg": _hex(bg)}
        visited = _connected_background_mask(arr, mask)
        arr_out = np.asarray(rgba).copy()
        arr_out[visited, 3] = 0
        out = Image.fromarray(arr_out, "RGBA")
        return out, {"removed": True, "bg": _hex(bg), "removed_pixels": int(visited.sum())}
    # Pure-Pillow fallback: remove a global near-white region, but only when the
    # border is overwhelmingly white.
    pixels = list(rgb.getdata())
    w, h = rgb.size
    border = []
    for x in range(w):
        border.append(pixels[x])
        border.append(pixels[(h - 1) * w + x])
    for y in range(h):
        border.append(pixels[y * w])
        border.append(pixels[y * w + w - 1])
    light = sum(1 for r, g, b in border if min(r, g, b) >= 225)
    if light / max(1, len(border)) < 0.8:
        return rgba, {"removed": False, "reason": "border is not mostly white"}
    arr_out = rgba.copy()
    src = rgba.load()
    dst = arr_out.load()
    removed = 0
    for y in range(h):
        for x in range(w):
            r, g, b, a = src[x, y]
            if min(r, g, b) >= 225:
                dst[x, y] = (r, g, b, 0)
                removed += 1
    return arr_out, {"removed": True, "bg": "#FFFFFF", "removed_pixels": removed}


def _top_colors(img: Image.Image, n: int = 8) -> list[dict[str, Any]]:
    rgba = img.convert("RGBA")
    small = Image.new("RGB", (min(256, rgba.width), min(256, rgba.height)), (255, 255, 255))
    small.thumbnail((256, 256))
    # Quantization is an overall palette hint, not a pixel-accurate color map.
    q = Image.new("RGB", (max(1, rgba.width // 2), max(1, rgba.height // 2)), (255, 255, 255))
    q.paste(rgba.convert("RGB").resize(q.size), (0, 0))
    q = q.quantize(colors=10, method=Image.Quantize.MEDIANCUT)
    pal = q.getpalette() or []
    counts = q.getcolors() or []
    result = []
    total = sum(c for c, _ in counts) or 1
    for count, index in sorted(counts, reverse=True)[:n]:
        idx = index * 3
        if idx + 2 >= len(pal):
            continue
        rr, gg, bb = pal[idx:idx + 3]
        if min(rr, gg, bb) >= 245 and count / total > 0.5:
            continue
        result.append({"hex": _hex((rr, gg, bb)), "share": round(count / total, 4)})
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--metadata", help="metadata JSON path (default: next to --out)")
    ap.add_argument("--max-edge", type=int, default=512)
    ap.add_argument("--tolerance", type=int, default=18)
    ap.add_argument("--padding", type=int, default=8)
    ap.add_argument("--keep-background", action="store_true", help="do not remove a light background")
    ap.add_argument("--no-trim", action="store_true", help="keep the original canvas instead of cropping")
    ap.add_argument("--no-resize", action="store_true")
    args = ap.parse_args()

    in_path = Path(args.input).resolve()
    out_path = Path(args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if not in_path.exists():
        raise SystemExit(f"input not found: {in_path}")
    if in_path.suffix.lower() == ".svg":
        if not CAIROSVG_AVAILABLE:
            raise SystemExit(
                "SVG input requires cairosvg or a raster conversion. "
                "Convert the SVG to PNG with an available renderer first."
            )
        import io
        png_bytes = cairosvg.svg2png(url=str(in_path))
        img = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
    else:
        img = Image.open(in_path).convert("RGBA")
    original_size = img.size
    original_mode = img.mode
    bg_info: dict[str, Any] = {"removed": False, "reason": "not requested"}
    if not args.keep_background:
        img, bg_info = _remove_border_background(img, tolerance=max(1, args.tolerance))
    if not args.no_trim:
        alpha = img.getchannel("A")
        bbox = alpha.getbbox()
        if bbox:
            # add a small transparent breathing room around the object
            x0, y0, x1, y1 = bbox
            pad = max(0, int(args.padding))
            x0 = max(0, x0 - pad)
            y0 = max(0, y0 - pad)
            x1 = min(img.width, x1 + pad)
            y1 = min(img.height, y1 + pad)
            img = img.crop((x0, y0, x1, y1))
        else:
            bg_info["warnings"] = "asset became fully transparent after background removal"
    if not args.no_resize and args.max_edge > 0:
        scale = min(1.0, args.max_edge / max(img.size))
        if scale < 1.0:
            img = img.resize((max(1, int(round(img.width * scale))), max(1, int(round(img.height * scale)))), Image.Resampling.LANCZOS)
    img.save(out_path, "PNG", optimize=True)
    meta_path = Path(args.metadata).resolve() if args.metadata else out_path.with_suffix(".meta.json")
    meta = {
        "schema_version": "figure-series-asset-normalization/v1",
        "input": str(in_path),
        "output": str(out_path),
        "normalized_at": datetime.now(timezone.utc).isoformat(),
        "original_size": list(original_size),
        "original_mode": original_mode,
        "output_size": list(img.size),
        "background": bg_info,
        "trimmed": not args.no_trim,
        "max_edge": args.max_edge,
        "top_colors": _top_colors(img),
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": "ok",
        "output": str(out_path),
        "metadata": str(meta_path),
        "output_size": list(img.size),
        "background": bg_info,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
