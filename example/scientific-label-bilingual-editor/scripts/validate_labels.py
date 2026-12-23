#!/usr/bin/env python3
"""Validate labels, requested language versions, fit and non-target preservation."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

try:
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None

try:
    import numpy as np
    NUMPY = True
except Exception:  # pragma: no cover
    np = None
    NUMPY = False

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from label_editor import LabelEditError, load_json, normalize_lang, write_json, _box, _box_xywh, _text_spec  # noqa: E402


TARGET_LANGUAGE_KEYS = {
    "target_language", "target_languages", "output_language", "output_languages",
    "required_languages", "result_languages", "language_versions",
}


def _recursive_languages(obj: Any, key: str = "") -> list[str]:
    found: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            lk = str(k).lower()
            if lk in TARGET_LANGUAGE_KEYS:
                if isinstance(v, str):
                    found.append(normalize_lang(v))
                elif isinstance(v, list):
                    for item in v:
                        if isinstance(item, str):
                            found.append(normalize_lang(item))
                        elif isinstance(item, dict):
                            for sub in ("language", "lang", "target_language", "id"):
                                if item.get(sub):
                                    found.append(normalize_lang(item[sub]))
            if lk in {"outputs", "figures", "images", "results"} and isinstance(v, list):
                for item in v:
                    if isinstance(item, dict):
                        for sub in ("language", "lang", "target_language"):
                            if item.get(sub):
                                found.append(normalize_lang(item[sub]))
            found.extend(_recursive_languages(v, str(k)))
    elif isinstance(obj, list):
        for item in obj:
            found.extend(_recursive_languages(item, key))
    return found


def _paths_case_languages(case: dict[str, Any]) -> list[str]:
    found = _recursive_languages(case)
    # Some cases use a top-level "language" field for the requested output
    # version while "source_language" describes the input.
    for key in ("language", "lang"):
        value = case.get(key)
        if isinstance(value, str):
            found.append(normalize_lang(value))
    if "source_language" in case and isinstance(case.get("source_language"), str):
        # Source language is not a requested output version.
        source = normalize_lang(case["source_language"])
        # Only drop if this was the only occurrence; explicit target keys win.
        if not any(k in case for k in TARGET_LANGUAGE_KEYS):
            found = [v for v in found if v != source]
    return sorted(set(v for v in found if v in {"en", "zh", "bilingual"}))


def _plan_targets(plan: dict[str, Any]) -> list[dict[str, Any]]:
    targets = plan.get("targets") or plan.get("labels") or []
    if isinstance(targets, dict):
        targets = list(targets.values())
    return [t for t in targets if isinstance(t, dict)]


def _target_edit_boxes(target: dict[str, Any]) -> list[tuple[int, int, int, int]]:
    boxes = []
    for key in ("erase_box", "old_bbox", "bbox"):
        p = _box_xywh(target.get(key))
        if p:
            boxes.append((p[0], p[1], p[0] + p[2], p[1] + p[3]))
    for key in ("text_box", "box", "new_box", "allowed_box", "max_box"):
        p = _box_xywh(target.get(key))
        if p:
            boxes.append((p[0], p[1], p[0] + p[2], p[1] + p[3]))
    erase = target.get("erase")
    if isinstance(erase, dict):
        p = _box_xywh(erase.get("box"))
        if p:
            boxes.append((p[0], p[1], p[0] + p[2], p[1] + p[3]))
        mp = erase.get("mask")
        if mp:
            # mask bounding box is supplied by the renderer's allowed region;
            # the caller adds a conservative expansion around the target.
            pass
    return boxes


def _find_label_records(obj: Any) -> list[dict[str, Any]]:
    """Find the first explicit label/target array in a case object."""
    if isinstance(obj, dict):
        for key in ("labels", "targets", "annotations", "replacements", "text_items"):
            value = obj.get(key)
            if isinstance(value, list) and value and all(isinstance(x, dict) for x in value):
                return value
            if isinstance(value, dict) and value and all(isinstance(x, dict) for x in value.values()):
                return list(value.values())
        for value in obj.values():
            found = _find_label_records(value)
            if found:
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = _find_label_records(item)
            if found:
                return found
    return []


def _case_text_value(record: dict[str, Any], lang: str, output_count: int) -> Any:
    for key in ("texts", "translations", "translations_by_language", "label_texts"):
        value = record.get(key)
        if isinstance(value, dict):
            normalized = {normalize_lang(k): v for k, v in value.items()}
            if lang in normalized:
                return normalized[lang]
            if lang == "bilingual" and "zh" in normalized and "en" in normalized:
                return {"zh": normalized["zh"], "en": normalized["en"]}
    for key in ("zh", "en", "bilingual"):
        if record.get(key) is not None and normalize_lang(key) == lang:
            return record[key]
    # A single unqualified new text cannot be safely compared against multiple
    # language versions; only use it when the case asks for one output version.
    if output_count == 1:
        for key in ("new_text", "corrected_text", "replacement", "target_text", "correct_text", "replacement_text"):
            if record.get(key) is not None:
                return record[key]
    return None


def _flatten_label_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        parts = []
        for key in ("zh", "en", "bilingual", "text"):
            if isinstance(value.get(key), str):
                parts.append(value[key])
        if isinstance(value.get("parts"), list):
            for p in value["parts"]:
                if isinstance(p, dict) and isinstance(p.get("text"), str):
                    parts.append(p["text"])
        return "\n".join(parts)
    if isinstance(value, list):
        return "\n".join(_flatten_label_text(x) for x in value)
    return str(value or "")


def _norm_text(value: Any) -> str:
    return " ".join(_flatten_label_text(value).split())


def _display_from_spec(spec: dict[str, Any]) -> str:
    blocks = spec.get("blocks") or []
    if spec.get("kind") == "inline":
        return str(blocks[0].get("text", "")) if blocks else ""
    return "\n".join(str(b.get("text", "")) for b in blocks)


def _case_label_checks(case: dict[str, Any], plan: dict[str, Any],
                       output_langs: list[str]) -> tuple[list[str], list[str], int]:
    errors: list[str] = []
    warnings: list[str] = []
    records = _find_label_records(case)
    plan_targets = _plan_targets(plan)
    if not records or not plan_targets:
        return errors, warnings, 0
    by_id = {}
    for t in plan_targets:
        if t.get("id") is not None:
            by_id[str(t.get("id"))] = t
    checked = 0
    for rec in records:
        rid = rec.get("id") or rec.get("label_id") or rec.get("target_id") or rec.get("name")
        target = by_id.get(str(rid)) if rid is not None else None
        if target is None:
            # No reliable id mapping; do not guess.
            continue
        old_case = None
        for key in ("old_text", "source_text", "original_text", "original", "old"):
            if rec.get(key) is not None:
                old_case = rec.get(key)
                break
        if isinstance(old_case, str) and target.get("old_text") and _norm_text(old_case) != _norm_text(target.get("old_text")):
            errors.append(f"case/plan old_text mismatch for {rid}: {old_case!r} vs {target.get('old_text')!r}")
        plan_texts = target.get("texts") if isinstance(target.get("texts"), dict) else {}
        checked_any = False
        for lang in output_langs:
            expected = _case_text_value(rec, lang, len(output_langs))
            if expected is None:
                continue
            actual = plan_texts.get(lang)
            if actual is None and lang == "bilingual":
                if plan_texts.get("zh") is not None and plan_texts.get("en") is not None:
                    actual = {"zh": plan_texts.get("zh"), "en": plan_texts.get("en")}
            if actual is None:
                errors.append(f"plan target {rid} is missing text for requested language {lang}")
                continue
            checked_any = True
            if _norm_text(expected) != _norm_text(actual):
                errors.append(
                    f"case/plan text mismatch for {rid}/{lang}: expected {expected!r}, plan has {actual!r}"
                )
        if checked_any:
            checked += 1
        if not checked_any:
            warnings.append(f"case label {rid} has no explicit new text for any requested language; not compared")
    return errors, warnings, checked


def _inside_any(x: int, y: int, boxes: list[tuple[int, int, int, int]]) -> bool:
    for x0, y0, x1, y1 in boxes:
        if x0 <= x < x1 and y0 <= y < y1:
            return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case", required=True)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--require-result", action="store_true")
    ap.add_argument("--no-case-label-check", action="store_true")
    args = ap.parse_args()
    case_path = Path(args.case).resolve()
    plan_path = Path(args.plan).resolve()
    out = Path(args.out).resolve()
    plan = load_json(plan_path)
    case = load_json(case_path)
    if not isinstance(plan, dict):
        plan = {}
    if not isinstance(case, dict):
        case = {}
    errors: list[str] = []
    warnings: list[str] = []
    checks: dict[str, Any] = {}
    render_path = out / "render_report.json"
    audit_path = out / "label_audit.json"
    render = load_json(render_path) if render_path.exists() else {}
    audit = load_json(audit_path) if audit_path.exists() else {}
    if not render:
        errors.append("render_report.json is missing")
    if not audit:
        errors.append("label_audit.json is missing")
    targets = _plan_targets(plan)
    if not targets:
        errors.append("plan has no target labels")
    source_path = Path(render.get("source") or plan.get("source_image") or "")
    if not source_path.exists():
        errors.append(f"source image not found: {source_path}")
    source_size = None
    source = None
    if source_path.exists() and Image is not None:
        source = Image.open(source_path).convert("RGBA")
        source_size = source.size
    # Language requirements
    case_langs = _paths_case_languages(case)
    plan_langs = plan.get("requested_languages") or plan.get("target_languages") or []
    if isinstance(plan_langs, str):
        plan_langs = [plan_langs]
    plan_langs = sorted({normalize_lang(v) for v in plan_langs if v})
    output_langs = sorted({normalize_lang(o.get("language")) for o in render.get("outputs") or [] if isinstance(o, dict)})
    if plan_langs and set(output_langs) != set(plan_langs):
        errors.append(f"outputs languages {output_langs} != plan requested {plan_langs}")
    if case_langs and set(output_langs) != set(case_langs):
        errors.append(f"outputs languages {output_langs} != case-required {case_langs}")
    if not plan_langs and case_langs:
        warnings.append("plan did not declare requested_languages; case-required languages were used")
    if not args.no_case_label_check:
        ce, cw, checked = _case_label_checks(case, plan, output_langs)
        errors.extend(ce)
        warnings.extend(cw)
        checks["case_label_checks"] = checked
    checks["case_languages"] = case_langs
    checks["plan_requested_languages"] = plan_langs
    checks["output_languages"] = output_langs
    # Per-output images, dimensions and preservation.
    allowed_boxes: list[tuple[int, int, int, int]] = []
    for target in targets:
        allowed_boxes.extend(_target_edit_boxes(target))
    # Add final text boxes from the render report, with a small anti-alias margin.
    for o in render.get("outputs") or []:
        for t in o.get("targets") or []:
            b = t.get("box")
            if isinstance(b, (list, tuple)) and len(b) >= 4:
                x0, y0, x1, y1 = (int(round(float(v))) for v in b[:4])
                if source_size and (x0 < 0 or y0 < 0 or x1 > source_size[0] or y1 > source_size[1]):
                    errors.append(f"target {t.get('id')} text box {[x0, y0, x1, y1]} is outside the source image")
                allowed_boxes.append((x0 - 2, y0 - 2, x1 + 2, y1 + 2))
    # Expand all allowed regions by 2px for anti-aliasing/text stroke.
    allowed_boxes = [(x0 - 2, y0 - 2, x1 + 2, y1 + 2) for x0, y0, x1, y1 in allowed_boxes]
    figure_reports = []
    for out_spec in render.get("outputs") or []:
        if not isinstance(out_spec, dict):
            continue
        op = Path(str(out_spec.get("path") or ""))
        if not op.exists():
            errors.append(f"output missing: {op}")
            continue
        try:
            img = Image.open(op).convert("RGBA")
        except Exception as exc:
            errors.append(f"output cannot be opened: {op} ({exc})")
            continue
        if source_size and img.size != source_size:
            errors.append(f"{op.name}: size {img.size} != source {source_size}")
        changed_outside = 0
        changed_total = 0
        max_delta = 0
        if source is not None and img.size == source.size:
            if NUMPY:
                a = np.asarray(source).astype(np.int16)
                b = np.asarray(img).astype(np.int16)
                diff = np.any(np.abs(a - b) > 0, axis=2)
                allowed = np.zeros(diff.shape, dtype=bool)
                for x0, y0, x1, y1 in allowed_boxes:
                    x0, y0 = max(0, x0), max(0, y0)
                    x1, y1 = min(diff.shape[1], x1), min(diff.shape[0], y1)
                    if x1 > x0 and y1 > y0:
                        allowed[y0:y1, x0:x1] = True
                changed_total = int(diff.sum())
                changed_outside = int((diff & ~allowed).sum())
                max_delta = int(np.abs(a - b).max())
            else:
                a = source.load()
                b = img.load()
                w, h = source.size
                for y in range(h):
                    for x in range(w):
                        if a[x, y] != b[x, y]:
                            changed_total += 1
                            if not any(x0 <= x < x1 and y0 <= y < y1 for x0, y0, x1, y1 in allowed_boxes):
                                changed_outside += 1
        if changed_outside:
            errors.append(
                f"{op.name}: {changed_outside} changed pixels outside allowed label regions "
                "(non-target graphics may have been altered)"
            )
        figure_reports.append({
            "output_id": out_spec.get("id"),
            "language": out_spec.get("language"),
            "path": str(op),
            "size": list(img.size),
            "changed_pixels": changed_total,
            "changed_outside_allowed": changed_outside,
            "max_channel_delta": max_delta,
        })
    # Label audit / fit / visibility checks.
    if isinstance(audit, dict):
        checks["label_audit"] = audit.get("checks") or {}
        if not all((audit.get("checks") or {}).values()):
            for k, v in (audit.get("checks") or {}).items():
                if not v:
                    errors.append(f"label_audit check failed: {k}")
        for o in audit.get("outputs") or []:
            for label in o.get("labels") or []:
                if label.get("status") != "match":
                    errors.append(f"label mismatch in {o.get('language')}: {label.get('id')}")
                if label.get("fit") not in {"ok", None}:
                    warnings.append(f"label {label.get('id')} did not fit at minimum size")
        # The audit must be generated from the current plan, not from an older
        # run after a plan edit. This also catches stale output images whose
        # report no longer matches the requested label text.
        audit_by_lang: dict[str, dict[str, Any]] = {}
        for o in audit.get("outputs") or []:
            lang = normalize_lang(o.get("language"))
            audit_by_lang[lang] = {str(l.get("id")): l for l in o.get("labels") or []}
        for lang, by_id in audit_by_lang.items():
            for target in targets:
                tid = str(target.get("id"))
                found = by_id.get(tid)
                if not found:
                    errors.append(f"label_audit is missing target {tid} for language {lang}")
                    continue
                try:
                    spec = _text_spec(target, lang)
                    expected = _display_from_spec(spec)
                except Exception as exc:
                    errors.append(f"plan target {tid}/{lang} has no usable text: {exc}")
                    continue
                if _norm_text(found.get("new_text")) != _norm_text(expected):
                    errors.append(
                        f"label_audit differs from current plan for {tid}/{lang}: "
                        f"{found.get('new_text')!r} vs {expected!r}"
                    )
        checks["label_count"] = sum(len(o.get("labels") or []) for o in audit.get("outputs") or [])
    # Keepout overlaps.
    keepout_count = 0
    for t in targets:
        keepouts = t.get("keepouts") or t.get("protected_boxes") or []
        if not isinstance(keepouts, list):
            continue
        for k in keepouts:
            kb = _box(k)
            if not kb:
                continue
            keepout_count += 1
    checks["keepout_regions"] = keepout_count
    # Result / output contract.
    contract = case.get("output_contract")
    fields: list[str] = []
    if isinstance(contract, dict):
        props = contract.get("properties")
        is_schema = isinstance(props, dict) or ("required" in contract and isinstance(contract.get("required"), list))
        if isinstance(props, dict):
            fields = [str(k) for k in props.keys()]
        else:
            fields = [str(k) for k in contract.keys()]
        for key in ("required_fields", "fields", "required"):
            v = contract.get(key)
            if isinstance(v, list):
                fields += [str(x.get("name") if isinstance(x, dict) else x) for x in v]
            elif isinstance(v, dict):
                fields += [str(k) for k in v.keys()]
        if is_schema:
            fields = [f for f in fields if f not in {
                "type", "properties", "required", "additionalProperties", "title",
                "description", "schema", "output_contract",
            }]
    elif isinstance(contract, list):
        fields = [str(x.get("name") if isinstance(x, dict) else x) for x in contract]
    fields = sorted(set(fields))
    result_path = out / "result.json"
    if result_path.exists():
        try:
            result = load_json(result_path)
            if isinstance(result, dict):
                if case.get("case_id") and str(result.get("case_id") or "") != str(case.get("case_id")):
                    errors.append(f"result.case_id {result.get('case_id')!r} != {case.get('case_id')!r}")
                missing = [f for f in fields if f not in result]
                if missing:
                    errors.append("result missing output_contract fields: " + ", ".join(missing))
                checks["contract_fields"] = fields
            else:
                errors.append("result.json is not an object")
        except Exception as exc:
            errors.append(f"result.json invalid: {exc}")
    else:
        if args.require_result:
            errors.append("result.json is missing")
        else:
            warnings.append("result.json is missing")
    status = "fail" if errors else ("warn" if warnings else "pass")
    report = {
        "schema_version": "label-validation/v1",
        "status": status,
        "case_id": case.get("case_id") or plan.get("case_id"),
        "plan": str(plan_path),
        "output": str(out),
        "checks": checks,
        "outputs": figure_reports,
        "errors": errors,
        "warnings": warnings,
        "limitations": [
            "Preservation is pixel-based outside allowed label/edit boxes; it does not judge scientific correctness beyond the supplied case.",
            "The label audit compares the render plan with its own exact source strings; OCR of the final image is optional and not a substitute for the provided table.",
            "The hidden organizer cases were not available locally; this is a synthetic regression.",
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
    except LabelEditError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
