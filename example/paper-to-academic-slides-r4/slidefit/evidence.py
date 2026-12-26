"""Per-page machine-readable fit audit of a built deck (read-only).

Opens the OUTPUT pptx and compares it against the template catalog produced by
template.inspect_template(), the page plan from apply.plan_pages() and the
deviations from apply.build_deck(), emitting a JSON-serializable evidence
report per slide. No file in the project is modified.
"""
import hashlib
import io
import re
import zipfile

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE, PP_PLACEHOLDER_TYPE
from pptx.oxml.ns import qn

from . import utils
from .verify import _has_slidenum_field, _rel

# ~2px at 110dpi, with headroom: per-page max |delta| (inches) below this is
# considered "within tolerance" in geometry_audit.
GEOM_TOL_IN = 0.02

_SLIDE_RE = re.compile(r"ppt/slides/slide\d+\.xml$")
_MASTER_RE = re.compile(r"ppt/slideMasters/slideMaster\d+\.xml$")
_LAYOUT_RE = re.compile(r"ppt/slideLayouts/slideLayout\d+\.xml$")
_A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
_P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"


# ---------------------------------------------------------------- zip helpers

def _package_theme_fp(z):
    """sha256 (first 16 hex) of the first `*theme1.xml` part, or None."""
    names = [n for n in z.namelist() if n.endswith("theme1.xml")]
    if not names:
        return None
    try:
        return hashlib.sha256(z.read(names[0])).hexdigest()[:16]
    except Exception:
        return None


def _any_slidenum_field(z, names):
    """True if any slideMaster/slideLayout part carries native a:fld slidenum."""
    parts = [n for n in names if _MASTER_RE.match(n) or _LAYOUT_RE.match(n)]
    for p in parts:
        try:
            if _has_slidenum_field(z.read(p)):
                return True
        except Exception:
            continue
    return False


def _theme_fp_for_slide(z, names, slide_part):
    """Resolve slide -> layout -> master -> theme and return its fingerprint."""
    m = re.search(r"slide(\d+)\.xml$", slide_part)
    if not m:
        return None
    try:
        rels_path = f"ppt/slides/_rels/slide{m.group(1)}.xml.rels"
        layout, _ = _rel(z, rels_path, "/slideLayout")
        if not layout or layout not in names:
            return None
        lrels = f"ppt/slideLayouts/_rels/{layout.rsplit('/', 1)[-1]}.rels"
        master, _ = _rel(z, lrels, "/slideMaster")
        if not master or master not in names:
            return None
        mrels = f"ppt/slideMasters/_rels/{master.rsplit('/', 1)[-1]}.rels"
        theme, _ = _rel(z, mrels, "/theme")
        if not theme or theme not in names:
            return None
        return hashlib.sha256(z.read(theme)).hexdigest()[:16]
    except Exception:
        return None


# ------------------------------------------------------------- slide helpers

def _textbox_shapes(slide):
    """Count text shapes that are NOT placeholders (e.g. add_textbox output)."""
    n = 0
    for shape in slide.shapes:
        try:
            if shape.has_text_frame and shape.placeholder_format.type is None:
                n += 1
        except Exception:
            continue
    return n


def _run_override(run):
    """True if the run explicitly declares a latin or ea typeface."""
    try:
        if run.font.name:
            return True
        rPr = run._r.find(qn("a:rPr"))
        if rPr is not None and (rPr.find(qn("a:latin")) is not None
                                or rPr.find(qn("a:ea")) is not None):
            return True
    except Exception:
        pass
    return False


def _any_override(slide):
    """True if any text run on the slide explicitly sets latin/a:ea typeface."""
    for shape in slide.shapes:
        try:
            if not shape.has_text_frame or shape.text_frame is None:
                continue
            for para in shape.text_frame.paragraphs:
                for run in para.runs:
                    if _run_override(run):
                        return True
        except Exception:
            continue
    return False


def _effective_level(slide):
    """master_theme_inherited | layout_placeholder | textbox_fallback | standalone."""
    has_layout = slide.slide_layout is not None
    if not has_layout:
        return "standalone"
    if _textbox_shapes(slide) == 0:
        return "layout_placeholder" if _any_override(slide) else "master_theme_inherited"
    return "textbox_fallback"


def _slide_title(slide):
    try:
        return slide.shapes.title
    except Exception:
        return None


def _slide_body(slide):
    """First slide placeholder with type BODY/OBJECT or idx == 1."""
    for shape in slide.shapes:
        try:
            pf = shape.placeholder_format
        except Exception:
            continue
        if pf.type in (PP_PLACEHOLDER_TYPE.BODY, PP_PLACEHOLDER_TYPE.OBJECT) or pf.idx == 1:
            return shape
    return None


def _ph_type_raw(shape):
    try:
        ph = shape._element.find(qn("p:nvSpPr") + "/" + qn("p:nvPr") + "/" + qn("p:ph"))
        return ph.get("type") if ph is not None else None
    except Exception:
        return None


def _first_text_run(shape):
    """First run with non-empty text in a shape, else None."""
    if shape is None:
        return None
    try:
        tf = shape.text_frame
    except Exception:
        return None
    if tf is None:
        return None
    for para in tf.paragraphs:
        for run in para.runs:
            if run.text.strip():
                return run
    return None


def _ea_typeface(run):
    """Effective EA typeface: rPr/a:ea@typeface, else latin font name, else ''."""
    try:
        rPr = run._r.find(qn("a:rPr"))
        if rPr is not None:
            ea = rPr.find(qn("a:ea"))
            if ea is not None and ea.get("typeface"):
                return ea.get("typeface")
    except Exception:
        pass
    try:
        return run.font.name or ""
    except Exception:
        return ""


def _font_entry(token, expected, applied, note=None):
    e = expected or ""
    if e == "":
        entry = {"token": token, "expected": e, "applied": applied, "match": True,
                 "note": "template 未声明，按回退栈处理"}
    else:
        entry = {"token": token, "expected": e, "applied": applied, "match": applied == e}
        if applied != e and note:
            entry["note"] = note
    return entry


# -------------------------------------------------------- catalog pair helpers

def _is_title_layout_ph(p):
    raw = (p.get("type_raw") or "").lower()
    return "title" in raw or "TITLE" in (p.get("type") or "")


def _is_body_layout_ph(p):
    return (p.get("idx") == 1 or (p.get("type") or "") in ("BODY", "OBJECT", "CONTENT")
            or (p.get("type_raw") or "") in ("body", "obj"))


def _find_layout_ph(layout_cat, kind):
    if not layout_cat:
        return None
    pred = _is_title_layout_ph if kind == "title" else _is_body_layout_ph
    for p in layout_cat.get("placeholders", []) or []:
        if pred(p):
            return p
    return None


def _catalog_geom(p):
    if p is None or any(p.get(k) is None for k in ("x", "y", "w", "h")):
        return None
    return {"left": int(p["x"]), "top": int(p["y"]),
            "width": int(p["w"]), "height": int(p["h"])}


def _geom_dict(shape, fallback_ph=None):
    """Shape (left, top, width, height) in EMU; missing dims inherit the layout."""
    fb = {"left": None, "top": None, "width": None, "height": None}
    if fallback_ph:
        fb = {"left": fallback_ph.get("x"), "top": fallback_ph.get("y"),
              "width": fallback_ph.get("w"), "height": fallback_ph.get("h")}
    out = {}
    for key in ("left", "top", "width", "height"):
        try:
            val = getattr(shape, key)
        except Exception:
            val = None
        if val is None:
            val = fb[key]
        if val is None:
            return None
        out[key] = int(val)
    return out


# ----------------------------------------------------- format_fit / geometry

def _geometry_fit_entries(title_shape, body_shape, layout_cat, narrowed):
    """placeholder_geometry tokens: slide placeholder rect vs catalog layout."""
    entries = []
    if layout_cat is None:
        return entries
    for kind, shape in (("title", title_shape), ("body", body_shape)):
        if shape is None:
            continue
        lph = _find_layout_ph(layout_cat, kind)
        if lph is None:
            continue
        expected = _catalog_geom(lph)
        if expected is None:
            continue
        applied = _geom_dict(shape, lph)
        if applied is None:
            continue
        match = all(applied[k] == expected[k] for k in ("left", "top", "width", "height"))
        if match:
            note = f"{kind} 占位符几何与版式完全一致"
        elif kind == "body" and narrowed:
            note = "body 收窄以放置图表（有意为之）"
        else:
            note = f"{kind} 占位符几何与版式不一致"
        entries.append({"token": f"placeholder_geometry_{kind}", "expected": expected,
                        "applied": applied, "match": match, "note": note})
    return entries


def _image_fit_entries(slide):
    """image_aspect_preserved tokens: displayed vs source pixel aspect ratio."""
    entries = []
    for shape in slide.shapes:
        try:
            if shape.shape_type != MSO_SHAPE_TYPE.PICTURE:
                continue
            blob = shape.image.blob if shape.image is not None else None
        except Exception:
            continue
        if not blob:
            continue
        try:
            from PIL import Image
            with Image.open(io.BytesIO(blob)) as im:
                pw, ph = im.size
        except Exception:
            continue
        try:
            w, h = shape.width, shape.height
        except Exception:
            continue
        if not pw or not ph or not w or not h:
            continue
        src, disp = pw / ph, w / h
        dev = abs(disp - src) / src if src else 1.0
        entries.append({
            "token": "image_aspect_preserved",
            "expected": round(src, 6),
            "applied": round(disp, 6),
            "match": dev <= 0.02,
            "note": f"显示/源宽高比偏差 {dev * 100:.2f}%",
        })
    return entries


def _geometry_audit_report(title_shape, body_shape, layout_cat, narrowed):
    details = []
    intentional = []
    max_delta = 0.0
    compared = 0
    if layout_cat is not None:
        for kind, shape in (("title", title_shape), ("body", body_shape)):
            if shape is None:
                continue
            lph = _find_layout_ph(layout_cat, kind)
            if lph is None:
                continue
            expected = _catalog_geom(lph)
            if expected is None:
                continue
            applied = _geom_dict(shape, lph)
            if applied is None:
                continue
            compared += 1
            dims = {"left": "Δx", "top": "Δy", "width": "Δw", "height": "Δh"}
            deltas = {d: (applied[k] - expected[k]) / 914400.0
                      for k, d in dims.items()}
            is_intentional = kind == "body" and narrowed
            if is_intentional:
                intentional.append("body 占位符几何（图文同页收窄，有意为之）")
            else:
                for v in deltas.values():
                    max_delta = max(max_delta, abs(v))
            parts = [f"{d}={v:+.3f}in" for d, v in deltas.items() if abs(v) > 1e-9]
            if parts:
                line = f"{kind} " + " ".join(parts)
                if is_intentional:
                    line += "（有意调整，不计入容差）"
            else:
                line = f"{kind} 与版式几何一致"
            details.append(line)
    if compared == 0:
        details.append("无标题/正文占位符可比对（文本框回退或独立页）")
    return {"max_delta_in": round(max_delta, 6),
            "within_tolerance": max_delta <= GEOM_TOL_IN,
            "intentional_adjustments": intentional,
            "details": details}


# ------------------------------------------------------------ per-page row

def _page_evidence(idx, slide, pages, dev_by_page, major, minor, cat_fp,
                   cat_layouts, slide_parts, theme_fps, deck_fp, slide_offset=0):
    page_no = idx - slide_offset
    page = pages[page_no - 1] if 0 < page_no <= len(pages) else {}
    dev = dev_by_page.get(page_no) or {}

    layout_obj = slide.slide_layout
    layout_name = layout_obj.name if layout_obj is not None else ""
    master_name = ""
    try:
        sm = layout_obj.slide_master if layout_obj is not None else None
        master_name = sm.name if sm is not None else ""
    except Exception:
        pass

    slide_part = slide_parts[idx - 1] if idx - 1 < len(slide_parts) \
        else f"ppt/slides/slide{idx}.xml"
    fp = theme_fps.get(slide_part)
    expected_fp = cat_fp if cat_fp is not None else deck_fp
    theme_ok = bool(fp) and (expected_fp is None or fp == expected_fp)

    # catalog layout: match by the actually bound layout name first, then plan
    layout_cat = None
    for cand in (layout_name, page.get("layout_name")):
        if not cand:
            continue
        hit = next((l for l in cat_layouts if l.get("name") == cand), None)
        if hit is not None:
            layout_cat = hit
            break

    narrowed = bool(page.get("images") or page.get("tables")) or any(
        "收窄" in str(x) for x in dev.get("position_adjustments", []))

    title_shape = _slide_title(slide)
    body_shape = _slide_body(slide)

    format_fit = []
    title_run = _first_text_run(title_shape)
    if title_run is not None:  # skip title tokens when the title has no text
        format_fit.append(_font_entry("title_latin_font", major.get("latin"),
                                      title_run.font.name or ""))
        format_fit.append(_font_entry("title_ea_font", major.get("ea"),
                                      _ea_typeface(title_run)))
    body_run = _first_text_run(body_shape)
    if body_run is not None:
        format_fit.append(_font_entry("body_latin_font", minor.get("latin"),
                                      body_run.font.name or ""))
        format_fit.append(_font_entry("body_ea_font", minor.get("ea"),
                                      _ea_typeface(body_run)))
        if _ph_type_raw(body_shape) == "subTitle":
            format_fit[-2]["note"] = "正文配对形状实为 SUBTITLE，字体取自 majorFont"
    format_fit.extend(_geometry_fit_entries(title_shape, body_shape, layout_cat, narrowed))
    format_fit.extend(_image_fit_entries(slide))

    geometry_audit = _geometry_audit_report(title_shape, body_shape, layout_cat, narrowed)

    # B1/B2: 页内复杂对象计数（成品侧事实，与 plan 的 complex_objects 对照）
    objects = {"charts": 0, "groups": 0, "connectors": 0, "ole": 0,
               "pictures": 0, "tables": 0}
    try:
        from lxml import etree
        P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
        C_NS = "http://schemas.openxmlformats.org/drawingml/2006/chart"
        A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
        for el in slide.shapes._spTree.iter():
            q = etree.QName(el)
            if q.namespace == P_NS and q.localname == "cxnSp":
                objects["connectors"] += 1
            elif q.namespace == P_NS and q.localname == "grpSp":
                objects["groups"] += 1
            elif q.namespace == P_NS and q.localname == "pic":
                objects["pictures"] += 1
            elif q.namespace == C_NS and q.localname == "chart":
                objects["charts"] += 1
            elif q.localname == "oleObj":
                objects["ole"] += 1
            elif q.namespace == A_NS and q.localname == "tbl":
                objects["tables"] += 1
        objects["count"] = sum(objects.values())
    except Exception:
        objects = {"note": "计数失败"}
    if page.get("stencil"):
        objects["stencil_sample"] = page.get("stencil", {}).get("sample")

    return {
        "page": page_no,
        "slide": idx,
        "role": page.get("role") or "content",
        "target_layout": layout_name or "?unknown?",
        "inheritance_chain": {
            "slide": slide_part,
            "layout": layout_name,
            "master": master_name,
            "theme_fingerprint_ok": theme_ok,
        },
        "effective_level": _effective_level(slide),
        "format_fit": format_fit,
        "geometry_audit": geometry_audit,
        "objects": objects,
    }


# ------------------------------------------------------------- public API

def collect_evidence(pptx_path, template_catalog, pages, deviations):
    """Return machine-readable per-page fit audit for a built deck."""
    catalog = template_catalog or {}
    cat_theme = (catalog.get("theme") or {})
    cat_fp = cat_theme.get("fingerprint")
    cat_fonts = cat_theme.get("fonts") or {}
    major = cat_fonts.get("majorFont") or {}
    minor = cat_fonts.get("minorFont") or {}
    cat_size = catalog.get("page_size") or {}
    cat_w, cat_h = cat_size.get("width_emu"), cat_size.get("height_emu")
    cat_layouts = catalog.get("layouts") or []
    pages = pages or []
    deviations = deviations or []
    dev_by_page = {d.get("page"): d for d in deviations if isinstance(d, dict)}

    evidence = {
        "deck_level": {
            "pages": 0,
            "page_size_match": False,
            "theme_fingerprint": None,
            "theme_fingerprint_match": False,
            "slide_number_field": False,
            "placeholder_pages": 0,
            "textbox_fallback_pages": 0,
            "standalone_pages": 0,
        },
        "per_page": [],
    }
    try:
        prs = Presentation(pptx_path)
    except Exception as e:
        evidence["deck_level"]["page_size_match"] = None
        evidence["per_page"].append({"page": 0, "error": f"无法打开输出包: {e}"})
        return evidence

    with zipfile.ZipFile(pptx_path) as z:
        names = set(z.namelist())
        slide_parts = sorted(n for n in names if _SLIDE_RE.match(n))
        deck_fp = _package_theme_fp(z)
        slide_number_field = _any_slidenum_field(z, names)
        theme_fps = {sp: _theme_fp_for_slide(z, names, sp) for sp in slide_parts}

    deck = evidence["deck_level"]
    # The template's own slides are kept ahead of the planned pages, so deck
    # slide N maps to planned page N - offset (0 when the template has no slides).
    slide_offset = max(0, len(prs.slides) - len(pages))
    size_ok = bool(
        cat_w is not None and cat_h is not None
        and int(prs.slide_width) == int(cat_w)
        and int(prs.slide_height) == int(cat_h)
    )
    levels = []
    for idx, slide in enumerate(prs.slides, 1):
        try:
            row = _page_evidence(idx, slide, pages, dev_by_page, major, minor,
                                 cat_fp, cat_layouts, slide_parts, theme_fps, deck_fp)
            levels.append(row["effective_level"])
        except Exception as e:
            row = {"page": idx, "error": str(e)}
        evidence["per_page"].append(row)

    deck["pages"] = len(evidence["per_page"])
    deck["page_size_match"] = size_ok
    deck["theme_fingerprint"] = deck_fp
    deck["theme_fingerprint_match"] = (deck_fp == cat_fp)
    deck["slide_number_field"] = slide_number_field
    deck["placeholder_pages"] = (levels.count("layout_placeholder")
                                 + levels.count("master_theme_inherited"))
    deck["textbox_fallback_pages"] = levels.count("textbox_fallback")
    deck["standalone_pages"] = levels.count("standalone")
    return evidence


def fit_match_rate(evidence):
    """Return deck-level and per-page match fractions of format_fit checks."""
    total = matched = 0
    per_page = []
    for row in (evidence or {}).get("per_page", []):
        if not isinstance(row, dict):
            continue
        n = row.get("page")
        if row.get("error") is not None:
            per_page.append({"page": n, "matched": 0, "total": 0, "rate": 1.0,
                             "note": f"页面错误（{row['error']}），无检查按 1.0 计"})
            continue
        fits = row.get("format_fit") or []
        m = sum(1 for f in fits if isinstance(f, dict) and f.get("match"))
        t = len(fits)
        matched += m
        total += t
        per_page.append({
            "page": n, "matched": m, "total": t,
            "rate": round(m / t, 4) if t else 1.0,
            "note": "matched/total of format_fit entries"
            if t else "无 format_fit 检查，按 1.0 计",
        })
    note = "matched/total of format_fit entries"
    if total == 0:
        note += "（无任何检查，deck_rate 按 1.0 计）"
    return {"deck_rate": round(matched / total, 4) if total else 1.0,
            "per_page": per_page, "note": note}