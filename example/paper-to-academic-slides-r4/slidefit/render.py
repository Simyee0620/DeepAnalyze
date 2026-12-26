"""Render PPTX to PDF/PNG previews with LibreOffice; report availability."""
import os
import shutil
import subprocess


def _soffice():
    for c in ("soffice", "libreoffice"):
        p = shutil.which(c)
        if p:
            return p
    return None


def render_pdf(pptx_path, out_dir, attempts=2):
    """Convert pptx -> pdf. Returns (pdf_path or None, message).

    A second attempt runs with a private LibreOffice profile: concurrent runs
    otherwise fail on a shared ``UserInstallation`` lock, which is the most
    common flaky render failure in batch evaluation.
    """
    soffice = _soffice()
    if not soffice:
        return None, "LibreOffice 不可用，无法渲染 PDF（成品 pptx 仍可编辑，仅缺 PDF 预览）"
    os.makedirs(out_dir, exist_ok=True)
    base = os.path.splitext(os.path.basename(pptx_path))[0]
    pdf = os.path.join(out_dir, base + ".pdf")
    if os.path.exists(pdf):
        try:
            os.remove(pdf)
        except Exception:
            pass
    last = ""
    for i in range(max(1, attempts)):
        cmd = [soffice, "--headless", "--convert-to", "pdf", "--outdir", out_dir]
        if i:  # isolated profile: avoids the shared-config lock
            cmd.insert(1, "-env:UserInstallation=file:///tmp/lo-slidefit-%d" % os.getpid())
        cmd.append(pptx_path)
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            last = (r.stderr or "").strip()[:300]
        except subprocess.TimeoutExpired:
            last = "LibreOffice 渲染超时"
        except Exception as e:  # noqa: BLE001
            last = str(e)[:200]
        if os.path.exists(pdf) and os.path.getsize(pdf) > 0:
            return pdf, "ok"
    return None, f"渲染失败: {last}"


def render_pngs(pdf_path, out_dir, dpi=150):
    """Convert pdf pages to PNG. Returns (list_of_paths, message)."""
    os.makedirs(out_dir, exist_ok=True)
    if shutil.which("pdftoppm"):
        try:
            subprocess.run(
                ["pdftoppm", "-png", "-r", str(dpi), pdf_path,
                 os.path.join(out_dir, "slide")],
                capture_output=True, text=True, timeout=300, check=True,
            )
        except Exception as e:
            return [], f"pdftoppm 失败: {e}"
    else:
        try:
            import pymupdf
            doc = pymupdf.open(pdf_path)
            for i, page in enumerate(doc, 1):
                pix = page.get_pixmap(dpi=dpi)
                pix.save(os.path.join(out_dir, f"slide-{i:02d}.png"))
            doc.close()
        except Exception as e:
            return [], f"PyMuPDF 失败: {e}"
    pngs = sorted(
        os.path.join(out_dir, f) for f in os.listdir(out_dir)
        if f.startswith("slide") and f.endswith(".png")
    )
    return pngs, "ok" if pngs else "无 PNG 输出"


def page_count_pdf(pdf_path):
    """Page count of a PDF without requiring PyMuPDF.

    Tries pypdf -> pdfinfo -> PyMuPDF -> pdftotext form feeds, so the render
    completeness check works in every environment that produced a PDF at all.
    """
    if not pdf_path or not os.path.exists(pdf_path):
        return None
    try:
        from pypdf import PdfReader
        return len(PdfReader(pdf_path).pages)
    except Exception:
        pass
    if shutil.which("pdfinfo"):
        try:
            import re as _re
            r = subprocess.run(["pdfinfo", pdf_path], capture_output=True,
                               text=True, timeout=60)
            m = _re.search(r"^Pages:\s+(\d+)", r.stdout or "", _re.M)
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
    if shutil.which("pdftotext"):
        try:
            r = subprocess.run(["pdftotext", "-layout", pdf_path, "-"],
                               capture_output=True, text=True, timeout=120)
            pages = (r.stdout or "").split("\f")
            while pages and not pages[-1].strip():
                pages.pop()
            return len(pages) or None
        except Exception:
            return None
    return None


def font_substitution_audit(pdf_path, declared_fonts):
    """Compare fonts declared in the deck (theme latin/ea/cs) with fonts actually
    embedded in the rendered PDF; report substitution instead of silently claiming
    success. declared_fonts: list of typeface names (may be empty/None)."""
    import re
    import shutil as _sh
    if not pdf_path or not os.path.exists(pdf_path):
        return {"available": False, "note": "无 PDF 可供字体审计"}
    if not _sh.which("pdffonts"):
        return {"available": False, "note": "pdffonts 不可用"}
    try:
        r = subprocess.run(["pdffonts", pdf_path], capture_output=True, text=True,
                           timeout=60)
        out = r.stdout or ""
    except Exception as e:
        return {"available": False, "note": f"pdffonts 失败: {e}"}
    embedded = []
    for line in out.splitlines()[2:]:
        line = line.rstrip()
        if not line or line.startswith(("----", "name")):
            continue
        name = line.split("  ")[0].strip()
        name = re.sub(r"^[A-Z]{6}\+", "", name)  # strip subset prefix
        if name:
            embedded.append(name)
    embedded = sorted(set(embedded))

    def _core(n):
        return re.sub(r"[^a-z0-9]+", "", n.lower())

    declared = [d for d in (declared_fonts or []) if d]
    matched, unmatched = [], []
    for d in declared:
        c = _core(d)
        if any(c in _core(e) or _core(e) in c for e in embedded) or not c:
            matched.append(d)
        else:
            unmatched.append(d)
    # likely substitutions: recognizable system/fallback faces not among declared
    fallback_markers = ("noto", "droid", "dejavu", "liberation", "ubuntu", "freesans",
                        "freeserif", "arial", "helvetica", "times")
    declared_cores = [_core(d) for d in declared if _core(d)]
    likely = sorted({
        e for e in embedded
        if not any(c in _core(e) for c in declared_cores)
        and any(m in _core(e) for m in fallback_markers)
    })
    verdict = "ok" if not unmatched and not likely else "substituted"
    return {"available": True, "declared": declared, "embedded": embedded,
            "matched_declared": matched, "unmatched_declared": unmatched,
            "likely_substituted": likely, "verdict": verdict,
            "note": "声明字体 vs PDF 实际内嵌字体的差异如实记录（换机渲染常见）"}
