"""OOXML-level verification of genuine template inheritance + media integrity."""
import hashlib
import posixpath
import re
import zipfile
from lxml import etree

PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"


def _part_of(rels_path):
    p = rels_path.replace("/_rels/", "/")
    if p.endswith(".rels"):
        p = p[:-5]
    return p


def _resolve(rels_path, target):
    base = posixpath.dirname(_part_of(rels_path))
    return posixpath.normpath(posixpath.join(base, target))


def _rel(z, rels_path, type_suffix):
    """Return (resolved_target, type) of the first relationship ending in type_suffix."""
    if rels_path not in z.namelist():
        return None, None
    root = etree.fromstring(z.read(rels_path))
    for rel in root.findall(f"{{{PKG_REL_NS}}}Relationship"):
        t = rel.get("Type", "")
        if t.endswith(type_suffix):
            return _resolve(rels_path, rel.get("Target")), t
    return None, None


def _rels_of_type(z, rels_path, type_suffix):
    if rels_path not in z.namelist():
        return []
    root = etree.fromstring(z.read(rels_path))
    out = []
    for rel in root.findall(f"{{{PKG_REL_NS}}}Relationship"):
        if rel.get("Type", "").endswith(type_suffix):
            out.append((_resolve(rels_path, rel.get("Target")), rel.get("Type")))
    return out


def _placeholder_idx_types(xml_bytes):
    root = etree.fromstring(xml_bytes)
    out = []
    for ph in root.iter(f"{{{P_NS}}}ph"):
        out.append({"idx": ph.get("idx"), "type": ph.get("type")})
    return out


def _has_slidenum_field(xml_bytes):
    """True if the XML contains a native slide-number field a:fld type='slidenum'."""
    root = etree.fromstring(xml_bytes)
    for fld in root.iter("{http://schemas.openxmlformats.org/drawingml/2006/main}fld"):
        if fld.get("type") == "slidenum":
            return True
    return False


def verify_inheritance(pptx_path):
    """Check slide -> layout -> master -> theme relationships and placeholder use."""
    report = {"ok": True, "slides": [], "theme_target": None, "problems": []}
    with zipfile.ZipFile(pptx_path) as z:
        names = set(z.namelist())
        slides = sorted(
            n for n in names if re.match(r"ppt/slides/slide\d+\.xml$", n)
        )
        if not slides:
            report["ok"] = False
            report["problems"].append("无 slideN.xml")
            return report
        for sn in slides:
            num = re.search(r"slide(\d+)\.xml$", sn).group(1)
            row = {"slide": sn, "layout": None, "master": None, "theme": None,
                   "placeholder_ok": True, "media_ok": True, "problems": []}
            rels_path = f"ppt/slides/_rels/slide{num}.xml.rels"
            layout, _ = _rel(z, rels_path, "/slideLayout")
            if not layout or layout not in names:
                row["placeholder_ok"] = False
                row["problems"].append(f"slide{num} 无有效 slideLayout 关系")
            else:
                row["layout"] = layout
                lnum = re.search(r"slideLayout(\d+)\.xml$", layout)
                lrels = f"ppt/slideLayouts/_rels/slideLayout{lnum.group(1)}.xml.rels" if lnum else None
                master, _ = _rel(z, lrels, "/slideMaster")
                if not master or master not in names:
                    row["problems"].append(f"{layout} 无有效 slideMaster 关系")
                else:
                    row["master"] = master
                    mrels = f"ppt/slideMasters/_rels/{posixpath.basename(master)[:-4]}.xml.rels"
                    theme, _ = _rel(z, mrels, "/theme")
                    if not theme or theme not in names:
                        row["problems"].append(f"{master} 无有效 theme 关系")
                    else:
                        row["theme"] = theme
                        report["theme_target"] = theme
                        report["theme_fingerprint"] = hashlib.sha256(z.read(theme)).hexdigest()[:16]
                # A slide placeholder inherits from the layout when its type or
                # idx matches a layout placeholder. OOXML omits one of the two
                # depending on placeholder kind (title has type, body has idx).
                if layout in names:
                    layout_phs = _placeholder_idx_types(z.read(layout))
                    l_types = {p["type"] for p in layout_phs if p["type"]}
                    l_idxs = {p["idx"] for p in layout_phs if p["idx"] is not None}
                    for ph in _placeholder_idx_types(z.read(sn)):
                        matched = False
                        if ph["type"] and ph["type"] in l_types:
                            matched = True
                        elif ph["idx"] is not None and ph["idx"] in l_idxs:
                            matched = True
                        elif ph["type"] and ph["idx"] is not None:
                            # both present: require a layout ph with same type AND idx
                            matched = any(
                                p["type"] == ph["type"] and p["idx"] == ph["idx"]
                                for p in layout_phs
                            )
                        if not matched:
                            row["placeholder_ok"] = False
                            row["problems"].append(
                                f"slide{num} 占位符 type={ph['type']} idx={ph['idx']} 未在 {layout} 中声明"
                            )
            # media integrity: embedded images/tables referenced by the slide exist
            if rels_path in names:
                for tgt, t in _rels_of_type(z, rels_path, "/image"):
                    if tgt not in names:
                        row["media_ok"] = False
                        row["problems"].append(f"图片关系目标缺失: {tgt}")
                for tgt, t in _rels_of_type(z, rels_path, "/chart"):
                    if tgt not in names:
                        row["media_ok"] = False
                        row["problems"].append(f"图表关系目标缺失: {tgt}")
            if row["problems"]:
                report["ok"] = False
            report["slides"].append(row)
        # native slide-number field availability anywhere in the package
        slidemaster_and_layouts = [
            n for n in names
            if re.match(r"ppt/slideMasters/slideMaster\d+\.xml$", n)
            or re.match(r"ppt/slideLayouts/slideLayout\d+\.xml$", n)
        ]
        report["slide_number_field"] = any(
            _has_slidenum_field(z.read(n)) for n in slidemaster_and_layouts
        )
    report["problems"] = [p for r in report["slides"] for p in r["problems"]]
    return report


def verify_media(pptx_path):
    """Return list of media parts present and their size."""
    out = []
    with zipfile.ZipFile(pptx_path) as z:
        for n in z.namelist():
            if n.startswith("ppt/media/"):
                info = z.getinfo(n)
                out.append({"name": n, "bytes": info.file_size})
    return out
