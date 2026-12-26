#!/usr/bin/env python3
"""Pure-stdlib encoding, BOM/mojibake, and delimiter/preamble probe helpers."""
from __future__ import annotations
import csv
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

MOJIBAKE_RE = re.compile(r"(?:Ã[\x80-\xbf]|Â[\x80-\xbf]|ï»¿|â€[™œž¦“”])")
CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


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
        for enc, label in (("utf-8", "utf-8"), ("gb18030", "gb18030"), ("cp1252", "latin-1"), ("latin-1", "latin-1")):
            try:
                text, detected = raw_bytes.decode(enc), label
                break
            except UnicodeDecodeError:
                continue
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
