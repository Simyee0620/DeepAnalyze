"""无模板基线稿构建 + 五维"使用增益"量化审计。

build_baseline  模拟没加载 Skill 的基础 Agent 会做的最直接的事：用 python-pptx
的默认模板同内容重建一份"基线稿"，与模板套用稿（apply.build_deck）构成对照。
build_baseline 面向上层 run.py 集成：基线稿是审计用的对照物，不计入正式交付。

compute_gain    把"模板套用 vs 无模板基线"的差距量化成五维指标：
  fit_match_rate / changed_pages / manual_fix_pages / number_gate /
  render_completeness，并给出 overall_gain_note。

防御约定（两个函数通用）：
  * pages / evidence / deviations / consistency_report / render_info 缺失或
    结构不符时，对应维度置 None 并追加一条 note，绝不抛异常；
  * build_baseline 签名固定返回 out_path：任何异常都记录后尽量保存已建部分
    并返回 out_path；逐页失败会追加到该页备注（[baseline 降级 ...] 标注），
    不影响幻灯片画面，也不阻断后续页面。
"""
import copy
import os
import re

from pptx import Presentation

from . import utils

_NUM = re.compile(r"\d+(?:\.\d+)?")

# python-pptx 默认模板是 10in × 7.5in（4:3），作为 page_size 缺失时的兜底
_EMU_DEFAULT_W = utils.in_to_emu(10)
_EMU_DEFAULT_H = utils.in_to_emu(7.5)


# ---------------------------------------------------------------------------
# build_baseline
# ---------------------------------------------------------------------------

def build_baseline(pages, out_path, page_size):
    """Build a 'no-template' baseline deck with the python-pptx default template.

    page_size: dict with width_emu/height_emu (EMU). Saves and returns out_path.

    规则（刻意"原始"，与模板套用稿做对照）：
      * Presentation() 默认模板，slide_width/slide_height 设为 page_size；
      * cover 用 slide_layouts[0]（Title Slide），其余用 slide_layouts[1]
        （Title and Content）；
      * title 直接写 shapes.title；body 用换行连接写入 placeholders[1]
        （idx=1 占位符存在才写，cover 页会落进副标题占位符——这就是基线的
        "最直接做法"）；
      * 页面 images 逐个以 PIL 取原尺寸，utils.fit_in_container 等比缩放后
        居中铺满整页（多图直接重叠，不做网格）；文件不存在就跳过；
      * tables 转纯文本行，每行单元格用 " | " 连接，追加到 body 尾部
        （不建原生表格）；
      * notes 写入 notes_slide；
      * 不设任何字体/颜色、不写 footer/页码、不做溢出处理、不处理 CJK 三族。

    防御式：任何页失败只记录并尽量存下已建部分；保存后做一次
    utils.canonicalize_pptx 保证确定性（canonicalize 重写 zip，必须在保存
    之后调用）。无论发生什么，返回值都是 out_path。
    """
    failures = []
    ps = dict(page_size) if isinstance(page_size, dict) else {}
    width_emu = int(ps.get("width_emu") or _EMU_DEFAULT_W)
    height_emu = int(ps.get("height_emu") or _EMU_DEFAULT_H)

    if isinstance(pages, dict):
        page_list = [pages]
    elif pages is None:
        page_list = []
    elif isinstance(pages, (list, tuple)):
        page_list = list(pages)
    else:
        try:
            page_list = list(pages)
        except Exception:
            page_list = []

    prs = None
    try:
        prs = Presentation()
        prs.slide_width = width_emu
        prs.slide_height = height_emu
    except Exception as e:
        failures.append({"page": None, "component": "presentation",
                         "error": str(e)})

    if prs is not None:
        for i, page in enumerate(page_list, 1):
            try:
                _build_baseline_slide(prs, page, i, width_emu, height_emu,
                                      failures)
            except Exception as e:
                failures.append({"page": i, "component": "slide",
                                 "error": str(e)})

    try:
        os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    except Exception as e:
        failures.append({"page": None, "component": "makedirs",
                         "error": str(e)})

    if prs is not None:
        try:
            prs.save(out_path)
        except Exception as e:
            failures.append({"page": None, "component": "save",
                             "error": str(e)})

    # 确定性：同一输入产字节一致输出（必须在 save 之后，canonicalize 重写 zip）
    try:
        utils.canonicalize_pptx(out_path)
    except Exception as e:
        failures.append({"page": None, "component": "canonicalize",
                         "error": str(e)})

    if failures:
        _write_failures_to_notes(out_path, failures)
    return out_path


def _build_baseline_slide(prs, page, page_no, width_emu, height_emu, failures):
    """Build one page of the baseline deck; per-component failures are recorded
    into `failures` and mirrored as harmless ``[baseline 降级 ...]`` notes lines."""
    if not isinstance(page, dict):
        page = {}
    markers = []

    def record(component, err):
        failures.append({"page": page_no, "component": component,
                         "error": str(err)})
        markers.append(f"[baseline 降级 {component}] {err}")

    layouts = prs.slide_layouts
    layout_idx = 0 if page.get("role") == "cover" else 1
    if layout_idx >= len(layouts):
        layout_idx = 0
        record("layout", "默认模板缺少版式[1]，回退版式[0]")
    slide = prs.slides.add_slide(layouts[layout_idx])

    # title -> shapes.title（不设字体颜色）
    title = page.get("title")
    if title:
        try:
            t = slide.shapes.title
            if t is not None:
                t.text_frame.text = str(title)
        except Exception as e:
            record("title", e)

    # body -> placeholders[1]，tables 转纯文本行追加其后
    body_items = [str(b) for b in (page.get("body") or []) if b]
    for t in (page.get("tables") or []):
        data = t.get("data") if isinstance(t, dict) else \
               (t if isinstance(t, (list, tuple)) else None)
        if not data:
            continue
        try:
            for row in data:
                if isinstance(row, (list, tuple)):
                    body_items.append(" | ".join(str(c) for c in row))
                else:
                    body_items.append(str(row))
        except Exception as e:
            record("table", e)
    joined = "\n".join(body_items)
    if joined:
        try:
            ph = slide.placeholders[1]  # idx=1；不存在则 KeyError → 跳过
            if ph is not None:
                ph.text_frame.text = joined
        except KeyError:
            pass  # 该版式没有 idx=1 占位符：基线稿直接跳过，不降级新建文本框
        except Exception as e:
            record("body", e)

    # images -> add_picture 等比缩放居中铺满整页；多图重叠正是基线的"直接做法"
    for img in (page.get("images") or []):
        path = img.get("path") if isinstance(img, dict) else img
        if not path or not os.path.exists(str(path)):
            continue  # 图片文件不存在就跳过
        try:
            from PIL import Image
            with Image.open(str(path)) as im:
                pw, ph = im.size
            nw, nh = utils.fit_in_container(pw, ph, width_emu, height_emu)
            if nw <= 0 or nh <= 0:
                continue
            x = (width_emu - int(nw)) // 2
            y = (height_emu - int(nh)) // 2
            slide.shapes.add_picture(str(path), x, y, int(nw), int(nh))
        except Exception as e:
            record("image", e)

    # notes -> notes_slide（含本页降级标注，标注不进画面、无害）
    note_lines = []
    if page.get("notes"):
        note_lines.append(str(page["notes"]))
    note_lines.extend(markers)
    if note_lines:
        try:
            slide.notes_slide.notes_text_frame.text = "\n".join(note_lines)
        except Exception as e:
            record("notes", e)


def _write_failures_to_notes(out_path, failures):
    """Best-effort: append internal failure log into the first slide's notes so
    the baseline artifacts stay self-describing without any extra sidecar file.
    Never raises."""
    try:
        prs = Presentation(out_path)
        slide = prs.slides[0]
        lines = [f"[baseline 内部失败日志] {len(failures)} 条",
                 f"out_path: {out_path}"]
        lines += [f"page={f.get('page')} {f.get('component')}: {f.get('error')}"
                  for f in failures]
        try:
            old = slide.notes_slide.notes_text_frame.text
        except Exception:
            old = ""
        slide.notes_slide.notes_text_frame.text = "\n".join(lines) + \
            (("\n\n" + old) if old else "")
        prs.save(out_path)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# compute_gain 相关小工具
# ---------------------------------------------------------------------------

def _page_entries(evidence):
    """Extract an ordered list of (page_no, page_entry) from an evidence blob.

    Accepts: dict with ``per_page`` (list or {page_no: entry}); a bare list of
    page entries; plain page entries get sequential page numbers. Returns None
    when the shape is unusable.
    """
    if isinstance(evidence, dict):
        items = evidence.get("per_page")
    elif isinstance(evidence, (list, tuple)):
        items = evidence
    else:
        return None
    if isinstance(items, dict):
        pair = []
        try:
            for key in sorted(items, key=lambda k: _safe_int(k)):
                pair.append((_safe_int(key), items[key]))
            items = pair
        except Exception:
            return None
    if not isinstance(items, (list, tuple)):
        return None
    out = []
    for i, p in enumerate(items, 1):
        if isinstance(p, dict):
            out.append((p.get("page") or i, p))
        else:
            out.append((i, p))
    return out or None


def _safe_int(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return 0


def _match_vector(entry):
    """Per-page format_fit match vector: [True, False, ...] per entry.

    Entry tolerances: bool as-is; dict uses matched/ok key; bare item (e.g.
    string) counts as a listed (matched) format item. Returns None when the
    page has no format_fit field at all.
    """
    if not isinstance(entry, dict):
        return None
    ff = entry.get("format_fit")
    if ff is None:
        return None
    if not isinstance(ff, (list, tuple)):
        return None
    vec = []
    for item in ff:
        if isinstance(item, bool):
            vec.append(item)
        elif isinstance(item, dict):
            val = item.get("match", item.get("matched", item.get("ok")))
            vec.append(bool(val))
        else:
            vec.append(True)  # 裸条目 = 已落实的格式项
    return vec


def _match_vectors(evidence):
    """Ordered [(page_no, [bool,...])] pairs; pages without format_fit get []."""
    entries = _page_entries(evidence)
    if entries is None:
        return None
    vecs = []
    for pg, entry in entries:
        vec = _match_vector(entry)
        vecs.append((pg, vec if vec is not None else []))
    return vecs


def _fit_match_rate_local(evidence):
    """Fallback fit_match_rate (evidence.py 尚不存在时使用)。

    按 per_page 各页 format_fit 条目统计：rate = 已匹配条目数 / 条目总数；
    没有任何 format_fit 条目时返回 None（不是 0，避免把"无数据"当"全没配上"）。
    """
    vectors = _match_vectors(evidence)
    if vectors is None:
        return None
    total = matched = 0
    for _pg, vec in vectors:
        total += len(vec)
        matched += sum(1 for v in vec if v)
    if total == 0:
        return None
    return matched / total


def _fit_match_rate(evidence, fallback_note_only=False):
    """Norm-based rate (0..1). Prefers evidence.fit_match_rate when it exists;
    percent 返回值（>1.5）自动除以 100 归一到比率。失败回退本地统计。

    Returns (rate_or_None, note_or_None).
    """
    if evidence is None:
        return None, "evidence 缺失"
    try:
        from .evidence import fit_match_rate as _fmr  # evidence.py 可能尚未创建
        try:
            r = _fmr(evidence)
        except Exception:
            r = None
        if isinstance(r, dict):
            r = r.get("rate", r.get("match_rate", r.get("deck_rate")))
        if isinstance(r, (int, float)):
            if r > 1.5:  # 疑似百分比值 → 归一化到 0..1
                r = r / 100.0
            return max(0.0, min(r, 1.0)), None
    except ImportError:
        pass
    return _fit_match_rate_local(evidence), None


def _significant_tokens(text):
    """数字 token（多位数/小数保留；一位数视为条目序号等噪音剔除）。
    与 consistency._significant 同一启发式。"""
    return [t for t in _NUM.findall(text or "")
            if not (len(t) == 1 and t.isdigit())]


def _count_numbers_in_pages(pages):
    """输出内容中有意义数字的数量：pages 的 title/body/tables/notes 中
    去重后的 significant 数字 token 数。pages 不可用时返回 None。"""
    if not isinstance(pages, (list, tuple)):
        return None
    chunks = []
    for p in pages or []:
        if not isinstance(p, dict):
            continue
        chunks.append(str(p.get("title") or ""))
        chunks.extend(str(b) for b in (p.get("body") or []))
        for t in (p.get("tables") or []):
            if isinstance(t, dict):
                for row in (t.get("data") or []):
                    if isinstance(row, (list, tuple)):
                        chunks.extend(str(c) for c in row)
                    else:
                        chunks.append(str(row))
        chunks.append(str(p.get("notes") or ""))
    tokens = set()
    for c in chunks:
        tokens.update(_significant_tokens(c))
    return len(tokens)


# ---------------------------------------------------------------------------
# compute_gain
# ---------------------------------------------------------------------------

def compute_gain(out_evidence, base_evidence, pages, deviations,
                 consistency_report, render_info):
    """Five-dimension quantified gain: template-fit vs baseline.

    五维说明与防御约定：
    1. fit_match_rate：优先调用 evidence.fit_match_rate(out/base_evidence)；
       evidence.py 尚不存在（ImportError）或调用失败时回退本地统计——按每个
       evidence 各 per_page 页的 format_fit 条目算 已匹配条目/条目总数
       （无任何条目 → None，不当作 0）；rate 归一化到 0..1，
       gain_pp = (out - baseline) × 100 再 round 2（百分点差）。
       两端缺失则 {"out": None, "baseline": None, "gain_pp": None} + note。
    2. changed_pages：out 与 base 的逐页 format_fit match 向量按顺序对齐
       （缺失页按空向量），向量不同的页计数并列出页码；某端整体不可用时
       count=None + note。
    3. manual_fix_pages：deviations 中 degradations / review / unresolved
       任一非空的页数 + 页码列表（"人工还需处理"的页，越少越好）；
       deviations 不可用时 count=None + note。
    4. number_gate：
       * 若 consistency_report 已有 "gate" 字段则原样放入；
       * 否则按当前 consistency.py（只有 ungrounded_numbers 列表）等价构造：
         state = "pass" if not ungrounded else "warn_not_found"；
         checked = 用 pages 内容（title/body/tables/notes）去重统计的
         有意义数字数量（一位整数视为序号噪音剔除；无 pages 或为 0 时
         以 "skipped_no_evidence" 覆盖 state 且 rate=None）；
         rate = 已溯源数 / 检查数 = (checked - len(ungrounded), 下限 0) /
         checked，round 4。ungrounded 与 checked 不是同一 token 口径时
         该 rate 只是近似下界，已在 methodology 里注明。
    5. render_completeness：render_info = {"pages": 输出 PDF 页数或 None,
       "slides": slide 总数}；complete = pages is not None 且等于 slides；
       pages=None 说明没渲染出 PDF（未安装 LibreOffice 等），complete 仍给
       False 并加 note；base 端不渲染，baseline_render="not_rendered_(budget)"。

    返回 dict 的键：methodology / fit_match_rate / changed_pages /
    manual_fix_pages / number_gate / render_completeness / overall_gain_note /
    notes（防御性明细，供上层记录）。
    """
    notes = []

    # ---- 1. fit_match_rate -------------------------------------------------
    rate_out, note_out = _fit_match_rate(out_evidence)
    rate_base, note_base = _fit_match_rate(base_evidence)
    if note_out:
        notes.append(f"fit_match_rate(out): {note_out}")
    if note_base:
        notes.append(f"fit_match_rate(baseline): {note_base}")
    if rate_out is None or rate_base is None:
        gain_pp = None
        notes.append("fit_match_rate: 一端或两端 evidence 缺失，gain_pp 置 None")
    else:
        gain_pp = round((rate_out - rate_base) * 100, 2)
    fit = {"out": rate_out, "baseline": rate_base, "gain_pp": gain_pp}

    # ---- 2. changed_pages --------------------------------------------------
    vec_out = _match_vectors(out_evidence) if out_evidence is not None else None
    vec_base = _match_vectors(base_evidence) if base_evidence is not None else None
    if vec_out is None and vec_base is None:
        changed_pages = {"count": None, "pages": []}
        notes.append("changed_pages: 两端 evidence 均无 format_fit 向量，count=None")
    else:
        changed = []
        n = max(len(vec_out or []), len(vec_base or []))
        for i in range(n):
            a = vec_out[i][1] if vec_out is not None and i < len(vec_out) else []
            b = vec_base[i][1] if vec_base is not None and i < len(vec_base) else []
            if a != b:
                if vec_out is not None and i < len(vec_out):
                    changed.append(vec_out[i][0])
                elif vec_base is not None and i < len(vec_base):
                    changed.append(vec_base[i][0])
                else:
                    changed.append(i + 1)
        changed_pages = {"count": len(changed), "pages": changed}

    # ---- 3. manual_fix_pages ------------------------------------------------
    if not isinstance(deviations, (list, tuple)):
        manual_fix = {"count": None, "pages": []}
        notes.append("manual_fix_pages: deviations 缺失，count=None")
    else:
        fix_pages = []
        for i, d in enumerate(deviations or [], 1):
            if not isinstance(d, dict):
                continue
            if d.get("degradations") or d.get("review") or d.get("unresolved"):
                fix_pages.append(d.get("page") or i)
        manual_fix = {"count": len(fix_pages), "pages": fix_pages}

    # ---- 4. number_gate ------------------------------------------------------
    report = consistency_report if isinstance(consistency_report, dict) else {}
    if report.get("gate"):
        gate = copy.deepcopy(report["gate"])
    else:
        # 等价构造 fallback：见本函数 docstring 第 4 条
        ungrounded = [str(x) for x in (report.get("ungrounded_numbers") or [])]
        checked = _count_numbers_in_pages(pages)
        if checked is None:
            gate = {"state": "skipped_no_evidence", "checked": None,
                    "ungrounded": ungrounded, "rate": None}
            notes.append("number_gate: pages 不可用，无法统计输出数字，state 置 "
                         "skipped_no_evidence")
        elif checked == 0:
            gate = {"state": "skipped_no_evidence", "checked": 0,
                    "ungrounded": ungrounded, "rate": None}
            notes.append("number_gate: 输出内容无有意义数字，state 置 "
                         "skipped_no_evidence")
        else:
            traced = max(0, checked - len(ungrounded))
            gate = {
                "state": "pass" if not ungrounded else "warn_not_found",
                "checked": checked,
                "ungrounded": ungrounded,
                "rate": round(traced / checked, 4),
            }

    # ---- 5. render_completeness ----------------------------------------------
    info = render_info if isinstance(render_info, dict) else {}
    if not info:
        render_comp = {"complete": None, "pdf_pages": None, "slides": None,
                       "baseline_render": "not_rendered_(budget)"}
        notes.append("render_completeness: render_info 缺失，complete=None")
    else:
        pdf_pages = info.get("pages")
        slides = info.get("slides")
        complete = (pdf_pages is not None and slides is not None
                    and pdf_pages == slides)
        if pdf_pages is None:
            notes.append("render_completeness: 输出 PDF 未生成（pages=None），"
                         "complete 计为 False")
        render_comp = {"complete": complete, "pdf_pages": pdf_pages,
                       "slides": slides,
                       "baseline_render": "not_rendered_(budget)"}

    # ---- overall_gain_note ----------------------------------------------------
    parts = []
    if fit["out"] is not None and fit["baseline"] is not None:
        parts.append(f"模板贴合率基线 {_pct(fit['baseline'])}→"
                     f"{_pct(fit['out'])}（{fit['gain_pp']:+g}pp）")
    else:
        parts.append("模板贴合率数据缺失（evidence 不足）")
    if manual_fix["count"] is None:
        parts.append("人工修正页数未知")
    else:
        parts.append(f"{manual_fix['count']} 页需人工修正")
    gs = gate.get("state")
    if gs == "pass":
        parts.append("数字全部可溯源")
    elif gs == "skipped_no_evidence":
        parts.append("输出无数字项可检查（跳过）")
    elif gate.get("ungrounded"):
        parts.append(f"{len(gate['ungrounded'])} 个数字未找到来源")
    else:
        parts.append("数字溯源状态未知")
    overall_gain_note = "，".join(parts)

    return {
        "methodology": ("模板套用稿 vs 无模板基线稿（python-pptx 默认模板同内容"
                        "重建）五维对比；数值越小/越高含义见各字段说明"),
        "fit_match_rate": fit,
        "changed_pages": changed_pages,
        "manual_fix_pages": manual_fix,
        "number_gate": gate,
        "render_completeness": render_comp,
        "overall_gain_note": overall_gain_note,
        "notes": notes,
    }


def _pct(rate):
    return f"{round(rate * 100)}%"