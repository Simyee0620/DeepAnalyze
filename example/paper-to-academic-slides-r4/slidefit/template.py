"""Template inspection: read master / layouts / placeholders / theme tokens."""
import hashlib
import zipfile
from pptx import Presentation
from lxml import etree

from . import utils

A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

PH_TYPE_NAMES = {
    "title": "TITLE",
    "body": "BODY",
    "ctrTitle": "CENTER_TITLE",
    "subTitle": "SUBTITLE",
    "pic": "PICTURE",
    "tbl": "TABLE",
    "sldNum": "SLIDE_NUMBER",
    "dt": "DATE",
    "ftr": "FOOTER",
    "hdr": "HEADER",
    "obj": "CONTENT",
    "chart": "CHART",
}


def _ph_type_raw(ph):
    try:
        el = ph._element
        pph = el.find(f".//{{{P_NS}}}ph")
        return pph.get("type") if pph is not None else None
    except Exception:
        return None


def _read_theme(pptx_path):
    theme = {"fonts": {}, "colors": {}, "fingerprint": None}
    try:
        with zipfile.ZipFile(pptx_path) as z:
            names = [n for n in z.namelist() if n.endswith("theme1.xml")]
            if not names:
                return theme
            raw = z.read(names[0])
            theme["fingerprint"] = hashlib.sha256(raw).hexdigest()[:16]
            root = etree.fromstring(raw)
            font_scheme = root.find(f".//{{{A_NS}}}fontScheme")
            if font_scheme is not None:
                for key in ("majorFont", "minorFont"):
                    node = font_scheme.find(f"{{{A_NS}}}{key}")
                    if node is None:
                        continue
                    entry = {}
                    for tag in ("latin", "ea", "cs"):
                        el = node.find(f"{{{A_NS}}}{tag}")
                        entry[tag] = el.get("typeface") if el is not None else None
                    theme["fonts"][key] = entry
            clr_scheme = root.find(f".//{{{A_NS}}}clrScheme")
            if clr_scheme is not None:
                for child in clr_scheme:
                    tag = etree.QName(child).localname
                    srgb = child.find(f"{{{A_NS}}}srgbClr")
                    sysc = child.find(f"{{{A_NS}}}sysClr")
                    if srgb is not None:
                        theme["colors"][tag] = srgb.get("val")
                    elif sysc is not None:
                        theme["colors"][tag] = sysc.get("lastClr") or sysc.get("val")
    except Exception:
        pass
    return theme


def inspect_template(pptx_path):
    """Return a structured template catalog (dict, JSON-serializable)."""
    prs = Presentation(pptx_path)
    catalog = {
        "template": pptx_path,
        "page_size": {
            "width_emu": prs.slide_width,
            "height_emu": prs.slide_height,
            "width_in": round(utils.emu_to_in(prs.slide_width), 3),
            "height_in": round(utils.emu_to_in(prs.slide_height), 3),
        },
        "theme": _read_theme(pptx_path),
        "masters": [],
        "layouts": [],
    }
    for m_idx, master in enumerate(prs.slide_masters):
        m = {"index": m_idx, "name": master.name, "layouts": []}
        for l_idx, layout in enumerate(master.slide_layouts):
            phs = []
            for ph in layout.placeholders:
                pf = ph.placeholder_format
                phs.append({
                    "idx": pf.idx,
                    "type": PH_TYPE_NAMES.get(_ph_type_raw(ph), str(pf.type).split(".")[0] if pf.type is not None else "CONTENT"),
                    "type_raw": _ph_type_raw(ph),
                    "name": getattr(ph, "name", ""),
                    "x": ph.left,
                    "y": ph.top,
                    "w": ph.width,
                    "h": ph.height,
                    "x_in": round(utils.emu_to_in(ph.left), 3),
                    "y_in": round(utils.emu_to_in(ph.top), 3),
                    "w_in": round(utils.emu_to_in(ph.width), 3),
                    "h_in": round(utils.emu_to_in(ph.height), 3),
                })
            m["layouts"].append({"index": l_idx, "name": layout.name, "placeholders": phs})
            catalog["layouts"].append({
                "master": master.name,
                "master_index": m_idx,
                "index": l_idx,
                "name": layout.name,
                "placeholders": phs,
            })
        catalog["masters"].append(m)
    return catalog


def layout_summary(catalog):
    """Human-readable one-line summary per layout (for logs / SKILL)."""
    lines = []
    for l in catalog["layouts"]:
        phs = ", ".join(f"{p['type_raw'] or p['type']}#{p['idx']}" for p in l["placeholders"])
        lines.append(f"layout[{l['index']}] '{l['name']}' ({l['master']}): {phs or '(no placeholders)'}")
    return "\n".join(lines)


def placeholder_of_type(layout, wanted):
    """Return the first placeholder whose type_raw matches `wanted`, else None."""
    for p in layout["placeholders"]:
        if (p["type_raw"] or p["type"]) in wanted:
            return p
    return None


def has_placeholder(layout, wanted):
    return placeholder_of_type(layout, wanted) is not None
