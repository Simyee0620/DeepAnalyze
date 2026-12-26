#!/usr/bin/env python3
"""Independent validator for a research-data-visualization output directory.

Checks the case contract, figure file set, QA/numeric flags, output manifest hashes
and overall honesty status.  It does not need matplotlib and never modifies outputs.

Usage:
  python3 -B scripts/validate.py --case /input/case.json --result /app/output/result.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

import sci_viz_core as core


def _nonempty(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, (str, list, dict, tuple)):
        return len(value) > 0
    return True


def _placeholder_hit(value: Any) -> str | None:
    markers = ("TODO", "FIXME", "TBD", "待补充", "占位", "PLACEHOLDER")
    text = json.dumps(core.to_jsonable(value), ensure_ascii=False)
    for m in markers:
        if m in text:
            return m
    return None


def validate(case_path: Path, result_path: Path, allow_partial: bool = False) -> dict:
    checks: list[dict] = []
    errors: list[str] = []
    warnings: list[str] = []
    case = core.load_case(case_path)
    try:
        result = json.loads(result_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"passed": False, "errors": [f"result.json cannot be parsed: {exc}"], "checks": [], "warnings": []}
    out = result_path.parent
    full = {}
    if (out / "result_full.json").is_file():
        try:
            full = json.loads((out / "result_full.json").read_text(encoding="utf-8"))
        except Exception:
            full = {}
    contract = core.output_contract_of(case)

    def check(name: str, ok: bool, detail: str | None = None, severity: str = "error"):
        checks.append({"name": name, "passed": bool(ok), "detail": ("" if ok else (detail or "")), "severity": severity})
        if not ok:
            if severity == "error":
                errors.append(f"{name}: {detail}")
            else:
                warnings.append(f"{name}: {detail}")

    expected_id = core.case_id_of(case)
    check("case_id", str(result.get("case_id")) == expected_id, f"expected {expected_id}, got {result.get('case_id')}")
    check("skill", isinstance(result.get("skill"), dict), "skill name/version object missing")
    check("output_contract_fields", all(k in result for k in contract),
          "missing: " + ", ".join(sorted(k for k in contract if k not in result)) if contract else "no output_contract declared",
          "error" if contract else "warning")
    if contract:
        empty = [k for k in contract if not _nonempty(result.get(k))]
        check("output_contract_nonempty", not empty, "empty: " + ", ".join(empty))
        placeholders = {k: _placeholder_hit(result.get(k)) for k in contract}
        hit = {k: v for k, v in placeholders.items() if v}
        check("output_contract_no_placeholders", not hit, f"placeholder markers in {hit}")
    figures = result.get("figures") or full.get("figures") or {}
    fig_list = figures.get("figures") or []
    check("figures_list", isinstance(fig_list, list), "figures.figures is not a list")
    n_requested = int(figures.get("n_requested") or 0)
    check("figures_count_consistency", n_requested == len(fig_list),
          f"n_requested={n_requested}, entries={len(fig_list)}")
    delivered = [e for e in fig_list if e.get("status") == "delivered"]
    failed = [e for e in fig_list if e.get("status") == "error"]
    if n_requested > 0:
        check("some_figures_delivered", len(delivered) > 0, f"delivered={len(delivered)}", "error" if not delivered else "warning")
    # Per-figure artifact checks.
    for e in fig_list:
        fid = e.get("figure_id")
        if e.get("status") == "error":
            check(f"figure_{fid}_honest_error", bool(e.get("error")), "error figure has no error message")
            continue
        files = e.get("files") or {}
        for key in ("pdf", "png", "svg", "csv", "tsv", "spec", "analysis", "lineage"):
            name = files.get(key)
            check(f"figure_{fid}_file_{key}", bool(name) and (out / name).is_file(), f"missing {key}: {name}")
        for gap in e.get("format_gaps", []) or []:
            if gap.get("in_scope"):
                check(f"figure_{fid}_format_{gap.get('format')}", False, "in-scope requested format missing: " + str(gap.get("reason")))
        check(f"figure_{fid}_qa", bool((e.get("qa") or {}).get("passed")), "figure QA did not pass")
        check(f"figure_{fid}_numeric_verification", bool((e.get("verification") or {}).get("passed", True)),
              "numeric verification did not pass")
        check(f"figure_{fid}_caption", bool((e.get("caption") or {}).get("standalone_text")), "standalone caption missing")
        check(f"figure_{fid}_map", bool(e.get("data_to_visual_map")), "data_to_visual_map missing")
        check(f"figure_{fid}_status", e.get("status") in ("delivered", "partial"), f"unexpected status {e.get('status')}")
    # Reproducibility and status.
    repro = result.get("reproducibility") or full.get("reproducibility") or {}
    if n_requested == 0:
        check("no_figures", True, "no figure requested; empty output may be legitimate", "warning")
    check("reproducibility_present", "performed" in repro, "reproducibility block missing", "warning")
    if repro.get("performed"):
        check("reproducibility_passed", bool(repro.get("passed")), f"mismatches={len(repro.get('mismatches') or [])}")
    status = result.get("status_detail") or result.get("status") or {}
    if isinstance(status, str):
        status = {"overall": {"success": "complete", "refused": "input_error"}.get(status, status)}
    overall = status.get("overall")
    allowed = ("complete", "partial", "empty", "input_error")
    check("status_enum", overall in allowed, f"unexpected status {overall}")
    if not allow_partial:
        check("status_complete", overall == "complete", f"overall status is {overall}")
    check("status_unmet_consistent", (overall != "complete") or not status.get("unmet"),
          "status is complete but unmet items exist")
    # Evidence and source files.
    ev = result.get("evidence_map") or full.get("evidence_map") or {}
    check("evidence_map_nonempty", bool(ev), "evidence_map is empty")
    for rel in ("source/source_data.csv", "cleaned_data.csv", "data_quality.json", "report.md", "captions.md"):
        check(f"artifact_{rel}", (out / rel).is_file(), f"missing {rel}")
    # Output manifest hash verification.
    manifest = result.get("output_manifest") or full.get("output_manifest") or {}
    if manifest:
        bad = []
        for rel, meta in manifest.items():
            p = out / rel
            if not p.is_file():
                bad.append(rel + " (missing)")
                continue
            if isinstance(meta, dict) and meta.get("sha256"):
                got = core.sha256_file(p)
                if got != meta["sha256"]:
                    bad.append(rel + " (sha mismatch)")
        check("output_manifest_hashes", not bad, "; ".join(bad[:10]))
    else:
        check("output_manifest_present", False, "output_manifest missing; can only verify file presence", "warning")
    # Figures map consistency.
    if fig_list:
        check("data_to_visual_map_nonempty",
              bool(result.get("data_to_visual_map") or full.get("data_to_visual_map")),
              "data_to_visual_map is empty")
    passed = len(errors) == 0
    return {"passed": passed, "errors": errors, "warnings": warnings, "checks": checks,
            "summary": {"case_id": expected_id, "status": overall, "figures_requested": n_requested,
                        "figures_delivered": len(delivered), "figures_error": len(failed),
                        "reproducibility": repro.get("passed"), "n_checks": len(checks)}}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True)
    parser.add_argument("--result", required=True)
    parser.add_argument("--allow-partial", action="store_true")
    args = parser.parse_args(argv)
    report = validate(Path(args.case), Path(args.result), allow_partial=args.allow_partial)
    print(json.dumps(core.to_jsonable(report), ensure_ascii=False, indent=1))
    if report["passed"]:
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
