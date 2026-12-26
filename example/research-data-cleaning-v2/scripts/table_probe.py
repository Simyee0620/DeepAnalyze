#!/usr/bin/env python3
"""Pure-stdlib encoding scorer, delimiter/preamble probe, and lightweight .xlsx (zipfile+xml) reader."""
from __future__ import annotations
import csv
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

MOJIBAKE_RE = re.compile(r"(?:Ã[\x80-\xbf]|Â[\x80-\xbf]|ï»¿|â€[™œž¦“”])")
CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_XLSX_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def load_json_sig(path: Path) -> Any:
    return json.loads(path.read_bytes().decode("utf-8-sig"))


def probe_encoding(raw_bytes: bytes) -> tuple[str, dict[str, Any]]:
    has_bom, detected, text = False, "unknown", ""
    for bom, enc, label in (
        (b"\xef\xbb\xbf", "utf-8-sig", "utf-8-sig"),
        (b"\xff\xfe", "utf-16", "utf-16-le"),
        (b"\xfe\xff", "utf-16", "utf-16-be"),
    ):
        if raw_bytes.startswith(bom):
            has_bom = True
            try:
                text, detected = raw_bytes.decode(enc), label
            except UnicodeDecodeError:
                text = ""
            break
    if detected == "unknown":
        best_score = -10**9
        for enc, label, bonus in (("utf-8", "utf-8", 20), ("gb18030", "gb18030", 8), ("cp1252", "cp1252", 4), ("shift_jis", "shift_jis", 2), ("latin-1", "latin-1", 0)):
            try:
                cand = raw_bytes.decode(enc)
            except UnicodeDecodeError:
                continue
            ctrl_pen = len(CTRL_RE.findall(cand)) * 25
            moji_pen = len(MOJIBAKE_RE.findall(cand)) * 30
            repl_pen = cand.count("\ufffd") * 50
            sci_bonus = sum(cand.count(ch) for ch in ("µ", "μ", "℃", "±", "×", "–")) * 2
            score = bonus + sci_bonus - ctrl_pen - moji_pen - repl_pen
            if score > best_score:
                best_score, text, detected = score, cand, label
        if detected == "unknown":
            text = raw_bytes.decode("utf-8", errors="replace")
    line_endings = [name for name, pat in (("CRLF", r"\r\n"), ("LF", r"(?<!\r)\n"), ("CR", r"\r(?!\n)")) if re.search(pat, text)]
    repl_count = text.count("\ufffd")
    mojibake = repl_count > 0 or bool(MOJIBAKE_RE.search(text)) or bool(CTRL_RE.search(text))
    return text, {
        "detected_encoding": detected,
        "has_bom": has_bom,
        "line_endings": line_endings,
        "mojibake_suspected": mojibake,
        "replacement_char_count": repl_count,
    }


def _detect_preamble_and_delimiter(raw_lines: list[str], suffix: str) -> tuple[int, str]:
    preamble, n = 0, len(raw_lines)
    while preamble < n and (not raw_lines[preamble].strip() or raw_lines[preamble].lstrip().startswith("#")):
        preamble += 1
    sample_lines = [ln for ln in raw_lines[preamble : preamble + 40] if ln.strip() and not ln.lstrip().startswith("#")]
    if not sample_lines:
        return preamble, ("\t" if suffix == ".tsv" else ",")
    candidates = ["\t", ",", ";", "|"] if suffix == ".tsv" else [",", "\t", ";", "|"]
    best_delim, best_score, best_mode = candidates[0], (-1, -1.0, False), 1
    for delim in candidates:
        counts = []
        for ln in sample_lines[:25]:
            try:
                counts.append(len(next(csv.reader([ln], delimiter=delim))))
            except csv.Error:
                counts.append(ln.count(delim) + 1)
        multi = [c for c in counts if c >= 2]
        if not multi:
            continue
        mode_c, freq = Counter(multi).most_common(1)[0]
        score = (
            1 if freq >= 2 or len(sample_lines) == 1 else 0,
            freq / max(len(counts), 1) + (0.05 if delim == "\t" and suffix == ".tsv" else 0.0),
            counts[0] == mode_c,
        )
        if score > best_score:
            best_score, best_delim, best_mode = score, delim, mode_c
    if best_mode >= 2:
        while preamble < n:
            s = raw_lines[preamble].strip()
            if not s or s.startswith("#"):
                preamble += 1
                continue
            try:
                cols = len(next(csv.reader([raw_lines[preamble]], delimiter=best_delim)))
            except csv.Error:
                cols = raw_lines[preamble].count(best_delim) + 1
            if cols < 2 and preamble + 1 < n:
                preamble += 1
            else:
                break
    return preamble, best_delim


def _col_index(ref: str) -> int:
    letters = "".join(ch for ch in ref if ch.isalpha()).upper()
    idx = 0
    for ch in letters:
        idx = idx * 26 + (ord(ch) - 64)
    return max(idx - 1, 0)


def _xlsx_sheet_map(zf: zipfile.ZipFile) -> list[tuple[str, str]]:
    wb = ET.fromstring(zf.read("xl/workbook.xml"))
    rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
    rid_to_target = {r.attrib["Id"]: r.attrib["Target"].lstrip("/") for r in rels}
    sheets = []
    for sh in wb.findall(".//m:sheets/m:sheet", _XLSX_NS):
        name = sh.attrib["name"]
        rid = sh.attrib.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
        target = rid_to_target.get(rid, "")
        if target and not target.startswith("xl/"):
            target = "xl/" + target
        if target in zf.namelist():
            sheets.append((name, target))
    return sheets


def read_xlsx_sheets(path: Path) -> list[str]:
    with zipfile.ZipFile(path, "r") as zf:
        return [name for name, _ in _xlsx_sheet_map(zf)]


def read_xlsx_rows(path: Path, sheet_name: str | None = None) -> tuple[list[str], list[list[str]]]:
    """Pure-stdlib .xlsx reader returning (header, data_rows); marks uncached formulas explicitly."""
    with zipfile.ZipFile(path, "r") as zf:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            sst = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in sst.findall("m:si", _XLSX_NS):
                shared.append("".join(t.text or "" for t in si.findall(".//m:t", _XLSX_NS)))
        smap = _xlsx_sheet_map(zf)
        if not smap:
            raise ValueError(f"{path.name}: no worksheets found")
        target = next((t for n, t in smap if n == sheet_name), None) if sheet_name else smap[0][1]
        if not target:
            raise ValueError(f"{path.name}: sheet {sheet_name!r} not found (available: {[n for n, _ in smap]})")
        root = ET.fromstring(zf.read(target))
        grid: list[list[str]] = []
        for row_el in root.findall(".//m:sheetData/m:row", _XLSX_NS):
            cells: dict[int, str] = {}
            for c in row_el.findall("m:c", _XLSX_NS):
                ci = _col_index(c.attrib.get("r", "A1"))
                ctype = c.attrib.get("t")
                f_el = c.find("m:f", _XLSX_NS)
                v_el = c.find("m:v", _XLSX_NS)
                is_el = c.find("m:is", _XLSX_NS)
                if ctype == "s" and v_el is not None and v_el.text is not None:
                    val = shared[int(v_el.text)]
                elif ctype == "inlineStr" and is_el is not None:
                    val = "".join(t.text or "" for t in is_el.findall(".//m:t", _XLSX_NS))
                elif v_el is not None and v_el.text is not None:
                    val = v_el.text
                elif f_el is not None:
                    val = "missing_cached_formula_value"
                else:
                    val = ""
                cells[ci] = val
            if cells:
                width = max(cells) + 1
                grid.append([cells.get(i, "") for i in range(width)])
        if not grid:
            return [], []
        header = [h.strip() for h in grid[0]]
        width = len(header)
        data = [r + [""] * max(0, width - len(r)) for r in grid[1:]]
        return header, data
