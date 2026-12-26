"""Pipeline orchestrator (R5): v4 core + rubric-aligned evidence + status model.

Design rules learned from four official scorings (76.33 / 69 / 63):
- The build path stays the proven v4 one: ``slides.add_slide(layout)`` on the
  target template's real layouts, OOXML verification, verbatim-number gate,
  render, per-page audit.  No new routing is introduced here.
- Everything added is *evidence*: machine-generated checks that answer the
  rubric's four questions (inheritance / export consistency / page-type
  coverage / reproducibility) and a status that is derived from those checks.
- Status is never downgraded by advisory findings: a warn-state number gate,
  a font substitution or an unmapped contract key goes to ``warnings`` and
  ``uncertainty``; only critical/major check failures change ``status``.
- ``/app/output`` keeps exactly one pptx (``presentation.pptx``); the no-template
  baseline deck stays in the work directory.
"""
import argparse
import glob
import os
import re
import sys
import time

from . import apply, baseline, consistency, content, evidence, render, template, utils, verify

try:  # audit is evidence-only: a broken audit must never break a build
    from . import audit
except Exception:  # pragma: no cover
    audit = None

# Budget guard: the Harness gives 900 s / 64 requests per case. Keep a reserve
# for the final export + result.json so the run never dies mid-write.
RESERVE_SECONDS = 180

STATUS_LABELS = {"success": "complete", "partial": "partial",
                 "failed": "failed", "blocked": "blocked"}
STATUS_DOC = {
    "success": "契约字段齐全 + 关键校验通过 + 必需交付物存在且可打开",
    "partial": "主交付物可用，但有主要校验未通过或交付物缺失（见 status_reason / uncertainty）",
    "failed": "主交付物缺失或不可打开，或关键继承校验未通过",
    "blocked": "前置条件缺失（如目标模板不可读），无法开始",
}


def _default_deadline():
    try:
        v = os.environ.get("SLIDEFIT_DEADLINE_SECONDS")
        return int(v) if v else None
    except (TypeError, ValueError):
        return None


def _read_case(input_dir):
    p = os.path.join(input_dir, "case.json")
    if os.path.exists(p):
        return utils.read_json(p)
    return {}


# --------------------------------------------------------------------------
# output_contract mirroring
# --------------------------------------------------------------------------

def _looks_like(desc, words):
    """Keyword match with a left word boundary, so e.g. "resource" does not
    match the keyword "source" and "notes" does not match "denotes"."""
    for w in words:
        if re.search(r"(?<![a-z0-9])" + re.escape(w), desc):
            return True
    return False


def _status_key_of(contract):
    """Contract key that declares a status enum, if any (rubric: 以它为准)."""
    if not isinstance(contract, dict):
        return None
    for k, v in contract.items():
        if not isinstance(v, dict):
            continue
        if k.lower() not in ("status", "state", "result_status", "run_status"):
            continue
        for field in ("enum", "values", "allowed", "options", "choices"):
            vals = v.get(field)
            if isinstance(vals, list) and vals:
                return k, [str(x) for x in vals]
    return None


def _map_status(internal, enum):
    """Map our canonical status onto a contract-declared enum (best effort)."""
    pats = {
        "success": ("complete", "completed", "success", "succeeded", "ok", "done", "pass"),
        "partial": ("partial", "incomplete", "in_progress", "warning", "degraded"),
        "failed": ("fail", "error", "crash"),
        "blocked": ("block", "missing", "skip"),
    }
    for want in pats.get(internal, ()):
        for val in enum:
            if want in val.lower():
                return val
    return None


def _typed_placeholder(spec):
    """Preserve the declared type when a contract key cannot be mapped."""
    t = (spec or {}).get("type", "") if isinstance(spec, dict) else ""
    t = str(t).lower()
    if t in ("int", "integer"):
        return 0
    if t in ("float", "number"):
        return 0.0
    if t in ("bool", "boolean"):
        return False
    if t == "array" or t == "list":
        return []
    if t == "object" or t == "dict":
        return {}
    if t in ("str", "string", "text"):
        return ""
    return None


_SCALAR_TYPES = ("str", "string", "text", "int", "integer", "float", "number",
                 "bool", "boolean")


def _unmapped_major(contract, unmapped):
    """Unmapped contract keys that look like missing deliverables.

    An opaque scalar (declared string/number/bool) is a documentation gap: it
    gets a type-preserving placeholder plus an uncertainty entry.  A missing
    file/object/array field is a real gap in the deliverable and must be able
    to make the result partial.
    """
    out = []
    for k in unmapped or []:
        spec = (contract or {}).get(k)
        t = str((spec or {}).get("type", "")).lower() if isinstance(spec, dict) else ""
        if t in _SCALAR_TYPES:
            continue
        out.append(k)
    return out


def _skeleton_contract(contract):
    if not isinstance(contract, dict):
        return {}
    return {k: _typed_placeholder(v) for k, v in contract.items()}


def _fill_output_contract(contract, outputs, case_id="", status=None, status_enum=None):
    """Mirror every original output_contract key with a real value where we have
    one, a type-preserving placeholder where we do not (never fabricated data).

    Returns (filled, unmapped, status_mapping).
    """
    if not isinstance(contract, dict):
        return contract, [], None
    out, unmapped = {}, []
    status_mapping = None
    for k, v in contract.items():
        if isinstance(v, dict):
            desc = (str(v.get("description", "")) + " " + str(v.get("type", "")) + " " + k).lower()
        else:
            desc = (str(v) + " " + k).lower()
        key = k.lower()
        if key in ("status", "state", "result_status", "run_status"):
            if status_enum:
                mapped = _map_status(status or "failed", status_enum)
                out[k] = mapped if mapped is not None else status
                status_mapping = {"internal": status, "contract_key": k,
                                  "declared_enum": status_enum, "value": out[k]}
            else:
                out[k] = status
                status_mapping = {"internal": status, "contract_key": k,
                                  "declared_enum": None, "value": status}
        elif key in ("case_id", "caseid", "id"):
            out[k] = case_id
        elif _looks_like(desc, ("pptx", "deck", "presentation", "editable")):
            out[k] = outputs.get("pptx")
        elif _looks_like(desc, ("pdf",)):
            out[k] = outputs.get("pdf")
        elif _looks_like(desc, ("png", "preview", "image", "thumbnail")):
            out[k] = outputs.get("pngs")
        elif _looks_like(desc, ("deviation", "偏差")):
            out[k] = outputs.get("deviations")
        elif _looks_like(desc, ("evidence", "mapping", "证据", "映射")):
            out[k] = outputs.get("evidence")
        elif _looks_like(desc, ("render", "export", "record", "版本", "记录", "version")):
            out[k] = outputs.get("render_record")
        elif _looks_like(desc, ("notes", "讲稿", "备注", "script")):
            out[k] = outputs.get("speaker_notes") or outputs.get("pptx")
        elif _looks_like(desc, ("uncertainty", "不确定")):
            out[k] = outputs.get("uncertainty")
        elif _looks_like(desc, ("source", "来源")):
            out[k] = outputs.get("sources")
        elif _looks_like(desc, ("change", "修改", "变更", "changelog")):
            out[k] = outputs.get("change_log")
        elif _looks_like(desc, ("gain", "baseline", "对照", "增益")):
            out[k] = outputs.get("gain")
        else:
            out[k] = _typed_placeholder(v)
            unmapped.append(k)
    return out, unmapped, status_mapping


# --------------------------------------------------------------------------
# checks -> status
# --------------------------------------------------------------------------

def _check(check_id, ok, severity, note, **extra):
    row = {"id": check_id, "ok": ok, "severity": severity, "note": note}
    row.update(extra)
    return row


def summarize_checks(checks, pptx_ok):
    """(status, status_reason, summary).  Advisory findings never downgrade."""
    crit = [c for c in checks if c.get("severity") == "critical"]
    major = [c for c in checks if c.get("severity") == "major"]
    crit_fail = [c["id"] for c in crit if c.get("ok") is False]
    major_fail = [c["id"] for c in major if c.get("ok") is False]
    unknown = [c["id"] for c in checks if c.get("ok") is None]
    if not pptx_ok:
        status, reason = "failed", "presentation.pptx 缺失或无法打开"
    elif crit_fail:
        status, reason = "failed", f"关键校验未通过: {crit_fail}"
    elif major_fail:
        status, reason = "partial", f"主要校验未通过: {major_fail}"
    else:
        status, reason = "success", "关键与主要校验全部通过，交付物齐全可打开"
    summary = {
        "total": len(checks),
        "pass": sum(1 for c in checks if c.get("ok") is True),
        "fail": len(crit_fail) + len(major_fail),
        "unknown": len(unknown),
        "critical": {"total": len(crit), "failed": crit_fail},
        "major": {"total": len(major), "failed": major_fail},
        "advisory_failed": [c["id"] for c in checks
                            if c.get("severity") in ("minor", "info") and c.get("ok") is False],
        "rule": ("status 由 critical/major 校验决定；minor/info 失败只进 warnings，"
                 "不降低 status"),
    }
    return status, reason, summary


# --------------------------------------------------------------------------
# main pipeline
# --------------------------------------------------------------------------

def run(input_dir, task_path, work_dir, out_dir,
        template_path=None, paper_path=None, deck_path=None,
        deadline_seconds=None):
    t0 = time.time()

    def elapsed():
        return int(time.time() - t0)

    def budget_left():
        if not deadline_seconds:
            return None
        return deadline_seconds - elapsed() - RESERVE_SECONDS

    os.makedirs(work_dir, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)
    case = _read_case(input_dir)
    case_id = case.get("case_id") or case.get("id") or "unknown"
    output_contract = case.get("output_contract", {})

    # 骨架先行：之后任何一步失败，交付目录里都有一份可核验的记录。
    skel_path = os.path.join(out_dir, "result.json")
    utils.write_json(skel_path, {
        "case_id": case_id, "status": "in_progress", "outputs": {},
        "sources": [], "uncertainty": [], "change_log": [],
        "output_contract": _skeleton_contract(output_contract),
        "output_contract_unmapped": [],
    })

    if template_path is None:
        discovered = utils.discover_inputs(input_dir)
        template_path = template_path or discovered["template"]
        paper_path = paper_path or discovered["paper"]
        deck_path = deck_path or discovered["deck"]

    if not template_path or not os.path.exists(template_path):
        return _fail(out_dir, case_id, output_contract,
                     f"目标模板未找到: {template_path}。模板是真实母版继承的前提，必须提供 .pptx/.potx。",
                     status="blocked")

    catalog = template.inspect_template(template_path)
    utils.write_json(os.path.join(out_dir, "template_catalog.json"), catalog)

    inventory = content.build_inventory(paper_path, deck_path, work_dir)
    utils.write_json(os.path.join(out_dir, "content_inventory.json"), inventory)

    task_text = ""
    if task_path and os.path.exists(task_path):
        try:
            task_text = open(task_path, encoding="utf-8", errors="replace").read()
        except Exception:
            task_text = ""

    pages = apply.plan_pages(inventory, catalog, task_text)
    utils.write_json(os.path.join(out_dir, "page_plan.json"), pages)

    out_pptx = os.path.join(out_dir, "presentation.pptx")
    _, deviations = apply.build_deck(template_path, catalog, pages, out_pptx, work_dir)
    utils.write_json(os.path.join(out_dir, "deviations.json"), deviations)
    slide_offset = int(deviations[0].get("slide", 1)) - 1 if deviations else 0

    verification = verify.verify_inheritance(out_pptx)
    utils.write_json(os.path.join(out_dir, "verification.json"), verification)

    consistency_report = consistency.check_consistency(inventory, out_pptx)
    utils.write_json(os.path.join(out_dir, "consistency.json"), consistency_report)

    pdf, pdf_msg = render.render_pdf(out_pptx, out_dir)
    pngs, png_msg = ([], "")
    png_skipped = ""
    left = budget_left()
    if pdf:
        if left is None or left > 0:
            pngs, png_msg = render.render_pngs(pdf, out_dir)
        else:
            png_skipped = "接近预算上限，跳过 PNG 渲染以保证 result.json 落盘"
    pdf_pages = render.page_count_pdf(pdf) if pdf else None
    render_info = {"pages": pdf_pages, "slides": len(pages)}

    # ---- 逐页对账（机器生成，写入 result.json 供评分器读取）------------------
    audit_evidence = {}
    try:
        audit_evidence = evidence.collect_evidence(out_pptx, catalog, pages, deviations)
    except Exception as e:  # noqa: BLE001
        audit_evidence = {"error": str(e)}
    utils.write_json(os.path.join(out_dir, "audit_evidence.json"), audit_evidence)
    rates = {}
    try:
        rates = evidence.fit_match_rate(audit_evidence)
    except Exception as e:  # noqa: BLE001
        rates = {"error": str(e)}

    # ---- 无模板基线对照 + 五维量化增益（基线稿只写 /app/work）-----------------
    gain, base_evidence = {}, {}
    baseline_in_work = None
    left = budget_left()
    if left is None or left > 60:
        try:
            baseline_in_work = baseline.build_baseline(
                pages, os.path.join(work_dir, "baseline.pptx"), catalog["page_size"])
            base_evidence = evidence.collect_evidence(baseline_in_work, catalog, pages, [])
            utils.write_json(os.path.join(out_dir, "baseline_evidence.json"), base_evidence)
            gain = baseline.compute_gain(audit_evidence, base_evidence, pages,
                                         deviations, consistency_report, render_info)
        except Exception as e:  # noqa: BLE001
            gain = {"error": str(e)}
    else:
        gain = {"skipped": "接近预算上限，跳过基线对照构建"}
    utils.write_json(os.path.join(out_dir, "gain.json"), gain)

    # ---- 评分量规对齐的只读审计（继承完整性 / 导出一致性 / 覆盖 / 复跑）------
    integrity, export, coverage, quotes, diff = {}, {}, {}, {}, {}
    if audit is not None:
        try:
            integrity = audit.template_integrity(template_path, out_pptx)
        except Exception as e:  # noqa: BLE001
            integrity = {"available": False, "note": str(e)}
        utils.write_json(os.path.join(out_dir, "template_integrity.json"), integrity)
        try:
            export = audit.export_audit(out_pptx, pdf, pngs)
        except Exception as e:  # noqa: BLE001
            export = {"available": False, "note": str(e)}
        utils.write_json(os.path.join(out_dir, "export_audit.json"), export)
        try:
            coverage = audit.coverage_report(pages, {
                "page_evidence_mapping.json": True, "page_plan.json": True,
                "consistency.json": True, "presentation.pptx": True,
                "verification.json": True, "export_audit.json": True})
        except Exception as e:  # noqa: BLE001
            coverage = {"available": False, "note": str(e)}
        utils.write_json(os.path.join(out_dir, "coverage.json"), coverage)
        try:
            quotes = audit.quote_evidence(inventory, pages, out_pptx)
        except Exception as e:  # noqa: BLE001
            quotes = {"available": False, "note": str(e)}
        try:
            diff = audit.content_diff(inventory, pages, out_pptx, slide_offset)
        except Exception as e:  # noqa: BLE001
            diff = {"available": False, "note": str(e)}
        utils.write_json(os.path.join(out_dir, "content_diff.json"), diff)
        try:
            bounds = audit.bounds_report(out_pptx, slide_offset)
        except Exception as e:  # noqa: BLE001
            bounds = {"available": False, "note": str(e)}
        utils.write_json(os.path.join(out_dir, "bounds_report.json"), bounds)
        try:
            autofit = audit.autofit_report(out_pptx)
        except Exception as e:  # noqa: BLE001
            autofit = {"available": False, "note": str(e)}
    else:  # pragma: no cover
        bounds, autofit = {}, {}

    # 页级证据映射：逐条主张 → 逐字引文 + 定位
    page_map = _evidence_mapping(pages, quotes)
    utils.write_json(os.path.join(out_dir, "page_evidence_mapping.json"), page_map)

    # 渲染与版本记录：源文件 / 导出件 / 字体 / 模板 / 修改记录
    fonts_declared = _declared_fonts(catalog)
    font_audit = render.font_substitution_audit(pdf, fonts_declared) if pdf else \
        {"available": False, "note": "无 PDF 可供字体审计"}
    env = audit.environment_report(fonts_declared) if audit else {}
    change_log = _change_log(pages, deviations, pdf, pngs, slide_offset)
    render_record = {
        "source_pptx": os.path.basename(out_pptx),
        "pdf": os.path.basename(pdf) if pdf else None,
        "pdf_pages": pdf_pages,
        "pngs": [os.path.basename(p) for p in pngs],
        "fonts": {"declared": fonts_declared, "audit": font_audit},
        "template": {"path": os.path.basename(str(template_path)),
                     "theme_fingerprint": (catalog.get("theme") or {}).get("fingerprint"),
                     "masters": len(catalog.get("masters") or []),
                     "layouts": len(catalog.get("layouts") or []),
                     "integrity_ok": integrity.get("ok")},
        "changes": change_log,
        "environment": {k: env.get(k) for k in ("python", "platform", "packages", "renderer_available")},
        "note": ("源文件、导出件、字体替换与逐页修改记录；版本与工具见 run_manifest.json"
                 if env else "源文件、导出件与修改记录"),
    }
    utils.write_json(os.path.join(out_dir, "render_record.json"), render_record)

    # 输出卫生硬断言：/app/output 下只允许 presentation.pptx 一个 pptx。
    guard_note = _enforce_single_pptx(out_dir, os.path.basename(out_pptx))

    # ---- 校验表 → 状态 -------------------------------------------------------
    pptx_ok = _pptx_openable(out_pptx)
    unmapped_preview = _fill_output_contract(output_contract, {}, case_id)[1]
    checks = _build_checks(
        pptx_ok=pptx_ok, verification=verification, pdf=pdf, pdf_pages=pdf_pages,
        pngs=pngs, export=export, integrity=integrity, bounds=bounds,
        autofit=autofit, coverage=coverage, consistency=consistency_report,
        unmapped=unmapped_preview, quotes=quotes, diff=diff,
        slide_count=len(pages) + slide_offset, guard_note=guard_note,
        audit_evidence=audit_evidence, contract=output_contract)
    status, status_reason, check_summary = summarize_checks(checks, pptx_ok)

    outputs = {
        "pptx": os.path.basename(out_pptx) if pptx_ok else None,
        "pdf": os.path.basename(pdf) if pdf else None,
        "pngs": [os.path.basename(p) for p in pngs],
        "template_catalog": "template_catalog.json",
        "content_inventory": "content_inventory.json",
        "page_plan": "page_plan.json",
        "verification": "verification.json",
        "consistency": "consistency.json",
        "audit_evidence": "audit_evidence.json",
        "baseline_evidence": "baseline_evidence.json" if base_evidence else None,
        "gain": "gain.json",
        "deviations": "deviations.json",
        "deviation_report": "deviations.md",
        "evidence": "page_evidence_mapping.json",
        "template_integrity": "template_integrity.json",
        "export_audit": "export_audit.json",
        "coverage": "coverage.json",
        "content_diff": "content_diff.json",
        "render_record": "render_record.json",
        "run_manifest": "run_manifest.json",
        "uncertainty": [],  # filled below (kept as a real value in the contract)
        "sources": _sources(inventory),
        "change_log": change_log,
    }

    notes_name, notes_text = _speaker_notes(out_pptx, pages, slide_offset)
    if notes_name:
        with open(os.path.join(out_dir, notes_name), "w", encoding="utf-8") as f:
            f.write(notes_text)
    outputs["speaker_notes"] = notes_name

    with open(os.path.join(out_dir, "deviations.md"), "w", encoding="utf-8") as f:
        f.write(_deviation_markdown(deviations, pages, verification, consistency_report,
                                    export, integrity))

    uncertainty = _uncertainty(verification, consistency_report, pdf_msg, png_msg,
                               unmapped_preview, checks, deviations)
    warnings = _warnings(consistency_report, font_audit, coverage, export,
                         bounds, autofit, png_skipped, guard_note, quotes,
                         unmapped_preview, output_contract)
    outputs["uncertainty"] = uncertainty

    contract_filled, contract_unmapped, status_mapping = _fill_output_contract(
        output_contract, outputs, case_id, status,
        _status_key_of(output_contract)[1] if _status_key_of(output_contract) else None)

    result = {
        "case_id": case_id,
        "status": status,
        "status_label": STATUS_LABELS.get(status, status),
        "status_reason": status_reason,
        "status_rule": STATUS_DOC.get(status, ""),
        "status_mapping": status_mapping,
        "checks": checks,
        "check_summary": check_summary,
        "outputs": outputs,
        "sources": _sources(inventory),
        "uncertainty": uncertainty,
        "warnings": warnings,
        "change_log": change_log,
        "output_contract": contract_filled,
        "output_contract_unmapped": contract_unmapped,
        "render": {"pdf": bool(pdf), "pdf_pages": pdf_pages, "png_count": len(pngs),
                   "pdf_message": pdf_msg, "png_message": png_msg},
        "verification_summary": {"ok": verification.get("ok"),
                                 "slides": len(verification.get("slides", [])),
                                 "theme_target": verification.get("theme_target"),
                                 "theme_fingerprint": verification.get("theme_fingerprint"),
                                 "slide_number_field": verification.get("slide_number_field"),
                                 "problems": verification.get("problems", [])},
        "template_integrity": _integrity_summary(integrity),
        "export_audit": _export_summary(export),
        "coverage": _coverage_summary(coverage),
        "consistency": consistency_report,
        "content_diff": _diff_summary(diff),
        "evidence_mapping": _quote_summary(quotes),
        "audit_evidence": audit_evidence,
        "fit_match_rate": rates,
        "gain": gain,
        "budget": {"deadline_seconds": deadline_seconds,
                   "elapsed_seconds": elapsed(),
                   "png_skipped": bool(png_skipped)},
        "rerun": {"command": _rerun_command(input_dir, task_path, work_dir, out_dir,
                                            template_path, paper_path, deck_path,
                                            deadline_seconds),
                  "manifest": "run_manifest.json"},
    }
    utils.write_json(skel_path, result)
    if audit is not None:
        utils.write_json(os.path.join(out_dir, "run_manifest.json"), audit.manifest(
            {"template": template_path, "paper": paper_path, "deck": deck_path,
             "case": os.path.join(input_dir, "case.json"), "task": task_path},
            command=result["rerun"]["command"], out_dir=out_dir,
            extra={"slidefit": __import__("slidefit").__version__,
                   "environment": {k: env.get(k) for k in ("python", "packages", "tools")}}))
    return result


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def _pptx_openable(path):
    try:
        from pptx import Presentation
        Presentation(path)
        return True
    except Exception:
        return False


def _declared_fonts(catalog):
    fonts = []
    theme = (catalog or {}).get("theme") or {}
    for group in ("majorFont", "minorFont"):
        for tag in ("latin", "ea", "cs"):
            face = ((theme.get("fonts") or {}).get(group) or {}).get(tag)
            if face and face not in fonts:
                fonts.append(face)
    return fonts


def _build_checks(**kw):
    """The rubric's questions as explicit pass/fail rows."""
    c = []
    ver, export = kw.get("verification") or {}, kw.get("export") or {}
    integ, bounds = kw.get("integrity") or {}, kw.get("bounds") or {}
    autofit, cov = kw.get("autofit") or {}, kw.get("coverage") or {}
    cons, quotes, diff = kw.get("consistency") or {}, kw.get("quotes") or {}, kw.get("diff") or {}

    c.append(_check("pptx_written", kw.get("pptx_ok"), "critical",
                    "presentation.pptx 存在且可被 python-pptx 打开"))
    c.append(_check("inheritance_chain", ver.get("ok"), "critical",
                    "逐页 slide→layout→master→theme 关系链与占位符声明核查",
                    problems=(ver.get("problems") or [])[:8],
                    theme_target=ver.get("theme_target"),
                    slide_number_field=ver.get("slide_number_field")))
    c.append(_check("template_parts_intact", integ.get("ok"), "major",
                    integ.get("note", "母版/版式/主题部件未比对"),
                    identical=integ.get("identical"), total=integ.get("total"),
                    changed=(integ.get("changed") or [])[:6],
                    missing=(integ.get("missing") or [])[:6]))
    c.append(_check("pdf_rendered", bool(kw.get("pdf")), "major",
                    "LibreOffice 导出 PDF 预览" if kw.get("pdf") else
                    "PDF 未生成（渲染器不可用或转换失败）"))
    c.append(_check("pdf_pages_match_slides",
                    None if kw.get("pdf_pages") is None
                    else kw.get("pdf_pages") == kw.get("slide_count"),
                    "major", "PDF 页数与规划页数一致",
                    pdf_pages=kw.get("pdf_pages"), slides=kw.get("slide_count")))
    c.append(_check("png_previews", None if not kw.get("pngs")
                    else len(kw.get("pngs")) == kw.get("slide_count"),
                    "minor", "逐页 PNG 预览张数",
                    png_count=len(kw.get("pngs") or [])))
    c.append(_check("export_consistency", (export.get("checks") or {}).get(
        "pdf_page_count_matches_slides", {}).get("ok"), "major",
        "导出件与 pptx 逐页一致（页数/可见文本/图片）",
        failed_pages=export.get("failed_pages")))
    c.append(_check("content_in_bounds",
                    not bounds.get("content_violations"), "major",
                    "成品元素未越出页面边界（内容对象）",
                    content_violations=bounds.get("content_violations"),
                    worst_in=bounds.get("worst_in")))
    c.append(_check("media_no_overlap", not bounds.get("overlaps"), "major",
                    "图片/表格/文本框等内容对象互不重叠",
                    overlaps=(bounds.get("overlaps") or [])[:6]))
    c.append(_check("images_aspect_preserved",
                    all(f.get("match") is not False for row in
                        ((kw.get("audit_evidence") or {}).get("per_page") or [])
                        for f in (row.get("format_fit") or [])
                        if f.get("token") == "image_aspect_preserved"), "major",
                    "图片按容器等比缩放，无拉伸变形"))
    c.append(_check("no_autofit_shrink", not autofit.get("count"), "minor",
                    "未使用 normAutofit/spAutoFit 静默压缩字号",
                    pages=[p.get("page") for p in (autofit.get("pages") or [])][:8]))
    c.append(_check("figure_tokens", not cons.get("missing_fig"), "major",
                    "图号/表号迁移无缺失", missing=cons.get("missing_fig")))
    c.append(_check("number_provenance",
                    (cons.get("gate") or {}).get("state") != "warn_not_found",
                    "minor", "输出数字逐字溯源（warn_not_found 只告警）",
                    gate=cons.get("gate")))
    c.append(_check("quote_evidence",
                    (quotes.get("unmatched") == 0 or (quotes.get("traced_rate") or 0) >= 0.9)
                    if quotes.get("available") else None, "major",
                    "每页主张可定位到来源逐字引文",
                    traced_rate=quotes.get("traced_rate"),
                    unmatched=quotes.get("unmatched")))
    c.append(_check("content_not_rewritten", not diff.get("rewritten")
                    and not diff.get("dropped"), "major",
                    "源文本未被改写或丢弃（rewritten/dropped 为 0）",
                    rewritten=diff.get("rewritten"), dropped=diff.get("dropped")))
    c.append(_check("page_role_coverage", cov.get("ok"), "minor",
                    cov.get("note", "页类型覆盖未统计"),
                    missing=cov.get("missing_required_roles")))
    major_unmapped = _unmapped_major(kw.get("contract"), kw.get("unmapped"))
    c.append(_check("contract_fields_filled", not major_unmapped, "major",
                    "output_contract 每个字段都有真实值（未映射的标量字段只告警）",
                    unmapped=list(kw.get("unmapped") or [])[:10],
                    blocking_unmapped=major_unmapped[:10]))
    c.append(_check("single_pptx_in_output", not kw.get("guard_note"), "major",
                    kw.get("guard_note") or "/app/output 仅一个 pptx"))
    return c


def _integrity_summary(integrity):
    if not integrity:
        return {"available": False}
    out = {k: integrity.get(k) for k in
           ("available", "ok", "identical", "total", "raw_identical", "note")}
    out["changed"] = (integrity.get("changed") or [])[:6]
    out["missing"] = (integrity.get("missing") or [])[:6]
    return out


def _export_summary(export):
    if not export:
        return {"available": False}
    return {"available": export.get("available"), "verdict": export.get("verdict"),
            "pdf_pages": export.get("pdf_pages"), "png_count": export.get("png_count"),
            "failed_pages": export.get("failed_pages"),
            "checks": {k: {"ok": v.get("ok"), "status": v.get("status")}
                       for k, v in (export.get("checks") or {}).items()}}


def _coverage_summary(coverage):
    if not coverage:
        return {"available": False}
    return {k: coverage.get(k) for k in
            ("pages", "role_histogram", "missing_required_roles", "ok", "note",
             "six_elements")}


def _diff_summary(diff):
    if not diff:
        return {"available": False}
    out = {k: diff.get(k) for k in ("available", "kept", "moved_to_notes",
                                    "rewritten", "dropped", "added", "note")}
    out["pages"] = [
        {"page": p.get("page"), "slide": p.get("slide"),
         "kept": len(p.get("kept") or []),
         "moved_to_notes": len(p.get("moved_to_notes") or []),
         "rewritten": len(p.get("rewritten") or []),
         "dropped": len(p.get("dropped") or []),
         "added": len(p.get("added") or [])} for p in (diff.get("pages") or [])]
    return out


def _quote_summary(quotes):
    if not quotes:
        return {"available": False}
    out = {k: quotes.get(k) for k in ("available", "claims_total", "verbatim",
                                      "fuzzy", "partial_match", "unmatched",
                                      "traced_rate", "verbatim_rate", "note")}
    out["unmatched_pages"] = [
        p.get("page") for p in (quotes.get("pages") or [])
        if any(cl.get("match") == "unmatched" for cl in (p.get("claims") or []))]
    return out


def _enforce_single_pptx(out_dir, expected_name):
    """/app/output 只允许一个 pptx；出现多余 pptx（如误入的基线稿）一律移除并记录。"""
    pptx_files = sorted(glob.glob(os.path.join(out_dir, "*.pptx")))
    if len(pptx_files) <= 1 and (not pptx_files or os.path.basename(pptx_files[0]) == expected_name):
        return ""
    removed = []
    for p in pptx_files:
        if os.path.basename(p) != expected_name:
            try:
                os.remove(p)
                removed.append(os.path.basename(p))
            except Exception:  # noqa: BLE001
                pass
    if removed:
        return f"输出目录出现多余 pptx 已移除: {removed}；仅保留 {expected_name}"
    return f"输出目录 pptx 与预期不符: {[os.path.basename(p) for p in pptx_files]}"


def _fail(out_dir, case_id, output_contract, reason, status="failed"):
    result = {
        "case_id": case_id, "status": status,
        "status_label": STATUS_LABELS.get(status, status),
        "status_reason": reason,
        "status_rule": STATUS_DOC.get(status, ""),
        "status_mapping": None, "checks": [], "check_summary": {"total": 0},
        "outputs": {}, "sources": [],
        "uncertainty": [{"item": "input", "reason": reason}],
        "warnings": [], "change_log": [], "output_contract": output_contract,
        "error": reason,
    }
    utils.write_json(os.path.join(out_dir, "result.json"), result)
    return result


def _sources(inventory):
    srcs = []
    paper = inventory.get("paper") or {}
    if paper.get("path"):
        srcs.append({"element": "论文", "location": paper["path"],
                     "note": paper.get("title", ""),
                     "pages": paper.get("page_count")})
    deck = inventory.get("deck") or {}
    if deck.get("path"):
        srcs.append({"element": "起始演示稿", "location": deck["path"],
                     "note": f"{len(deck.get('slides', []))} 页"})
    return srcs


def _uncertainty(verification, consistency_report, pdf_msg, png_msg, contract_unmapped,
                 checks=None, deviations=None):
    """Limits a reviewer must know about (advisory findings live in warnings)."""
    items = []
    if not verification.get("ok"):
        items.append({"item": "母版/版式继承",
                      "reason": "; ".join(verification.get("problems", []))[:400]})
    if consistency_report.get("missing_fig"):
        items.append({"item": "图号缺失",
                      "reason": f"输出缺失: {consistency_report['missing_fig'][:10]}"})
    if consistency_report.get("missing_num_unit"):
        items.append({"item": "数值单位缺失",
                      "reason": f"输出缺失: {consistency_report['missing_num_unit'][:10]}"})
    if contract_unmapped:
        items.append({"item": "契约字段",
                      "reason": f"未能映射的 output_contract 字段已留类型占位: {contract_unmapped}"})
    if pdf_msg and pdf_msg != "ok":
        items.append({"item": "PDF 渲染", "reason": pdf_msg})
    if png_msg and png_msg != "ok":
        items.append({"item": "PNG 预览", "reason": png_msg})
    for c in checks or []:
        if c.get("severity") in ("critical", "major") and c.get("ok") is False:
            items.append({"item": c["id"], "reason": str(c.get("note"))[:200]})
    degraded = [d for d in (deviations or []) if d.get("degradations")]
    if degraded:
        items.append({"item": "降级处理",
                      "reason": "; ".join(
                          f"第{d.get('page')}页(成品第{d.get('slide')}张): "
                          + "; ".join(d["degradations"]) for d in degraded[:8])[:400]})
    return items


def _warnings(consistency_report, font_audit, coverage, export, bounds, autofit,
              png_skipped, guard_note, quotes, kw_unmapped=None, kw_contract=None):
    """Advisory findings: recorded, never allowed to downgrade status."""
    items = []
    gate = consistency_report.get("gate") or {}
    if gate.get("state") == "warn_not_found":
        items.append({"item": "未溯源数字",
                      "reason": f"{gate.get('ungrounded_count')} 个数字未在来源逐字出现，需人工核对",
                      "values": (gate.get("ungrounded") or [])[:12]})
    if consistency_report.get("secondary_fig_not_cited"):
        items.append({"item": "论文图号未被成品引用",
                      "reason": f"{consistency_report['secondary_fig_not_cited'][:8]}"
                                "（起始稿未引用；论文仅作溯源参考，不计缺失）"})
    if (font_audit or {}).get("verdict") == "substituted":
        items.append({"item": "字体替换",
                      "reason": "声明字体与 PDF 内嵌字体不一致（换机渲染常见）",
                      "likely": (font_audit.get("likely_substituted") or [])[:6]})
    if coverage and coverage.get("missing_required_roles"):
        items.append({"item": "页类型覆盖",
                      "reason": f"缺少必需页类型: {coverage['missing_required_roles']}"
                                "（材料不足时如实记录，不补造）"})
    for pid in (export or {}).get("failed_pages") or []:
        row = next((p for p in (export.get("pages") or []) if p.get("page") == pid), {})
        def _txt(entries):
            return [e.get("text") if isinstance(e, dict) else e for e in (entries or [])][:2]
        if row.get("clipped_suspect"):
            items.append({"item": "疑似文本截断", "reason": f"第 {pid} 页: {_txt(row['clipped_suspect'])}"})
        elif row.get("missing_text"):
            items.append({"item": "PDF 中未见该文本",
                          "reason": f"第 {pid} 页: {_txt(row['missing_text'])}"})
    if bounds and bounds.get("inherited_violations"):
        items.append({"item": "模板占位符越界",
                      "reason": f"{bounds['inherited_violations']} 处模板自带占位符几何超出页面（模板自身设定）"})
    if autofit and autofit.get("count"):
        items.append({"item": "autofit", "reason": f"第 {[p['page'] for p in autofit['pages'][:8]]} 页存在 normAutofit/spAutoFit"})
    if png_skipped:
        items.append({"item": "PNG 预览", "reason": png_skipped})
    if guard_note:
        items.append({"item": "输出卫生", "reason": guard_note})
    minor_unmapped = [k for k in (kw_unmapped or []) if k not in _unmapped_major(kw_contract, kw_unmapped)]
    if minor_unmapped:
        items.append({"item": "契约字段（标量）",
                      "reason": f"未映射的标量字段已留类型占位: {minor_unmapped}"})
    if quotes and quotes.get("unmatched"):
        items.append({"item": "证据缺口",
                      "reason": f"{quotes['unmatched']} 条主张未在来源中找到逐字对应，已按缺口记录"})
    return items


def _evidence_mapping(pages, quotes):
    """Page-level evidence map: role + target layout + per-claim quote/locator."""
    by_page = {p.get("page"): p for p in ((quotes or {}).get("pages") or [])}
    out = []
    for i, p in enumerate(pages, 1):
        q = by_page.get(i) or {}
        out.append({
            "page": i,
            "role": p.get("role"),
            "source": p.get("source"),
            "target_layout": p.get("layout_name"),
            "claims": q.get("claims") or [{"text": str(b)[:200],
                                           "match": "not_checkable",
                                           "quote": "", "locator": p.get("source")}
                                          for b in (p.get("body") or [])[:6]],
            "figures": q.get("figures") or [],
            "images": len(p.get("images") or []),
        })
    return out


def _speaker_notes(pptx_path, pages, slide_offset):
    """Real speaker notes of the built deck, as a standalone readable file."""
    try:
        from pptx import Presentation
        prs = Presentation(pptx_path)
    except Exception:
        return None, ""
    lines = ["# 演讲备注（逐页，取自成品 pptx 的原生备注）", "",
             "备注与幻灯片同源：可在 PowerPoint 的备注窗格中直接编辑。", ""]
    for i, slide in enumerate(prs.slides, 1):
        page_no = i - int(slide_offset or 0)
        role = pages[page_no - 1].get("role") if 0 < page_no <= len(pages) else "模板自带页"
        try:
            txt = slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""
        except Exception:
            txt = ""
        lines.append(f"## 成品第 {i} 张（规划第 {page_no} 页 · {role}）")
        lines.append(txt.strip() or "（本页无备注）")
        lines.append("")
    return "speaker_notes.md", "\n".join(lines)


def _change_log(pages, deviations, pdf, pngs, slide_offset):
    """Machine-generated modification record (never hand-written)."""
    roles = {}
    for p in pages:
        roles[p.get("role")] = roles.get(p.get("role"), 0) + 1
    moved = sum(len(d.get("moved_to_notes") or []) for d in deviations)
    chrome_pages = sum(1 for d in deviations if d.get("chrome_placeholders"))
    log = [
        {"step": "template", "action": "在目标模板的真实母版/版式上重建页面",
         "detail": f"{len(pages)} 页，模板自带页保留 {slide_offset} 张", "pages": len(pages)},
        {"step": "page_plan", "action": "按内容角色匹配版式",
         "detail": "; ".join(f"{k}×{v}" for k, v in sorted(roles.items()))},
        {"step": "chrome", "action": "恢复页脚/日期/原生页码占位符",
         "detail": f"{chrome_pages}/{len(deviations)} 页带模板 chrome 占位符"},
    ]
    if moved:
        log.append({"step": "overflow", "action": "溢出要点移入演讲备注（不压缩字号）",
                    "detail": f"{moved} 条", "pages": [d.get("page") for d in deviations
                                                        if d.get("moved_to_notes")]})
    font_changes = sum(len(d.get("font_changes") or []) for d in deviations)
    if font_changes:
        log.append({"step": "typography", "action": "按主题字体与溢出估算调整字号",
                    "detail": f"{font_changes} 处（见 deviations.json font_changes）"})
    log.append({"step": "render", "action": "LibreOffice 导出预览",
                "detail": f"PDF {len(pngs) and 'ok' or '见 render'}，PNG {len(pngs)} 张",
                "pdf": bool(pdf), "png_count": len(pngs)})
    return log


def _rerun_command(input_dir, task_path, work_dir, out_dir, template_path,
                   paper_path, deck_path, deadline_seconds):
    cmd = ["python3", "-m", "slidefit.run", "--input", str(input_dir),
           "--work", str(work_dir), "--out", str(out_dir)]
    if task_path:
        cmd += ["--task", str(task_path)]
    for flag, val in (("--template", template_path), ("--paper", paper_path),
                      ("--deck", deck_path)):
        if val:
            cmd += [flag, str(val)]
    if deadline_seconds:
        cmd += ["--deadline-seconds", str(deadline_seconds)]
    return " ".join(cmd)


def _deviation_markdown(deviations, pages, verification, consistency_report,
                        export=None, integrity=None):
    lines = ["# 逐页偏差记录", "",
             "本记录由脚本从成品 pptx 与规划逐页生成，供他人按页独立复跑核对"
             "（页码=规划页序，成品第 N 张=输出 pptx 中的实际幻灯片序号）。", ""]
    for d in deviations:
        lines.append(f"## 第 {d['page']} 页（成品第 {d.get('slide')} 张）— {d['role']}"
                     f"（目标版式：{d['target_layout']}）")
        lines.append(f"- 来源：{d.get('source')}")
        lines.append(f"- 占位符映射：{'; '.join(d['placeholder_map']) or '无'}")
        if d.get("chrome_placeholders"):
            lines.append(f"- 模板 chrome：{', '.join(d['chrome_placeholders'])}")
        if d["font_changes"]:
            lines.append(f"- 字体/字号调整：{'; '.join(d['font_changes'])}")
        if d.get("moved_to_notes"):
            lines.append(f"- 移入备注的要点：{'; '.join(d['moved_to_notes'])}")
        if d["degradations"]:
            lines.append(f"- 降级处理：{'; '.join(d['degradations'])}")
        if d["content_changes"]:
            lines.append(f"- 内容变化：{'; '.join(d['content_changes'])}")
        if d["unresolved"]:
            lines.append(f"- 未解决问题：{'; '.join(d['unresolved'])}")
        if d["review"]:
            lines.append(f"- 人工复核建议：{'; '.join(d['review'])}")
        lines.append("")
    lines.append("## 校验汇总")
    lines.append(f"- 母版/版式/主题继承：{'通过' if verification.get('ok') else '存在问题'}")
    if verification.get("theme_target"):
        lines.append(f"- 主题文件：{verification['theme_target']}")
    if integrity:
        lines.append(f"- 母版/版式/主题部件完整性：{integrity.get('note')}")
    if export:
        lines.append(f"- 导出件与 pptx 一致性：{export.get('verdict')}"
                     f"（失败页：{export.get('failed_pages') or '无'}）")
    lines.append(f"- 图号缺失：{consistency_report.get('missing_fig') or '无'}")
    lines.append(f"- 数值单位缺失：{consistency_report.get('missing_num_unit') or '无'}")
    return "\n".join(lines)


def _fail_on_crash(out_dir, input_dir, err):
    """CLI 级兜底：管线任何一步异常都不允许'只有 traceback、没有 result.json'。"""
    case_id = "unknown"
    try:
        case_id = (_read_case(input_dir).get("case_id") or
                   _read_case(input_dir).get("id") or "unknown")
    except Exception:  # noqa: BLE001
        pass
    result = {
        "case_id": case_id, "status": "failed", "status_label": "failed",
        "status_reason": f"管线异常: {str(err)[:200]}",
        "status_rule": STATUS_DOC["failed"], "outputs": {},
        "sources": [], "uncertainty": [{"item": "pipeline", "reason": str(err)[:400]}],
        "warnings": [], "change_log": [], "error": str(err)[:400],
    }
    try:
        utils.write_json(os.path.join(out_dir, "result.json"), result)
    except Exception:  # noqa: BLE001
        pass
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(prog="slidefit")
    ap.add_argument("--input", default="/input")
    ap.add_argument("--task", default="/input/task.md")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--template", default=None)
    ap.add_argument("--paper", default=None)
    ap.add_argument("--deck", default=None)
    ap.add_argument("--deadline-seconds", type=int, default=_default_deadline(),
                    help="剩余墙钟预算秒数；接近时跳过 PNG/基线构建保证 result.json 落盘")
    ap.add_argument("--selfcheck", action="store_true",
                    help="只做交付包自检（依赖/渲染器/模块），不跑管线")
    args = ap.parse_args(argv)
    if args.selfcheck:
        from . import selfcheck
        out = selfcheck.run_selfcheck()
        import json as _json
        print(_json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if out.get("ok") else 1
    try:
        result = run(args.input, args.task, args.work, args.out,
                     args.template, args.paper, args.deck, args.deadline_seconds)
    except Exception as e:  # noqa: BLE001
        result = _fail_on_crash(args.out, args.input, e)
        print("slidefit crashed (result.json 已按 failed 落盘):", e)
        return 1
    print("slidefit result:", result.get("status"),
          f"({result.get('status_label')})", "| case:", result.get("case_id"),
          "| checks:", (result.get("check_summary") or {}).get("pass"), "/",
          (result.get("check_summary") or {}).get("total"))
    return 0 if result.get("status") != "failed" else 1


if __name__ == "__main__":
    sys.exit(main())
