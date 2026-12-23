#!/usr/bin/env python3
"""Inspect an unknown label-editing case and expose its images, labels and contract."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Iterable

try:
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from label_editor import load_json, normalize_lang, write_json, _resolve  # noqa: E402


IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".svg"}


def _walk_strings(obj: Any, path: str = "") -> Iterable[tuple[str, str]]:
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from _walk_strings(v, f"{path}.{k}" if path else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _walk_strings(v, f"{path}[{i}]")


def _image_summary(path: Path) -> dict[str, Any]:
    item: dict[str, Any] = {"path": str(path), "bytes": path.stat().st_size, "suffix": path.suffix.lower()}
    if Image is None or path.suffix.lower() == ".svg":
        item["note"] = "image size not sampled"
        return item
    try:
        with Image.open(path) as im:
            item["size"] = list(im.size)
            item["mode"] = im.mode
    except Exception as exc:
        item["error"] = str(exc)
    return item


def _maybe_list(case: dict[str, Any], names: Iterable[str]) -> Any:
    for name in names:
        if name in case and case[name] is not None:
            return case[name]
    return None


def _records(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        if all(isinstance(v, dict) for v in value.values()):
            value = list(value.values())
        else:
            value = [value]
    if not isinstance(value, list):
        return []
    records = []
    for i, item in enumerate(value):
        if not isinstance(item, dict):
            continue
        rec = {"index": i, "keys": list(item.keys())}
        for key in ("id", "label_id", "name", "target_id"):
            if item.get(key) is not None:
                rec["id"] = item.get(key)
                break
        text_fields = {}
        for key in ("old_text", "source_text", "original_text", "old", "text", "new_text", "corrected_text",
                    "replacement", "zh", "en", "bilingual", "translation", "font", "bbox", "box", "position"):
            if item.get(key) is not None:
                val = item[key]
                text_fields[key] = val if not isinstance(val, (dict, list)) else val
        rec["fields"] = text_fields
        records.append(rec)
    return records


def _languages(case: dict[str, Any]) -> list[str]:
    result = set()
    for key in ("target_language", "target_languages", "output_language", "output_languages",
                "required_languages", "language_versions"):
        value = case.get(key)
        if value is None:
            continue
        vals = value if isinstance(value, list) else [value]
        for v in vals:
            if isinstance(v, str):
                result.add(normalize_lang(v))
    for key in ("language", "lang"):
        value = case.get(key)
        if isinstance(value, str) and key == "language":
            # Top-level language is usually the requested output language.
            result.add(normalize_lang(value))
    return sorted(result)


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
    case = load_json(case_path)
    if not isinstance(case, dict):
        raise SystemExit("case.json must be an object")
    bases = [case_path.parent, Path(args.input_root).resolve(), Path.cwd()]
    # Discover image files both from explicit values and by listing the input folder.
    files: dict[str, Path] = {}
    for path, value in _walk_strings(case):
        if Path(value).suffix.lower() in IMAGE_EXTS and len(value) <= 800:
            found = _resolve(value, *bases)
            if found:
                files[str(found)] = found
    input_root = Path(args.input_root)
    if input_root.exists():
        for p in input_root.rglob("*"):
            if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
                files[str(p.resolve())] = p.resolve()
    images = [_image_summary(p) for p in sorted(files.values())]
    source_candidates = []
    for key in ("source_image", "image", "original_image", "figure", "input_image", "source"):
        if case.get(key):
            source_candidates.append(case.get(key))
    label_value = _maybe_list(case, ["labels", "targets", "annotations", "replacements", "text_items", "items"])
    label_records = _records(label_value)
    known = {
        "case_id": case.get("case_id") or case.get("id"),
        "title": case.get("title") or case.get("name"),
        "source_candidates": source_candidates,
        "target_languages": _languages(case),
        "labels/targets": label_records,
        "fonts": _maybe_list(case, ["font", "fonts", "font_requirements", "typography"]),
        "output_contract": case.get("output_contract") if isinstance(case.get("output_contract"), dict) else case.get("output_contract"),
        "top_level_keys": list(case.keys()),
    }
    report = {
        "schema_version": "label-edit-intake/v1",
        "case_file": str(case_path),
        "task_file": str(Path(args.task).resolve()) if args.task else None,
        "known_blocks": known,
        "images": images,
        "notes": [
            "This is a structural report, not a final plan.",
            "Use only case-provided old/new texts and the confirmed bilingual table; do not translate.",
            "Set output languages from the checked case, not from the language of the chat prompt.",
        ],
    }
    write_json(work / "intake_report.json", report)
    lines = [
        "# Label-edit case intake",
        "",
        f"- case_id: `{known['case_id']}`",
        f"- target languages: `{known['target_languages']}`",
        f"- source candidates: `{source_candidates}`",
        "",
        "## Label / target candidates",
        "",
        "```json",
        json.dumps(label_records, ensure_ascii=False, indent=2),
        "```",
        "",
        "## Images",
        "",
        "```json",
        json.dumps(images, ensure_ascii=False, indent=2),
        "```",
        "",
        "## Output contract",
        "",
        "```json",
        json.dumps(known["output_contract"], ensure_ascii=False, indent=2),
        "```",
        "",
        "## Top-level keys",
        "",
        "`" + ", ".join(known["top_level_keys"]) + "`",
    ]
    (work / "intake_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"status": "ok", "report": str(work / "intake_report.md"), "json": str(work / "intake_report.json"),
                      "images": len(images), "label_candidates": len(label_records), "target_languages": known["target_languages"]},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
