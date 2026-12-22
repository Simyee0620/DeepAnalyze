#!/usr/bin/env python3
"""Compare generated figure labels with source-figure labels where available.

This closes a gap in content_check: a plan can be internally consistent while
still having dropped a label from the source figure.  The audit extracts SVG
<text>, uses optional OCR for raster sources, and also accepts an explicit
labels sidecar for cases where the runtime provides a separate vision/OCR tool.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Iterable

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from figureseries import IMAGE_EXTS, load_json, write_json  # noqa: E402
from validate_series import _all_text, _figures  # noqa: E402


def _norm(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def _dedupe(values: Iterable[str]) -> list[str]:
    out = []
    seen = set()
    for value in values:
        s = re.sub(r"\s+", " ", str(value or "")).strip()
        if not s or s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out


def _svg_labels(path: Path) -> tuple[list[str], dict[str, Any]]:
    root = ET.parse(path).getroot()
    labels: list[str] = []
    for el in root.iter():
        tag = el.tag.split("}")[-1]
        if tag == "text":
            try:
                raw = "".join(el.itertext()) if tag == "text" else "".join(el.itertext())
            except Exception:
                raw = el.text or ""
            text = re.sub(r"\s+", " ", raw).strip()
            if text and len(text) <= 400:
                labels.append(text)
        for attr in ("aria-label", "data-label", "data-title"):
            if el.attrib.get(attr):
                labels.append(str(el.attrib[attr]))
    return _dedupe(labels), {"elements": sum(1 for _ in root.iter()), "text_like": len(labels)}


def _ocr_labels(path: Path, lang: str) -> tuple[list[str], str | None, str]:
    """Return labels, used engine, and a note.  OCR is optional and conservative."""
    try:
        import pytesseract  # type: ignore
        from PIL import Image
    except Exception as exc:
        return [], None, f"pytesseract/Pillow unavailable: {exc}"
    try:
        # This also verifies the Tesseract executable is present.
        pytesseract.get_tesseract_version()
    except Exception as exc:
        return [], None, f"Tesseract executable unavailable: {exc}"
    try:
        with Image.open(path) as im:
            txt = pytesseract.image_to_string(im, lang=lang or "eng")
        lines = [re.sub(r"\s+", " ", line).strip() for line in txt.splitlines()]
        return _dedupe(lines), "pytesseract", ""
    except Exception as exc:
        return [], None, f"OCR failed: {exc}"


def _sidecar_labels(path: Path) -> list[str]:
    candidates = [
        Path(str(path) + ".labels.json"),
        path.with_suffix(".labels.json"),
        Path(str(path) + ".labels.txt"),
        path.with_suffix(".labels.txt"),
    ]
    for candidate in candidates:
        if not candidate.exists():
            continue
        try:
            if candidate.suffix == ".json":
                value = load_json(candidate)
                if isinstance(value, dict):
                    value = value.get("labels") or value.get("text") or value.get("required_labels") or []
                if isinstance(value, str):
                    value = [value]
                if isinstance(value, list):
                    return _dedupe(str(v) for v in value)
            else:
                return _dedupe(line for line in candidate.read_text(encoding="utf-8-sig").splitlines())
        except Exception:
            continue
    return []


def _resolve(value: Any, *bases: Path) -> Path | None:
    if not value:
        return None
    p = Path(str(value)).expanduser()
    candidates = [p] if p.is_absolute() else []
    if not p.is_absolute():
        for base in bases:
            candidates.append(base / p)
    for candidate in candidates:
        try:
            if candidate.exists() and candidate.is_file():
                return candidate.resolve()
        except Exception:
            continue
    return None


def _case_figure(case: dict[str, Any], fig_id: str) -> dict[str, Any] | None:
    figures = case.get("figures")
    if isinstance(figures, dict):
        value = figures.get(fig_id)
        if isinstance(value, dict):
            return value
    if isinstance(figures, list):
        for item in figures:
            if isinstance(item, dict) and str(item.get("id") or item.get("figure_id")) == str(fig_id):
                return item
    return None


def _case_source_figures(case: dict[str, Any]) -> dict[str, Any]:
    raw = case.get("source_figures") if isinstance(case, dict) else None
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, list):
        result: dict[str, Any] = {}
        for i, item in enumerate(raw):
            if isinstance(item, dict):
                key = str(item.get("id") or item.get("figure_id") or f"index-{i}")
                result[key] = item
            else:
                result[f"index-{i}"] = item
        return result
    return {}


def _labels_for_figure(case: dict[str, Any], figure: dict[str, Any],
                       plan_dir: Path, case_dir: Path, work: Path, out: Path,
                       labels_map: dict[str, Any], ocr_enabled: bool, ocr_lang: str) -> dict[str, Any]:
    fid = str(figure.get("id") or "")
    bases = [plan_dir, case_dir, work, out, Path.cwd()]
    candidates = [
        figure.get("source_figure"), figure.get("source"), figure.get("input_figure"),
        figure.get("reference_figure"), figure.get("replaces"),
    ]
    cf = _case_figure(case, fid) or {}
    for key in ("source_figure", "source", "input", "image", "file", "path", "reference_figure"):
        if cf.get(key):
            candidates.append(cf.get(key))
    source_map = _case_source_figures(case)
    if fid in source_map:
        val = source_map[fid]
        candidates.append(val.get("path") if isinstance(val, dict) else val)
    if str(figure.get("replaces") or "") in source_map:
        val = source_map[str(figure["replaces"])]
        candidates.append(val.get("path") if isinstance(val, dict) else val)

    source_path = None
    for candidate in candidates:
        if candidate and not isinstance(candidate, (dict, list)):
            source_path = _resolve(candidate, *bases, Path(str(figure.get("_source_dir") or "")))
            if source_path:
                break
    labels: list[str] = []
    source_kind = "none"
    label_source = "none"
    notes: list[str] = []
    source_info: dict[str, Any] = {}
    # Explicit labels supplied by the agent/vision tool take precedence.
    for key in (fid, str(source_path) if source_path else None, str(figure.get("source_figure") or "")):
        if key and labels_map.get(key):
            val = labels_map[key]
            if isinstance(val, dict):
                val = val.get("labels") or val.get("text") or []
            if isinstance(val, str):
                val = [val]
            if isinstance(val, list):
                labels = _dedupe(str(v) for v in val)
                label_source = "sidecar" if isinstance(labels_map.get(key), (list, str)) else "case"
                break
    case_labels = case.get("source_labels") if isinstance(case, dict) else None
    if not labels and isinstance(case_labels, dict):
        for key in (fid, str(source_path) if source_path else None):
            if key and key in case_labels:
                val = case_labels[key]
                labels = _dedupe(val if isinstance(val, list) else [val])
                label_source = "case"
                break
    if not labels and isinstance(figure.get("source_labels"), list):
        labels = _dedupe(str(v) for v in figure["source_labels"])
        label_source = "case"
    if not labels and source_path:
        side = _sidecar_labels(source_path)
        if side:
            labels = side
            label_source = "sidecar"
    if not labels and source_path:
        suffix = source_path.suffix.lower()
        if suffix == ".svg":
            try:
                labels, source_info = _svg_labels(source_path)
                source_kind = "svg"
                label_source = "svg" if labels else "none"
            except Exception as exc:
                notes.append(f"SVG source parse failed: {exc}")
        elif suffix in IMAGE_EXTS and ocr_enabled:
            labels, engine, note = _ocr_labels(source_path, ocr_lang)
            source_kind = "raster-ocr" if labels else "raster"
            label_source = "ocr" if labels else "none"
            source_info["ocr_engine"] = engine
            if note:
                notes.append(note)
        else:
            source_kind = "raster" if suffix in IMAGE_EXTS else "other"
    return {
        "figure_id": fid,
        "source": str(source_path) if source_path else "",
        "source_kind": source_kind,
        "label_source": label_source,
        "source_labels": labels,
        "source_info": source_info,
        "notes": notes,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case", required=True)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--out", required=True, help="output directory for content_audit_report.json")
    ap.add_argument("--work", default=".", help="work directory for resolving source paths")
    ap.add_argument("--labels-file", help="JSON mapping figure_id/source path to labels (from OCR/vision)")
    ap.add_argument("--ocr-lang", default="eng")
    ap.add_argument("--no-ocr", action="store_true")
    args = ap.parse_args()
    case_path = Path(args.case).resolve()
    plan_path = Path(args.plan).resolve()
    out = Path(args.out).resolve()
    work = Path(args.work).resolve()
    out.mkdir(parents=True, exist_ok=True)
    case = load_json(case_path)
    plan = load_json(plan_path)
    if not isinstance(case, dict):
        case = {}
    if not isinstance(plan, dict):
        plan = {}
    labels_map: dict[str, Any] = {}
    if args.labels_file:
        raw = load_json(args.labels_file)
        if isinstance(raw, dict):
            labels_map = raw.get("figures") if isinstance(raw.get("figures"), dict) else raw
        elif isinstance(raw, list):
            labels_map = {str(i): v for i, v in enumerate(raw)}
    figures = _figures(plan)
    figure_reports = []
    for figure in figures:
        entry = _labels_for_figure(case, figure, plan_path.parent, case_path.parent, work, out,
                                   labels_map, not args.no_ocr, args.ocr_lang)
        source_labels = _dedupe(entry["source_labels"])
        output_labels = _dedupe(_all_text(figure))
        source_set = {_norm(v) for v in source_labels}
        output_set = {_norm(v) for v in output_labels}
        # Use substring containment for source labels: some SVGs split a phrase
        # into several <text>/<tspan> runs while the output stores the full label.
        output_norm = [_norm(v) for v in output_labels]
        missing = [s for s in source_labels if not any(_norm(s) in o for o in output_norm)]
        extra = [s for s in output_labels if _norm(s) not in source_set] if source_set else []
        missing = _dedupe(missing)
        extra = _dedupe(extra)
        source_count = len(source_labels)
        coverage = round((source_count - len(missing)) / source_count, 4) if source_count else None
        if not source_labels:
            status = "unavailable"
        elif missing and entry["label_source"] == "ocr":
            status = "warn"
        elif missing:
            status = "fail"
        elif extra:
            status = "warn"
        else:
            status = "pass"
        figure_reports.append({
            **entry,
            "output_labels": output_labels,
            "missing": missing,
            "extra": extra,
            "source_label_count": source_count,
            "output_label_count": len(output_labels),
            "coverage": coverage,
            "status": status,
        })
    statuses = [r["status"] for r in figure_reports]
    if any(s == "fail" for s in statuses):
        overall = "fail"
    elif any(s == "warn" for s in statuses):
        overall = "warn"
    elif all(s == "unavailable" for s in statuses) or not statuses:
        overall = "unavailable"
    else:
        overall = "pass"
    missing_total = sum(len(r["missing"]) for r in figure_reports)
    source_total = sum(r["source_label_count"] for r in figure_reports)
    report = {
        "schema_version": "figure-series-content-audit/v1",
        "case_id": case.get("case_id") or plan.get("case_id"),
        "status": overall,
        "source_basis": [
            "source SVG text extraction",
            "optional raster OCR (pytesseract when available)",
            "labels sidecar / labels-file from a vision tool",
        ],
        "figures": figure_reports,
        "summary": {
            "figure_count": len(figure_reports),
            "figures_with_source_labels": sum(1 for r in figure_reports if r["source_labels"]),
            "source_labels": source_total,
            "missing_total": missing_total,
            "coverage": round((source_total - missing_total) / source_total, 4) if source_total else None,
            "label_sources": sorted({r["label_source"] for r in figure_reports}),
        },
        "notes": [
            "Missing labels from SVG/sidecar/case labels are errors; OCR-only misses are warnings because OCR can be noisy.",
            "Extra output labels are warnings: a source SVG may omit an edge label, or the output may add a title.",
            "No source figure or OCR/sidecar means 'unavailable' (not a pass). The plan's content_check still applies.",
        ],
    }
    write_json(out / "content_audit_report.json", report)
    print(json.dumps({
        "status": "ok",
        "report": str(out / "content_audit_report.json"),
        "audit_status": overall,
        "figures": len(figure_reports),
        "missing": missing_total,
        "coverage": report["summary"]["coverage"],
    }, ensure_ascii=False, indent=2))
    return 0 if overall in {"pass", "warn", "unavailable"} else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
