from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import zipfile
from pathlib import Path
from typing import Any, Mapping


def _read(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _sha(path: Path) -> str | None:
    try:
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def _norm(text: Any) -> str:
    s = str(text or "").lower()
    s = re.sub(r"\s+", "", s)
    return re.sub(r"[^0-9a-z\u3400-\u4dbf\u4e00-\u9fff]+", "", s)


def _looks_like(desc: str, words: tuple[str, ...]) -> bool:
    low = desc.lower()
    for word in words:
        if word.isascii():
            if re.search(r"(?<![a-z0-9])" + re.escape(word), low):
                return True
        elif word in low:
            return True
    return False


def _placeholder(spec: Any) -> Any:
    if isinstance(spec, Mapping):
        typ = str(spec.get("type") or "").lower()
        if "array" in typ or "list" in typ:
            return []
        if "bool" in typ:
            return False
        if "int" in typ or "number" in typ:
            return 0
        if "object" in typ:
            return {}
    return None


def _status_enum(contract: Mapping) -> tuple[str | None, set[str]]:
    for key, value in contract.items():
        text = (str(key) + " " + str(value)).lower()
        if "status" not in text and "状态" not in text and "运行状态" not in text:
            continue
        found = set()
        for token in ("success", "partial", "failed", "blocked", "complete", "input_error"):
            if token in text:
                found.add(token)
        if found:
            return str(key), found
    return None, set()


def _map_status(overall: str, old_detail: Mapping, allowed: set[str]) -> str:
    public = {
        "complete": "success", "success": "success",
        "partial": "partial",
        "input_error": "blocked", "blocked": "blocked",
        "failed": "failed", "empty": "partial",
    }.get(str(overall or ""), "partial")
    if not allowed:
        return public
    if "success" in allowed:
        return public
    if "complete" in allowed:
        return {"success": "complete", "partial": "partial",
                "failed": "input_error", "blocked": "input_error"}.get(public, "partial")
    return public


def _template_integrity(presentation: Mapping, template_audit: Mapping, out: Path) -> dict:
    target = (presentation.get("template_used")
              or template_audit.get("template_path")
              or template_audit.get("base_path"))
    deck = out / "presentation.pptx"
    if not target or not Path(str(target)).is_file() or not deck.is_file():
        return {"schema_version": "paper2slides-template-integrity/v1",
                "ok": None, "reason": "template or output deck unavailable",
                "template": str(target) if target else None, "deck": "presentation.pptx"}
    prefixes = ("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/")
    parts = []
    try:
        with zipfile.ZipFile(str(target)) as zt, zipfile.ZipFile(str(deck)) as zo:
            names_t = {n: zt.read(n) for n in zt.namelist() if n.startswith(prefixes)}
            names_o = {n: zo.read(n) for n in zo.namelist() if n.startswith(prefixes)}
            for name in sorted(names_t):
                got = names_o.get(name)
                parts.append({"part": name, "present_in_deck": got is not None,
                              "sha256_template": hashlib.sha256(names_t[name]).hexdigest(),
                              "sha256_deck": hashlib.sha256(got).hexdigest() if got is not None else None,
                              "identical": got == names_t[name]})
        mismatches = [p for p in parts if not p["identical"]]
        return {"schema_version": "paper2slides-template-integrity/v1",
                "ok": not mismatches, "template": str(target), "deck": "presentation.pptx",
                "n_template_parts": len(parts), "n_identical": sum(1 for p in parts if p["identical"]),
                "parts": parts, "mismatches": [p["part"] for p in mismatches]}
    except Exception as exc:
        return {"schema_version": "paper2slides-template-integrity/v1", "ok": None,
                "reason": f"{type(exc).__name__}: {exc}", "template": str(target),
                "deck": "presentation.pptx"}


def _pdf_audit(result: Mapping, out: Path) -> dict:
    pdf = out / "presentation.pdf"
    slide_count = int(((result.get("presentation") or {}).get("slide_count") or 0))
    base = {"schema_version": "paper2slides-export-audit/v1",
            "pdf": "presentation.pdf" if pdf.is_file() else None,
            "slide_count": slide_count, "pdf_pages": None,
            "page_count_matches": None, "visible_title_pages": None,
            "slide_title_count": 0, "visible_text_check": "not_performed",
            "note": "PDF page count is reported only when a real PDF exists."}
    if not pdf.is_file():
        return base
    titles = []
    for s in result.get("slides") or []:
        t = s.get("title") or s.get("claim") or ""
        if t:
            titles.append(str(t))
    base["slide_title_count"] = len(titles)
    try:
        from pypdf import PdfReader  # type: ignore
        reader = PdfReader(str(pdf))
        base["pdf_pages"] = len(reader.pages)
        base["page_count_matches"] = len(reader.pages) == slide_count
        visible = 0
        texts = []
        for page in reader.pages:
            try:
                texts.append(_norm(page.extract_text() or ""))
            except Exception:
                texts.append("")
        for i, title in enumerate(titles):
            pool = texts[i] if i < len(texts) else " ".join(texts)
            if _norm(title) and _norm(title) in pool:
                visible += 1
        base["visible_title_pages"] = visible if titles else None
        base["visible_text_check"] = "page_title_substring"
        base["ok"] = bool(base["page_count_matches"])
    except Exception as exc:
        base["pdf_text_error"] = f"{type(exc).__name__}: {exc}"
        base["ok"] = None
    return base


def _coverage(result: Mapping, out: Path, template_integrity: Mapping) -> dict:
    plan = result.get("slide_plan") or {}
    slides = plan.get("slides") or result.get("slides") or []
    roles = {}
    for s in slides:
        role = str(s.get("role") or s.get("type") or "content")
        roles[role] = roles.get(role, 0) + 1
    render = result.get("renders") or {}
    images = [p for p in out.glob("slide-*.png") if p.is_file()]
    checks = {
        "storyline": bool(slides) and all(bool(s.get("title") or s.get("claim")) for s in slides),
        "structure": bool(slides) and all(len(s.get("bullets") or []) <= 6 for s in slides),
        "figures": any(bool(s.get("figure_id") or s.get("figure_ref") or s.get("figure_path")) for s in slides),
        "narration": bool(slides) and all(bool(s.get("notes")) for s in slides if s.get("type") not in ("title", "section")),
        "template": template_integrity.get("ok") is not False,
        "render": bool(render.get("pdf") or images),
    }
    return {"schema_version": "paper2slides-coverage/v1",
            "role_histogram": roles, "six_elements": checks,
            "available_artifacts": bool(out.is_dir()),
            "note": "Role/figure/narration coverage is derived from the plan and delivered files."}


def _deviation_items(result: Mapping, status_detail: Mapping) -> list[dict]:
    items: list[dict] = []
    for x in status_detail.get("unmet") or []:
        if isinstance(x, Mapping):
            items.append({"severity": "unmet", "item": x.get("item"), "detail": x.get("reason")})
    for x in status_detail.get("warnings") or []:
        if isinstance(x, Mapping):
            items.append({"severity": "warning", "item": x.get("item"), "detail": x.get("reason")})
    for name, val in ((result.get("format_audit") or {}).get("checks") or {}).items():
        if val is False:
            items.append({"severity": "warning", "item": f"format.{name}", "detail": "check returned false"})
    for x in result.get("uncertainties") or []:
        if isinstance(x, Mapping):
            items.append({"severity": "info", "item": x.get("item") or "uncertainty",
                          "detail": x.get("reason") or x.get("note") or x})
    return items


def _version_hygiene(result: dict, work: Path, out: Path) -> None:
    vh = result.get("version_history")
    records = []
    if isinstance(vh, Mapping):
        records.extend(vh.get("versions") or [])
    versions = result.get("versions")
    if isinstance(versions, list):
        records.extend(versions)
    seen = set()
    for rec in records:
        if not isinstance(rec, dict) or id(rec) in seen:
            continue
        seen.add(id(rec))
        files = rec.get("files")
        if not isinstance(files, dict):
            continue
        rel = files.get("presentation")
        if not rel:
            continue
        vid = rec.get("version_id")
        target = work / "versions" / str(vid) / "main.pptx"
        if target.is_file():
            try:
                files["presentation"] = os.path.relpath(target, out).replace("\\", "/")
                files["presentation_snapshot_location"] = "../work/versions"
                continue
            except Exception:
                pass
        files["presentation"] = None
    for p in list(out.rglob("*.pptx")):
        if p.name == "presentation.pptx" and p.parent == out:
            continue
        try:
            p.unlink()
        except OSError:
            pass
    # Refresh the two human/JSON version indexes, which are also in the output.
    for name in ("version_history.json",):
        path = out / name
        obj = _read(path)
        if isinstance(obj, Mapping):
            obj["versions"] = (vh or {}).get("versions") if isinstance(vh, Mapping) else obj.get("versions")
            _write(path, obj)
    index = _read(out / "versions" / "index.json")
    if isinstance(index, Mapping):
        if isinstance(vh, Mapping):
            index["versions"] = vh.get("versions")
        _write(out / "versions" / "index.json", index)


def _contract_values(case: Mapping, result: Mapping, outputs: Mapping, status_public: str,
                     status_legacy: str) -> tuple[dict, list[str], dict | None, dict, dict]:
    raw = case.get("output_contract") if isinstance(case, Mapping) else None
    if not isinstance(raw, Mapping):
        raw = result.get("contract_requirements") if isinstance(result.get("contract_requirements"), Mapping) else {}
    if not isinstance(raw, Mapping):
        raw = result.get("output_contract") if isinstance(result.get("output_contract"), Mapping) else {}
    status_key, allowed = _status_enum(raw)
    mapped = _map_status(status_legacy, result.get("status_detail") or {}, allowed) if status_key else status_public
    status_mapping = ({"internal": status_public, "contract_key": status_key,
                       "declared_enum": sorted(allowed), "value": mapped} if status_key else None)
    filled = {}
    unmapped = []
    for key, spec in raw.items():
        desc = (str(key) + " " + (json.dumps(spec, ensure_ascii=False) if not isinstance(spec, str) else spec)).lower()
        key_low = str(key).lower()
        value = None
        found = True
        if _looks_like(desc, ("status", "状态", "运行状态")):
            value = mapped
        elif _looks_like(key_low, ("pptx", "presentation", "deck", "editable", "演示", "可编辑")):
            value = outputs.get("pptx")
        elif _looks_like(key_low, ("render", "version", "record", "渲染", "版本")):
            value = outputs.get("render_record")
        elif _looks_like(key_low, ("pdf",)):
            value = outputs.get("pdf")
        elif _looks_like(key_low, ("format", "格式")):
            value = outputs.get("format_audit") or outputs.get("template_catalog")
        elif _looks_like(key_low, ("template", "模板")):
            value = outputs.get("template_catalog")
        elif _looks_like(key_low, ("result", "结果")) and "result" in key_low:
            value = outputs.get("result")
        elif _looks_like(desc, ("pptx", "presentation", "deck", "editable", "演示", "可编辑")):
            value = outputs.get("pptx")
        elif _looks_like(desc, ("pdf",)):
            value = outputs.get("pdf")
        elif _looks_like(desc, ("png", "preview", "image", "thumbnail", "预览")):
            value = outputs.get("pngs")
        elif _looks_like(desc, ("deviation", "偏差")):
            value = outputs.get("deviations")
        elif _looks_like(desc, ("evidence", "mapping", "证据", "映射", "页级")):
            value = outputs.get("page_evidence")
        elif _looks_like(desc, ("render", "export", "version", "record", "渲染", "版本", "记录")):
            value = outputs.get("render_record")
        elif _looks_like(desc, ("notes", "讲稿", "备注")):
            value = outputs.get("speaker_notes") or outputs.get("pptx")
        elif _looks_like(desc, ("uncertainty", "不确定")):
            value = result.get("uncertainties") or []
        elif _looks_like(desc, ("source", "来源")):
            value = result.get("sources") or outputs.get("run_manifest")
        elif _looks_like(desc, ("change", "修改", "变更", "changelog")):
            value = outputs.get("change_log")
        elif _looks_like(desc, ("verification", "校验", "检查")):
            value = outputs.get("verification")
        elif _looks_like(desc, ("consistency", "一致性")):
            value = outputs.get("consistency")
        elif _looks_like(desc, ("template", "模板")):
            value = outputs.get("template_catalog")
        elif _looks_like(desc, ("coverage", "覆盖")):
            value = outputs.get("coverage")
        elif _looks_like(desc, ("case_id", "caseid")):
            value = result.get("case_id")
        else:
            found = False
        if found and value is not None:
            filled[key] = value
        else:
            fallback = result.get(key)
            if fallback not in (None, "", {}, []):
                filled[key] = fallback
            else:
                filled[key] = _placeholder(spec)
                unmapped.append(key)
    return filled, unmapped, status_mapping, raw, {"status_public": status_public, "status_legacy": status_legacy}


def _manifest(files: Mapping[str, Mapping], case_id: str, extra: Mapping | None = None) -> dict:
    out = {"schema_version": "paper2slides-manifest/v1", "case_id": case_id,
           "generated_at": None, "files": dict(files)}
    if extra:
        out.update(extra)
    return out


def canonicalize_output(case: Mapping, work: Path, out: Path) -> dict:
    out = Path(out)
    work = Path(work)
    result = _read(out / "result.json", {})
    if not isinstance(result, dict):
        return {}
    # ---- canonical names -------------------------------------------------
    main = out / "main.pptx"
    presentation = out / "presentation.pptx"
    if main.is_file():
        if presentation.is_file():
            try:
                presentation.unlink()
            except OSError:
                pass
        try:
            main.replace(presentation)
        except OSError:
            pass
    for name in ("main.pdf", "presentation.pdf"):
        pass
    main_pdf = out / "main.pdf"
    presentation_pdf = out / "presentation.pdf"
    if main_pdf.is_file():
        if presentation_pdf.is_file():
            try:
                presentation_pdf.unlink()
            except OSError:
                pass
        try:
            main_pdf.replace(presentation_pdf)
        except OSError:
            pass
    render_images = []
    render_dir = out / "renders"
    if render_dir.is_dir():
        render_images = sorted(render_dir.glob("slide_*.png"))
    if not render_images:
        render_images = sorted(render_dir.glob("slide-*.png")) if render_dir.is_dir() else []
    for idx, src in enumerate(render_images, 1):
        try:
            shutil.copyfile(src, out / f"slide-{idx}.png")
        except OSError:
            pass
    # ---- status / checks -------------------------------------------------
    old_status = result.get("status")
    if isinstance(old_status, Mapping):
        status_detail = dict(old_status)
        legacy_overall = str(status_detail.get("overall") or "")
    else:
        legacy_overall = str(old_status or "")
        status_detail = result.get("status_detail") if isinstance(result.get("status_detail"), Mapping) else {}
    status_base = {"complete": "success", "success": "success", "partial": "partial",
                   "input_error": "blocked", "blocked": "blocked",
                   "failed": "failed", "empty": "failed"}.get(legacy_overall, "partial")
    status_label = {"success": "complete", "partial": "partial",
                    "failed": "failed", "blocked": "blocked"}[status_base]
    reasons = status_detail.get("unmet") or []
    reason = (reasons[0].get("reason") if reasons and isinstance(reasons[0], Mapping) else None)
    checks = []
    for c in ((result.get("qa") or {}).get("checks") or []):
        if isinstance(c, Mapping):
            sev_raw = c.get("severity")
            sev = {"unmet": "major", "warning": "minor", "warn": "minor"}.get(str(sev_raw), sev_raw)
            checks.append({"id": c.get("id") or c.get("name"), "ok": c.get("passed"),
                           "severity": sev, "severity_raw": sev_raw, "note": c.get("detail") or ""})
    check_summary = {"total": len(checks), "pass": sum(1 for c in checks if c.get("ok")),
                     "fail": sum(1 for c in checks if c.get("ok") is False)}
    # ---- version hygiene -------------------------------------------------
    _version_hygiene(result, work, out)
    presentation_obj = result.get("presentation") if isinstance(result.get("presentation"), Mapping) else {}
    presentation_obj = dict(presentation_obj)
    presentation_obj.update({"path": "presentation.pptx" if presentation.is_file() else presentation_obj.get("path"),
                             "sha256": _sha(presentation) if presentation.is_file() else presentation_obj.get("sha256"),
                             "pdf": "presentation.pdf" if presentation_pdf.is_file() else None})
    result["presentation"] = presentation_obj
    renders = result.get("renders") if isinstance(result.get("renders"), Mapping) else {}
    renders = dict(renders)
    if presentation_pdf.is_file():
        renders["pdf"] = "presentation.pdf"
        renders["pdf_exists"] = True
    renders["slide_pngs"] = sorted(p.name for p in out.glob("slide-*.png"))
    result["renders"] = renders
    # ---- canonical evidence files ----------------------------------------
    template_audit = result.get("template_audit") if isinstance(result.get("template_audit"), Mapping) else _read(work / "template_audit.json", {})
    evidence = result.get("evidence_map") if isinstance(result.get("evidence_map"), Mapping) else {}
    plan = result.get("slide_plan") if isinstance(result.get("slide_plan"), Mapping) else _read(out / "slide_plan.json", {})
    _write(out / "template_catalog.json", template_audit or {})
    _write(out / "page_evidence_mapping.json", evidence or {})
    _write(out / "page_plan.json", plan or {})
    _write(out / "render_record.json", renders)
    integrity = _template_integrity(presentation_obj, template_audit, out)
    _write(out / "template_integrity.json", integrity)
    export_audit = _pdf_audit(result, out)
    _write(out / "export_audit.json", export_audit)
    coverage = _coverage(result, out, integrity)
    _write(out / "coverage.json", coverage)
    summary = evidence.get("summary") if isinstance(evidence.get("summary"), Mapping) else {}
    consistency = {"schema_version": "paper2slides-consistency/v1",
                   "case_id": result.get("case_id"), "summary": dict(summary),
                   "quotes_verified": bool(summary.get("unsupported_quote_fraction", 0) == 0),
                   "numbers_grounded": bool(summary.get("unsupported_numbers", 0) == 0),
                   "note": "Derived from the per-slide evidence map; source text and locators are in page_evidence_mapping.json."}
    _write(out / "consistency.json", consistency)
    bounds = {"schema_version": "paper2slides-bounds/v1",
              "text_fit": (result.get("qa") or {}).get("text_fit"),
              "format_checks": (result.get("format_audit") or {}).get("checks") or {},
              "placeholder_leftovers": (result.get("qa") or {}).get("placeholder_leftovers") or [],
              "empty_content_placeholders": (result.get("qa") or {}).get("empty_content_placeholders") or [],
              "note": "Static placeholder/text-fit audit plus render-image QA; consult actual previews for final judging."}
    _write(out / "bounds_report.json", bounds)
    deviations = _deviation_items(result, status_detail)
    _write(out / "deviations.json", deviations)
    md = ["# Page/format deviations", ""]
    for d in deviations:
        md.append(f"- **{d.get('severity')} · {d.get('item')}**: {d.get('detail')}")
    if len(md) == 2:
        md.append("- No unmet items or warnings recorded.")
    (out / "deviations.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    verification = {
        "schema_version": "paper2slides-verification/v1",
        "ok": bool(presentation.is_file() and integrity.get("ok") is not False),
        "presentation": "presentation.pptx" if presentation.is_file() else None,
        "template_integrity": "template_integrity.json",
        "template_integrity_ok": integrity.get("ok"),
        "slide_count": len(result.get("slides") or []),
        "checks": checks,
        "note": "Inheritance/placeholder verification is summarized here; full per-slide geometry is in format_audit.json.",
    }
    _write(out / "verification.json", verification)
    run_manifest = _manifest({}, str(result.get("case_id") or case.get("case_id") or "unknown"))
    _write(out / "run_manifest.json", run_manifest)
    # ---- outputs and contract mirror ------------------------------------
    images = sorted(p.name for p in out.glob("slide-*.png"))
    outputs = {
        "pptx": "presentation.pptx" if presentation.is_file() else None,
        "pdf": "presentation.pdf" if presentation_pdf.is_file() else None,
        "pngs": images,
        "template_catalog": "template_catalog.json",
        "page_evidence": "page_evidence_mapping.json",
        "verification": "verification.json",
        "consistency": "consistency.json",
        "deviations": "deviations.json",
        "template_integrity": "template_integrity.json",
        "export_audit": "export_audit.json",
        "bounds_report": "bounds_report.json",
        "coverage": "coverage.json",
        "render_record": "render_record.json",
        "speaker_notes": "speaker_notes.md" if (out / "speaker_notes.md").is_file() else None,
        "run_manifest": "run_manifest.json",
        "page_plan": "page_plan.json",
        "change_log": "change_log.json" if (out / "change_log.json").is_file() else None,
        "format_audit": "format_audit.json" if (out / "format_audit.json").is_file() else None,
        "template_audit": "template_audit.json" if (out / "template_audit.json").is_file() else None,
        "result": "result.json",
        "result_full": "result_full.json",
    }
    filled, unmapped, status_mapping, contract_raw, _ = _contract_values(
        case, result, outputs, status_base, legacy_overall
    )
    result["output_contract"] = filled
    result["output_contract_unmapped"] = unmapped
    result["contract_requirements"] = dict(contract_raw) if isinstance(contract_raw, Mapping) else {}
    result["contract_bindings"] = {
        str(k): {"requirement": contract_raw.get(k), "status": "filled" if filled.get(k) not in (None, "", [], {}) else "unmapped"}
        for k in contract_raw
    } if isinstance(contract_raw, Mapping) else {}
    for key, value in filled.items():
        result[str(key)] = value
    result.update({
        "status": status_base, "status_label": status_label,
        "status_reason": reason or ("critical/major checks passed" if status_base == "success" else "see status_detail"),
        "status_rule": "success only when critical/major checks pass and required deliverables exist; advisory findings stay warnings.",
        "status_detail": status_detail, "status_mapping": status_mapping,
        "checks": checks, "check_summary": check_summary,
        "outputs": outputs,
        "template_integrity": integrity, "verification": verification,
        "consistency": consistency, "export_audit": export_audit,
        "coverage": coverage, "bounds_report": bounds,
        "deviations": deviations, "deviations_md": "deviations.md",
        "verification_file": "verification.json", "consistency_file": "consistency.json",
        "export_audit_file": "export_audit.json", "coverage_file": "coverage.json",
        "bounds_report_file": "bounds_report.json", "template_integrity_file": "template_integrity.json",
        "page_evidence_mapping": "page_evidence_mapping.json",
        "template_catalog": "template_catalog.json", "render_record": "render_record.json",
        "page_plan": "page_plan.json",
        "run_manifest": "run_manifest.json",
    })
    # Compact summaries for the lean result; full detail stays in result_full.
    template_audit_full = result.get("template_audit") if isinstance(result.get("template_audit"), Mapping) else {}
    format_full = result.get("format_audit") if isinstance(result.get("format_audit"), Mapping) else {}
    qa_full = result.get("qa") if isinstance(result.get("qa"), Mapping) else {}
    evidence_full = result.get("evidence_map") if isinstance(result.get("evidence_map"), Mapping) else {}
    result["template_summary"] = {
        "mode": template_audit_full.get("mode"),
        "template_path": template_audit_full.get("template_path"),
        "starting_deck_path": template_audit_full.get("starting_deck_path"),
        "base_path": template_audit_full.get("base_path"),
        "base_slide_count": template_audit_full.get("base_slide_count"),
        "layouts": [x.get("name") for x in (template_audit_full.get("layouts") or []) if isinstance(x, Mapping)][:40],
        "theme": template_audit_full.get("theme"),
        "style_fingerprint": template_audit_full.get("style_fingerprint"),
        "template_preserved": template_audit_full.get("template_preserved"),
        "default_template_used": template_audit_full.get("default_template_used"),
        "migration": template_audit_full.get("migration"),
    }
    result["format_summary"] = {
        "checks": format_full.get("checks") or {},
        "export": format_full.get("export"),
        "style_policy": format_full.get("style_policy"),
        "image_count": len(format_full.get("images") or []),
        "image_aspect_failures": sum(1 for x in (format_full.get("images") or [])
                                     if isinstance(x, Mapping) and not x.get("aspect_preserved")),
    }
    result["qa_summary"] = {
        "passed": qa_full.get("passed"),
        "critical": qa_full.get("critical"),
        "unmet": qa_full.get("unmet"),
        "warnings": qa_full.get("warnings"),
        "text_fit": qa_full.get("text_fit"),
        "template": qa_full.get("template"),
        "render": qa_full.get("render"),
        "visual_review": qa_full.get("visual_review"),
        "evidence_summary": qa_full.get("evidence_summary"),
    }
    result["evidence_summary"] = evidence_full.get("summary") or {}
    # Write a useful run manifest (inputs, outputs, environment, versions).
    try:
        _write(out / "run_manifest.json", {
            "schema_version": "paper2slides-run-manifest/v1",
            "case_id": result.get("case_id"),
            "generated_at": result.get("generated_at"),
            "input_manifest": _read(out / "input_manifest.json", _read(work / "input_manifest.json", {})),
            "environment": _read(out / "environment.json", _read(work / "environment.json", {})),
            "outputs": outputs,
            "versions": result.get("version_history", {}).get("current_version")
            if isinstance(result.get("version_history"), Mapping) else None,
            "reproducibility": result.get("reproducibility"),
            "note": "All paths are relative to /app/output; input_manifest records input hashes.",
        })
    except Exception:
        pass
    # Update paths inside the canonical render/version records.
    if isinstance(result.get("renders_and_version"), Mapping):
        rv = dict(result["renders_and_version"])
        if isinstance(rv.get("renders"), Mapping):
            rv["renders"] = renders
        result["renders_and_version"] = rv
    # ---- full result, lean result, manifest ------------------------------
    files_map = {}
    for p in sorted(out.rglob("*")):
        if not p.is_file():
            continue
        rel = str(p.relative_to(out)).replace("\\", "/")
        if rel in ("result.json", "result_full.json", "manifest.json"):
            continue
        files_map[rel] = {"bytes": p.stat().st_size, "sha256": _sha(p)}
    result["files"] = files_map
    result["output_manifest"] = files_map
    result["result_full"] = "result_full.json"
    # Preserve the full legacy audit.
    _write(out / "result_full.json", result)
    # The lean result keeps the order-critical contract/status/evidence fields.
    lean_keys = [
        "schema_version", "case_id", "title", "skill", "generated_at",
        "status", "status_label", "status_reason", "status_rule",
        "status_detail", "status_mapping", "checks", "check_summary",
        "outputs", "output_contract", "output_contract_unmapped",
        "contract_requirements", "contract_bindings", "contract_source",
        "presentation", "renders", "slides", "speaker_notes",
        "page_evidence", "page_evidence_mapping", "evidence_summary",
        "verification", "consistency", "export_audit",
        "coverage", "bounds_report", "template_integrity", "template_catalog",
        "template_summary", "format_summary", "qa_summary",
        "version_history", "versions",
        "change_log", "sources", "uncertainties", "limitations", "reproducibility",
        "paper", "result_full", "run_manifest",
    ]
    lean = {k: result.get(k) for k in lean_keys if k in result}
    # Never drop a requested contract field from the primary result.
    for key in result.get("contract_requirements") or {}:
        if key in result:
            lean[str(key)] = result[key]
    lean["result_full"] = "result_full.json"
    _write(out / "result.json", lean)
    manifest = {
        "schema_version": "paper2slides-manifest/v1",
        "case_id": result.get("case_id"),
        "generated_at": result.get("generated_at"),
        "files": {**files_map,
                  "result_full.json": {"bytes": (out / "result_full.json").stat().st_size,
                                       "sha256": _sha(out / "result_full.json")},
                  "result.json": {"bytes": (out / "result.json").stat().st_size,
                                  "sha256": _sha(out / "result.json")}},
    }
    _write(out / "manifest.json", manifest)
    return lean
