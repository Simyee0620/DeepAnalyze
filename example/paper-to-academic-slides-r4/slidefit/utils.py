"""Shared helpers: units, geometry, text, file discovery, CJK font policy."""
import json
import math
import os
import re
from pathlib import Path

EMU_PER_INCH = 914400
EMU_PER_PT = 12700
EMU_PER_CM = 360000

# Ordered CJK-capable font stack used for EACH run of text. The Latin face
# leads for ASCII/digits, the EA face covers Chinese; both must be declared
# so LibreOffice/PowerPoint keep the right glyph source after re-opening.
FONT_LATIN = "Calibri"
FONT_EA = "Microsoft YaHei"  # 中文环境常用；如缺失回退 Noto Sans CJK SC

# Fallback EA faces to try when the primary EA font is missing.
FONT_EA_FALLBACKS = [
    "Microsoft YaHei",
    "Noto Sans CJK SC",
    "Source Han Sans SC",
    "WenQuanYi Micro Hei",
    "PingFang SC",
]


def emu_to_in(emu):
    return emu / EMU_PER_INCH


def emu_to_pt(emu):
    return emu / EMU_PER_PT


def in_to_emu(v):
    return int(round(v * EMU_PER_INCH))


def pt_to_emu(v):
    return int(round(v * EMU_PER_PT))


def norm(s):
    """Normalize whitespace for comparison."""
    if s is None:
        return ""
    return re.sub(r"\s+", " ", str(s)).strip()


def contains_chinese(s):
    return bool(re.search(r"[\u4e00-\u9fff]", s or ""))


def fit_in_container(w, h, cw, ch):
    """Return (nw, nh) that fits (w,h) inside (cw,ch) preserving aspect ratio."""
    if w <= 0 or h <= 0 or cw <= 0 or ch <= 0:
        return 0.0, 0.0
    scale = min(cw / w, ch / h)
    return w * scale, h * scale


def estimate_lines(text, char_per_line):
    """Paragraph-aware line count (CJK chars count 1, Latin ~0.55). Each newline
    starts a new line, so bullet lists are counted per bullet."""
    if not text:
        return 0
    total = 0
    for para in str(text).split("\n"):
        units = sum(1 if contains_chinese(ch) else 0.55 for ch in para)
        total += max(1, math.ceil(units / max(1, char_per_line)))
    return total


def find_files(base, patterns, maxdepth=3):
    """Find files under `base` matching any lowercase glob in `patterns`."""
    hits = []
    base = Path(base)
    if not base.exists():
        return hits
    for p in base.rglob("*"):
        if p.is_file():
            try:
                rel = p.relative_to(base)
            except ValueError:
                continue
            if len(rel.parts) > maxdepth:
                continue
            name = p.name.lower()
            for pat in patterns:
                if pat.startswith("*") and name.endswith(pat[1:]):
                    hits.append(str(p))
                    break
                elif pat == name:
                    hits.append(str(p))
                    break
    return sorted(set(hits))


def discover_inputs(input_dir):
    """Heuristically discover template / paper / starting-deck under /input.

    归类只看文件名（basename），且按优先级决定"模板"：
      1) *.potx（模板扩展名，天然模板）
      2) basename == template.*（精确）
      3) basename 以 "template" 开头（template_v2.pptx 等）
      4) basename 含 "template"（starting_template.pptx 等，兜底）
    其余第一个 pptx 记作起始稿。完整路径里的 "template" 子串不影响归类。
    """
    res = {"template": None, "paper": None, "deck": None, "others": []}
    pptx_files = [f for f in find_files(input_dir, ["*"])
                  if f.lower().endswith((".pptx", ".potx"))]

    def _name(f):
        return os.path.basename(f).lower()

    for f in pptx_files:
        if res["template"] is None and _name(f).endswith(".potx"):
            res["template"] = f
    for f in pptx_files:
        if res["template"] is None and _name(f) == "template.pptx":
            res["template"] = f
    for f in pptx_files:
        if res["template"] is None and _name(f).startswith("template"):
            res["template"] = f
    for f in pptx_files:
        if res["template"] is None and "template" in _name(f):
            res["template"] = f
    for f in pptx_files:
        if f != res["template"] and res["deck"] is None:
            res["deck"] = f

    for f in find_files(input_dir, ["*"]):
        n = f.lower()
        base = os.path.basename(n)
        if f in pptx_files:
            continue
        if n.endswith(".pdf") and res["paper"] is None and "template" not in base:
            res["paper"] = f
        elif n.endswith((".txt", ".md")) and res["paper"] is None \
                and "task" not in base and "template" not in base:
            res["paper"] = f
        else:
            res["others"].append(f)
    return res


def write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def canonicalize_pptx(path):
    """Rewrite a pptx with deterministic member order and fixed timestamps.

    Keeps [Content_Types].xml first (OPC requirement) and copies external
    attributes, so the same input always yields byte-identical output.
    """
    import zipfile
    tmp = path + ".canonical.tmp"
    with zipfile.ZipFile(path) as zin:
        names = sorted(zin.namelist(), key=lambda n: (n != "[Content_Types].xml", n))
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for n in names:
                info = zin.getinfo(n)
                zi = zipfile.ZipInfo(n, date_time=(1980, 1, 1, 0, 0, 0))
                zi.compress_type = zipfile.ZIP_DEFLATED
                zi.external_attr = info.external_attr
                zi.internal_attr = info.internal_attr
                zi.create_system = 0
                zout.writestr(zi, zin.read(n))
    os.replace(tmp, path)


def read_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)
