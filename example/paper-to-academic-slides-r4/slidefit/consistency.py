"""Scientific-content consistency check between source and built deck."""
import re

from . import utils

_NUM_UNIT = re.compile(
    r"\d+(?:\.\d+)?\s*(?:%|kPa|MPa|Pa|nm|µm|μm|mm|cm|m|°C|℃|K|mol|mM|µM|μM|nM|s|min|h|g|mg|kg|mL|L|Hz|GHz|MHz|V|A|W|eV|pH)"
)
_FIG = re.compile(r"(?i)\b(?:fig(?:ure)?\.?|图)\s*(\d+)[a-z]?")
_TBL = re.compile(r"(?i)\b(?:table\.?|表)\s*(\d+)[a-z]?")
_NUM = re.compile(r"\d+(?:\.\d+)?")


def _tokens(text):
    text = text or ""
    return {
        "num_unit": sorted(set(m.group(0) for m in _NUM_UNIT.finditer(text))),
        "fig": sorted(set(m.group(0) for m in _FIG.finditer(text))),
        "numbers": sorted(set(m.group(0) for m in _NUM.finditer(text))),
    }


def _ids(text, kind):
    """Canonical figure/table ids: 'Fig. 1', 'Figure 1' and '图 1' are the same
    figure, so compare the numbers instead of the literal labels."""
    text = text or ""
    pat = _FIG if kind == "fig" else _TBL
    return sorted({m.group(1) for m in pat.finditer(text)})


def _deck_text_tokens(inventory):
    deck = inventory.get("deck") or {}
    parts = []
    for s in deck.get("slides", []):
        parts.append(s.get("title", ""))
        parts.extend(s.get("body") or [])
        parts.append(s.get("notes", ""))
    return " ".join(parts)


def _paper_text(inventory):
    paper = inventory.get("paper") or {}
    parts = [paper.get("title", ""), paper.get("abstract", "")]
    for s in paper.get("sections", []):
        parts.append(s.get("heading", ""))
        parts.append(s.get("text", ""))
    return " ".join(parts)


def _source_text(inventory):
    """Primary content source: the starting deck when present (it is the thing
    being migrated), otherwise the paper.  The other becomes a secondary
    reference whose tokens are reported but not enforced."""
    deck_txt = _deck_text_tokens(inventory)
    if deck_txt.strip():
        return deck_txt, _paper_text(inventory), "deck"
    return _paper_text(inventory), "", "paper"


def _deck_text(pptx_path):
    """All text of the BUILT deck, excluding template chrome placeholders."""
    from pptx import Presentation
    from pptx.enum.shapes import PP_PLACEHOLDER_TYPE
    chrome = (PP_PLACEHOLDER_TYPE.DATE, PP_PLACEHOLDER_TYPE.FOOTER,
              PP_PLACEHOLDER_TYPE.SLIDE_NUMBER)
    prs = Presentation(pptx_path)
    parts = []
    for slide in prs.slides:
        for shape in slide.shapes:
            if not shape.has_text_frame:
                continue
            try:
                ph_type = shape.placeholder_format.type
            except Exception:
                ph_type = None
            if ph_type in chrome:
                continue  # template footer/date/page-number is chrome, not content
            parts.append(shape.text_frame.text)
        try:
            if slide.has_notes_slide:
                parts.append(slide.notes_slide.notes_text_frame.text)
        except Exception:
            pass
    return " ".join(parts)


def _significant(numbers):
    """Drop trivial single-digit tokens (bullet/slide numbering), keep the rest."""
    out = []
    for n in numbers:
        if len(n) == 1 and n.isdigit():
            continue
        out.append(n)
    return out


def check_consistency(inventory, pptx_path):
    """Compare protected tokens (figure/table ids, numbers+units) source vs deck.

    The **primary** source is the starting deck when the case provides one (that
    is the material being migrated); otherwise the paper.  Tokens that only exist
    in the secondary source are reported as `secondary_*_not_cited` (advisory) —
    a deck is not required to cite every figure of the paper.
    """
    primary_text, secondary_text, primary_kind = _source_text(inventory)
    src = _tokens(primary_text)
    sec = _tokens(secondary_text) if secondary_text else {"num_unit": [], "fig": []}
    out = _tokens(_deck_text(pptx_path))

    missing_fig = [x for x in src["fig"] if x not in out["fig"]]
    missing_tbl = [x for x in _ids(primary_text, "tbl") if x not in _ids(_deck_text(pptx_path), "tbl")]
    missing_num_unit = [x for x in src["num_unit"] if x not in out["num_unit"]]
    secondary_fig = [x for x in sec["fig"] if x not in out["fig"]]
    # numbers in output but not found verbatim in source = potential fabrication.
    # Filter single-digit bullets/slide numbers; anything multi-digit/decimal is
    # a real candidate for human review.
    src_set = set(src["numbers"]) | set(sec["numbers"])
    ungrounded = [x for x in _significant(out["numbers"]) if x not in src_set][:40]
    gate = _number_gate(out["numbers"], ungrounded)
    return {
        "primary_source": primary_kind,
        "source_fig_tokens": len(src["fig"]),
        "output_fig_tokens": len(out["fig"]),
        "missing_fig": missing_fig,
        "missing_table": missing_tbl,
        "secondary_fig_not_cited": secondary_fig[:20],
        "missing_num_unit": missing_num_unit[:60],
        "ungrounded_numbers": ungrounded,
        "gate": gate,
        "verdict": ("ok" if not missing_fig and not missing_tbl and not missing_num_unit
                    else "review"),
    }


def _number_gate(all_numbers, ungrounded):
    """Four-state verbatim-number gate.

    pass                — significant numbers checked, every one traced to source
    warn_not_found      — at least one significant output number untraced (soft)
    skipped_no_evidence — no significant numbers present to enforce on
    """
    checked = len(_significant(all_numbers))
    if checked == 0:
        return {"state": "skipped_no_evidence", "checked": 0,
                "ungrounded": [], "rate": None,
                "note": "输出中无可校验的多位数/小数，跳过数字取证"}
    n_bad = len(ungrounded)
    rate = round((checked - n_bad) / checked, 4)
    if n_bad == 0:
        return {"state": "pass", "checked": checked, "ungrounded": [],
                "ungrounded_count": 0, "rate": rate,
                "note": f"{checked} 个数字全部在来源逐字出现"}
    return {"state": "warn_not_found", "checked": checked, "ungrounded": ungrounded,
            "ungrounded_count": n_bad, "rate": rate,
            "note": f"{n_bad}/{checked} 个数字未在来源逐字出现，需人工核对"}
