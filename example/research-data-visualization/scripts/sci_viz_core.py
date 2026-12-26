#!/usr/bin/env python3
"""Core I/O, typing, statistics and contract helpers for the
research-data-visualization Skill.

The module intentionally keeps all scientific decisions explicit: missing values,
declared sentinels, invalid numeric cells and outliers are counted, never silently
imputed or dropped.  It is pure Python + pandas/NumPy/SciPy and has no R dependency.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import shutil
import sqlite3
import tempfile
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd

try:  # SciPy is part of the Scientific Python stack and is required for inference.
    from scipy import stats as _scipy_stats
except Exception as _exc:  # pragma: no cover - surfaced as an explicit error later
    _scipy_stats = None
    SCIPY_IMPORT_ERROR = f"{type(_exc).__name__}: {_exc}"
else:
    SCIPY_IMPORT_ERROR = ""

SKILL_NAME = "research-data-visualization"
SKILL_VERSION = "1.0.0"

MISSING_TOKENS_DEFAULT = {"", "na", "n/a", "nan", "null", "none", ".", "nil", "missing"}
SUPPORTED_SUFFIXES = {".csv", ".tsv", ".txt", ".data", ".dat", ".json", ".xlsx", ".xls", ".sqlite", ".sqlite3", ".db", ".sql"}
CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


# --------------------------------------------------------------------------------------
# Small utilities
# --------------------------------------------------------------------------------------
def is_cjk(text: Any) -> bool:
    return bool(CJK_RE.search(str(text or "")))


def clean_str(value: Any) -> str:
    return "" if value is None else str(value).strip()


def humanize_column(name: str) -> str:
    name = re.sub(r"^__+", "", str(name))
    name = name.replace("_", " ").replace("-", " ")
    name = re.sub(r"\s+", " ", name).strip()
    if not name:
        return "value"
    return name[0].upper() + name[1:] if name[0].isalpha() else name


def safe_slug(value: Any, default: str = "figure") -> str:
    text = unicodedata.normalize("NFKC", clean_str(value))
    text = re.sub(r"[^0-9A-Za-z_\-]+", "-", text.replace(" ", "-")).strip("-")
    return text[:80] or default


def format_number(value: Any, digits: int = 4) -> str:
    """Compact human-readable number for captions and reports."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "NA"
    if not math.isfinite(v):
        return "NA"
    av = abs(v)
    if av == 0:
        return "0"
    if av >= 1e5 or av < 1e-3:
        return f"{v:.{max(1, digits - 1)}e}"
    s = f"{v:.{digits}g}"
    if "e" not in s:
        return s
    return f"{v:.{max(1, digits - 1)}e}"


def format_p(value: Any) -> str:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "NA"
    if not math.isfinite(v):
        return "NA"
    if v < 1e-4:
        return f"{v:.2e}"
    if v < 0.001:
        return f"{v:.5f}"
    return f"{v:.4f}"


def wrap_mixed(text: Any, width: int) -> str:
    """Wrap text without breaking English words; works for CJK too."""
    text = str(text or "").strip()
    if not text:
        return ""
    out: list[str] = []
    line = ""
    # CJK characters count roughly twice; English words stay intact.
    tokens = re.findall(r"[A-Za-z0-9_.%+\-]+|\s+|.", text)
    for tok in tokens:
        if tok.isspace():
            if line:
                line += " "
            continue
        limit = width * 2
        if sum(2 if ord(ch) > 127 else 1 for ch in line + tok) > limit and line:
            out.append(line.rstrip())
            line = tok
        else:
            line += tok
    if line.strip():
        out.append(line.rstrip())
    return "\n".join(out)


def balanced_wrap(text: Any, max_units: int) -> str:
    """Wrap text into balanced lines using display width (CJK = 2, Latin = 1).

    This avoids the common "one orphan character on the second title line" problem
    while still keeping Latin words intact.
    """
    text = str(text or "").strip()
    if not text or max_units <= 4:
        return text
    # Tokens: Latin/number/unit words, whitespace, or individual CJK characters.
    tokens = re.findall(r"[A-Za-z0-9_.%+\-/]+|\s+|.", text)
    # Merge CJK punctuation and ordinary characters into single-character tokens.
    def width(tok: str) -> int:
        return sum(2 if ord(ch) > 127 else 1 for ch in tok)

    atoms: list[str] = []
    for tok in tokens:
        if not tok:
            continue
        if tok.isspace():
            if atoms:
                atoms[-1] = atoms[-1] + " "
            continue
        if width(tok) > max_units:
            # Extremely long word: split character-wise so it can still fit.
            for ch in tok:
                atoms.append(ch)
        else:
            atoms.append(tok)
    if not atoms:
        return text
    if sum(width(a) for a in atoms) <= max_units:
        return "".join(atoms).strip()
    # Dynamic programming over token boundaries.  Cost = squared slack per line,
    # with a small line count penalty to avoid gratuitous extra lines.
    n = len(atoms)
    widths = [width(a) for a in atoms]
    prefix = [0]
    for w in widths:
        prefix.append(prefix[-1] + w)
    INF = 10**12
    dp = [INF] * (n + 1)
    prev = [-1] * (n + 1)
    dp[0] = 0.0
    for i in range(1, n + 1):
        # candidate line = atoms[j:i]
        for j in range(i - 1, -1, -1):
            line_w = prefix[i] - prefix[j]
            if line_w > max_units and j < i - 1:
                break
            # Do not start a line with a dangling space; keep words intact by token design.
            seg = "".join(atoms[j:i]).strip()
            if not seg:
                continue
            w = width(seg)
            slack = max_units - w
            cost = dp[j] + slack * slack + (0.25 if slack == max_units else 0)
            if cost < dp[i]:
                dp[i] = cost
                prev[i] = j
    if prev[n] < 0:
        return text
    lines: list[str] = []
    i = n
    while i > 0:
        j = prev[i]
        lines.append("".join(atoms[j:i]).strip())
        i = j
    lines.reverse()
    return "\n".join(lines)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def stable_sha256_json(obj: Any) -> str:
    payload = json.dumps(to_jsonable(obj), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def to_jsonable(obj: Any) -> Any:
    """Recursively convert pandas/numpy values and NaN/Inf to JSON-safe values."""
    if obj is None:
        return None
    if isinstance(obj, (str, bool, int)):
        return obj
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        val = float(obj)
        return val if math.isfinite(val) else None
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, (pd.Timestamp, datetime)):
        try:
            if pd.isna(obj):
                return None
        except Exception:
            pass
        return obj.isoformat()
    if isinstance(obj, (np.datetime64,)):
        try:
            return pd.Timestamp(obj).isoformat()
        except Exception:
            return None
    if isinstance(obj, (pd.Timedelta,)):
        return str(obj)
    if isinstance(obj, (np.ndarray,)):
        return [to_jsonable(v) for v in obj.tolist()]
    if isinstance(obj, (pd.Series,)):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (pd.DataFrame,)):
        return {str(k): to_jsonable(v) for k, v in obj.to_dict(orient="list").items()}
    if isinstance(obj, Mapping):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [to_jsonable(v) for v in obj]
    if isinstance(obj, Path):
        return str(obj)
    try:
        if pd.isna(obj):
            return None
    except Exception:
        pass
    return str(obj)


def write_json(path: Path, obj: Any, indent: int = 1) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(to_jsonable(obj), ensure_ascii=False, indent=indent, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def read_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_csv(path: Path, frame: pd.DataFrame, index: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=index, encoding="utf-8")


def write_tsv(path: Path, frame: pd.DataFrame, index: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, sep="\t", index=index, encoding="utf-8")


def copy_text(src: Path, dst: Path) -> bool:
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        return True
    except Exception:
        return False


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def md_escape(value: Any) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ")


# --------------------------------------------------------------------------------------
# Case / task / contract
# --------------------------------------------------------------------------------------
def load_case(path: str | Path) -> dict:
    path = Path(path)
    data = read_json(path)
    if isinstance(data, dict) and isinstance(data.get("case"), dict):
        data = data["case"]
    if not isinstance(data, dict):
        raise ValueError(f"case.json must contain a JSON object: {path}")
    return data


def case_id_of(case: Mapping) -> str:
    for key in ("case_id", "caseId", "id"):
        value = case.get(key)
        if value not in (None, ""):
            return str(value)
    return "UNKNOWN-CASE"


def task_text_of(case: Mapping, task_path: str | Path | None = None) -> str:
    parts: list[str] = []
    for key in ("task_instruction", "task", "question", "prompt", "instruction", "description", "objective"):
        value = case.get(key)
        if value:
            parts.append(str(value))
    if not parts and task_path:
        p = Path(task_path)
        if p.is_file():
            parts.append(p.read_text(encoding="utf-8-sig"))
    return "\n".join(p for p in parts if p).strip()


def output_contract_of(case: Mapping) -> dict:
    raw = case.get("output_contract") or case.get("outputContract") or {}
    if isinstance(raw, list):
        raw = {str(k): "" for k in raw}
    if not isinstance(raw, dict):
        return {}
    return {str(k): ("" if v is None else str(v)) for k, v in raw.items()}


def load_data_dictionary(case: Mapping) -> dict:
    raw = case.get("data_dictionary") or case.get("dataDictionary") or case.get("dictionary") or {}
    if isinstance(raw, dict):
        # Public-interface dictionary files sometimes wrap the per-column
        # mapping in a columns/fields/variables envelope.
        for envelope in ("columns", "fields", "variables", "data_dictionary"):
            if isinstance(raw.get(envelope), (dict, list)):
                raw = raw[envelope]
                break
    if isinstance(raw, list):
        out = {}
        for item in raw:
            if isinstance(item, dict):
                name = item.get("name") or item.get("column") or item.get("field")
                if name:
                    out[str(name)] = item
        raw = out
    if not isinstance(raw, dict):
        return {}
    result: dict[str, dict] = {}
    for name, spec in raw.items():
        if isinstance(spec, str):
            spec = {"label": spec}
        if not isinstance(spec, dict):
            spec = {}
        result[str(name)] = dict(spec)
    return result


# --------------------------------------------------------------------------------------
# Dataset resolution and loading
# --------------------------------------------------------------------------------------
@dataclass
class DataBundle:
    case: dict
    raw: pd.DataFrame
    df: pd.DataFrame
    columns: dict[str, dict]
    quality: dict
    provenance: dict
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    task_text: str = ""
    dictionary: dict = field(default_factory=dict)

    @property
    def row_count(self) -> int:
        return len(self.raw)

    def label(self, column: str) -> str:
        spec = self.columns.get(column, {})
        return str(spec.get("label") or humanize_column(column))

    def unit(self, column: str) -> str:
        return str(self.columns.get(column, {}).get("unit") or "")

    def kind(self, column: str) -> str:
        return str(self.columns.get(column, {}).get("kind") or "text")

    def axis_label(self, column: str, include_unit: bool = True) -> str:
        label = self.label(column)
        unit = self.unit(column)
        if include_unit and unit and unit.lower() not in label.lower():
            return f"{label} ({unit})"
        return label

    def continuous_columns(self) -> list[str]:
        return [c for c, s in self.columns.items() if s.get("kind") == "continuous"]

    def categorical_columns(self) -> list[str]:
        return [c for c, s in self.columns.items() if s.get("kind") in ("categorical", "ordinal")]

    def temporal_columns(self) -> list[str]:
        return [c for c, s in self.columns.items() if s.get("kind") == "temporal"]


def _normalise_dataset_refs(case: Mapping) -> tuple[list[str], dict | None, list[dict] | None, dict]:
    """Return (file refs, dataset spec, inline rows, extra info)."""
    dataset = case.get("dataset")
    if dataset is None:
        dataset = case.get("data")
    if dataset is None:
        dataset = case.get("table")
    specs: list[dict] = []
    if isinstance(dataset, str):
        specs = [{"path": dataset}]
    elif isinstance(dataset, list):
        specs = [x if isinstance(x, dict) else {"path": x} for x in dataset]
    elif isinstance(dataset, dict):
        specs = [dataset]
    elif dataset is not None:
        specs = [{"value": dataset}]

    refs: list[str] = []
    rows: list[dict] | None = None
    for spec in specs:
        for key in ("rows", "records", "data"):
            val = spec.get(key)
            if isinstance(val, list):
                rows = val
                break
        if rows is not None:
            break
        for key in ("path", "file", "filepath", "csv_path", "tsv_path", "json_path",
                    "sqlite_path", "database_path", "db_path"):
            val = spec.get(key)
            if isinstance(val, str) and val.strip():
                refs.append(val.strip())
                break
    extra_spec = specs[0] if specs else {}
    # A list of file refs without a dataset wrapper.
    if not refs and not rows:
        for key in ("data_path", "dataset_path", "data_file", "input_file", "file"):
            val = case.get(key)
            if isinstance(val, str) and val.strip():
                refs.append(val.strip())
                break
    # A list of table descriptions.
    if not refs and not rows:
        for key in ("tables", "files", "inputs"):
            val = case.get(key)
            if isinstance(val, list):
                for item in val:
                    if isinstance(item, str):
                        refs.append(item)
                    elif isinstance(item, dict):
                        for kk in ("path", "file", "filepath", "csv_path", "sqlite_path", "database_path"):
                            if isinstance(item.get(kk), str):
                                refs.append(item[kk])
                if refs:
                    break
    return refs, extra_spec, rows, {"specs": specs}


def _candidate_bases(case_dir: Path) -> list[Path]:
    bases: list[Path] = []
    for b in [case_dir, case_dir / "input", case_dir.parent / "input", case_dir.parent,
              Path.cwd(), Path.cwd() / "input", Path("/input"), Path("/app/input"), Path("/app/work")]:
        if b not in bases:
            bases.append(b)
    for parent in case_dir.parents:
        for b in (parent / "input", parent):
            if b not in bases:
                bases.append(b)
    return bases


def resolve_path(ref: str, case_dir: Path) -> tuple[Path | None, list[str]]:
    attempted: list[str] = []
    ref_path = Path(ref)
    if ref_path.is_absolute():
        attempted.append(str(ref_path))
        if ref_path.is_file():
            return ref_path, attempted
        if ref_path.is_dir():
            for p in sorted(ref_path.iterdir()):
                if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES:
                    return p, attempted
    bases = _candidate_bases(case_dir)
    for base in bases:
        for cand in (base / ref_path, base / ref_path.name):
            attempted.append(str(cand))
            if cand.is_file():
                return cand, attempted
            if cand.is_dir():
                for p in sorted(cand.iterdir()):
                    if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES:
                        return p, attempted
    # Bounded recursive lookup by basename under nearby input roots.
    name = ref_path.name
    seen: set[str] = set()
    for base in bases:
        if str(base) in seen:
            continue
        seen.add(str(base))
        root = base / "input" if (base / "input").is_dir() else base
        try:
            for hit in sorted(root.rglob(name)):
                try:
                    depth = len(hit.relative_to(root).parts)
                except ValueError:
                    continue
                if hit.is_file() and depth <= 5:
                    attempted.append(str(hit))
                    return hit, attempted
        except OSError:
            continue
    return None, attempted


# Material files in the current public interface are a role -> path
# mapping (for example {"data": "materials/concrete.sqlite",
# "dictionary": "materials/dictionary.json"}). Older cases used a
# top-level dataset path. Keep both interfaces explicit: a dictionary
# file is never mistaken for the analysed table, and a work-order file is
# never read as data.
MATERIAL_DICT_HINTS = ("dict", "dictionary", "schema", "semantic", "字段", "字典", "变量说明")
MATERIAL_WORK_HINTS = ("task", "workorder", "work_order", "instruction", "rule", "说明", "工作单", "任务")
MATERIAL_DATA_HINTS = ("data", "dataset", "table", "csv", "tsv", "sqlite", "sql", "db", "数据", "表")


def _material_entries(case: Mapping) -> list[tuple[str, str]]:
    raw = case.get("materials")
    if raw is None:
        raw = case.get("inputs")
    if raw is None:
        raw = case.get("material")
    entries: list[tuple[str, str]] = []

    def add(role: Any, value: Any) -> None:
        if isinstance(value, str) and value.strip():
            entries.append((str(role or ""), value.strip()))
        elif isinstance(value, Mapping):
            path = None
            for key in ("path", "file", "filepath", "src", "uri"):
                if isinstance(value.get(key), str) and value[key].strip():
                    path = value[key].strip()
                    break
            if path:
                entries.append((str(role or value.get("role") or ""), path))
        elif isinstance(value, (list, tuple)):
            for item in value:
                add(role, item)

    if isinstance(raw, Mapping):
        for role, value in raw.items():
            add(role, value)
    elif isinstance(raw, (list, tuple)):
        for i, value in enumerate(raw):
            add(f"item_{i}", value)
    elif isinstance(raw, str):
        add("data", raw)
    return entries


def resolve_case_materials(case: Mapping, case_dir: Path) -> dict:
    """Resolve materials into data, dictionary and work-order files."""
    info: dict[str, Any] = {
        "data": None, "dictionary": None, "workorder": None,
        "entries": [], "notes": [],
    }
    def _resolve_material(ref: str) -> Path | None:
        ref_path = Path(ref)
        candidates: list[Path] = []
        if ref_path.is_absolute():
            candidates.append(ref_path)
        else:
            for base in (case_dir, case_dir / "input", case_dir.parent / "input",
                         case_dir.parent, Path("/input"), Path("/app/input")):
                candidates.append(base / ref)
                candidates.append(base / ref_path.name)
        for cand in candidates:
            try:
                if cand.is_file():
                    return cand
            except OSError:
                continue
        return None

    for role, ref in _material_entries(case):
        path = _resolve_material(ref)
        if path is None:
            info["notes"].append(f"Material reference did not resolve: {role}={ref}")
            continue
        role_low = role.casefold()
        name_low = path.name.casefold()
        suffix = path.suffix.lower()
        is_dict = (any(h in role_low for h in MATERIAL_DICT_HINTS)
                   or any(h in name_low for h in ("dict", "dictionary", "schema", "字段", "字典")))
        is_work = (any(h in role_low for h in MATERIAL_WORK_HINTS)
                   or any(h in name_low for h in ("task", "workorder", "work_order", "工作单")))
        is_data = suffix in SUPPORTED_SUFFIXES and not (
            suffix in {".md", ".yaml", ".yml"} or is_dict or is_work)
        if is_dict and suffix in {".json", ".yaml", ".yml"}:
            info["dictionary"] = info["dictionary"] or path
        elif is_work and suffix in {".md", ".txt", ".yaml", ".yml", ".json"}:
            info["workorder"] = info["workorder"] or path
        elif is_data or any(h in role_low for h in MATERIAL_DATA_HINTS):
            if info["data"] is None or role_low in ("data", "dataset", "table"):
                info["data"] = path
        info["entries"].append({"role": role, "ref": ref, "resolved": str(path),
                                "kind": "dictionary" if is_dict else "workorder" if is_work else "data" if is_data else "unknown"})
    return info


def _read_csv_raw(path: Path, spec: dict | None = None) -> tuple[pd.DataFrame, str, str]:
    spec = spec or {}
    text = None
    encoding_used = "utf-8-sig"
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            text = path.read_text(encoding=encoding)
            encoding_used = encoding
            break
        except (UnicodeDecodeError, LookupError):
            continue
    if text is None:
        raise ValueError(f"Could not decode {path}")
    sample = "\n".join(text.splitlines()[:20])
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
        delimiter = dialect.delimiter
    except csv.Error:
        pass
    # Keep every value exactly as text; table typing is done explicitly below.
    header = spec.get("header", spec.get("has_header", True))
    header = not (header is False or str(header).lower() in ("false", "no", "0", "none"))
    names = spec.get("columns") if header is False else None
    try:
        df = pd.read_csv(io.StringIO(text), sep=delimiter, dtype=object, keep_default_na=False,
                         na_filter=False, header=(0 if header else None), names=names)
    except Exception:
        if delimiter != "\t":
            df = pd.read_csv(io.StringIO(text), sep="\t", dtype=object, keep_default_na=False,
                             na_filter=False, header=(0 if header else None), names=names)
        else:
            raise
    return df, delimiter, encoding_used


def _read_excel_raw(path: Path, spec: dict) -> pd.DataFrame:
    sheet = spec.get("sheet") or spec.get("sheet_name") or 0
    return pd.read_excel(path, sheet_name=sheet, dtype=object)


def _read_json_table(path: Path) -> pd.DataFrame:
    data = read_json(path)
    if isinstance(data, dict):
        if isinstance(data.get("rows"), list):
            return pd.DataFrame(data["rows"], columns=data.get("columns"))
        if isinstance(data.get("data"), list):
            return pd.DataFrame(data["data"])
        # Dict of columns -> DataFrame only if all values are lists/scalars.
        if data and all(isinstance(v, list) for v in data.values()):
            return pd.DataFrame(data)
    if isinstance(data, list):
        if data and isinstance(data[0], dict):
            return pd.DataFrame(data)
        return pd.DataFrame({"value": data})
    raise ValueError(f"Unsupported JSON table shape: {path}")


def _sqlite_table_choice(con: sqlite3.Connection, spec: dict, dictionary: Mapping) -> tuple[str, str | None]:
    tables = [r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name"
    )]
    if not tables:
        raise ValueError("SQLite database contains no user tables")
    query = spec.get("sql") or spec.get("query") or spec.get("sql_query")
    if isinstance(query, str) and query.strip():
        return tables[0], query.strip()
    wanted = spec.get("table") or spec.get("table_name") or spec.get("sqlite_table")
    if isinstance(wanted, str) and wanted in tables:
        return wanted, None
    if isinstance(wanted, str) and wanted:
        # Case-insensitive fallback.
        for t in tables:
            if t.lower() == wanted.lower():
                return t, None
    if len(tables) == 1:
        return tables[0], None
    # Choose the table with the most overlap with the data dictionary, then the largest.
    best = None
    for t in tables:
        try:
            cols = [r[1] for r in con.execute(f'PRAGMA table_info("{t}")')]
            rows = con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
        except Exception:
            cols, rows = [], 0
        overlap = len(set(cols) & set(dictionary.keys()))
        score = (overlap, rows)
        if best is None or score > best[0]:
            best = (score, t)
    return best[1], None


def _read_sqlite_raw(path: Path, spec: dict, dictionary: Mapping) -> tuple[pd.DataFrame, dict]:
    uri_path = path.resolve().as_posix()
    # Percent-encode spaces but preserve the drive/UNC separators and colon.
    from urllib.parse import quote
    uri = "file:" + quote(uri_path, safe="/:") + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    try:
        table, query = _sqlite_table_choice(con, spec, dictionary)
        if query:
            df = pd.read_sql_query(query, con)
            return df, {"table": table, "query": query, "engine": "sqlite", "mode": "read-only"}
        df = pd.read_sql_query(f'SELECT * FROM "{table}"', con)
        return df, {"table": table, "query": f'SELECT * FROM "{table}"', "engine": "sqlite", "mode": "read-only"}
    finally:
        con.close()


def _read_sql_dump_raw(path: Path, spec: dict, dictionary: Mapping) -> tuple[pd.DataFrame, dict]:
    """Read an SQL text dump in memory (public-interface sqlite examples)."""
    sql = path.read_text(encoding="utf-8-sig", errors="replace")
    con = sqlite3.connect(":memory:")
    try:
        con.executescript(sql)
        table, query = _sqlite_table_choice(con, spec, dictionary)
        if query:
            df = pd.read_sql_query(query, con)
            return df, {"table": table, "query": query, "engine": "sqlite-sql-dump",
                        "mode": "in-memory"}
        df = pd.read_sql_query(f'SELECT * FROM "{table}"', con)
        return df, {"table": table, "query": f'SELECT * FROM "{table}"',
                    "engine": "sqlite-sql-dump", "mode": "in-memory"}
    finally:
        con.close()


def _scan_data_files(case_dir: Path) -> list[Path]:
    candidates: list[Path] = []
    for base in [case_dir, case_dir / "input", Path("/input"), Path("/input/data"), Path.cwd() / "input"]:
        try:
            if not base.is_dir():
                continue
            for p in sorted(base.iterdir()):
                if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES:
                    candidates.append(p)
        except OSError:
            continue
    return candidates


def normalise_missing_token(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip().casefold()


def _tokens_match_scalar(value: Any, tokens: set[str], allow_numeric: bool = True) -> bool:
    """Return True when a scalar matches a declared token (string or numeric)."""
    if value is None or not tokens:
        return False
    if isinstance(value, str):
        return normalise_missing_token(value) in tokens
    if isinstance(value, bool):
        return False
    try:
        if pd.isna(value):
            return False
    except Exception:
        pass
    if allow_numeric:
        try:
            fval = float(value)
        except (TypeError, ValueError):
            return False
        for tok in tokens:
            try:
                if math.isfinite(float(tok)) and float(tok) == fval:
                    return True
            except (TypeError, ValueError):
                continue
    return False


def _raw_missing_scalar(value: Any, tokens: set[str]) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return normalise_missing_token(value) in tokens
    try:
        if pd.isna(value):
            return True
    except Exception:
        pass
    return _tokens_match_scalar(value, tokens)


def _scalar_to_string(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        if value.is_integer():
            return str(int(value))
        return str(value)
    if isinstance(value, (np.integer,)):
        return str(int(value))
    if isinstance(value, (np.floating,)):
        v = float(value)
        if not math.isfinite(v):
            return None
        return str(int(v)) if v.is_integer() else str(v)
    if isinstance(value, (pd.Timestamp, datetime)):
        return value
    if pd.isna(value):
        return None
    return value


def _effective_missing_tokens(spec: dict, global_missing: Iterable[str]) -> set[str]:
    tokens = {normalise_missing_token(t) for t in global_missing}
    for key in ("missing_values", "missing", "null_values", "na_values", "sentinels", "sentinel_values"):
        val = spec.get(key)
        if isinstance(val, str):
            tokens.add(normalise_missing_token(val))
        elif isinstance(val, (list, tuple, set)):
            tokens.update(normalise_missing_token(v) for v in val)
    return tokens


def _parse_numeric(series: pd.Series) -> tuple[pd.Series, int, int]:
    """Return numeric series, count of invalid strings, count of non-finite values."""
    before_missing = series.isna()
    numeric = pd.to_numeric(series, errors="coerce")
    nonfinite = pd.Series(False, index=series.index)
    if len(numeric):
        nonfinite = (~np.isfinite(numeric.to_numpy(dtype=float, na_value=np.nan))) & numeric.notna()
    invalid = numeric.isna() & (~before_missing) & (~nonfinite)
    # Values that were finite but coerced: coerce to NaN.
    numeric = numeric.where(np.isfinite(numeric), np.nan)
    return numeric.astype(float), int(invalid.sum()), int(nonfinite.sum())


def _infer_kind(name: str, series: pd.Series, spec: dict) -> str:
    declared = clean_str(spec.get("type") or spec.get("dtype") or spec.get("variable_type")).lower()
    if declared:
        if declared in {"continuous", "numeric", "quantitative", "float", "double", "integer", "int", "number",
                        "连续", "连续型", "数值", "数值型", "定量"}:
            return "continuous"
        if declared in {"categorical", "category", "nominal", "factor", "boolean", "bool", "string", "discrete",
                        "分类", "类别", "离散", "定类", "字符串", "布尔"}:
            return "categorical"
        if declared in {"ordinal", "ordered", "有序", "序数"}:
            return "ordinal"
        if declared in {"temporal", "date", "datetime", "time", "timestamp", "时间", "日期", "时间序列", "时间型"}:
            return "temporal"
        if declared in {"key", "id", "identifier", "标识", "编号", "主键"}:
            return "key"
        if declared in {"text", "free_text", "文本"}:
            return "text"
    values = series.dropna()
    if values.empty:
        return "categorical"
    name_l = name.lower()
    # Time-like strings.
    sample = values.astype(str).head(50)
    if sample.map(lambda s: bool(re.match(r"^\d{4}-\d{1,2}-\d{1,2}([ T]\d{1,2}:\d{2})?", s))).mean() >= 0.8:
        return "temporal"
    numeric = pd.to_numeric(values, errors="coerce")
    numeric_ratio = float(numeric.notna().mean())
    unique = values.astype(str).nunique()
    # Identifier / key heuristics.
    if name_l in {"id", "index", "row", "row_id", "record_id"} or name_l.endswith("_id") or name_l.startswith("id_"):
        return "key"
    if unique == len(values) and re.search(r"(^|_)(id|key|code)(_|$)", name_l):
        return "key"
    # Numeric codes used as labels in common grouped datasets.
    group_words = ("class", "group", "species", "variety", "cultivar", "category", "type", "label", "target", "treatment", "site")
    if numeric_ratio >= 0.9 and any(w in name_l for w in group_words) and unique <= 20:
        # Keep the numeric channel for plotting but treat the values as labels.
        if "strength" in name_l or "yield" in name_l or "value" in name_l:
            return "continuous"
        return "categorical"
    if numeric_ratio >= 0.85:
        return "continuous"
    if unique <= max(12, len(values) // 5) or unique <= 50:
        return "categorical"
    return "text"


def _sort_categories(values: Iterable[Any], allowed: Sequence[Any] | None, kind: str) -> list[str]:
    vals = [str(v) for v in values if v is not None and str(v) != ""]
    uniq: list[str] = []
    seen: set[str] = set()
    for v in vals:
        if v not in seen:
            uniq.append(v)
            seen.add(v)
    if allowed:
        order = [str(a) for a in allowed]
        ordered = [v for v in order if v in seen]
        ordered += [v for v in uniq if v not in set(ordered)]
        return ordered
    def key(v: str):
        try:
            return (0, float(v), v)
        except Exception:
            return (1, 0.0, v)
    if kind == "ordinal" or all(_is_number_string(v) for v in uniq):
        return sorted(uniq, key=key)
    return uniq


def _is_number_string(value: str) -> bool:
    try:
        return math.isfinite(float(str(value).strip()))
    except Exception:
        return False


def build_data_bundle(case: dict, case_dir: Path, task_text: str = "", case_path: str | None = None) -> DataBundle:
    case_dir = Path(case_dir)
    dictionary = load_data_dictionary(case)
    refs, spec, inline_rows, extra = _normalise_dataset_refs(case)
    dataset_spec = dict(spec) if isinstance(spec, dict) else {}
    warnings: list[str] = []
    notes: list[str] = []
    material_info = resolve_case_materials(case, case_dir)
    if material_info.get("dictionary"):
        try:
            file_dict_raw = read_json(Path(material_info["dictionary"]))
            file_dict = load_data_dictionary({"data_dictionary": file_dict_raw})
            dictionary = {**file_dict, **dictionary}
            if isinstance(case, dict):
                existing = case.get("data_dictionary") if isinstance(case.get("data_dictionary"), dict) else {}
                merged = {**existing}
                merged = {**file_dict, **merged}
                if merged:
                    case["data_dictionary"] = merged
        except Exception as exc:
            warnings.append(f"Dictionary material could not be read: {material_info['dictionary']}: {exc}")
    if material_info.get("workorder"):
        try:
            work_text = Path(material_info["workorder"]).read_text(encoding="utf-8-sig", errors="replace")
            if work_text.strip() and work_text.strip() not in (task_text or ""):
                task_text = (task_text or "").rstrip() + "\n\n" + work_text.strip() + "\n"
        except Exception as exc:
            warnings.append(f"Work-order material could not be read: {material_info['workorder']}: {exc}")
    if not refs and inline_rows is None and material_info.get("data"):
        refs = [str(material_info["data"])]
        dataset_spec = {"path": str(material_info["data"])}
        if isinstance(case, dict):
            case["dataset"] = {"path": str(material_info["data"]),
                               "name": (case.get("dataset") or {}).get("name") if isinstance(case.get("dataset"), dict) else None}
            case["dataset"] = {k: v for k, v in case["dataset"].items() if v is not None}
    for note_text in material_info.get("notes") or []:
        warnings.append(note_text)
    provenance: dict = {
        "case_id": case_id_of(case),
        "case_file": str(case_path) if case_path else None,
        "source": dict(case.get("source") or {}) if isinstance(case.get("source"), dict) else case.get("source"),
        "dataset_name": None,
        "path": None,
        "resolved_path": None,
        "table": None,
        "query": None,
        "kind": None,
        "sha256": None,
        "n_rows": None,
        "n_columns": None,
        "attempted_paths": [],
        "inline": False,
    }
    provenance["materials"] = {
        "data": str(material_info.get("data")) if material_info.get("data") else None,
        "dictionary": str(material_info.get("dictionary")) if material_info.get("dictionary") else None,
        "workorder": str(material_info.get("workorder")) if material_info.get("workorder") else None,
        "entries": material_info.get("entries") or [],
    }
    raw_df: pd.DataFrame | None = None
    source_kind = ""
    if inline_rows is not None:
        raw_df = pd.DataFrame(inline_rows, columns=(spec or {}).get("columns"))
        source_kind = "inline rows"
        provenance["inline"] = True
    elif refs:
        case_dir = Path(case_dir)
        ref = refs[0]
        path, attempted = resolve_path(ref, case_dir)
        provenance["attempted_paths"] = attempted
        if path is None:
            # Last resort: a single data file in the case directory.
            candidates = _scan_data_files(case_dir)
            if len(candidates) == 1:
                path = candidates[0]
                warnings.append(f"Declared dataset path was not found; used the only nearby data file: {path.name}")
            else:
                raise FileNotFoundError(
                    "Dataset path could not be resolved. Tried: " + "; ".join(attempted[:20])
                )
        provenance["path"] = ref
        provenance["resolved_path"] = str(path)
        provenance["kind"] = path.suffix.lower().lstrip(".")
        provenance["sha256"] = sha256_file(path)
        suffix = path.suffix.lower()
        if suffix in {".csv", ".tsv", ".txt", ".data", ".dat"}:
            raw_df, delimiter, encoding = _read_csv_raw(path, spec or {})
            provenance["delimiter"] = delimiter
            provenance["encoding"] = encoding
            source_kind = "delimited table"
        elif suffix in {".xlsx", ".xls"}:
            raw_df = _read_excel_raw(path, spec or {})
            source_kind = "Excel workbook"
        elif suffix == ".json":
            raw_df = _read_json_table(path)
            source_kind = "JSON table"
        elif suffix in {".sqlite", ".sqlite3", ".db"}:
            raw_df, dbmeta = _read_sqlite_raw(path, spec or {}, dictionary)
            provenance.update(dbmeta)
            source_kind = "SQLite query"
        elif suffix == ".sql":
            raw_df, dbmeta = _read_sql_dump_raw(path, spec or {}, dictionary)
            provenance.update(dbmeta)
            source_kind = "SQL text dump (in-memory SQLite)"
        else:
            raise ValueError(f"Unsupported dataset suffix: {suffix}")
    else:
        candidates = _scan_data_files(case_dir)
        if len(candidates) == 1:
            path = candidates[0]
            provenance["path"] = path.name
            provenance["resolved_path"] = str(path)
            provenance["kind"] = path.suffix.lower().lstrip(".")
            provenance["sha256"] = sha256_file(path)
            suffix = path.suffix.lower()
            if suffix in {".csv", ".tsv", ".txt", ".data", ".dat"}:
                raw_df, delimiter, encoding = _read_csv_raw(path, spec or {})
                provenance["delimiter"] = delimiter
                provenance["encoding"] = encoding
            elif suffix in {".xlsx", ".xls"}:
                raw_df = _read_excel_raw(path, spec or {})
            elif suffix == ".json":
                raw_df = _read_json_table(path)
            elif suffix in {".sqlite", ".sqlite3", ".db"}:
                raw_df, dbmeta = _read_sqlite_raw(path, spec or {}, dictionary)
                provenance.update(dbmeta)
            elif suffix == ".sql":
                raw_df, dbmeta = _read_sql_dump_raw(path, spec or {}, dictionary)
                provenance.update(dbmeta)
            source_kind = "auto-discovered nearby data file"
            warnings.append(f"No dataset field was supplied; using the only nearby data file: {path.name}")
        else:
            raise ValueError(
                "No dataset was provided and no unique nearby data file could be discovered. "
                "Declare dataset.path, dataset.rows, or provide a data file next to case.json."
            )
    if raw_df is None:
        raise ValueError("Failed to load a table from the case input")

    raw_df = raw_df.copy()
    raw_df.columns = [clean_str(c) for c in raw_df.columns]
    if any(not c for c in raw_df.columns):
        raw_df.columns = [f"column_{i+1}" if not c else c for i, c in enumerate(raw_df.columns)]
    if raw_df.columns.duplicated().any():
        warnings.append("Duplicate column names detected; pandas suffixing is retained and documented.")
    # Keep raw values (including their original missing markers) for the snapshot.
    raw_snapshot = raw_df.copy()
    # Normalised string/object frame for typed analysis.
    norm = raw_df.copy()
    norm = norm.replace({np.nan: None})
    # Remove leading/trailing whitespace on object values.
    for col in norm.columns:
        if norm[col].dtype == object:
            norm[col] = norm[col].map(lambda v: v.strip() if isinstance(v, str) else v)

    # Global missing markers are only used when they exactly match an empty-like token.
    global_missing = set(MISSING_TOKENS_DEFAULT)
    # Build typed columns.
    typed_cols: dict[str, pd.Series] = {}
    qc_cols: dict[str, pd.Series] = {}
    col_info: dict[str, dict] = {}
    quality_cols: dict[str, dict] = {}
    for col in norm.columns:
        spec = dictionary.get(col, {})
        if not isinstance(spec, dict):
            spec = {}
        tokens = _effective_missing_tokens(spec, global_missing)
        # Convert missing tokens to NaN per column. A sentinel is only removed when declared
        # in the dictionary for this column; no global guessing.
        def normalize_cell(v: Any, tokens: set[str] = tokens) -> Any:
            if v is None:
                return np.nan
            if isinstance(v, str):
                if normalise_missing_token(v) in tokens:
                    return np.nan
            if _tokens_match_scalar(v, tokens):
                return np.nan
            try:
                if pd.isna(v):
                    return np.nan
            except Exception:
                pass
            return v

        # Count declared sentinels before removal, without counting ordinary missing tokens twice.
        sentinel_tokens = set()
        for key in ("sentinels", "sentinel_values"):
            val = spec.get(key)
            if isinstance(val, str):
                sentinel_tokens.add(normalise_missing_token(val))
            elif isinstance(val, (list, tuple, set)):
                sentinel_tokens.update(normalise_missing_token(v) for v in val)
        sentinel_removed = 0
        if sentinel_tokens:
            sentinel_removed = int(norm[col].map(lambda v: _tokens_match_scalar(v, sentinel_tokens)).sum())
        missing_only_tokens = tokens - sentinel_tokens
        raw_missing = int(norm[col].map(lambda v: _raw_missing_scalar(v, missing_only_tokens)).sum())
        # Duplicate detection is done on the raw values after normalising only
        # missing markers, before numeric coercion/sentinel removal.  Otherwise
        # different raw records (e.g. "bad" and missing) would collapse into the
        # same NA and be falsely reported as exact duplicates.
        qc_cols[col] = norm[col].map(
            lambda v: np.nan if _raw_missing_scalar(v, missing_only_tokens)
            else (v.strip() if isinstance(v, str) else v)
        )
        values = norm[col].map(normalize_cell)
        kind = _infer_kind(col, values, spec)
        invalid_numeric = 0
        nonfinite = 0
        invalid_date = 0
        if kind == "continuous":
            typed, invalid_numeric, nonfinite = _parse_numeric(values)
            parsed_missing = int(typed.isna().sum())
        elif kind == "temporal":
            typed = pd.to_datetime(values, errors="coerce")
            invalid_date = int((typed.isna() & values.notna()).sum())
            parsed_missing = int(typed.isna().sum())
        elif kind in ("categorical", "ordinal"):
            typed = values.map(_scalar_to_string).map(lambda v: clean_str(v) if v is not None else np.nan)
            typed = typed.replace("", np.nan)
            parsed_missing = int(typed.isna().sum())
        else:
            typed = values.map(_scalar_to_string).map(lambda v: clean_str(v) if v is not None else np.nan)
            typed = typed.replace("", np.nan)
            parsed_missing = int(typed.isna().sum())
        typed_cols[col] = typed
        label = clean_str(spec.get("label") or spec.get("display_name") or spec.get("short_label") or humanize_column(col))
        unit = clean_str(spec.get("unit") or spec.get("units") or "")
        allowed = spec.get("allowed_values") or spec.get("allowedValues") or spec.get("levels")
        if isinstance(allowed, str):
            allowed = [a.strip() for a in re.split(r"[,;|]", allowed) if a.strip()]
        if not isinstance(allowed, list):
            allowed = []
        kind_out = kind
        if kind == "ordinal":
            kind_out = "ordinal"
        col_info[col] = {
            "name": col,
            "label": label,
            "unit": unit,
            "kind": kind_out,
            "declared_type": clean_str(spec.get("type") or spec.get("dtype")),
            "description": clean_str(spec.get("description") or spec.get("note") or ""),
            "allowed_values": [str(a) for a in allowed],
            "missing_tokens": sorted(tokens),
            "sentinels": sorted(sentinel_tokens),
        }
        # Value-level QC.
        uniq_nonnull = set(str(v) for v in typed.dropna().unique())
        outliers = {}
        if kind == "continuous":
            q1, q3 = typed.quantile(0.25), typed.quantile(0.75)
            iqr = q3 - q1
            low, high = q1 - 1.5 * iqr, q3 + 1.5 * iqr
            if iqr > 0:
                outliers = {
                    "rule": "1.5 x IQR",
                    "lower": float(low),
                    "upper": float(high),
                    "count": int(((typed < low) | (typed > high)).sum()),
                }
            else:
                outliers = {"rule": "1.5 x IQR", "lower": None, "upper": None, "count": 0}
        quality_cols[col] = {
            "raw_missing": raw_missing,
            "sentinel_removed": sentinel_removed,
            "invalid_numeric": invalid_numeric,
            "nonfinite": nonfinite,
            "invalid_date": invalid_date,
            "parsed_missing": parsed_missing,
            "missing_pct": (100.0 * parsed_missing / len(norm)) if len(norm) else 0.0,
            "unique": len(uniq_nonnull),
            "constant": bool(len(uniq_nonnull) <= 1),
            "high_cardinality": bool(kind in ("categorical", "ordinal", "text") and len(uniq_nonnull) > max(50, 0.5 * max(1, len(norm)))),
            "outliers": outliers,
            "allowed_violations": [
                str(v) for v in typed.dropna().unique() if allowed and str(v) not in {str(a) for a in allowed}
            ][:20],
        }
    df = pd.DataFrame(typed_cols, index=norm.index)
    # Duplicate and row-level QC on the normalised frame (missing values are comparable).
    try:
        qc_df = pd.DataFrame(qc_cols, index=norm.index)
        duplicate_count = int(qc_df.duplicated(keep="first").sum())
    except Exception:
        duplicate_count = 0
    # Category order / sample sizes.
    sample_sizes: dict[str, dict] = {}
    for col, info in col_info.items():
        if info["kind"] in ("categorical", "ordinal"):
            ordered = _sort_categories(df[col].dropna().tolist(), info.get("allowed_values"), info["kind"])
            sample_sizes[col] = {v: int((df[col].astype(str) == v).sum()) for v in ordered}
    # Group sizes by every plausible categorical (cap stored cardinality).
    group_sizes: dict[str, dict] = {}
    for col, info in col_info.items():
        if info["kind"] in ("categorical", "ordinal") and quality_cols[col]["unique"] <= 50:
            group_sizes[col] = sample_sizes.get(col, {})
    quality = {
        "n_rows": int(len(df)),
        "n_columns": int(df.shape[1]),
        "duplicate_rows": duplicate_count,
        "duplicate_rule": "Fully duplicated rows are retained by default and counted; no implicit deduplication or imputation is performed.",
        "missing_rule": "Per-column missing markers and explicitly declared sentinels are converted to missing; analysis figures use complete cases for their required fields and record excluded row ids.",
        "outlier_rule": "Outliers are flagged by the 1.5 x IQR rule and retained in all primary analyses unless the task explicitly declares a different rule.",
        "columns": quality_cols,
        "group_sizes": group_sizes,
        "constant_columns": [c for c, q in quality_cols.items() if q["constant"]],
        "high_cardinality_columns": [c for c, q in quality_cols.items() if q["high_cardinality"]],
        "column_order": list(col_info.keys()),
    }
    provenance.update({
        "n_rows": int(len(df)),
        "n_columns": int(df.shape[1]),
        "dataset_name": dataset_spec.get("name"),
        "source_kind": source_kind,
        "missing_markers_default": sorted(MISSING_TOKENS_DEFAULT),
        "source_sha256": provenance.get("sha256"),
    })
    return DataBundle(
        case=case,
        raw=raw_snapshot,
        df=df,
        columns=col_info,
        quality=quality,
        provenance=provenance,
        warnings=warnings,
        notes=notes,
        task_text=task_text,
        dictionary=dictionary,
    )


# --------------------------------------------------------------------------------------
# Group / statistics helpers
# --------------------------------------------------------------------------------------
def _as_float_array(series: pd.Series) -> np.ndarray:
    vals = pd.to_numeric(series, errors="coerce").to_numpy(dtype=float)
    return vals[np.isfinite(vals)]


def summarize_numeric(series: pd.Series) -> dict:
    arr = _as_float_array(series)
    n = int(arr.size)
    if n == 0:
        return {"n": 0, "mean": None, "sd": None, "se": None, "ci95": None, "median": None,
                "q1": None, "q3": None, "min": None, "max": None, "iqr": None}
    mean = float(np.mean(arr))
    sd = float(np.std(arr, ddof=1)) if n >= 2 else None
    se = float(sd / math.sqrt(n)) if sd is not None else None
    ci = None
    if se is not None and _scipy_stats is not None:
        try:
            ci = float(_scipy_stats.t.ppf(0.975, n - 1) * se)
        except Exception:
            ci = None
    q1, q3 = (float(x) for x in np.percentile(arr, [25, 75]))
    return {
        "n": n,
        "mean": mean,
        "sd": sd,
        "se": se,
        "ci95": ci,
        "ci95_lower": (mean - ci) if ci is not None else None,
        "ci95_upper": (mean + ci) if ci is not None else None,
        "median": float(np.median(arr)),
        "q1": q1,
        "q3": q3,
        "iqr": q3 - q1,
        "min": float(np.min(arr)),
        "max": float(np.max(arr)),
    }


def error_value(summary: dict, error_type: str) -> float | None:
    if error_type == "sd":
        return summary.get("sd")
    if error_type == "se":
        return summary.get("se")
    if error_type == "ci95":
        return summary.get("ci95")
    return None


def group_summaries(df: pd.DataFrame, x: str, y: str, order: list[str] | None = None) -> tuple[list[dict], list[str]]:
    sub = df[[x, y]].copy()
    sub = sub[sub[x].notna() & sub[y].notna()]
    labels = order or _sort_categories(sub[x].tolist(), None, "categorical")
    labels = [l for l in labels if (sub[x].astype(str) == l).any()]
    series = []
    for lab in labels:
        vals = sub.loc[sub[x].astype(str) == lab, y]
        s = summarize_numeric(vals)
        s["category"] = lab
        s["n"] = int(vals.notna().sum())
        series.append(s)
    return series, labels


def pairwise_comparisons(df: pd.DataFrame, x: str, y: str, order: list[str] | None = None) -> list[dict]:
    sub = df[[x, y]].copy()
    sub = sub[sub[x].notna() & sub[y].notna()]
    labels = order or _sort_categories(sub[x].tolist(), None, "categorical")
    labels = [l for l in labels if (sub[x].astype(str) == l).any()]
    out = []
    for i in range(len(labels)):
        for j in range(i + 1, len(labels)):
            a = _as_float_array(sub.loc[sub[x].astype(str) == labels[i], y])
            b = _as_float_array(sub.loc[sub[x].astype(str) == labels[j], y])
            if len(a) < 2 or len(b) < 2:
                out.append({"group_a": labels[i], "group_b": labels[j], "n_a": len(a), "n_b": len(b),
                            "method": None, "statistic": None, "p_value": None, "p_adj_bh": None})
                continue
            if _scipy_stats is None:
                out.append({"group_a": labels[i], "group_b": labels[j], "n_a": len(a), "n_b": len(b),
                            "method": None, "statistic": None, "p_value": None, "p_adj_bh": None})
                continue
            normal = all(len(g) >= 3 and _shapiro_p(g) >= 0.05 for g in (a, b))
            if normal:
                stat, p = _scipy_stats.ttest_ind(a, b, equal_var=False)
                method = "Welch two-sample t-test"
            else:
                stat, p = _scipy_stats.mannwhitneyu(a, b, alternative="two-sided")
                method = "Mann-Whitney U test"
            out.append({"group_a": labels[i], "group_b": labels[j], "n_a": len(a), "n_b": len(b),
                        "method": method, "statistic": _safe_float(stat), "p_value": _safe_float(p), "p_adj_bh": None})
    pvals = [o["p_value"] for o in out]
    adjusted = bh_fdr(pvals)
    for o, q in zip(out, adjusted):
        o["p_adj_bh"] = q
    return out


def _shapiro_p(arr: np.ndarray) -> float:
    if _scipy_stats is None or len(arr) < 3:
        return 1.0
    try:
        if len(arr) > 5000:
            arr = arr[:5000]
        if np.allclose(arr, arr[0]):
            return 0.0
        return float(_scipy_stats.shapiro(arr).pvalue)
    except Exception:
        return 1.0


def bh_fdr(pvals: Sequence[float | None]) -> list[float | None]:
    idx = [(i, float(p)) for i, p in enumerate(pvals) if p is not None and math.isfinite(float(p))]
    if not idx:
        return [None] * len(pvals)
    idx.sort(key=lambda x: x[1])
    m = len(idx)
    adj = [None] * len(pvals)
    running = 1.0
    for rank in range(m, 0, -1):
        i, p = idx[rank - 1]
        running = min(running, p * m / rank)
        adj[i] = min(1.0, running)
    return adj


def _safe_float(val: Any) -> float | None:
    try:
        v = float(val)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def overall_group_test(df: pd.DataFrame, x: str, y: str, order: list[str] | None = None) -> dict:
    sub = df[[x, y]].copy()
    sub = sub[sub[x].notna() & sub[y].notna()]
    labels = order or _sort_categories(sub[x].tolist(), None, "categorical")
    labels = [l for l in labels if (sub[x].astype(str) == l).any()]
    groups = [_as_float_array(sub.loc[sub[x].astype(str) == lab, y]) for lab in labels]
    groups = [g for g in groups if len(g) > 0]
    result = {"groups": labels, "n_groups": len(groups), "method": None, "statistic": None,
              "df_num": None, "df_den": None, "p_value": None, "effect_size": None,
              "effect_size_type": None, "assumptions": {}, "notes": []}
    if len(groups) < 2 or _scipy_stats is None:
        result["notes"].append("At least two non-empty groups and SciPy are required for an omnibus test.")
        return result
    shapiro_ok = all(len(g) >= 3 and _shapiro_p(g) >= 0.05 for g in groups)
    try:
        levene_ok = len(groups) >= 2 and bool(_scipy_stats.levene(*groups).pvalue >= 0.05) if all(len(g) >= 2 for g in groups) else False
    except Exception:
        levene_ok = False
    result["assumptions"] = {"shapiro_normal_each_group": bool(shapiro_ok),
                             "levene_equal_variance": bool(levene_ok),
                             "alpha": 0.05}
    all_n = sum(len(g) for g in groups)
    try:
        if shapiro_ok and levene_ok:
            stat, p = _scipy_stats.f_oneway(*groups)
            result.update({"method": "One-way ANOVA", "statistic": _safe_float(stat),
                           "df_num": len(groups) - 1, "df_den": all_n - len(groups),
                           "p_value": _safe_float(p)})
            ss_between = sum(len(g) * (np.mean(g) - np.mean(np.concatenate(groups))) ** 2 for g in groups)
            ss_total = float(np.sum((np.concatenate(groups) - np.mean(np.concatenate(groups))) ** 2))
            result["effect_size"] = (ss_between / ss_total) if ss_total > 0 else None
            result["effect_size_type"] = "eta squared"
        else:
            stat, p = _scipy_stats.kruskal(*groups)
            result.update({"method": "Kruskal-Wallis H test", "statistic": _safe_float(stat),
                           "df_num": len(groups) - 1, "df_den": None, "p_value": _safe_float(p)})
            if all_n > len(groups):
                result["effect_size"] = max(0.0, (float(stat) - len(groups) + 1) / (all_n - len(groups)))
                result["effect_size_type"] = "epsilon squared"
        result["notes"].append("Assumption checks: Shapiro-Wilk per group and Levene equal-variance test; a non-significant check is not proof of the assumption.")
    except Exception as exc:
        result["notes"].append(f"Omnibus test failed: {type(exc).__name__}: {exc}")
    return result


def correlation_pair(x: pd.Series, y: pd.Series) -> dict:
    sub = pd.DataFrame({"x": pd.to_numeric(x, errors="coerce"), "y": pd.to_numeric(y, errors="coerce")}).dropna()
    n = int(len(sub))
    out = {"n": n, "pearson_r": None, "pearson_p": None, "pearson_ci95": [None, None],
           "spearman_rho": None, "spearman_p": None, "note": ""}
    if n < 3:
        out["note"] = "Fewer than 3 pairwise-complete observations."
        return out
    xv, yv = sub["x"].to_numpy(float), sub["y"].to_numpy(float)
    if np.allclose(xv, xv[0]) or np.allclose(yv, yv[0]):
        out["note"] = "One variable is constant; correlation is undefined."
        return out
    if _scipy_stats is not None:
        try:
            r, p = _scipy_stats.pearsonr(xv, yv)
            out["pearson_r"] = _safe_float(r)
            out["pearson_p"] = _safe_float(p)
            if n > 3 and abs(float(r)) < 1:
                z = math.atanh(float(r))
                se = 1.0 / math.sqrt(n - 3)
                out["pearson_ci95"] = [_safe_float(math.tanh(z - 1.959963984540054 * se)),
                                       _safe_float(math.tanh(z + 1.959963984540054 * se))]
            rho, sp = _scipy_stats.spearmanr(xv, yv)
            out["spearman_rho"] = _safe_float(rho)
            out["spearman_p"] = _safe_float(sp)
        except Exception as exc:
            out["note"] = f"Correlation failed: {type(exc).__name__}: {exc}"
    else:
        out["note"] = "SciPy is unavailable."
    return out


def ols_fit(x: pd.Series, y: pd.Series, confidence: float = 0.95) -> dict:
    sub = pd.DataFrame({"x": pd.to_numeric(x, errors="coerce"), "y": pd.to_numeric(y, errors="coerce")}).dropna()
    xv, yv = sub["x"].to_numpy(float), sub["y"].to_numpy(float)
    n = int(len(xv))
    out = {"n": n, "slope": None, "intercept": None, "r": None, "p_value": None, "r2": None,
           "adj_r2": None, "rmse": None, "mae": None, "slope_se": None,
           "slope_ci95": [None, None], "method": "Ordinary least squares (OLS)",
           "confidence_level": confidence, "note": ""}
    if n < 2:
        out["note"] = "Fewer than 2 complete observations."
        return out
    sxx = float(np.sum((xv - np.mean(xv)) ** 2))
    if sxx <= 1e-15:
        out["note"] = "x has zero variance; a slope is undefined."
        return out
    try:
        slope, intercept, r, p, stderr = _scipy_stats.linregress(xv, yv)
        pred = intercept + slope * xv
        resid = yv - pred
        sse = float(np.sum(resid ** 2))
        sst = float(np.sum((yv - np.mean(yv)) ** 2))
        mse = sse / (n - 2) if n > 2 else None
        rmse = math.sqrt(sse / n)
        mae = float(np.mean(np.abs(resid)))
        out.update({
            "slope": _safe_float(slope), "intercept": _safe_float(intercept), "r": _safe_float(r),
            "p_value": _safe_float(p), "r2": (1 - sse / sst) if sst > 0 else None,
            "adj_r2": (1 - (1 - (1 - sse / sst)) * (n - 1) / (n - 2)) if (sst > 0 and n > 2) else None,
            "rmse": rmse, "mae": mae, "slope_se": _safe_float(stderr),
            "mse": mse,
        })
        if mse is not None and n > 2:
            tcrit = float(_scipy_stats.t.ppf(0.5 + confidence / 2, n - 2))
            out["slope_ci95"] = [_safe_float(slope - tcrit * stderr), _safe_float(slope + tcrit * stderr)]
        else:
            out["slope_ci95"] = [None, None]
    except Exception as exc:
        out["note"] = f"OLS failed: {type(exc).__name__}: {exc}"
    return out


def prediction_band(fit: dict, x_grid: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """OLS mean-response confidence band at the supplied x grid."""
    if fit.get("slope") is None or fit.get("intercept") is None:
        return None
    if fit.get("n", 0) <= 2 or fit.get("mse") is None or _scipy_stats is None:
        return None
    # Recover x values for the design sum; the fit dict stores Sxx indirectly only through
    # slope_se.  Recompute Sxx/mean from the supplied observed x when the caller asks.
    return None


def ols_with_band(x: pd.Series, y: pd.Series, grid: np.ndarray | None = None, confidence: float = 0.95) -> tuple[dict, np.ndarray | None, np.ndarray | None, np.ndarray | None]:
    sub = pd.DataFrame({"x": pd.to_numeric(x, errors="coerce"), "y": pd.to_numeric(y, errors="coerce")}).dropna()
    xv, yv = sub["x"].to_numpy(float), sub["y"].to_numpy(float)
    fit = ols_fit(sub["x"], sub["y"], confidence=confidence)
    if fit.get("slope") is None or fit.get("intercept") is None or len(xv) < 3:
        return fit, None, None, None
    if grid is None:
        grid = np.linspace(float(np.min(xv)), float(np.max(xv)), 200)
    try:
        slope, intercept = float(fit["slope"]), float(fit["intercept"])
        pred = intercept + slope * xv
        resid = yv - pred
        n = len(xv)
        mse = float(np.sum(resid ** 2) / (n - 2))
        xbar = float(np.mean(xv))
        sxx = float(np.sum((xv - xbar) ** 2))
        if sxx <= 1e-15 or mse < 0:
            return fit, grid, intercept + slope * grid, None
        tcrit = float(_scipy_stats.t.ppf(0.5 + confidence / 2, n - 2))
        se_mean = np.sqrt(mse * (1.0 / n + (grid - xbar) ** 2 / sxx))
        mean = intercept + slope * grid
        lo = mean - tcrit * se_mean
        hi = mean + tcrit * se_mean
        return fit, grid, mean, np.vstack([lo, hi])
    except Exception:
        return fit, grid, None, None


def pca_fit(df: pd.DataFrame, variables: Sequence[str]) -> dict:
    sub = df[list(variables)].copy()
    for col in variables:
        sub[col] = pd.to_numeric(sub[col], errors="coerce")
    sub = sub.dropna()
    n = int(len(sub))
    out = {"n": n, "variables": list(variables), "n_components": 0, "explained_variance_ratio": [],
           "loadings": {}, "note": ""}
    if n < 3 or len(variables) < 2:
        out["note"] = "PCA requires at least 3 complete rows and 2 continuous variables."
        return out
    try:
        arr = sub.to_numpy(float)
        means = arr.mean(axis=0)
        stds = arr.std(axis=0, ddof=0)
        valid = stds > 0
        if not np.all(valid):
            out["note"] = "Dropped constant variables: " + ", ".join(v for v, ok in zip(variables, valid) if not ok)
        arr = arr[:, valid]
        vars_used = [v for v, ok in zip(variables, valid) if ok]
        if arr.shape[1] < 2:
            return out
        z = (arr - arr.mean(axis=0)) / arr.std(axis=0, ddof=0)
        u, s, vt = np.linalg.svd(z, full_matrices=False)
        eig = (s ** 2) / max(1, n - 1)
        ratios = eig / eig.sum() if eig.sum() > 0 else np.zeros_like(eig)
        scores = u[:, :2] * s[:2]
        out.update({
            "variables": vars_used,
            "n_components": int(min(2, len(vars_used))),
            "explained_variance_ratio": [float(x) for x in ratios[:2]],
            "loadings": {
                v: [
                    float(vt[0, i]),
                    float(vt[1, i]) if vt.shape[0] > 1 else 0.0,
                ]
                for i, v in enumerate(vars_used)
            },
            "note": "PCA on standardized variables (z-scores), computed from the complete-case numeric matrix.",
        })
        out["scores"] = scores
        out["score_rows"] = sub.index.tolist()
    except Exception as exc:
        out["note"] = f"PCA failed: {type(exc).__name__}: {exc}"
    return out


# --------------------------------------------------------------------------------------
# Column lookup helpers
# --------------------------------------------------------------------------------------
def resolve_column_name(bundle: DataBundle, raw_name: Any) -> str | None:
    if raw_name is None:
        return None
    name = clean_str(raw_name)
    if not name:
        return None
    if name in bundle.columns:
        return name
    # exact label match
    for col, spec in bundle.columns.items():
        if name == spec.get("label"):
            return col
    # case-insensitive
    low = name.casefold()
    for col in bundle.columns:
        if low in (col.casefold(), str(bundle.columns[col].get("label", "")).casefold()):
            return col
    # a column key embedded in a label expression (e.g. "花瓣长" -> "花瓣长度")
    candidates = []
    for col, spec in bundle.columns.items():
        alias = str(spec.get("label") or "")
        if alias and (name in alias or alias in name):
            candidates.append((abs(len(alias) - len(name)), col))
    if candidates:
        candidates.sort()
        return candidates[0][1]
    return None


def column_aliases(bundle: DataBundle, col: str) -> set[str]:
    spec = bundle.columns.get(col, {})
    aliases = {col, str(spec.get("label") or "")}
    label = str(spec.get("label") or "")
    # Common Chinese suffixes are often omitted in prose (长度 -> 长).
    for suffix, short in (("长度", "长"), ("宽度", "宽"), ("高度", "高"), ("直径", "径"),
                          ("浓度", "浓度"), ("含量", "含量"), ("强度", "强度")):
        if label.endswith(suffix):
            aliases.add(label[: -len(suffix)] + short)
    # Remove trailing units in parentheses for text matching.
    aliases = {a.strip() for a in aliases if a and a.strip()}
    return aliases


def find_mentioned_columns(bundle: DataBundle, text: str) -> list[dict]:
    """Return mentioned columns ordered by first character offset in the task text."""
    if not text:
        return []
    text_fold = text.casefold()
    found: list[dict] = []
    for col in bundle.columns:
        best_pos = None
        best_alias = None
        for alias in column_aliases(bundle, col):
            needle = alias.casefold()
            if not needle:
                continue
            pos = text_fold.find(needle)
            if pos >= 0 and (best_pos is None or pos < best_pos or (pos == best_pos and len(alias) > len(best_alias or ""))):
                best_pos = pos
                best_alias = alias
        if best_pos is not None:
            found.append({"column": col, "alias": best_alias, "position": best_pos})
    found.sort(key=lambda d: (d["position"], str(d["column"])))
    return found


# --------------------------------------------------------------------------------------
# Contract binding
# --------------------------------------------------------------------------------------
CONTRACT_ALIASES = {
    "figures": "figures", "图件": "figures", "图表": "figures", "图": "figures", "figure_list": "figures",
    "figure": "figure_path", "figure_path": "figure_path", "figure_png": "figure_path",
    "main_figure": "figure_path", "主图": "figure_path",
    "figure_vector": "figure_vector_path", "vector": "figure_vector_path",
    "plotting_code": "plotting_code_path", "plot_script": "plotting_code_path",
    "code": "plotting_code_path", "绘图代码": "plotting_code_path", "作图代码": "plotting_code_path",
    "caption": "caption_path", "figure_caption": "caption_path", "图注": "caption_path",
    "data_summary": "data_summary_path", "summary": "data_summary_path", "描述统计": "data_summary_path",
    "clean_table": "clean_table_path", "clean_data": "clean_table_path", "清洗表": "clean_table_path",
    "quality_checks": "quality_checks_path", "qa": "quality_checks_path", "质量检查": "quality_checks_path",
    "chart_selection_rationale": "chart_selection_rationale", "chart_choice": "chart_selection_rationale",
    "选图理由": "chart_selection_rationale",
    "exceptions": "exceptions", "anomalies": "exceptions", "异常说明": "exceptions",
    "change_records": "change_records", "clean_log": "change_records",
    "sources": "evidence_map", "source_audit": "evidence_map", "来源定位": "evidence_map",
    "data_to_visual_map": "data_to_visual_map", "data_to_visual_mapping": "data_to_visual_map",
    "映射": "data_to_visual_map", "数据到视觉映射": "data_to_visual_map", "视觉映射": "data_to_visual_map",
    "evidence_map": "evidence_map", "evidence": "evidence_map", "证据": "evidence_map",
    "证据映射": "evidence_map", "证据记录": "evidence_map", "来源定位": "evidence_map",
    "状态说明": "status", "status": "status", "运行状态": "status", "state": "status",
    "analysis": "analysis", "analysis_results": "analysis", "分析结果": "analysis", "结果": "analysis",
    "results": "analysis", "data_quality": "data_quality", "质量与复现证据": "data_quality",
    "质量": "data_quality", "quality": "data_quality",
    "anomalies": "anomalies", "异常说明": "anomalies", "异常": "anomalies",
    "uncertainty": "uncertainties", "uncertainties": "uncertainties", "不确定性": "uncertainties",
    "limitations": "limitations", "限制": "limitations", "局限": "limitations",
    "report": "report", "报告": "report", "captions": "captions", "图注": "captions",
    "tables": "tables", "表": "tables",
}


def bind_contract(case: Mapping, payload: Mapping) -> tuple[dict, dict]:
    """Bind generated sections to every original output_contract field.

    Exact matches and a small set of documented aliases are used.  For an unknown
    field name we keep the original requirement and point to the closest evidence
    section instead of fabricating a result.
    """
    contract = output_contract_of(case)
    result = dict(payload)
    bindings: dict[str, dict] = {}
    for key, requirement in contract.items():
        chosen = None
        if key.casefold() in ("status", "state") and "status_text" in payload:
            chosen = "status_text"
        elif key in payload:
            chosen = key
        elif key in CONTRACT_ALIASES and CONTRACT_ALIASES[key] in payload:
            chosen = CONTRACT_ALIASES[key]
        else:
            low = key.casefold()
            for needle, target in CONTRACT_ALIASES.items():
                if needle.casefold() in low and target in payload:
                    chosen = target
                    break
            if chosen is None:
                for target in ("analysis", "figures", "evidence_map", "status"):
                    if target in payload and (target in low or low in target):
                        chosen = target
                        break
        if chosen is not None:
            result[key] = payload[chosen]
            bindings[key] = {"bound_to": chosen, "requirement": requirement, "status": "filled"}
        else:
            approx = next((k for k in ("analysis", "figures", "evidence_map", "status") if k in payload), None)
            result[key] = payload.get(approx, {}) if approx else {}
            bindings[key] = {"bound_to": approx, "requirement": requirement,
                             "status": "best_effort" if approx else "unmet"}
    # Remove any nested duplicate contract binding key if it exists; keep the requirement text.
    if contract:
        result["output_contract"] = contract
        result["contract_bindings"] = bindings
    return result, bindings
