"""Rubric-aligned, read-only audit of a finished deck.

The pipeline already proves *inheritance* (verify.py) and *content consistency*
(consistency.py). This module adds the evidence a reviewer needs to answer the
four questions the rubric asks, each as a machine-generated pass/fail row:

  1. 母版/版式/主题是否真实继承     -> template_integrity (parts byte/c14n identical)
  2. 导出件是否与 pptx 渲染一致     -> export_audit (page count, visible text, images)
  3. 从封面到结论的页类型是否覆盖   -> coverage_report (+ six elements)
  4. 逐页偏差记录能否支撑独立复跑   -> content_diff, quote_evidence, manifest

Every public function is defensive: it never raises, and on failure returns
``{"available": False, "note": ...}`` so a broken audit can never break a build.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile

from . import utils

A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
_CHROME = ("dt", "ftr", "sldNum")

# page roles a complete academic deck is expected to cover, in story order
REQUIRED_ROLES = ["cover", "background", "methods", "results", "conclusion"]
OPTIONAL_ROLES = ["toc", "section", "question", "comparison", "discussion",
                  "acknowledgement"]

# 六类要素 -> (artifact that proves it, check id)
SIX_ELEMENTS = [
    ("论文主线", "page_evidence_mapping.json", "quote_evidence"),
    ("页结构", "page_plan.json", "page_role_coverage"),
    ("图表引用", "consistency.json", "figure_tokens"),
    ("讲解逻辑", "presentation.pptx (notes)", "speaker_notes"),
    ("模板约束", "verification.json + template_integrity.json", "inheritance_chain"),
    ("导出渲染", "export_audit.json", "export_consistency"),
]

_PUNCT = re.compile(r"[\s·…,.;:，。；：！？、（）()\[\]【】%\-—–~·\"'“”‘’/\\|<>]")


def _norm(s):
    return _PUNCT.sub("", str(s or "")).lower()


def _tokens(s):
    """CJK chars one by one, latin/digit runs as words (order-free comparison)."""
    out = []
    for m in re.finditer(r"[\u4e00-\u9fff]|[A-Za-z0-9]+(?:\.[0-9]+)?", str(s or "")):
        out.append(m.group(0).lower())
    return out


def _overlap(a, b):
    if not a or not b:
        return 0.0
    sa, sb = set(a), set(b)
    return len(sa & sb) / max(1, min(len(sa), len(sb)))


def sha256_file(path):
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None


def _c14n(xml_bytes):
    """Canonical XML digest: insensitive to attribute order / re-serialization."""
    from lxml import etree
    root = etree.fromstring(xml_bytes)
    return hashlib.sha256(etree.tostring(root, method="c14n")).hexdigest()


# --------------------------------------------------------------------------
# 1. template integrity: master / layout / theme parts survive untouched
# --------------------------------------------------------------------------

def template_integrity(template_path, pptx_path):
    """Compare every slideMaster/slideLayout/theme part of the target template
    with the same part in the built deck.

    ``identical`` means the canonical XML is unchanged, i.e. the deck really
    reuses the template's own master/layout/theme parts instead of re-drawing a
    look-alike.  ``raw_identical`` additionally records byte equality.
    """
    out = {"available": False, "parts": [], "ok": None,
           "identical": 0, "changed": [], "missing": [], "raw_identical": 0}
    if not template_path or not os.path.exists(template_path):
        out["note"] = "模板不可读，无法比对"
        return out
    if not pptx_path or not os.path.exists(pptx_path):
        out["note"] = "成品 pptx 不存在，无法比对"
        return out
    try:
        with zipfile.ZipFile(template_path) as zt, zipfile.ZipFile(pptx_path) as zo:
            tn = set(zt.namelist())
            on = set(zo.namelist())
            wanted = sorted(n for n in tn if re.match(
                r"ppt/(slideMasters|slideLayouts|theme)/[^/]+\.xml$", n))
            for part in wanted:
                row = {"part": part, "raw_identical": False, "c14n_identical": False}
                if part not in on:
                    row["status"] = "missing_in_output"
                    out["missing"].append(part)
                else:
                    a, b = zt.read(part), zo.read(part)
                    row["bytes_template"] = len(a)
                    row["bytes_output"] = len(b)
                    row["raw_identical"] = a == b
                    try:
                        row["c14n_identical"] = _c14n(a) == _c14n(b)
                    except Exception as e:  # noqa: BLE001
                        row["c14n_error"] = str(e)[:120]
                    row["sha256_template"] = hashlib.sha256(a).hexdigest()[:16]
                    row["sha256_output"] = hashlib.sha256(b).hexdigest()[:16]
                    if row["raw_identical"]:
                        row["status"] = "identical"
                        out["raw_identical"] += 1
                    elif row["c14n_identical"]:
                        row["status"] = "identical_after_reserialize"
                    else:
                        row["status"] = "changed"
                        out["changed"].append(part)
                    if row["raw_identical"] or row["c14n_identical"]:
                        out["identical"] += 1
                out["parts"].append(row)
        out["available"] = True
        out["total"] = len(out["parts"])
        out["ok"] = bool(out["parts"]) and not out["changed"] and not out["missing"]
        out["note"] = ("母版/版式/主题部件与目标模板逐项一致"
                       if out["ok"] else
                       "存在被改写或缺失的母版/版式/主题部件（见 changed/missing）")
    except Exception as e:  # noqa: BLE001
        out["note"] = f"模板完整性比对失败: {e}"
    return out


# --------------------------------------------------------------------------
# 2. export audit: does the PDF/PNG export match the pptx?
# --------------------------------------------------------------------------

def _shape_bounds(shape):
    try:
        return (shape.left, shape.top, shape.width, shape.height)
    except Exception:
        return None


def bounds_report(pptx_path, slide_offset=0):
    """Shapes outside the slide canvas: content shapes we added vs inherited
    placeholder geometry (the latter is the template's own choice)."""
    out = {"available": False, "pages": [], "content_violations": 0,
           "inherited_violations": 0, "worst_in": 0.0, "overlaps": []}
    try:
        from pptx import Presentation
        from pptx.enum.shapes import MSO_SHAPE_TYPE
        prs = Presentation(pptx_path)
        sw, sh = int(prs.slide_width), int(prs.slide_height)
        tol = utils.in_to_emu(0.02)
        for i, slide in enumerate(prs.slides, 1):
            row = {"page": i, "content_out": [], "inherited_out": []}
            # slides the template shipped with are kept verbatim (v4 fidelity):
            # their own design overlaps are the template author's, not ours
            is_template_slide = i <= int(slide_offset or 0)
            for shape in slide.shapes:
                b = _shape_bounds(shape)
                if not b or any(v is None for v in b):
                    continue
                l, t, w, h = (int(v) for v in b)
                if w <= 0 or h <= 0:
                    continue
                over = max(-l, -t, l + w - sw, t + h - sh)
                if over <= tol:
                    continue
                try:
                    is_ph = shape.placeholder_format.type is not None
                except Exception:
                    is_ph = False
                try:
                    kind = "picture" if shape.shape_type == MSO_SHAPE_TYPE.PICTURE else \
                           "table" if getattr(shape, "has_table", False) and shape.has_table else \
                           "placeholder" if is_ph else "textbox/shape"
                except Exception:
                    kind = "shape"
                item = {"name": getattr(shape, "name", "?"), "kind": kind,
                        "over_in": round(over / 914400.0, 4)}
                (row["inherited_out"] if is_ph else row["content_out"]).append(item)
                out["worst_in"] = max(out["worst_in"], round(over / 914400.0, 4))
            out["content_violations"] += len(row["content_out"])
            out["inherited_violations"] += len(row["inherited_out"])
            # Content shapes we placed ourselves must not cover each other,
            # and must not cover the title/subtitle placeholders either.
            from pptx.enum.shapes import PP_PLACEHOLDER_TYPE as _PPT
            content_boxes, protected_boxes = [], []
            if is_template_slide:
                content_boxes, protected_boxes = [], []  # nothing to judge
            for shape in slide.shapes:
                try:
                    ph_type = shape.placeholder_format.type
                except Exception:
                    ph_type = None
                b0 = _shape_bounds(shape)
                if not b0 or any(v is None for v in b0):
                    continue
                box = (getattr(shape, "name", "?"), int(b0[0]), int(b0[1]),
                       int(b0[2]), int(b0[3]))
                if ph_type is None:
                    content_boxes.append(box)
                elif ph_type in (_PPT.TITLE, _PPT.CENTER_TITLE, _PPT.SUBTITLE):
                    protected_boxes.append(box)
            pairs = [] if is_template_slide else [
                (content_boxes[i], content_boxes[j])
                for i in range(len(content_boxes))
                for j in range(i + 1, len(content_boxes))]
            pairs += [] if is_template_slide else [
                (a, b) for a in content_boxes for b in protected_boxes]
            for (n1, x1, y1, w1, h1), (n2, x2, y2, w2, h2) in pairs:
                ox = max(0, min(x1 + w1, x2 + w2) - max(x1, x2))
                oy = max(0, min(y1 + h1, y2 + h2) - max(y1, y2))
                inter = ox * oy
                if not inter:
                    continue
                ratio = inter / max(1, min(w1 * h1, w2 * h2))
                if ratio > 0.15:
                    row.setdefault("overlaps", []).append(
                        {"a": n1, "b": n2, "ratio": round(ratio, 3)})
                    out["overlaps"].append({"page": i, "a": n1, "b": n2,
                                            "ratio": round(ratio, 3)})
            out["pages"].append(row)
        out["available"] = True
        out["slide_size_emu"] = [sw, sh]
        out["overlap_count"] = len(out["overlaps"])
        out["note"] = ("内容对象无重叠、未越界" if not out["overlaps"]
                       and not out["content_violations"] else
                       "存在重叠或越界的内容对象（见 overlaps / pages[].content_out）")
    except Exception as e:  # noqa: BLE001
        out["note"] = f"越界检查失败: {e}"
    return out


def autofit_report(pptx_path):
    """Detect *applied* autofit shrinking (normAutofit@fontScale<100%).

    A layout may legitimately declare ``<a:normAutofit/>`` with no fontScale;
    that is the template's own setting and only becomes a defect when a
    fontScale/lnSpcReduction is actually written (i.e. text was squeezed).
    """
    out = {"available": False, "pages": [], "count": 0, "declared_pages": []}
    try:
        with zipfile.ZipFile(pptx_path) as z:
            for n in sorted(z.namelist()):
                m = re.match(r"ppt/slides/slide(\d+)\.xml$", n)
                if not m:
                    continue
                xml = z.read(n).decode("utf-8", "replace")
                declared = [t for t in ("normAutofit", "spAutoFit") if f"<a:{t}" in xml]
                if not declared:
                    continue
                out["declared_pages"].append({"page": int(m.group(1)), "tags": declared})
                shrunk = []
                for tag in re.finditer(r"<a:normAutofit([^>]*)/?>", xml):
                    attrs = tag.group(1)
                    fs = re.search(r'fontScale="(\d+)"', attrs)
                    if (fs and int(fs.group(1)) < 100000) or "lnSpcReduction" in attrs:
                        shrunk.append(tag.group(0)[:80])
                if shrunk:
                    out["pages"].append({"page": int(m.group(1)), "tags": declared,
                                         "applied": shrunk[:3]})
        out["count"] = len(out["pages"])
        out["available"] = True
        out["note"] = ("无实际缩放（fontScale<100%）" if not out["count"] else
                       f"{out['count']} 页存在实际缩放")
    except Exception as e:  # noqa: BLE001
        out["note"] = f"autofit 检查失败: {e}"
    return out


def _pdf_page_text(pdf_path):
    """Per-page text of the PDF via pdftotext (poppler); None when unavailable."""
    if not pdf_path or not os.path.exists(pdf_path) or not shutil.which("pdftotext"):
        return None
    try:
        r = subprocess.run(["pdftotext", "-layout", pdf_path, "-"],
                           capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            return None
        return (r.stdout or "").split("\f")
    except Exception:
        return None


def _pdf_page_count(pdf_path):
    """Page count without PyMuPDF: pypdf -> pdfinfo -> pdftotext form feeds."""
    if not pdf_path or not os.path.exists(pdf_path):
        return None
    try:
        from pypdf import PdfReader
        return len(PdfReader(pdf_path).pages)
    except Exception:
        pass
    if shutil.which("pdfinfo"):
        try:
            r = subprocess.run(["pdfinfo", pdf_path], capture_output=True,
                               text=True, timeout=60)
            m = re.search(r"^Pages:\s+(\d+)", r.stdout or "", re.M)
            if m:
                return int(m.group(1))
        except Exception:
            pass
    try:
        import pymupdf
        doc = pymupdf.open(pdf_path)
        n = doc.page_count
        doc.close()
        return n
    except Exception:
        pass
    pages = _pdf_page_text(pdf_path)
    if pages is not None:
        while pages and not pages[-1].strip():
            pages.pop()
        return len(pages) or None
    return None


def _pdf_images_per_page(pdf_path):
    """Images per PDF page via pdfimages -list (poppler); None when unavailable."""
    if not pdf_path or not os.path.exists(pdf_path) or not shutil.which("pdfimages"):
        return None
    try:
        r = subprocess.run(["pdfimages", "-list", pdf_path], capture_output=True,
                           text=True, timeout=120)
        counts = {}
        for line in (r.stdout or "").splitlines()[2:]:
            cols = line.split()
            if len(cols) > 3 and cols[0].isdigit():
                counts[int(cols[0])] = counts.get(int(cols[0]), 0) + 1
        return counts
    except Exception:
        return None


def _slide_text(slide):
    """All visible text of a slide, chrome (date/footer/slide-number) excluded."""
    from pptx.enum.shapes import PP_PLACEHOLDER_TYPE
    chrome = (PP_PLACEHOLDER_TYPE.DATE, PP_PLACEHOLDER_TYPE.FOOTER,
              PP_PLACEHOLDER_TYPE.SLIDE_NUMBER)
    parts = []
    for shape in slide.shapes:
        try:
            if not shape.has_text_frame:
                continue
            if shape.placeholder_format.type in chrome:
                continue
        except Exception:
            pass
        parts.append(shape.text_frame.text)
    return parts


def export_audit(pptx_path, pdf_path, pngs=None, page_texts=None):
    """Per-page pptx <-> PDF consistency: page count, visible text, images."""
    out = {"available": False, "pages": [], "checks": {}}
    pngs = list(pngs or [])
    try:
        from pptx import Presentation
        from pptx.enum.shapes import MSO_SHAPE_TYPE
        prs = Presentation(pptx_path)
    except Exception as e:  # noqa: BLE001
        out["note"] = f"无法打开成品 pptx: {e}"
        return out
    texts = page_texts if page_texts is not None else _pdf_page_text(pdf_path)
    pdf_pages = _pdf_page_count(pdf_path)
    img_per_page = _pdf_images_per_page(pdf_path)
    n_slides = len(prs.slides)

    out["checks"]["pdf_page_count_matches_slides"] = {
        "ok": pdf_pages == n_slides, "pdf_pages": pdf_pages, "slides": n_slides,
        "status": "unknown" if pdf_pages is None else ("pass" if pdf_pages == n_slides else "fail")}
    out["checks"]["png_preview_count_matches_slides"] = {
        "ok": len(pngs) == n_slides, "png_count": len(pngs), "slides": n_slides,
        "status": "not_applicable" if not pngs else
                  ("pass" if len(pngs) == n_slides else "fail")}

    clipped_pages, invisible_pages = [], []
    for i, slide in enumerate(prs.slides, 1):
        row = {"page": i, "text_visible": None, "clipped_suspect": [],
               "missing_text": [], "images_pptx": 0, "images_pdf": None,
               "image_count_match": None, "status": "pass"}
        pics = 0
        for shape in slide.shapes:
            try:
                if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                    pics += 1
            except Exception:
                pass
        row["images_pptx"] = pics
        if img_per_page is not None:
            got = img_per_page.get(i, 0)
            row["images_pdf"] = got
            row["image_count_match"] = (got >= pics)
            if pics and got < pics:
                row["status"] = "fail"
        if texts is None:
            row["status"] = "unknown"
            out["pages"].append(row)
            continue
        ptxt = _norm(texts[i - 1] if i - 1 < len(texts) else "")
        # tokens come from the RAW page text: _norm() strips "." and "%" so
        # "12.9"/"0.1" would become "129"/"01" and never match a claim token.
        ptoks = set(_tokens(texts[i - 1] if i - 1 < len(texts) else ""))
        for para in _slide_text(slide):
            for line in str(para).split("\n"):
                n = _norm(line)
                toks = set(_tokens(line))
                if len(n) < 6 or not toks:
                    continue
                if n in ptxt:
                    continue
                # pdftotext interleaves columns (body + table on one page), so a
                # contiguous substring test gives false "clipped" hits: compare
                # token coverage instead, which is order-free and still drops
                # when the tail of a text box is really cut off.
                cov = len(toks & ptoks) / len(toks)
                if cov >= 0.9:
                    continue
                if cov >= 0.5:
                    row["clipped_suspect"].append({"text": line[:60],
                                                   "token_coverage": round(cov, 3)})
                else:
                    row["missing_text"].append({"text": line[:60],
                                                "token_coverage": round(cov, 3)})
        if row["clipped_suspect"]:
            clipped_pages.append(i)
            row["status"] = "fail"
        if row["missing_text"]:
            invisible_pages.append(i)
            row["status"] = "fail"
        row["text_visible"] = not row["missing_text"] and not row["clipped_suspect"]
        out["pages"].append(row)

    out["checks"]["text_visible_in_pdf"] = {
        "ok": not invisible_pages and not clipped_pages,
        "pages_missing_text": invisible_pages, "pages_clipped_suspect": clipped_pages,
        "status": "unknown" if texts is None else
                  ("pass" if not invisible_pages and not clipped_pages else "fail")}
    out["checks"]["images_present_in_pdf"] = {
        "ok": all(p["image_count_match"] is not False for p in out["pages"]),
        "status": "unknown" if img_per_page is None else
                  ("pass" if all(p["image_count_match"] is not False for p in out["pages"]) else "fail")}
    out["pdf_pages"] = pdf_pages
    out["png_count"] = len(pngs)
    out["available"] = True
    failed = [p["page"] for p in out["pages"] if p["status"] == "fail"]
    out["verdict"] = "ok" if not failed else "review"
    out["failed_pages"] = failed
    return out


# --------------------------------------------------------------------------
# 3. coverage: page roles from cover to conclusion + the six rubric elements
# --------------------------------------------------------------------------

def coverage_report(pages, artifacts=None):
    """Which page roles the deck covers, plus the six elements the rubric names."""
    pages = list(pages or [])
    roles = [p.get("role") or "content" for p in pages]
    by_role = {}
    for i, r in enumerate(roles, 1):
        by_role.setdefault(r, []).append(i)
    missing = [r for r in REQUIRED_ROLES if r not in by_role]
    out = {
        "pages": len(pages),
        "role_histogram": {r: len(v) for r, v in sorted(by_role.items())},
        "roles_present": {r: v for r, v in sorted(by_role.items())},
        "required_roles": REQUIRED_ROLES,
        "missing_required_roles": missing,
        "optional_roles_present": [r for r in OPTIONAL_ROLES if r in by_role],
        "story_order": [{"page": i, "role": r} for i, r in enumerate(roles, 1)],
        "ok": not missing,
        "note": ("封面→结论的必需页类型齐全" if not missing else
                 f"缺少必需页类型: {missing}（按材料实际情况可能合理，需人工确认）"),
    }
    elements = []
    for name, artifact, check in SIX_ELEMENTS:
        row = {"element": name, "evidence": artifact, "check_id": check}
        if artifacts:
            row["artifact_written"] = bool(artifacts.get(artifact.split(" ")[0]))
        elements.append(row)
    out["six_elements"] = elements
    out["six_elements_note"] = ("六类要素逐项对应可核验产物；check 结果见 checks 表同名字段"
                                if artifacts else "六类要素对应产物清单")
    return out


# --------------------------------------------------------------------------
# 4a. quote-level page evidence: every claim traced to a source locator
# --------------------------------------------------------------------------

_SENT_SPLIT = re.compile(r"[^。！？；\n]*[。！？；]?")


def _sentences(text, limit=4000):
    text = str(text or "")
    out, cur = [], ""
    for chunk in text.splitlines():
        cur += chunk
        if len(cur) > 40 and re.search(r"[。！？；.!?]\s*$", cur.strip()):
            out.append(cur.strip())
            cur = ""
        if len(cur) > 400:
            out.append(cur.strip())
            cur = ""
    if cur.strip():
        out.append(cur.strip())
    return [s for s in out if len(s) > 3][:limit]


def _paper_locators(inventory):
    """[(locator, text)] for every paper section, with PDF page when known."""
    paper = (inventory or {}).get("paper") or {}
    out = []
    for sec in paper.get("sections", []) or []:
        loc = f"论文 §{sec.get('heading', '?')}"
        if sec.get("page"):
            loc += f" p.{sec['page']}"
        out.append((loc, sec.get("text", "")))
    if paper.get("abstract"):
        out.append(("论文 摘要", paper["abstract"]))
    return out


def _deck_locators(inventory):
    deck = (inventory or {}).get("deck") or {}
    out = []
    for s in deck.get("slides", []) or []:
        txt = " ".join([s.get("title", "")] + list(s.get("body") or []) + [s.get("notes", "")])
        out.append((f"起始演示稿 slide {s.get('index')}", txt))
    return out


def _best_quote(claim, locators):
    """Return (match, quote, locator, ratio) for one claim."""
    n_claim = _norm(claim)
    if len(n_claim) < 4:
        return "not_checkable", "", "", None
    toks = _tokens(claim)
    best = ("unmatched", "", "", 0.0)
    for loc, text in locators:
        if not text:
            continue
        if n_claim in _norm(text):
            # exact substring: quote the shortest sentence containing it
            for s in _sentences(text):
                if n_claim in _norm(s):
                    return "verbatim", s[:300], loc, 1.0
            return "verbatim", str(text)[:300], loc, 1.0
        for s in _sentences(text):
            r = _overlap(toks, _tokens(s))
            if r > best[3]:
                best = ("fuzzy", s[:300], loc, round(r, 4))
    if best[3] >= 0.85:
        return best
    if best[3] >= 0.55:
        return ("partial_match", best[1], best[2], best[3])
    return "unmatched", "", "", round(best[3], 4)


def quote_evidence(inventory, pages, pptx_path=None):
    """Per-page claim -> {match, quote, locator}.  Unmatched claims are reported
    as gaps, never filled with invented quotes."""
    pages = list(pages or [])
    deck_loc = _deck_locators(inventory)
    paper_loc = _paper_locators(inventory)
    out = {"available": True, "pages": [], "claims_total": 0,
           "verbatim": 0, "fuzzy": 0, "partial_match": 0, "unmatched": 0,
           "not_checkable": 0}
    for i, page in enumerate(pages, 1):
        src_slide = page.get("source_index")
        primary = [d for d in deck_loc if src_slide and f"slide {src_slide}" in d[0]]
        claims = []
        for body in (page.get("body") or [])[:8]:
            match, quote, loc, ratio = _best_quote(body, primary or paper_loc or deck_loc)
            # secondary trace: starting-deck text re-checked against the paper
            paper_trace = None
            if primary and paper_loc:
                m2, q2, l2, r2 = _best_quote(body, paper_loc)
                if m2 in ("verbatim", "fuzzy", "partial_match"):
                    paper_trace = {"match": m2, "quote": q2, "locator": l2, "ratio": r2}
            claims.append({"text": str(body)[:200], "match": match, "quote": quote,
                           "locator": loc, "ratio": ratio, "paper_trace": paper_trace})
            out[match] = out.get(match, 0) + 1
            out["claims_total"] += 1
        figs = []
        for f in ((page.get("figures") or []))[:6]:
            figs.append({"id": f.get("id"), "caption": f.get("caption")})
        out["pages"].append({
            "page": i, "role": page.get("role"),
            "source": page.get("source"),
            "target_layout": page.get("layout_name"),
            "claims": claims,
            "figures": figs,
        })
    # not_checkable = too short to match (author line, page number, ...): it is
    # neither traced nor a gap, so it stays out of the denominator.
    checkable = max(1, out["claims_total"] - out["not_checkable"])
    traced = out["verbatim"] + out["fuzzy"] + out["partial_match"]
    out["checkable"] = out["claims_total"] - out["not_checkable"]
    out["traced_rate"] = round(traced / checkable, 4)
    out["verbatim_rate"] = round(out["verbatim"] / checkable, 4)
    out["note"] = ("逐条主张对应来源定位与逐字引文；unmatched 表示未找到来源，"
                   "按缺口记录，不补写")
    return out


# --------------------------------------------------------------------------
# 4b. content diff: nothing rewritten, nothing silently dropped
# --------------------------------------------------------------------------

def content_diff(inventory, pages, pptx_path, slide_offset=0):
    """Compare each planned page's source text with the built slide.

    kept           — source bullet present verbatim in the slide body
    moved_to_notes — bullet not on the slide but present in its speaker notes
    rewritten      — bullet only partially present (token overlap, needs review)
    dropped        — bullet neither on the slide nor in notes
    added          — slide text that does not come from the source page
    """
    out = {"available": False, "pages": [], "kept": 0, "moved_to_notes": 0,
           "rewritten": 0, "dropped": 0, "added": 0}
    try:
        from pptx import Presentation
        prs = Presentation(pptx_path)
    except Exception as e:  # noqa: BLE001
        out["note"] = f"无法打开成品 pptx: {e}"
        return out
    for i, page in enumerate(pages, 1):
        idx = i - 1 + int(slide_offset or 0)
        if idx >= len(prs.slides):
            break
        slide = prs.slides[idx]
        body_norm = _norm(" ".join(_slide_text(slide)))
        notes = ""
        try:
            if slide.has_notes_slide:
                notes = slide.notes_slide.notes_text_frame.text
        except Exception:
            notes = ""
        notes_norm = _norm(notes)
        src_items = [b for b in (page.get("body") or []) if str(b).strip()]
        if page.get("title"):
            src_items = [page["title"]] + src_items
        row = {"page": i, "slide": idx + 1, "kept": [], "moved_to_notes": [],
               "rewritten": [], "dropped": [], "added": []}
        used = set()
        for item in src_items:
            n = _norm(item)
            if len(n) < 4:
                continue
            if n in body_norm:
                row["kept"].append(str(item)[:120])
                used.add(n)
            elif n in notes_norm:
                row["moved_to_notes"].append(str(item)[:120])
            else:
                toks = _tokens(item)
                best = 0.0
                for para in _slide_text(slide):
                    best = max(best, _overlap(toks, _tokens(para)))
                if best >= 0.6:
                    row["rewritten"].append({"text": str(item)[:120], "overlap": round(best, 3)})
                else:
                    row["dropped"].append(str(item)[:120])
        for para in _slide_text(slide):
            for line in str(para).split("\n"):
                n = _norm(line)
                if len(n) >= 6 and n not in used and n not in _norm(
                        " ".join(str(b) for b in src_items)):
                    row["added"].append(line[:120])
        for k in ("kept", "moved_to_notes", "rewritten", "dropped", "added"):
            out[k] += len(row[k])
        out["pages"].append(row)
    out["available"] = True
    out["note"] = ("源文本→成品文本逐条对照：kept/moved_to_notes 表示未改写；"
                   "rewritten/dropped 需人工复核；added 为模板自带页或规划新增内容")
    return out


# --------------------------------------------------------------------------
# 5. environment + reproducibility manifest
# --------------------------------------------------------------------------

def _tool_version(args):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=30)
        txt = (r.stdout or "") + (r.stderr or "")
        return (txt.strip().splitlines() or [""])[0][:160]
    except Exception:
        return None


def environment_report(theme_fonts=None):
    """Observed tools/versions/fonts, so a reviewer can reproduce the export.

    Tool/font probes are cached per process: the same interpreter is reused for
    several cases, and re-running ``soffice --version`` per case is pure waste.
    """
    return _environment_cached(tuple(theme_fonts or ()))


def _lru_cache(maxsize=8):
    def deco(fn):
        cache = {}

        def wrapper(key):
            if key not in cache:
                if len(cache) >= maxsize:
                    cache.pop(next(iter(cache)))
                cache[key] = fn(key)
            return cache[key]
        return wrapper
    return deco


@_lru_cache()
def _environment_cached(theme_fonts):
    out = {"python": sys.version.split()[0], "platform": sys.platform,
           "packages": {}, "tools": {}, "fonts": []}
    for mod, attr in (("pptx", "__version__"), ("lxml", "__version__"),
                      ("PIL", "__version__")):
        try:
            m = __import__(mod)
            out["packages"][mod] = getattr(m, attr, "unknown")
        except Exception:
            out["packages"][mod] = None
    for name, cmd in (("soffice", ["soffice", "--version"]),
                      ("libreoffice", ["libreoffice", "--version"]),
                      ("pdftoppm", ["pdftoppm", "-v"]),
                      ("pdftotext", ["pdftotext", "-v"]),
                      ("pdffonts", ["pdffonts", "-v"]),
                      ("pdfimages", ["pdfimages", "-v"]),
                      ("pdfinfo", ["pdfinfo", "-v"])):
        path = shutil.which(name)
        out["tools"][name] = {"path": path,
                              "version": _tool_version(cmd) if path else None}
    out["renderer_available"] = bool(out["tools"]["soffice"]["path"]
                                     or out["tools"]["libreoffice"]["path"])
    if theme_fonts:
        seen = []
        for f in theme_fonts:
            if not f or f in seen:
                continue
            seen.append(f)
            resolved = None
            if shutil.which("fc-match"):
                try:
                    r = subprocess.run(["fc-match", "-f", "%{family}", f],
                                       capture_output=True, text=True, timeout=30)
                    resolved = (r.stdout or "").strip()[:80] or None
                except Exception:
                    resolved = None
            available = bool(resolved) and _norm(f) in _norm(resolved)
            out["fonts"].append({"requested": f, "resolved": resolved,
                                 "available": available})
        out["missing_fonts"] = [f["requested"] for f in out["fonts"]
                                if not f["available"]]
    return out


def manifest(input_files=None, command=None, out_dir=None, extra=None):
    """SHA-256 of every input + output artifact plus the exact rerun command."""
    files = []
    for label, path in (input_files or {}).items():
        if not path or not os.path.exists(path):
            files.append({"role": label, "path": path, "exists": False})
            continue
        files.append({"role": label, "path": path, "exists": True,
                      "bytes": os.path.getsize(path),
                      "sha256": sha256_file(path)})
    out = {"command": command, "inputs": files, "outputs": []}
    if out_dir and os.path.isdir(out_dir):
        for n in sorted(os.listdir(out_dir)):
            p = os.path.join(out_dir, n)
            if os.path.isfile(p):
                out["outputs"].append({"file": n, "bytes": os.path.getsize(p),
                                       "sha256": sha256_file(p)})
    if extra:
        out.update(extra)
    out["note"] = ("输入/输出逐文件 SHA-256：他人可用同一输入与命令复跑并逐字节比对"
                   "（时间戳与 zip 元数据已规范化）")
    return out
