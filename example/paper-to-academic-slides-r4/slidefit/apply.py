"""Page planning, layout matching, and slide building with genuine inheritance."""
import copy
import os
from pptx import Presentation
from pptx.enum.shapes import PP_PLACEHOLDER_TYPE
from pptx.util import Emu, Pt
from pptx.dml.color import RGBColor
from pptx.oxml.ns import qn

from . import template as T
from . import utils

ROLE_KEYWORDS = [
    ("cover", ["封面", "cover", "title page", "标题页", "首页"]),
    ("toc", ["目录", "outline", "contents", "agenda", "overview", "总览", "框架"]),
    ("section", ["section", "部分", "章节", "第", "part"]),
    ("background", ["背景", "background", "introduction", "引言", "研究现状", "motivation", "动机"]),
    ("question", ["问题", "question", "research question", "研究问题", "目标", "objective", "gap"]),
    ("methods", ["方法", "method", "实验", "experiment", "approach", "设计", "方案", "模型", "model"]),
    ("results", ["结果", "result", "findings", "数据", "data", "实验", "表现", "performance"]),
    ("comparison", ["对比", "comparison", "比较", "baseline", "对照", "ablation", "消融"]),
    ("discussion", ["讨论", "discussion", "分析", "analysis", "解释", "interpretation", "局限", "limitation"]),
    ("conclusion", ["结论", "conclusion", "总结", "summary", "小结", "takeaway", "贡献", "contribution"]),
    ("acknowledgement", ["致谢", "acknowledg", "thanks", "感谢", "谢", "结束", "ending", "closing"]),
]

# role -> ordered layout-name keyword groups (first match wins)
LAYOUT_KEYWORDS = [
    ("cover", ["title slide", "title", "标题", "封面", "cover", "首", "标题幻灯片"]),
    ("toc", ["table of contents", "contents", "目录", "agenda", "outline", "总览", "框架"]),
    ("section", ["section header", "section", "节标题", "章节", "标题", "divider", "过渡"]),
    ("comparison", ["two content", "comparison", "two", "对比", "比较", "双栏", "双内容"]),
    ("acknowledgement", ["closing", "end", "结束", "致谢", "thanks", "thank", "谢谢", "封底"]),
    ("content", ["title and content", "content", "内容", "标题和内容", "title", "正文", "单栏"]),
]


def detect_role(title, body):
    text = utils.norm((title or "") + " " + " ".join(body or []))
    low = text.lower()
    scores = {}
    for role, kws in ROLE_KEYWORDS:
        scores[role] = sum(1 for k in kws if k in low)
    best = max(scores, key=scores.get)
    if scores[best] == 0:
        return "content"
    return best


def _match_layout_for_role(role, catalog):
    layouts = catalog["layouts"]
    # try role-specific keywords, then generic content keywords
    groups = [g for r, g in LAYOUT_KEYWORDS if r == role] + [
        g for r, g in LAYOUT_KEYWORDS if r == "content"
    ]
    for group in groups:
        for kw in group:
            for l in layouts:
                if kw in l["name"].lower():
                    return l
    # fallback by placeholder composition
    for l in layouts:
        if T.has_placeholder(l, {"title", "ctrTitle"}):
            return l
    return layouts[0] if layouts else None


def choose_layout(role, catalog):
    l = _match_layout_for_role(role, catalog)
    if l is None:
        return None, "no layouts in template"
    reason = f"role '{role}' → layout[{l['index']}] '{l['name']}'"
    if role == "cover" and not T.has_placeholder(l, {"ctrTitle", "title"}):
        reason += " (警告：封面版式缺少标题占位符)"
    return l, reason


def plan_pages(inventory, catalog, task_instruction=""):
    """Build page specs from content inventory; role + target layout per page."""
    pages = []
    # Prefer the starting deck (concrete slide structure) when present.
    deck = inventory.get("deck")
    paper = inventory.get("paper") or {}
    if deck and deck.get("slides"):
        slides = deck["slides"]
        n = len(slides)
        for idx, s in enumerate(slides, 1):
            role = detect_role(s.get("title"), s.get("body"))
            if idx == 1 and n > 1:
                role = "cover"
            elif idx == n and n > 1:
                text = (s.get("title") or "") + " " + " ".join(s.get("body") or [])
                if any(k in text.lower() for k in ("acknowledg", "致谢", "谢谢", "thank", "结束")):
                    role = "acknowledgement"
                elif role not in ("conclusion", "discussion", "acknowledgement"):
                    role = "conclusion"
            layout, reason = choose_layout(role, catalog)
            pages.append({
                "role": role,
                "source": s.get("source"),
                "source_index": s.get("index"),
                "title": s.get("title"),
                "body": s.get("body", []),
                "images": s.get("images", []),
                "tables": s.get("tables", []),
                "notes": s.get("notes", ""),
                "layout_index": layout["index"] if layout else None,
                "layout_name": layout["name"] if layout else None,
                "master_index": layout["master_index"] if layout else None,
                "match_reason": reason,
            })
        return pages
    # No deck: derive a canonical structure from the paper.
    title = paper.get("title") or "科研汇报"
    pages.append(_mk("cover", "论文标题", title, "", [], [], None, catalog))
    if paper.get("abstract"):
        pages.append(_mk("background", "研究背景与问题", "", paper["abstract"], [], [], "论文摘要", catalog))
    for sec in paper.get("sections", [])[:8]:
        role = detect_role(sec.get("heading", ""), [sec.get("text", "")])
        pages.append(_mk(role, sec.get("heading", "内容"), "", sec.get("text", ""), [], [], f"论文章节: {sec.get('heading','')}", catalog))
    if paper.get("references"):
        pages.append(_mk("acknowledgement", "参考文献", "", "", [], [], "", catalog))
    # attach the paper's figure/table captions to the page that cites them, so
    # the page-level evidence map can name the figure a claim refers to.
    figs_all = (paper.get("figures") or []) + (paper.get("tables") or [])
    for p in pages:
        body_txt = utils.norm(" ".join(p.get("body") or [])).lower().replace(" ", "")
        p["figures"] = [{"id": f.get("id"), "caption": f.get("caption", "")}
                        for f in figs_all
                        if str(f.get("id", "")).lower().replace(" ", "") in body_txt]
    return pages


def _mk(role, title, body, text, images, tables, notes, catalog):
    layout, reason = choose_layout(role, catalog)
    body_list = [text] if text else ([body] if body else [])
    return {
        "role": role,
        "source": notes or "论文",
        "source_index": None,
        "title": title,
        "body": body_list,
        "images": images,
        "tables": tables,
        "notes": notes,
        "layout_index": layout["index"] if layout else None,
        "layout_name": layout["name"] if layout else None,
        "master_index": layout["master_index"] if layout else None,
        "match_reason": reason,
    }


def set_run_font(run, latin, ea, size=None, bold=None, color=None, cs=None):
    f = run.font
    f.name = latin
    rPr = run._r.get_or_add_rPr()
    for tag, face in (("a:ea", ea), ("a:cs", cs)):
        if not face:
            continue
        el = rPr.find(qn(tag))
        if el is None:
            el = rPr.makeelement(qn(tag), {})
            latin_el = rPr.find(qn("a:latin"))
            if latin_el is not None:
                latin_el.addnext(el)
            else:
                rPr.append(el)
        el.set("typeface", face)
    if size is not None:
        f.size = Pt(size)
    if bold is not None:
        f.bold = bold
    if color is not None:
        f.color.rgb = RGBColor.from_string(color.lstrip("#"))


def _fill_text_frame(tf, text, latin, ea, base_size, min_size, max_lines_note, bold=False, cs=None):
    """Fill a text frame, shrinking font when estimated to overflow. Returns note."""
    tf.clear()
    tf.text = text
    size = base_size
    note = ""
    # conservative chars-per-line for a ~9in frame at the current size (CJK units)
    cpl = max(6, int(648 / base_size))
    lines = utils.estimate_lines(text, cpl)
    if lines > max_lines_note:
        size = max(min_size, base_size - 2 * (lines - max_lines_note))
        note = f"文本约 {lines} 行，字号 {base_size}pt → {size}pt"
    for p in tf.paragraphs:
        for run in p.runs:
            set_run_font(run, latin, ea, size=size, bold=bold, cs=cs)
    return note


def _capacity_lines(height_emu, size_pt):
    """Conservative max lines fitting in a text frame of given height at size_pt."""
    line_h = size_pt * 1.35 * utils.EMU_PER_PT
    return max(2, int(height_emu / line_h))


def _split_overflow(body_items, width_emu, height_emu, min_size):
    """Move trailing bullets to notes until the rest fits at floor size."""
    cpl = max(6, int(width_emu / (min_size * utils.EMU_PER_PT)))
    fits, moved = list(body_items), []
    joined = "\n".join(fits)
    while len(fits) > 1 and utils.estimate_lines(joined, cpl) > _capacity_lines(height_emu, min_size):
        moved.insert(0, fits.pop())
        joined = "\n".join(fits)
    return fits, moved


def _restore_footer_placeholders(slide, layout, master):
    """Clone date/footer/slide-number placeholders back onto a slide.

    python-pptx's ``slides.add_slide(layout)`` drops dt/ftr/sldNum placeholders,
    so template footers and native page numbers would otherwise be lost. We
    re-clone them from the layout (correct position + idx) and, for date/footer,
    take the text from the master so the template's real footer wins over any
    stale cached text in the layout. The slide-number field is kept intact.
    """
    wanted = (PP_PLACEHOLDER_TYPE.DATE, PP_PLACEHOLDER_TYPE.FOOTER,
              PP_PLACEHOLDER_TYPE.SLIDE_NUMBER)
    master_tx = {}
    for ph in master.placeholders:
        t = ph.placeholder_format.type
        if t in wanted:
            try:
                master_tx[t] = ph._element.find(qn("p:txBody"))
            except Exception:
                master_tx[t] = None
    spTree = slide._element.spTree
    cNvPrs = spTree.findall(qn("p:sp") + "/" + qn("p:nvSpPr") + "/" + qn("p:cNvPr"))
    next_id = max([int(e.get("id")) for e in cNvPrs] + [0], default=0) + 1
    for ph in layout.placeholders:
        t = ph.placeholder_format.type
        if t not in wanted:
            continue
        new_sp = copy.deepcopy(ph._element)
        cNvPr = new_sp.find(qn("p:nvSpPr") + "/" + qn("p:cNvPr"))
        if cNvPr is not None:
            cNvPr.set("id", str(next_id))
            cNvPr.set("name", f"{cNvPr.get('name') or 'Placeholder'} {next_id}")
            next_id += 1
        # date/footer: use the master's text (the layout copy may carry a stale
        # cached value); slide number keeps its native a:fld field from the layout.
        if t in (PP_PLACEHOLDER_TYPE.DATE, PP_PLACEHOLDER_TYPE.FOOTER):
            src = master_tx.get(t)
            dst = new_sp.find(qn("p:txBody"))
            if src is not None and dst is not None:
                dst.getparent().replace(dst, copy.deepcopy(src))
        spTree.append(new_sp)


def _content_rect(layout_ph, slide_w, slide_h):
    """Return (x, y, w, h) EMU for a content area: placeholder rect or safe fallback."""
    if layout_ph is not None:
        return layout_ph["x"], layout_ph["y"], layout_ph["w"], layout_ph["h"]
    margin = utils.in_to_emu(0.6)
    return margin, utils.in_to_emu(1.4), slide_w - 2 * margin, slide_h - utils.in_to_emu(1.4) - margin


def build_deck(template_path, catalog, pages, out_pptx, work_dir=""):
    """Build a deck on the template's real layouts; return (pptx, deviations)."""
    prs = Presentation(template_path)
    page_size = catalog["page_size"]
    slide_w, slide_h = page_size["width_emu"], page_size["height_emu"]
    theme = catalog.get("theme", {}).get("fonts", {})
    major = theme.get("majorFont", {}) or {}
    minor = theme.get("minorFont", {}) or {}
    latin = major.get("latin") or utils.FONT_LATIN
    ea = major.get("ea") or utils.FONT_EA
    cs = major.get("cs") or latin
    body_latin = minor.get("latin") or latin
    body_ea = minor.get("ea") or ea
    body_cs = minor.get("cs") or body_latin
    masters = prs.slide_masters
    deviations = []
    # The template's own slides stay in the deck (v4 fidelity), so planned page
    # N is deck slide N + offset.  Recording both numbers keeps the per-page
    # deviation record usable for an independent page-by-page re-check.
    slide_offset = len(prs.slides)

    for i, page in enumerate(pages, 1):
        dev = {
            "page": i,
            "slide": slide_offset + i,
            "role": page["role"],
            "source": page.get("source"),
            "target_layout": page.get("layout_name"),
            "target_layout_index": page.get("layout_index"),
            "placeholder_map": [],
            "font_changes": [],
            "position_adjustments": [],
            "content_changes": [],
            "moved_to_notes": [],
            "degradations": [],
            "unresolved": [],
            "review": [],
        }
        layout_obj = None
        if page.get("master_index") is not None and page.get("layout_index") is not None \
           and page["master_index"] < len(masters) \
           and page["layout_index"] < len(masters[page["master_index"]].slide_layouts):
            layout_obj = masters[page["master_index"]].slide_layouts[page["layout_index"]]
        if layout_obj is None:
            layout_obj = masters[0].slide_layouts[0]
            dev["degradations"].append("未找到匹配版式，回退到第一个版式")
        slide = prs.slides.add_slide(layout_obj)
        master_obj = masters[page.get("master_index", 0)] if page.get("master_index") is not None else masters[0]
        _restore_footer_placeholders(slide, layout_obj, master_obj)
        # batch-consistency evidence: which chrome placeholders this page carries
        chrome = []
        for ph in slide.placeholders:
            try:
                t = ph.placeholder_format.type
            except Exception:
                continue
            if t in (PP_PLACEHOLDER_TYPE.DATE, PP_PLACEHOLDER_TYPE.FOOTER,
                     PP_PLACEHOLDER_TYPE.SLIDE_NUMBER):
                chrome.append(str(t).split(".")[0].lower())
        dev["chrome_placeholders"] = sorted(set(chrome))

        # title
        if page.get("title"):
            try:
                t = slide.shapes.title
                if t is not None:
                    note = _fill_text_frame(t.text_frame, page["title"], latin, ea, 32, 20, 3, bold=True, cs=cs)
                    dev["placeholder_map"].append(f"title → {t.name}")
                    if note:
                        dev["font_changes"].append(f"标题: {note}")
                else:
                    # No title placeholder on this layout (common on hand-made
                    # templates): keep the title as a text box instead of
                    # dropping it, and record the fallback.
                    margin = utils.in_to_emu(0.6)
                    tb = slide.shapes.add_textbox(
                        margin, utils.in_to_emu(0.35),
                        slide_w - 2 * margin, utils.in_to_emu(0.95))
                    note = _fill_text_frame(tb.text_frame, page["title"], latin,
                                            ea, 32, 20, 3, bold=True, cs=cs)
                    dev["placeholder_map"].append("title → 新增文本框（版式无标题占位符）")
                    dev["degradations"].append("版式无标题占位符，标题改为文本框")
                    if note:
                        dev["font_changes"].append(f"标题: {note}")
            except Exception as e:
                dev["degradations"].append(f"标题写入失败: {e}")

        # body -> body placeholder (real layout placeholder, not a fresh textbox)
        body_ph = next(
            (p for p in layout_obj.placeholders
             if p.placeholder_format.type in (PP_PLACEHOLDER_TYPE.BODY, PP_PLACEHOLDER_TYPE.OBJECT)),
            None,
        )
        images = [im for im in page.get("images", [])
                  if im.get("path") and os.path.exists(im["path"])]
        tables = [t for t in page.get("tables", []) if t.get("data")]
        body_items = [b for b in page.get("body", []) if b]

        # subtitle placeholder (cover/subtitle), used before the generic body
        subtitle_ph = next(
            (p for p in layout_obj.placeholders
             if p.placeholder_format.type == PP_PLACEHOLDER_TYPE.SUBTITLE),
            None,
        )
        if subtitle_ph is not None and body_items and page["role"] in ("cover", "section"):
            try:
                ph = slide.placeholders[subtitle_ph.placeholder_format.idx]
                _fill_text_frame(ph.text_frame, body_items[0], latin, ea, 20, 16, 3, cs=cs)
                dev["placeholder_map"].append(f"subtitle → idx {subtitle_ph.placeholder_format.idx}")
                body_items = body_items[1:]
            except Exception as e:
                dev["degradations"].append(f"副标题写入失败: {e}")

        has_body = bool(body_items)
        has_media = bool(images or tables)

        # content rect from the real body placeholder geometry when available
        if body_ph is not None:
            cx, cy, cw, ch = body_ph.left, body_ph.top, body_ph.width, body_ph.height
        else:
            cx, cy, cw, ch = _content_rect(None, slide_w, slide_h)
        body_rect = (cx, cy, cw, ch)
        media_rect = (cx, cy, cw, ch)
        if has_body and has_media:
            split = 0.58
            gap = utils.in_to_emu(0.3)
            body_rect = (cx, cy, int(cw * split), ch)
            media_rect = (cx + int(cw * split) + gap, cy, cw - int(cw * split) - gap, ch)
        # figures and a table on the same page must not share one rectangle:
        # stack them (figures above, table below) inside the media region.
        fig_rect, tbl_rect = media_rect, media_rect
        if images and tables:
            mx0, my0, mw0, mh0 = media_rect
            g = utils.in_to_emu(0.15)
            fig_h = int(mh0 * 0.55)
            fig_rect = (mx0, my0, mw0, max(fig_h - g // 2, utils.in_to_emu(0.6)))
            tbl_rect = (mx0, my0 + fig_h + g // 2, mw0,
                        max(mh0 - fig_h - g, utils.in_to_emu(0.5)))
            dev["position_adjustments"].append("图表与表格同页：图上表下分区，避免重叠")

        moved_to_notes = []
        if has_body:
            if body_ph is not None:
                try:
                    ph = slide.placeholders[body_ph.placeholder_format.idx]
                    if has_media:
                        ph.left, ph.top, ph.width, ph.height = body_rect
                        dev["position_adjustments"].append("正文占位符收窄为左 58%，右侧留给图表")
                    body_items, moved_to_notes = _split_overflow(body_items, ph.width, ph.height, 12)
                    joined = "\n".join(body_items)
                    note = _fill_text_frame(ph.text_frame, joined, body_latin, body_ea, 18, 12, 8, cs=body_cs)
                    dev["placeholder_map"].append(f"body → idx {body_ph.placeholder_format.idx}")
                    if note:
                        dev["font_changes"].append(f"正文: {note}")
                    if moved_to_notes:
                        dev["font_changes"].append(f"正文溢出，{len(moved_to_notes)} 条要点移入备注")
                except Exception as e:
                    dev["degradations"].append(f"正文写入失败: {e}")
            else:
                x, y, w, h = body_rect
                # a fallback text box must not land on top of the title
                # placeholder (common on hand-made cover layouts).
                try:
                    # below the lowest of title/subtitle placeholders, so the
                    # fallback box never covers a filled subtitle line
                    bottom = 0
                    for ph in slide.placeholders:
                        try:
                            if ph.placeholder_format.type in (
                                    PP_PLACEHOLDER_TYPE.TITLE,
                                    PP_PLACEHOLDER_TYPE.CENTER_TITLE,
                                    PP_PLACEHOLDER_TYPE.SUBTITLE):
                                bottom = max(bottom, int(ph.top + ph.height))
                        except Exception:
                            continue
                    if bottom:
                        y = max(int(y), bottom + utils.in_to_emu(0.15))
                        h = max(int(slide_h - y - utils.in_to_emu(0.7)),
                                utils.in_to_emu(0.7))
                        dev["position_adjustments"].append(
                            "文本框回退：置于标题/副标题占位符下方")
                except Exception:
                    pass
                tb = slide.shapes.add_textbox(x, y, w, h)
                body_items, moved_to_notes = _split_overflow(body_items, w, h, 12)
                joined = "\n".join(body_items)
                _fill_text_frame(tb.text_frame, joined, body_latin, body_ea, 18, 12, 8, cs=body_cs)
                dev["degradations"].append("版式无正文占位符，改为文本框（模板继承仅限母版/版式背景）")
                dev["placeholder_map"].append("body → 新增文本框")
                if moved_to_notes:
                    dev["font_changes"].append(f"正文溢出，{len(moved_to_notes)} 条要点移入备注")

        # images -> media region (single fit; multiple side-by-side grid)
        if images:
            mx, my, mw, mh = fig_rect
            n = len(images)
            cell_w = mw // n
            for k, img in enumerate(images):
                try:
                    from PIL import Image
                    with Image.open(img["path"]) as im:
                        pw, ph = im.size
                    nw, nh = utils.fit_in_container(pw, ph, cell_w, mh)
                    x = mx + k * cell_w + (cell_w - int(nw)) // 2
                    y = my + (mh - int(nh)) // 2
                    slide.shapes.add_picture(img["path"], x, y, int(nw), int(nh))
                    dev["placeholder_map"].append(
                        f"image {os.path.basename(img['path'])} → 等比缩放（区域 {k+1}/{n}）"
                    )
                except Exception as e:
                    dev["degradations"].append(f"图片插入失败 {img.get('path')}: {e}")

        # tables -> media region (or content region when no body)
        for t in tables:
            data = t["data"]
            x, y, w, h = tbl_rect
            try:
                rows, cols = len(data), len(data[0])
                gfx = slide.shapes.add_table(rows, cols, x, y, w, h)
                for r, row in enumerate(data):
                    for c, val in enumerate(row):
                        gfx.table.cell(r, c).text = str(val)
                dev["placeholder_map"].append(f"table {rows}x{cols} → 原生表格")
            except Exception as e:
                dev["degradations"].append(f"表格插入失败: {e}")

        # notes (original speaker notes + any overflowed bullets moved here)
        notes_text = page.get("notes", "")
        if moved_to_notes:
            extra = "\n".join(f"- {m}" for m in moved_to_notes)
            notes_text = f"{notes_text}\n\n[溢出移入]\n{extra}".strip() if notes_text else f"[溢出移入]\n{extra}"
        if moved_to_notes:
            dev["moved_to_notes"] = [str(m)[:160] for m in moved_to_notes]
        if notes_text:
            try:
                slide.notes_slide.notes_text_frame.text = notes_text
                if moved_to_notes:
                    dev["placeholder_map"].append("notes → 原生备注（含溢出移入要点）")
            except Exception:
                dev["degradations"].append("备注写入失败（可能是版式或包限制）")

        if not page.get("title") and not page.get("body"):
            dev["review"].append("本页内容为空，建议人工核对是否遗漏来源内容")
        deviations.append(dev)

    os.makedirs(os.path.dirname(os.path.abspath(out_pptx)), exist_ok=True)
    prs.save(out_pptx)
    try:
        utils.canonicalize_pptx(out_pptx)
    except Exception as e:
        # canonicalization is best-effort; the saved deck is still valid
        pass
    return out_pptx, deviations
