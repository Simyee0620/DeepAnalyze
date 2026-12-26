#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Contract finalizer and validator for the multistep data-analysis skill.

Run AFTER pipeline.py:
    python3 finalize.py --case /input --out /app/output

What it does
------------
1. Discovers output-contract fields from every place a case can declare them:
   case.json keys (output_contract / contract / result_fields / ...), separate
   contract or interface files (output_contract.json/.md/.txt/.yaml,
   synthetic_public_interface.*, deliverables.*), and simple bullet lists.
2. For each declared field missing at the top level of result.json, tries to
   fill it from computed outputs via exact results keys and documented aliases
   (cleaned_data, figures, statistics, report, ...).
3. Validates: contract fields non-null, case_id matches, referenced artifacts
   exist, report.md exists. Writes evidence/final_validation.json.
4. Keeps status honest: if a required contract field is still missing, status
   becomes "partial" and the missing fields are recorded in anomalies.

Exit code 0 whenever finalization ran (even if partial); 2 if result.json is
missing/unreadable.
"""

import argparse
import json
import os
import re
import sys


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def read_text(path):
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            with open(path, "r", encoding=enc) as f:
                return f.read()
        except UnicodeDecodeError:
            continue
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


WRAPPER_KEYS = ("output_contract", "outputContract", "contract", "required_outputs",
                "result_fields", "required_fields", "optional_fields", "fields",
                "outputs", "deliverables", "properties", "required", "optional")


def add_fields(fields, name, desc="", source="", required=True):
    name = str(name).strip().strip("`*\"' ")
    if not name or len(name) > 80 or " " in name:
        return
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name):
        return
    desc_s = str(desc)
    if "optional" in desc_s.lower() or "可选" in desc_s:
        required = False
    if name not in fields:
        fields[name] = {"description": desc_s[:300], "source": source,
                        "required": bool(required)}
    elif required and not fields[name].get("required", True):
        fields[name]["required"] = True


def fields_from_json_obj(obj, fields, source, required=True):
    if isinstance(obj, dict):
        req_names = None
        if isinstance(obj.get("required"), list):
            req_names = {str(x) for x in obj["required"] if isinstance(x, str)}
        if isinstance(obj.get("properties"), dict):
            for pk, pv in obj["properties"].items():
                desc = pv if isinstance(pv, str) else json.dumps(pv, ensure_ascii=False, default=str)
                is_req = bool(required) and (req_names is None or str(pk) in req_names)
                add_fields(fields, pk, desc, source, required=is_req)
        for wrap in ("output_contract", "outputContract", "contract", "required_outputs",
                     "result_fields", "required_fields", "optional_fields", "fields",
                     "outputs", "deliverables"):
            if isinstance(obj.get(wrap), (dict, list)):
                fields_from_json_obj(obj[wrap], fields, source,
                                     required=bool(required) and wrap != "optional_fields")
        if isinstance(obj.get("required"), list) and not isinstance(obj.get("properties"), dict):
            for nm in obj["required"]:
                if isinstance(nm, str):
                    add_fields(fields, nm, "", source, required=required)
        if isinstance(obj.get("optional"), list):
            for nm in obj["optional"]:
                if isinstance(nm, str):
                    add_fields(fields, nm, "", source, required=False)
        for k, v in obj.items():
            if str(k).startswith("_") or k in WRAPPER_KEYS or k in ("type", "additionalProperties",
                                                                    "$schema"):
                continue
            desc = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)
            add_fields(fields, k, desc, source, required=required)
    elif isinstance(obj, list):
        for item in obj:
            if isinstance(item, str):
                add_fields(fields, item, "", source, required=required)
            elif isinstance(item, dict) and (item.get("name") or item.get("field")):
                add_fields(fields, item.get("name") or item.get("field"),
                           item.get("description") or item.get("type") or "", source,
                           required=bool(required) and not bool(item.get("optional")))


def _parse_fence(lines, fields, source):
    """Parse a fenced code block inside a contract document: JSON first, then
    top-level `key: value` lines (YAML-like)."""
    block = "\n".join(lines).strip()
    if not block:
        return
    try:
        obj = json.loads(block)
        if isinstance(obj, (dict, list)):
            fields_from_json_obj(obj, fields, source)
            return
    except Exception:
        pass
    for ln in lines:
        if not ln.strip() or ln[:1].isspace():
            continue
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*[:：]\s*(.*)$", ln.strip())
        if m:
            add_fields(fields, m.group(1), m.group(2).strip().strip("\"'"), source)


def fields_from_text(text, fields, source):
    """Markdown / plain-text contract: look for field-ish tokens in the whole
    document, preferring lines under output/contract headings, bullet lists
    and fenced JSON/YAML code blocks."""
    lines = text.splitlines()
    in_section = False
    in_fence = False
    fence_lines = []
    doc_is_contract = any(k in text.lower() for k in
                          ("output", "contract", "deliverable", "输出", "契约", "字段"))
    for ln in lines:
        if ln.strip().startswith("```"):
            if not in_fence:
                in_fence = True
                fence_lines = []
            else:
                in_fence = False
                if in_section or doc_is_contract:
                    _parse_fence(fence_lines, fields, source)
                fence_lines = []
            continue
        if in_fence:
            fence_lines.append(ln)
            continue
        low = ln.lower()
        if re.match(r"^\s*#{1,6}\s+", ln):
            in_section = any(k in low for k in ("output", "contract", "deliverable", "field",
                                                "输出", "契约", "字段", "交付"))
            continue
        if not in_section and not any(k in low for k in ("output", "contract", "deliverable",
                                                          "must contain", "required", "输出", "契约")):
            continue
        # bullet forms: - field_name: description | - `field_name`
        m = re.match(r"^\s*[-*+]\s+`?([A-Za-z_][A-Za-z0-9_]*)`?\s*(?:[:：\-—]\s*(.*))?$", ln)
        if m:
            add_fields(fields, m.group(1), m.group(2) or "", source)
            continue
        # plain form: field_name: description
        m = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*[:：]\s*(.+)$", ln)
        if m and m.group(1).lower() not in ("note", "notes", "example", "task", "source",
                                             "format", "warning", "tip", "description",
                                             "title", "input", "output", "input_files"):
            add_fields(fields, m.group(1), m.group(2), source)
            continue
        # inline backticked names on a contract-ish line
        for tok in re.findall(r"`([A-Za-z_][A-Za-z0-9_]*)`", ln):
            add_fields(fields, tok, ln.strip()[:200], source)


EXPLICIT_CONTAINERS = ("output_contract", "outputContract", "contract",
                       "result_fields", "required_fields", "output_fields",
                       "expected_output", "expected_outputs", "deliverables",
                       "output_contract_fields", "outputs", "fields",
                       "required", "optional", "properties")


def fields_from_case_json(obj, fields, source):
    """case.json: explicit contract containers win; only when none exist fall
    back to v2's permissive top-level key discovery."""
    if isinstance(obj, dict):
        explicit = [k for k in EXPLICIT_CONTAINERS if isinstance(obj.get(k), (dict, list))]
        if explicit:
            fields_from_json_obj({k: obj[k] for k in explicit}, fields, source)
            cid = obj.get("case_id")
            if isinstance(cid, str):
                add_fields(fields, "case_id", "identical to case.json case_id", source)
        else:
            fields_from_json_obj(obj, fields, source)
    elif isinstance(obj, list):
        fields_from_json_obj(obj, fields, source)


def discover_contract(case_dir):
    fields = {}
    sources = []
    # 1) case.json
    for name in ("case.json", "task.json"):
        p = os.path.join(case_dir, name)
        if os.path.exists(p):
            try:
                obj = load_json(p)
                sub = {}
                fields_from_case_json(obj, sub, name)
                for k, v in sub.items():
                    if k not in fields:
                        fields[k] = v
                sources.append(name)
            except Exception:
                pass
    # 2) separate contract / interface / deliverables files
    pat = re.compile(r"(output[-_ ]?contract|contract|deliverable|interface|schema|required)", re.I)
    for root, dirs, files in os.walk(case_dir):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
        for fn in sorted(files):
            if fn.lower() in ("case.json", "task.json", "task.md", "task.txt"):
                continue
            if not pat.search(fn):
                continue
            p = os.path.join(root, fn)
            rel = os.path.relpath(p, case_dir).replace("\\", "/")
            try:
                if fn.lower().endswith(".json"):
                    sub = {}
                    fields_from_json_obj(load_json(p), sub, rel)
                    for k, v in sub.items():
                        if k not in fields:
                            fields[k] = v
                    sources.append(rel)
                elif fn.lower().endswith((".md", ".txt", ".yaml", ".yml", ".rst")):
                    sub = {}
                    fields_from_text(read_text(p), sub, rel)
                    for k, v in sub.items():
                        if k not in fields:
                            fields[k] = v
                    sources.append(rel)
            except Exception:
                continue
    return fields, sources


def infer_artifacts(out_dir, result):
    cleaned = []
    data_dir = os.path.join(out_dir, "data")
    if os.path.isdir(data_dir):
        for fn in sorted(os.listdir(data_dir)):
            if fn.endswith("_cleaned.csv"):
                cleaned.append("data/" + fn)
    stats = result.get("results", {}).get("statistics") or {}
    figs = [f.get("file", "").replace("\\", "/") for f in
            (result.get("results", {}).get("figures") or []) if isinstance(f, dict)]
    return {
        "cleaned_data": cleaned[0] if cleaned else None,
        "cleaned_table": cleaned[0] if cleaned else None,
        "cleaned_file": cleaned[0] if cleaned else None,
        "cleaned_csv": cleaned[0] if cleaned else None,
        "cleaned_data_files": cleaned,
        "cleaned_tables": cleaned,
        "cleaned_dataset_path": cleaned[0] if cleaned else None,
        "cleaned_dataset": cleaned[0] if cleaned else None,
        "data_files": cleaned,
        "tables": cleaned,
        "data": cleaned,
        "datasets": cleaned,
        "dataset": cleaned[0] if cleaned else None,
        "cleaned_rows": (result.get("results", {}).get("cleaning") or [{}])[0].get("rows_cleaned"),
        "figures": figs,
        "figure_paths": figs,
        "figure_files": figs,
        "key_figures": figs,
        "plots": figs,
        "charts": figs,
        "statistics": stats,
        "stats": stats,
        "statistics_file": "statistics.json",
        "report": "report.md",
        "analysis_report": "report.md",
        "report_path": "report.md",
        "report_file": "report.md",
        "database": result.get("results", {}).get("database") or [],
        "sql_results": result.get("results", {}).get("database") or [],
        "sql_query_results": result.get("results", {}).get("database") or [],
        "query_results": result.get("results", {}).get("database") or [],
        "queries": result.get("results", {}).get("database") or [],
        "log": "evidence/change_log.jsonl",
        "change_log": "evidence/change_log.jsonl",
        "cleaning_changes": "evidence/cleaning_changes.csv",
        "qc": "evidence/qc_report.json",
        "quality_checks": "evidence/qc_report.json",
        "code": "pipeline.py",
        "script": "pipeline.py",
        "pipeline": "pipeline.py",
        "environment": "evidence/environment.json",
    }


def file_exists_ref(out_dir, value):
    """Check a string reference to a file in out_dir, if it looks like a path."""
    if not isinstance(value, str):
        return True
    v = value.strip()
    if not v or len(v) > 200 or "\n" in v:
        return True
    if re.match(r"^[a-z]+://", v):
        return True
    cand = os.path.join(out_dir, v.replace("\\", "/"))
    if os.path.exists(cand):
        return True
    if os.path.exists(os.path.join(out_dir, v)):
        return True
    return False


def main(argv=None):
    ap = argparse.ArgumentParser(description="finalize and validate result.json against the case contract")
    ap.add_argument("--case", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--work", default=None)
    args = ap.parse_args(argv)

    res_path = os.path.join(args.out, "result.json")
    if not os.path.exists(res_path):
        print("FATAL: result.json not found: " + res_path, file=sys.stderr)
        return 2
    try:
        result = load_json(res_path)
    except Exception as e:
        print("FATAL: cannot parse result.json: " + str(e), file=sys.stderr)
        return 2

    fields, sources = discover_contract(args.case)
    # keep only real data-contract fields (drop structural noise)
    noise = {"id", "type", "title", "description", "task", "name", "version", "version_x"}
    fields = {k: v for k, v in fields.items() if k not in noise}

    artifacts = infer_artifacts(args.out, result)
    results_sub = result.get("results") or {}

    filled_now = []
    art_norm = {}
    for ak in artifacts:
        art_norm.setdefault(re.sub(r"[^a-z0-9]", "", ak.lower()), ak)
    for k in fields:
        if result.get(k) is not None:
            continue
        kl = k.lower()
        val = artifacts.get(kl)
        if val is None:
            ak = art_norm.get(re.sub(r"[^a-z0-9]", "", kl))
            if ak is not None:
                val = artifacts.get(ak)
        if val is None and k in results_sub:
            val = results_sub[k]
        if val is None:
            # last resort: a top-level statistics key with the same name
            st = results_sub.get("statistics") or {}
            if k in st:
                val = st[k]
        if val is not None:
            result[k] = val
            filled_now.append({"field": k, "source": "auto-fill(alias)"})

    # build/update checklist
    checklist = []
    missing = []
    missing_optional = []
    for k, meta in fields.items():
        present = result.get(k) is not None
        req = bool(meta.get("required", True))
        if not present:
            if req:
                missing.append(k)
            else:
                missing_optional.append(k)
        checklist.append({"field": k, "required": req, "filled": present,
                          "description": meta.get("description", ""),
                          "source": meta.get("source", "")})
    result["contract_checklist"] = checklist
    result["_contract_fields_seen"] = sorted(fields.keys())

    # status honesty
    run_log = {}
    rl = os.path.join(args.out, "evidence", "run_log.txt")
    if os.path.exists(rl):
        try:
            run_log = load_json(rl)
        except Exception:
            run_log = {}
    anomalies = result.get("anomalies") or []
    non_contract_anoms = [a for a in anomalies
                          if not (isinstance(a, dict) and a.get("stage") == "contract")]
    failed_stage = any((v or {}).get("status") == "failed"
                       for v in (run_log.get("stage_status") or {}).values())
    old_status = result.get("status")
    if missing:
        result["status"] = "partial"
    elif old_status == "partial" and not non_contract_anoms and not failed_stage:
        result["status"] = "complete"
        anomalies = non_contract_anoms
    # record persistent contract anomaly
    anomalies = [a for a in (result.get("anomalies") or [])
                 if not (isinstance(a, dict) and a.get("stage") == "contract")]
    if missing:
        anomalies.append({"stage": "contract",
                          "error": "required contract fields unresolved: " + ", ".join(missing)})
    result["anomalies"] = anomalies
    result.setdefault("summary", {})
    result["summary"]["limitations"] = [str(a) for a in anomalies]

    # validation checks
    checks = []

    def chk(name, ok, detail=""):
        checks.append({"name": name, "status": "pass" if ok else "fail", "detail": str(detail)})

    case_id_expected = None
    for nm in ("case.json", "task.json"):
        p = os.path.join(args.case, nm)
        if os.path.exists(p):
            try:
                cj = load_json(p)
                case_id_expected = cj.get("case_id") or cj.get("id")
                break
            except Exception:
                pass
    chk("case_id matches case.json", case_id_expected is None or str(result.get("case_id")) == str(case_id_expected),
        f"result={result.get('case_id')} case={case_id_expected}")
    chk("report.md exists", os.path.exists(os.path.join(args.out, "report.md")),
        os.path.join(args.out, "report.md"))
    fig_ok = True
    for f in (results_sub.get("figures") or []):
        if isinstance(f, dict) and f.get("file"):
            fp = os.path.join(args.out, f["file"])
            if not (os.path.exists(fp) and os.path.getsize(fp) > 512):
                fig_ok = False
    chk("all figure files exist", fig_ok)
    ref_bad = []
    for k in ("cleaned_data", "report", "statistics_file", "qc"):
        v = result.get(k)
        if isinstance(v, str) and v and not file_exists_ref(args.out, v):
            ref_bad.append((k, v))
    chk("referenced artifact paths exist", len(ref_bad) == 0, str(ref_bad))
    chk("found contract fields", len(fields) > 0, f"{len(fields)} fields from {sources}")
    chk("all contract fields filled", len(missing) == 0,
        f"missing={missing}" if missing else f"{len(fields)} fields"
        + (f" (optional missing: {missing_optional})" if missing_optional else ""))
    validation = {"checks": checks, "all_pass": all(c["status"] == "pass" for c in checks),
                  "contract_sources": sources, "contract_fields": sorted(fields.keys()),
                  "required_fields": sorted(k for k, m in fields.items()
                                            if m.get("required", True)),
                  "optional_fields": sorted(k for k, m in fields.items()
                                            if not m.get("required", True)),
                  "filled_now": filled_now, "missing": missing,
                  "missing_optional": missing_optional, "status": result.get("status")}
    with open(os.path.join(args.out, "evidence", "final_validation.json"), "w", encoding="utf-8") as f:
        json.dump(validation, f, ensure_ascii=False, indent=2, default=str)

    # save result
    with open(res_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, default=str)

    # append contract checklist section to report.md (idempotent)
    rp = os.path.join(args.out, "report.md")
    if os.path.exists(rp):
        txt = read_text(rp)
        marker = "## 10. Contract checklist"
        if marker not in txt and fields:
            lines = ["", marker, "",
                     "| field | filled | source |", "|-|-|-|"]
            for c in checklist:
                lines.append(f"| {c['field']} | {'yes' if c['filled'] else 'NO'} | {c.get('source', '')} |")
            lines.append("")
            with open(rp, "w", encoding="utf-8") as f:
                f.write(txt.rstrip() + "\n" + "\n".join(lines) + "\n")

    print(json.dumps({"status": result.get("status"), "case_id": result.get("case_id"),
                      "contract_fields": len(fields), "missing": missing,
                      "missing_optional": missing_optional,
                      "filled_now": [x["field"] for x in filled_now],
                      "all_pass": validation["all_pass"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
