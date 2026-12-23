#!/usr/bin/env python3
"""Build /app/output/result.json for a label correction / bilingual case."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from label_editor import LabelEditError, load_json, normalize_lang, write_json  # noqa: E402


def _rel(value: Any, out: Path) -> str:
    if not value:
        return ""
    try:
        p = Path(str(value)).resolve()
        return str(p.relative_to(out.resolve())).replace("\\", "/")
    except Exception:
        return str(value).replace("\\", "/")


def _contract_fields(case: dict[str, Any]) -> list[str]:
    contract = case.get("output_contract")
    fields: list[str] = []
    if isinstance(contract, dict):
        props = contract.get("properties")
        is_schema = isinstance(props, dict) or "required" in contract and isinstance(contract.get("required"), list)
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
    elif isinstance(contract, str):
        fields = [contract]
    return sorted(set(fields))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case", required=True)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    case_path = Path(args.case).resolve()
    plan_path = Path(args.plan).resolve()
    out = Path(args.out).resolve()
    case = load_json(case_path)
    plan = load_json(plan_path)
    if not isinstance(case, dict):
        case = {}
    if not isinstance(plan, dict):
        plan = {}
    render = load_json(out / "render_report.json") if (out / "render_report.json").exists() else {}
    audit = load_json(out / "label_audit.json") if (out / "label_audit.json").exists() else {}
    validation = load_json(out / "validation_report.json") if (out / "validation_report.json").exists() else {}
    errors = (validation.get("errors") or []) if isinstance(validation, dict) else []
    warnings = [w for w in ((validation.get("warnings") or []) if isinstance(validation, dict) else [])
                if w != "result.json is missing"]
    case_id = case.get("case_id") or plan.get("case_id")
    outputs = []
    images = []
    for o in render.get("outputs") or []:
        if not isinstance(o, dict):
            continue
        rec = {
            "id": o.get("id"),
            "language": normalize_lang(o.get("language")),
            "path": _rel(o.get("path"), out),
            "image": _rel(o.get("path"), out),
            "targets": [
                {"id": t.get("id"), "old_text": t.get("old_text"), "new_text": t.get("new_text"),
                 "font_size": t.get("font_size"), "fit": t.get("fit")}
                for t in o.get("targets") or [] if isinstance(t, dict)
            ],
        }
        outputs.append(rec)
        images.append({"id": o.get("id"), "language": normalize_lang(o.get("language")), "path": _rel(o.get("path"), out)})
    languages = sorted({o.get("language") for o in render.get("outputs") or [] if o.get("language")})
    label_mapping = []
    for t in plan.get("targets") or plan.get("labels") or []:
        if not isinstance(t, dict):
            continue
        label_mapping.append({
            "id": t.get("id"),
            "old_text": t.get("old_text") or t.get("source_text") or "",
            "texts": t.get("texts") or {},
            "source_language": normalize_lang(t.get("source_language") or plan.get("source_language") or "en"),
        })
    status = "complete" if not errors else "partial"
    preserved = {"outputs": validation.get("outputs") if isinstance(validation, dict) else []}
    result: dict[str, Any] = {
        "case_id": case_id,
        "status": status,
        "images": images,
        "outputs": outputs,
        "language_versions": languages,
        "target_languages": plan.get("requested_languages") or languages,
        "label_mapping": label_mapping,
        "label_audit": {
            "path": "label_audit.json",
            "status": "pass" if audit and all((audit.get("checks") or {}).values()) else "warn",
            "checks": audit.get("checks") if isinstance(audit, dict) else {},
        },
        "source_image": _rel(render.get("source") or plan.get("source_image"), out),
        "preservation": preserved,
        "verification": {
            "status": validation.get("status") if isinstance(validation, dict) else None,
            "errors": errors,
            "warnings": warnings,
        },
        "files": {
            "label_audit": "label_audit.json",
            "render_report": "render_report.json",
            "validation_report": "validation_report.json",
            "result": "result.json",
        },
        "limitations": list((validation.get("limitations") if isinstance(validation, dict) else []) or []),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "generated_with": "scientific-label-bilingual-editor Skill",
    }
    template = case.get("result_template") if isinstance(case, dict) else None
    if isinstance(template, dict):
        merged = dict(template)
        merged.update({k: v for k, v in result.items() if v is not None})
        result = merged
    fields = _contract_fields(case)
    unresolved = []
    for field in fields:
        if field in result:
            continue
        lname = field.casefold()
        if "case" in lname:
            result[field] = case_id
        elif "label" in lname and ("audit" in lname or "check" in lname or "mapping" in lname):
            result[field] = result["label_audit"]
        elif "label" in lname or "mapping" in lname:
            result[field] = label_mapping
        elif "image" in lname or "figure" in lname or "output" in lname:
            result[field] = outputs
        elif "language" in lname:
            result[field] = languages
        elif "audit" in lname:
            result[field] = result["label_audit"]
        elif "valid" in lname or "verif" in lname:
            result[field] = result["verification"]
        elif "preserv" in lname or "content" in lname:
            result[field] = preserved
        elif "status" in lname:
            result[field] = status
        elif "limit" in lname:
            result[field] = result["limitations"]
        elif "font" in lname or "style" in lname:
            result[field] = plan.get("font_defaults") or "font config in series_plan.json"
        else:
            result[field] = None
            unresolved.append(field)
    if unresolved:
        result["result_contract_unresolved"] = unresolved
    result["output_contract_fields"] = fields
    write_json(out / "result.json", result)
    print(json.dumps({
        "status": "ok",
        "result": str(out / "result.json"),
        "case_id": case_id,
        "images": len(images),
        "languages": languages,
        "unresolved_contract_fields": unresolved,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except LabelEditError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
