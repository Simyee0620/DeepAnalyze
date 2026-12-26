"""Conservative, high-signal input profiler: corpus-digest.md (<=32KB), profile-summary.md, safe clean-spec.json, and guardrails."""
from __future__ import annotations
import hashlib, json, os, re, sqlite3, sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from cleaning import rows, ABSENT, Token
from guardrails import ensure_disjoint_dirs, extract_contract_schema, write_early_checkpoint, write_source_snapshot
from table_probe import probe_encoding, _detect_preamble_and_delimiter, read_xlsx_sheets

DATA_EXTS = {'.csv', '.tsv', '.txt', '.dat', '.json', '.jsonl', '.ndjson', '.db', '.sqlite', '.sqlite3', '.xlsx'}
TEXT_EXTS = {'.md', '.txt', '.json', '.yaml', '.yml'}
META_NAMES = {'clean-spec.json', 'material-index.json', 'profile-summary.md', 'corpus-digest.md', 'source-snapshot.json', '.checkpoint_sha'}
RULE_WORDS = ('dict', 'dictionary', 'schema', 'glossary', 'rule', 'rules', 'qc', 'threshold', 'unit', 'lookup', 'mapping')
META_WORDS = ('case', 'result', 'readme', 'note', 'instruction', 'workorder', 'work_order', 'task', 'resource', 'license')
SUSPECT_SENTINELS = {'nd', 'n.d.', 'na', 'n/a', 'null', 'none', 'missing', '-999', '-9999', '9999', '未检出', '<lod', '<loq'}


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _json(v) -> str:
    return json.dumps(v, ensure_ascii=False, indent=2, allow_nan=False) + '\n'


def _rel(p: Path, root: Path) -> str:
    return Path(os.path.relpath(p, root)).as_posix()


def _token(v):
    if v is ABSENT:
        return {'kind': 'absent'}
    if v is None:
        return {'kind': 'null', 'value': None}
    item = {'kind': 'empty' if isinstance(v, str) and not v.strip() else 'value', 'value': str(v), 'type': type(v).__name__, 'raw_token': str(v)}
    if isinstance(v, Token):
        mantissa, marker, exp = re.split(r'([eE])', str(v), maxsplit=1) if re.search(r'[eE]', str(v)) else (str(v), None, None)
        fraction = mantissa.partition('.')[2]
        item.update(json_number=True, has_exponent=bool(marker), exponent=exp if marker else None,
                    trailing_zero_digits=len(fraction) - len(fraction.rstrip('0')) if fraction else 0)
    return item


def _files(root: Path, work: Path):
    return sorted({
        p.resolve() for p in root.rglob('*')
        if p.is_file() and work.resolve() not in p.resolve().parents
        and p.name.lower() not in META_NAMES
        and not any(x in {'.git', '__pycache__'} for x in p.resolve().parts)
    })


def _role(p: Path) -> str:
    n, stem = p.name.lower(), p.stem.lower()
    if n in {'case.json', 'result.json', 'quality-gold.md'} or any(w in stem for w in META_WORDS):
        return 'metadata'
    if any(w in stem for w in RULE_WORDS):
        return 'rules'
    return 'table' if p.suffix.lower() in DATA_EXTS else 'other'


def _sqlite_tables(p: Path) -> list[str]:
    with sqlite3.connect(p) as db:
        return [r[0] for r in db.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%' order by name")]


def _scan(p: Path, root: Path, table=None):
    rs = list(rows(p, table=table, source=_rel(p, root)))
    fields = list(dict.fromkeys(k for r in rs for k in r.keys())) if rs else []
    field_stats = {}
    for f in fields:
        c = Counter()
        examples, seen_sentinels, non_empty = [], [], []
        dot_n = comma_n = int_n = long_id_n = date_n = unit_tail_n = 0
        for r in rs:
            v = r.get(f, ABSENT)
            k = 'absent' if v is ABSENT else 'null' if v is None else 'empty' if v == '' else 'value'
            c[k] += 1
            if k == 'value':
                sv = str(v).strip()
                non_empty.append(sv)
                if re.fullmatch(r'[+\-−]?\d+(?:,\d{3})*\.\d+(?:[eE][+\-]?\d+)?', sv):
                    dot_n += 1
                elif re.fullmatch(r'[+\-−]?\d+,\d+(?:[eE][+\-]?\d+)?', sv):
                    comma_n += 1
                elif re.fullmatch(r'[+\-−]?\d+', sv):
                    int_n += 1
                if re.fullmatch(r'\d{16,}', sv) or (re.fullmatch(r'0\d+', sv) and len(sv) > 1):
                    long_id_n += 1
                if re.fullmatch(r'\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{4}', sv):
                    date_n += 1
                if re.search(r'\d\s*(?:mg/L|ug/L|µg/L|μg/L|mW|MW|g/L|℃|°C|K|mg/cm2|mg/cm²)\b', sv):
                    unit_tail_n += 1
                if sv.lower() in SUSPECT_SENTINELS and sv not in seen_sentinels:
                    seen_sentinels.append(sv)
            if len(examples) < 5:
                examples.append({'row': r.number, 'ref': r.ref, 'raw': _token(v)})
        field_stats[f] = {
            'counts': dict(c),
            'unique_ratio': round(len(set(non_empty)) / max(len(non_empty), 1), 3),
            'decimal_hints': {'dot': dot_n, 'comma': comma_n, 'integer': int_n},
            'identifier_or_leading_zero_count': long_id_n,
            'date_like_count': date_n,
            'inline_unit_like_count': unit_tail_n,
            'suspect_sentinels': seen_sentinels,
            'examples': examples,
        }
    return {'table': table, 'rows': len(rs), 'fields': fields, 'field_stats': field_stats}


def _candidate(p: Path, root: Path):
    base = {'path': _rel(p, root), 'role': _role(p), 'sha256': _sha(p), 'bytes': p.stat().st_size}
    suf = p.suffix.lower()
    if suf in {'.db', '.sqlite', '.sqlite3'}:
        tables = _sqlite_tables(p)
        base.update(format='sqlite', tables=tables)
        for t in tables:
            try:
                base.setdefault('table_stats', []).append(_scan(p, root, t))
            except Exception as e:
                base.setdefault('diagnostics', []).append(f'{t}: {e}')
        return base
    if suf == '.xlsx':
        sheets = read_xlsx_sheets(p)
        base.update(format='xlsx', tables=sheets)
        for s in sheets:
            try:
                base.setdefault('table_stats', []).append(_scan(p, root, s))
            except Exception as e:
                base.setdefault('diagnostics', []).append(f'{s}: {e}')
        return base
    raw = p.read_bytes()
    text, info = probe_encoding(raw)
    base.update(format=suf.lstrip('.'), encoding=info.get('detected_encoding'),
                bom=info.get('has_bom'), line_endings=info.get('line_endings', []))
    if suf in {'.csv', '.tsv', '.txt', '.dat'}:
        lines = text.splitlines()
        skip, sep = _detect_preamble_and_delimiter(lines, suf)
        base.update(delimiter=sep, skip=skip)
    if base['role'] == 'table' or suf in {'.csv', '.tsv', '.jsonl', '.ndjson'}:
        try:
            base.update(_scan(p, root))
        except Exception as e:
            base['diagnostics'] = [str(e)]
    return base


def _write_corpus_digest(root: Path, candidates: list[dict], work: Path, max_bytes: int = 32000):
    """Write a compact <=32KB corpus digest prioritizing workorders, dictionaries, and case.json."""
    lines = ['# Input Corpus Digest (Workorders, Dictionaries, Rules)', '']
    used = 0
    for c in candidates:
        p = root / c['path']
        if c['role'] in ('metadata', 'rules') or (p.suffix.lower() in TEXT_EXTS and c.get('rows', 0) == 0):
            if p.stat().st_size > 200000:
                continue
            try:
                text, _ = probe_encoding(p.read_bytes())
            except Exception:
                continue
            budget = min(4000, max(512, max_bytes - used))
            if used >= max_bytes:
                lines.append(f"- `{c['path']}` omitted (32KB digest budget reached; inspect directly)")
                continue
            snippet = text[:budget].rstrip()
            block = f"## `{c['path']}` ({c['role']}, {c['bytes']} B)\n```text\n{snippet}\n```\n"
            lines.append(block)
            used += len(block.encode('utf-8'))
    (work / 'corpus-digest.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')


def initialize(input_path, workdir, case_path=None, output_dir=None):
    root, work = Path(input_path).resolve(), Path(workdir).resolve()
    ensure_disjoint_dirs(root, work, Path(output_dir).resolve() if output_dir else None)
    work.mkdir(parents=True, exist_ok=True)
    if not root.is_dir():
        raise ValueError('input must be a directory')

    candidates = [_candidate(p, root) for p in _files(root, work)]
    write_source_snapshot(root, work, [c['path'] for c in candidates])

    plausible = []
    for c in candidates:
        if c.get('format') in ('sqlite', 'xlsx') and c.get('table_stats'):
            for ts in c['table_stats']:
                if ts.get('rows', 0) > 0:
                    plausible.append(dict(c, **ts))
        elif not c.get('diagnostics') and c.get('rows', 0) > 0 and c['role'] == 'table':
            plausible.append(c)

    case_obj = None
    cp = Path(case_path) if case_path else (root / 'case.json' if (root / 'case.json').is_file() else None)
    if cp and cp.is_file():
        try:
            loaded = json.loads(cp.read_text(encoding='utf-8-sig'))
            if isinstance(loaded, dict):
                case_obj = loaded
        except Exception:
            pass

    index = {'input_root': '.', 'case_summary': {k: case_obj.get(k) for k in ('case_id', 'output_contract', 'status') if case_obj and k in case_obj} or None,
             'files': candidates, 'candidate_sources': plausible}
    (work / 'material-index.json').write_text(_json(index), encoding='utf-8')
    _write_corpus_digest(root, candidates, work)

    # Objective profile summary (never guesses keys/fields/marks silently in spec)
    slines = [
        '# Input Profile Summary', '',
        '| Path | Table/Sheet | Encoding | Sep | Skip | Rows | Columns | Dec(./,/int) | LongID/0Pad | Suspect Sentinels |',
        '| --- | --- | --- | --- | ---: | ---: | --- | --- | ---: | --- |',
    ]
    for c in plausible:
        fs = c.get('field_stats', {})
        dots = sum(v['decimal_hints']['dot'] for v in fs.values())
        commas = sum(v['decimal_hints']['comma'] for v in fs.values())
        ints = sum(v['decimal_hints']['integer'] for v in fs.values())
        lids = sum(v['identifier_or_leading_zero_count'] for v in fs.values())
        sents = sorted({s for v in fs.values() for s in v['suspect_sentinels']})
        cols_preview = ', '.join(c.get('fields', [])[:8]) + (' ...' if len(c.get('fields', [])) > 8 else '')
        slines.append(
            f"| `{c['path']}` | {c.get('table') or '-'} | {c.get('encoding','')} | `{c.get('delimiter','')}` | "
            f"{c.get('skip', 0)} | {c.get('rows', 0)} | {cols_preview} | {dots}/{commas}/{ints} | {lids} | {', '.join(sents) or '-'} |"
        )
    (work / 'profile-summary.md').write_text('\n'.join(slines) + '\n', encoding='utf-8')

    # Conservative clean-spec.json skeleton (never auto-switches to tables[] or truncates keys)
    contract: dict = {
        'cleaned_table': 'cleaned.csv', 'change_log': 'change-log.csv',
        'record_map': 'record-map.csv', 'quality_report': 'quality-report.json',
        'quality_report_md': 'data-quality-report.md', 'reproduce': 'reproduce_clean.py',
    }
    meta = extract_contract_schema(case_obj)
    if case_obj and meta['needs_result_json']:
        contract['result'] = {
            'path': 'result.json',
            'metadata': {'case_id': case_obj.get('case_id', 'unknown'), 'status': 'success'},
            'links': {'cleaned_table': 'cleaned_table', 'change_log': 'change_log',
                      'record_map': 'record_map', 'quality_report': 'quality_report',
                      'quality_report_md': 'quality_report_md'},
        }
    selected = []
    if len(plausible) == 1:
        p0 = plausible[0]
        item = {'path': p0['path']}
        for k, ck in (('encoding', 'encoding'), ('sep', 'delimiter'), ('skip', 'skip'), ('table', 'table')):
            if p0.get(ck) is not None:
                item[k] = p0[ck]
        selected.append(item)

    spec_path = work / 'clean-spec.json'
    if not spec_path.exists():
        spec = {'input': '.', 'sources': selected, 'key': [], 'keep': [], 'fields': {}, 'layout': 'wide', 'output_contract': contract}
        spec_path.write_text(_json(spec), encoding='utf-8')

    early_ckpt = write_early_checkpoint(Path(output_dir), work, case_obj, [c['path'] for c in candidates]) if output_dir else None
    return {
        'workdir': str(work), 'files': len(candidates), 'candidate_sources': len(plausible),
        'selected_sources': len(selected), 'spec': spec_path.name,
        'index': 'material-index.json', 'summary': 'profile-summary.md',
        'digest': 'corpus-digest.md', 'early_checkpoint': early_ckpt,
    }
