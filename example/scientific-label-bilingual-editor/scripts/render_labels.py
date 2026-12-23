#!/usr/bin/env python3
"""Apply corrected labels and requested language versions to the source image."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from label_editor import (  # noqa: E402
    LabelEditError,
    load_json,
    normalize_lang,
    render_plan,
    write_json,
    _text_spec,
)


def _display_text(spec: dict[str, Any]) -> str:
    blocks = spec.get("blocks") or []
    if spec.get("kind") == "inline":
        return str(blocks[0].get("text", "")) if blocks else ""
    return "\n".join(str(b.get("text", "")) for b in blocks)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--case", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    plan_path = Path(args.plan).resolve()
    case_path = Path(args.case).resolve()
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    plan = load_json(plan_path)
    case = load_json(case_path)
    if not isinstance(plan, dict):
        raise LabelEditError("plan must be an object")
    report = render_plan(plan, plan_path, case if isinstance(case, dict) else {}, out, case_path)
    # Build an explicit old -> new label audit per requested output.
    labels_audit = []
    case_id = plan.get("case_id") or (case or {}).get("case_id")
    targets = plan.get("targets") or plan.get("labels") or []
    if isinstance(targets, dict):
        targets = list(targets.values())
    targets = [t for t in targets if isinstance(t, dict)]
    for output in report.get("outputs") or []:
        labels = []
        for target in targets:
            lang = normalize_lang(output.get("language"))
            spec = _text_spec(target, lang)
            expected = _display_text(spec)
            rendered = next((x for x in output.get("targets") or [] if str(x.get("id")) == str(target.get("id"))), {})
            rendered_text = str(rendered.get("new_text") or "")
            def norm(s):
                return " ".join(str(s or "").split())
            status = "match" if norm(expected) == norm(rendered_text) else "mismatch"
            labels.append({
                "id": target.get("id"),
                "old_text": target.get("old_text") or target.get("source_text") or "",
                "new_text": expected,
                "rendered_text": rendered_text,
                "language": lang,
                "font_size": rendered.get("font_size"),
                "line_count": rendered.get("line_count"),
                "fit": rendered.get("fit"),
                "status": status,
            })
        labels_audit.append({
            "output_id": output.get("id"),
            "language": output.get("language"),
            "path": output.get("path"),
            "labels": labels,
        })
    languages = sorted({normalize_lang(o.get("language")) for o in report.get("outputs") or []})
    requested = plan.get("requested_languages") or plan.get("target_languages")
    if isinstance(requested, str):
        requested = [requested]
    requested_norm = sorted({normalize_lang(v) for v in (requested or [])})
    checks = {
        "all_outputs_present": all(Path(o.get("path") or "").exists() for o in report.get("outputs") or []),
        "all_expected_languages_present": (not requested_norm) or set(languages) == set(requested_norm),
        "no_extra_language_versions": (not requested_norm) or set(languages) <= set(requested_norm),
        "no_label_mismatch": all(l.get("status") == "match" for o in labels_audit for l in o.get("labels") or []),
        "no_fit_overflow": all(l.get("fit") == "ok" for o in labels_audit for l in o.get("labels") or []),
    }
    audit = {
        "schema_version": "label-audit/v1",
        "case_id": case_id,
        "source_language": normalize_lang(plan.get("source_language") or "en"),
        "requested_languages": requested_norm,
        "output_languages": languages,
        "outputs": labels_audit,
        "checks": checks,
        "notes": [
            "new_text is copied from the case-provided label table; no terminology is translated by the Skill.",
            "No language version beyond the requested outputs is produced.",
            "The audit is a render-plan/audit comparison; when OCR is available, an additional visual check is recommended.",
        ],
    }
    write_json(out / "label_audit.json", audit)
    print(json.dumps({
        "status": "ok",
        "render_report": str(out / "render_report.json"),
        "label_audit": str(out / "label_audit.json"),
        "outputs": [{"id": o.get("id"), "language": o.get("language"), "path": o.get("path")} for o in report.get("outputs") or []],
        "checks": checks,
        "warnings": report.get("warnings") or [],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except LabelEditError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
