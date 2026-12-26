#!/usr/bin/env python3
"""Unified pure-stdlib CLI: init, build, and contract-aware dynamic disk verify (with checknums & checkpoint check)."""
from __future__ import annotations
import argparse
import csv
import json
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from guardrails import sha256_file, verify_source_snapshot
from table_probe import load_json_sig


def _discover_artifacts(out: Path, case_obj: dict | None) -> dict:
    """Resolve actual delivered paths dynamically: run-manifest.json -> result.json links -> defaults."""
    roles: dict = {}
    mf_path = out / "run-manifest.json"
    if mf_path.is_file():
        mf = load_json_sig(mf_path)
        if isinstance(mf, dict) and isinstance(mf.get("roles"), dict):
            roles.update(mf["roles"])
    res_path = out / roles.get("result", "result.json")
    if res_path.is_file():
        try:
            robj = load_json_sig(res_path)
            if isinstance(robj, dict):
                for rkey, target in (("cleaned_table", "cleaned_table"), ("cleaned_tables", "cleaned_tables"),
                                     ("change_log", "change_log"), ("record_map", "record_map"),
                                     ("quality_report", "quality_report"), ("quality_report_md", "quality_report_md")):
                    if target not in roles and robj.get(rkey):
                        roles[target] = robj[rkey]
        except Exception:
            pass
    for role, default_name in (("cleaned_table", "cleaned.csv"), ("change_log", "change-log.csv"),
                               ("record_map", "record-map.csv"), ("quality_report", "quality-report.json"),
                               ("quality_report_md", "data-quality-report.md")):
        if role not in roles and (out / default_name).is_file():
            roles[role] = default_name
    if "cleaned_tables" not in roles and (out / "cleaned").is_dir():
        cfiles = sorted((out / "cleaned").glob("*_cleaned.csv"))
        if cfiles:
            roles["cleaned_tables"] = {p.stem.removesuffix("_cleaned"): p.relative_to(out).as_posix() for p in cfiles}
    return roles


def _read_table_disk(path: Path) -> list[dict]:
    if path.suffix.lower() == ".json":
        obj = load_json_sig(path)
        return obj if isinstance(obj, list) else []
    delim = "\t" if path.suffix.lower() == ".tsv" else ","
    with path.open("r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh, delimiter=delim))


def verify_delivery(input_dir: Path, out_dir: Path, case_path: Path | None = None, work_dir: Path | None = None) -> dict:
    """Dynamic disk-level verification: never returns silent pass on empty or custom-named deliveries."""
    inp, out = Path(input_dir).resolve(), Path(out_dir).resolve()
    errors, warnings, checks = [], [], []
    if not out.is_dir():
        return {"status": "fail", "exit_code": 1, "errors": [f"Output directory missing: {out}"], "warnings": [], "checks": []}

    if work_dir:
        errors.extend(verify_source_snapshot(inp, Path(work_dir)))

    cp = Path(case_path) if case_path else (inp / "case.json" if (inp / "case.json").is_file() else None)
    case_obj = load_json_sig(cp) if cp and cp.is_file() else None
    roles = _discover_artifacts(out, case_obj)
    if not roles:
        return {"status": "fail", "exit_code": 1, "errors": ["No verifiable delivery artifacts found in output directory"], "warnings": [], "checks": []}

    # 1. Quality report & read-only input SHA-256 check
    report = None
    qr_rel = roles.get("quality_report")
    if isinstance(qr_rel, str) and (out / qr_rel).is_file():
        try:
            report = load_json_sig(out / qr_rel)
            checks.append(f"{qr_rel} valid UTF-8 JSON")
        except Exception as exc:
            errors.append(f"Invalid quality report {qr_rel}: {exc}")
    if isinstance(report, dict) and isinstance(report.get("inputs"), dict):
        for rel, expected_sha in report["inputs"].items():
            fp = (inp / rel).resolve()
            if not fp.is_file():
                errors.append(f"Input missing on disk: {rel}")
            elif sha256_file(fp) != expected_sha:
                errors.append(f"Input mutated after build: {rel}")
        if not errors:
            checks.append(f"Verified {len(report['inputs'])} read-only input SHA-256 hash(es)")

    # 2. Cleaned table(s) non-finite & alignment check
    cleaned_paths: list[Path] = []
    if isinstance(roles.get("cleaned_tables"), dict):
        cleaned_paths.extend(out / rel for rel in roles["cleaned_tables"].values())
    elif isinstance(roles.get("cleaned_table"), str):
        cleaned_paths.append(out / roles["cleaned_table"])
    total_cleaned_rows = 0
    for cf in cleaned_paths:
        if not cf.is_file():
            errors.append(f"Declared cleaned table missing: {cf.name}")
            continue
        rows = _read_table_disk(cf)
        total_cleaned_rows += len(rows)
        for idx, row in enumerate(rows, 1):
            for col, val in row.items():
                if val is None:
                    errors.append(f"{cf.name} row {idx}: ragged column {col}")
                elif str(val).strip().lower() in ("nan", "inf", "-inf", "infinity", "-infinity"):
                    errors.append(f"{cf.name} row {idx} col {col}: non-finite token {val!r}")
    if cleaned_paths:
        checks.append(f"Disk-parsed {len(cleaned_paths)} cleaned table(s) ({total_cleaned_rows} rows)")
        if isinstance(report, dict) and report.get("output_rows") != total_cleaned_rows:
            errors.append(f"Output row mismatch: report={report.get('output_rows')} != disk({total_cleaned_rows})")

    # 3. Record-map row conservation
    rm_rel = roles.get("record_map")
    if isinstance(rm_rel, str) and (out / rm_rel).is_file():
        rm_rows = _read_table_disk(out / rm_rel)
        deduped = sum(1 for r in rm_rows if r.get("action") == "deduplicate")
        retained = len(rm_rows) - deduped
        if isinstance(report, dict):
            if report.get("input_rows") != len(rm_rows):
                errors.append(f"Row conservation failed: report.input_rows={report.get('input_rows')} != {rm_rel}({len(rm_rows)})")
            if report.get("removed_rows") != deduped or report.get("retained_rows") != retained:
                errors.append(f"Dedupe conservation failed: report({report.get('retained_rows')}/{report.get('removed_rows')}) != disk({retained}/{deduped})")
        checks.append(f"{rm_rel} row conservation verified ({len(rm_rows)} -> {retained} retained, {deduped} deduped)")

    # 4. Change-log zero silent imputation check
    cl_rel = roles.get("change_log")
    if isinstance(cl_rel, str) and (out / cl_rel).is_file():
        cl_rows = _read_table_disk(out / cl_rel)
        for idx, e in enumerate(cl_rows, 1):
            if str(e.get("valid", "")).strip().lower() == "false" and str(e.get("cleaned_value", "")).strip() != "":
                errors.append(f"Silent imputation detected at {cl_rel} row {idx}: valid=False but cleaned_value={e.get('cleaned_value')!r}")
        if isinstance(report, dict) and report.get("observed_cells") != len(cl_rows):
            errors.append(f"Observed cell count mismatch: report={report.get('observed_cells')} != {cl_rel}({len(cl_rows)})")
        checks.append(f"{cl_rel} audited ({len(cl_rows)} cell events, zero silent imputation)")

    # 5. Markdown report checknums cross-check
    md_rel = roles.get("quality_report_md")
    if isinstance(md_rel, str) and (out / md_rel).is_file() and isinstance(report, dict):
        md_txt = (out / md_rel).read_text(encoding="utf-8")
        for label, key in (("Input Rows", "input_rows"), ("Retained Rows", "retained_rows"),
                           ("Deduplicated / Removed Rows", "removed_rows"), ("Output Rows", "output_rows"),
                           ("Observed Cells", "observed_cells"), ("Unit Conversions", "conversions")):
            if f"| {label} | {report[key]} |" not in md_txt:
                errors.append(f"checknums mismatch in {md_rel}: expected '| {label} | {report[key]} |'")
        if not any("checknums" in e for e in errors):
            checks.append(f"{md_rel} checknums 6/6 metrics match {qr_rel}")

    # 6. Result contract & early checkpoint replacement check
    res_rel = roles.get("result", "result.json")
    res_path = out / res_rel
    if res_path.is_file():
        if work_dir and (Path(work_dir) / ".checkpoint_sha").is_file():
            if sha256_file(res_path) == (Path(work_dir) / ".checkpoint_sha").read_text(encoding="utf-8").strip():
                errors.append("result.json is still identical to early init checkpoint (.checkpoint_sha)")
        if isinstance(case_obj, dict):
            robj = load_json_sig(res_path)
            if case_obj.get("case_id") and robj.get("case_id") != case_obj.get("case_id"):
                errors.append(f"case_id mismatch: result={robj.get('case_id')!r} != case={case_obj.get('case_id')!r}")
            if "status" in robj and robj["status"] not in ("success", "partial", "needs_review", "failed"):
                errors.append(f"Invalid status in {res_rel}: {robj['status']!r}")
            checks.append(f"{res_rel} vs case.json contract check passed")

    if isinstance(report, dict) and report.get("warnings"):
        warnings.append(f"quality report retains {len(report['warnings'])} soft warning(s) for review")

    return {"status": "fail" if errors else "pass", "exit_code": 1 if errors else 0, "errors": errors, "warnings": warnings, "checks": checks}


def main() -> int:
    parser = argparse.ArgumentParser(description="Clean scientific aggregate tables (single/multi-table), trace records, and verify deliveries.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Profile inputs, write corpus-digest.md, profile-summary.md, clean-spec.json, and contract-aware checkpoint")
    p_init.add_argument("--input", required=True)
    p_init.add_argument("--workdir", required=True)
    p_init.add_argument("--case", help="Optional path to case.json")
    p_init.add_argument("--output", help="Optional output directory for contract-aware early checkpoint")

    p_build = sub.add_parser("build", help="Apply declarative spec and atomically deliver cleaned artifacts + Markdown report")
    p_build.add_argument("--spec", required=True)
    p_build.add_argument("--out", required=True)
    p_build.add_argument("--input", help="Override input directory")
    p_build.add_argument("--case", help="Optional path to case.json for contract adaptation")

    p_ver = sub.add_parser("verify", help="Dynamic disk verification of delivery artifacts, checknums, and read-only inputs")
    p_ver.add_argument("--input", required=True)
    p_ver.add_argument("--out", required=True)
    p_ver.add_argument("--case", help="Optional path to case.json")
    p_ver.add_argument("--workdir", help="Optional workdir to verify source-snapshot and .checkpoint_sha")

    args = parser.parse_args()
    try:
        if args.command == "init":
            from profile_inputs import initialize
            res = initialize(Path(args.input), Path(args.workdir), args.case, args.output)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        if args.command == "build":
            from delivery import build
            res = build(args.spec, args.out, args.input, args.case)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        res = verify_delivery(Path(args.input), Path(args.out), Path(args.case) if args.case else None, Path(args.workdir) if args.workdir else None)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return res["exit_code"]
    except (ValueError, KeyError, OSError, TypeError, ArithmeticError, LookupError, csv.Error, sqlite3.Error) as exc:
        parser.error(f"{args.command}: {exc}")


if __name__ == "__main__":
    sys.exit(main())
