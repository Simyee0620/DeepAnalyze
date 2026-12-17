#!/usr/bin/env python3
"""Inspect an unknown case.json and produce a compact, agent-readable report.

The hidden cases may use different key names.  This command therefore does not
try to guess the final mapping silently; it lists the exact structure, files,
style-related blocks, assets, figure-like lists and output contract so the agent
can make and record an explicit mapping.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Iterable

try:
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from figureseries import IMAGE_EXTS, load_json, write_json  # noqa: E402


def _short(value: Any, limit: int = 280) -> Any:
    if isinstance(value, (dict, list)):
        return value
    s = str(value)
    return s if len(s) <= limit else s[:limit] + "…"


def _walk_strings(obj: Any, path: str = "") -> Iterable[tuple[str, str]]:
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from _walk_strings(v, f"{path}.{k}" if path else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _walk_strings(v, f"{path}[{i}]")


def _looks_like_path(value: str) -> bool:
    if not value or len(value) > 800 or "\n" in value:
        return False
    if value.startswith(("http://", "https://", "data:")):
        return False
    suffix = Path(value).suffix.lower()
    return suffix in IMAGE_EXTS | {".json", ".csv", ".tsv", ".txt", ".md", ".yaml", ".yml"}


def _find_file(value: str, bases: Iterable[Path]) -> Path | None:
    s = value.strip()
    p = Path(s)
    if p.is_absolute():
        return p.resolve() if p.exists() else None
    for base in bases:
        cand = (base / p).resolve()
        if cand.exists():
            return cand
    return None


def _svg_summary(path: Path) -> dict[str, Any]:
    try:
        root = ET.parse(path).getroot()
        texts = []
        tags: dict[str, int] = {}
        for el in root.iter():
            tag = el.tag.split("}")[-1]
            tags[tag] = tags.get(tag, 0) + 1
            if tag == "text":
                t = "".join(el.itertext()).strip()
                if t:
                    texts.append(t)
        return {"texts": texts[:120], "tags": tags, "text_count": len(texts)}
    except Exception as exc:
        return {"error": str(exc)}


def _image_summary(path: Path) -> dict[str, Any]:
    item: dict[str, Any] = {"path": str(path), "bytes": path.stat().st_size, "suffix": path.suffix.lower()}
    if path.suffix.lower() == ".svg":
        item.update(_svg_summary(path))
        return item
    if Image is None:
        item["note"] = "Pillow unavailable; image dimensions/colors not sampled"
        return item
    try:
        im = Image.open(path).convert("RGB")
        item["size"] = list(im.size)
        q = im.resize((max(1, min(200, im.width // 2)), max(1, min(200, im.height // 2)))).quantize(colors=8)
        palette = q.getpalette() or []
        counts = q.getcolors() or []
        total = sum(c for c, _ in counts) or 1
        colors = []
        for count, idx in sorted(counts, reverse=True)[:8]:
            off = idx * 3
            if off + 2 < len(palette):
                r, g, b = palette[off:off + 3]
                colors.append({"hex": "#{:02X}{:02X}{:02X}".format(r, g, b), "share": round(count / total, 4)})
        item["top_colors"] = colors
    except Exception as exc:
        item["error"] = str(exc)
    return item


def _key_tree(obj: Any, depth: int = 3) -> Any:
    if depth <= 0 or not isinstance(obj, (dict, list)):
        return type(obj).__name__
    if isinstance(obj, list):
        return {"type": "list", "len": len(obj), "first": _key_tree(obj[0], depth - 1) if obj else None}
    return {str(k): _key_tree(v, depth - 1) for k, v in obj.items()}


def _maybe_list(obj: Any, names: Iterable[str]) -> Any:
    if not isinstance(obj, dict):
        return None
    for name in names:
        value = obj.get(name)
        if value is not None:
            return value
    return None


def _extract_records(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        values = list(value.values()) if all(isinstance(v, dict) for v in value.values()) else [value]
    elif isinstance(value, list):
        values = value
    else:
        return []
    records = []
    for i, item in enumerate(values):
        if not isinstance(item, dict):
            continue
        ident = item.get("id") or item.get("figure_id") or item.get("asset_id") or item.get("name") or item.get("title") or f"item-{i + 1}"
        records.append({
            "id": ident,
            "title": item.get("title") or item.get("name") or "",
            "keys": list(item.keys())[:50],
            "file": item.get("file") or item.get("path") or item.get("source") or item.get("image") or "",
        })
    return records


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case", required=True)
    ap.add_argument("--task", help="task.md")
    ap.add_argument("--work", required=True)
    ap.add_argument("--input-root", default="/input")
    args = ap.parse_args()
    case_path = Path(args.case).resolve()
    work = Path(args.work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    base_dirs = [case_path.parent, Path(args.input_root).resolve(), Path.cwd()]
    case = load_json(case_path)
    if not isinstance(case, dict):
        raise SystemExit("case.json must be an object")
    # Discover references.
    file_strings = {}
    for path, value in _walk_strings(case):
        if isinstance(value, str) and _looks_like_path(value):
            found = _find_file(value, base_dirs)
            if found is not None:
                file_strings[value] = {**file_strings.get(value, {}), "json_paths": file_strings.get(value, {}).get("json_paths", []) + [path], "resolved": str(found)}
    image_items = []
    for value, info in file_strings.items():
        resolved = Path(info["resolved"])
        if resolved.suffix.lower() in IMAGE_EXTS:
            image_items.append(_image_summary(resolved))
    # Known blocks are reported as raw values for the agent, not interpreted.
    known = {
        "case_id": case.get("case_id") or case.get("id"),
        "title": case.get("title") or case.get("name"),
        "figures": _extract_records(_maybe_list(case, ["figures", "series", "target_figures", "targets", "output_figures", "requests"])),
        "assets": _extract_records(_maybe_list(case, ["assets", "asset_library", "materials", "icons", "available_assets", "objects"])),
        "style": _maybe_list(case, ["style", "style_spec", "style_rules", "reference_style", "theme"]),
        "palette": _maybe_list(case, ["palette", "colors"]),
        "style_reference": _maybe_list(case, ["style_reference", "reference_figure", "reference_images"]),
        "output_contract": case.get("output_contract") if isinstance(case, dict) else None,
        "must_preserve": _maybe_list(case, ["must_preserve", "preserve", "required_preservation"]),
        "instructions": case.get("instructions") or case.get("task") or case.get("requirements"),
    }
    report = {
        "schema_version": "figure-series-intake/v1",
        "case_file": str(case_path),
        "task_file": str(Path(args.task).resolve()) if args.task else None,
        "case_id": known["case_id"],
        "top_level_keys": list(case.keys()),
        "key_tree": _key_tree(case, 3),
        "known_blocks": known,
        "files_found": sorted(file_strings.values(), key=lambda x: x.get("resolved", "")),
        "images": image_items,
        "notes": [
            "This report only describes the input; it is not the final mapping.",
            "Create an explicit mapping from the case to series_plan.json; record assumptions if keys are ambiguous.",
            "Never infer missing scientific labels or object counts; use explicit case text, assets and reference figures.",
        ],
    }
    write_json(work / "intake_report.json", report)
    lines = [
        "# Case intake report",
        "",
        f"- case_id: `{known['case_id']}`",
        f"- case: `{case_path}`",
        f"- task: `{Path(args.task).resolve() if args.task else ''}`",
        "",
        "## Top-level keys",
        "",
        "```json",
        json.dumps(_key_tree(case, 3), ensure_ascii=False, indent=2),
        "```",
        "",
        "## Known blocks (raw/truncated where appropriate)",
        "",
        "```json",
        json.dumps({k: _short(v, 300) if not isinstance(v, (dict, list)) else v for k, v in known.items()}, ensure_ascii=False, indent=2),
        "```",
        "",
        "## Files found",
        "",
    ]
    if file_strings:
        for value, info in sorted(file_strings.items()):
            lines.append(f"- `{value}` → `{info['resolved']}`")
    else:
        lines.append("- No local file-like paths found directly in case.json. Check task.md and relative input paths.")
    lines += ["", "## Image/file summaries", "", "```json", json.dumps(image_items, ensure_ascii=False, indent=2), "```", ""]
    (work / "intake_report.md").write_text("\n".join(lines), encoding="utf-8")
    # A palette sampling file for style-reference images.
    palette_hints = []
    for item in image_items:
        if item.get("top_colors"):
            palette_hints.append({"path": item["path"], "size": item.get("size"), "top_colors": item["top_colors"]})
    write_json(work / "style_hints.json", {"note": "Sampled colors are hints, not a font/layout specification.", "images": palette_hints})
    print(json.dumps({"status": "ok", "report": str(work / "intake_report.md"), "json": str(work / "intake_report.json"), "images": len(image_items)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
