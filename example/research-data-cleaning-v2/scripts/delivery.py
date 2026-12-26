"""Atomic delivery projection with single-source Markdown report, contract schema adapter, run-manifest, and replay bundler."""
from __future__ import annotations
import argparse
import csv
import io
import json
import tempfile
from pathlib import Path

from cleaning import check
from guardrails import adapt_result_to_contract, cross_check, ensure_disjoint_dirs, is_early_checkpoint_file, write_run_manifest
from workflow import execute, read_spec, _only, _names

DEFAULT_FILES = dict(
    cleaned_table='cleaned.csv',
    change_log='change-log.csv',
    record_map='record-map.csv',
    quality_report='quality-report.json',
    quality_report_md='data-quality-report.md',
    reproduce='reproduce_clean.py',
)


def _json(value):
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n'


def _tabular(records, columns, suffix):
    if not records:
        return '' if suffix != '.json' else '[]\n'
    if columns is None:
        columns = list(records[0])
    if isinstance(columns, list):
        columns = {k: k for k in _names(columns, 'columns')}
    if not isinstance(columns, dict) or not columns:
        raise ValueError('columns needs a list or an output-to-source mapping')
    projected = [{out: r.get(src, '') for out, src in columns.items()} for r in records]
    if suffix == '.json':
        return _json(projected)
    if suffix not in ('.csv', '.tsv'):
        raise ValueError('Use .csv, .tsv or .json for tabular delivery')
    stream = io.StringIO(newline='')
    writer = csv.writer(stream, delimiter='\t' if suffix == '.tsv' else ',', lineterminator='\n')
    writer.writerow(columns)
    for row in projected:
        writer.writerow(json.dumps(v, ensure_ascii=False, separators=(',', ':')) if isinstance(v, (list, dict)) else v for v in row.values())
    return stream.getvalue()


def _render_markdown_report(products) -> str:
    qr = products['quality_report']
    lines = [
        '# Data Quality & Cleaning Audit Report', '',
        '## 1. Global Row & Cell Conservation', '',
        '| Metric | Count |', '| --- | ---: |',
        f"| Input Rows | {qr['input_rows']} |",
        f"| Retained Rows | {qr['retained_rows']} |",
        f"| Deduplicated / Removed Rows | {qr['removed_rows']} |",
        f"| Output Rows | {qr['output_rows']} |",
        f"| Resolved Duplicate Groups | {qr['resolved_groups']} |",
        f"| Unresolved Duplicate Groups (review) | {qr['unresolved_groups']} |",
        f"| Observed Cells | {qr['observed_cells']} |",
        f"| Changed Cells | {qr['changed_cells']} |",
        f"| Unit Conversions | {qr['conversions']} |",
        f"| Review Cells (soft warnings) | {qr['review_cells']} |", '',
        '## 2. Per-Table & Per-Field Summary', '',
    ]
    tbl_map = qr['tables'] if qr.get('multi_table') else {'main': qr}
    for tname, tr in tbl_map.items():
        lines.append(f"### Table `{tname}` (in={tr['input_rows']}, retained={tr['retained_rows']}, removed={tr['removed_rows']})")
        lines.append('')
        lines.append('| Field | Rule | Target Unit | Total | Non-Numeric | Converted | Out-of-Range | Flags |')
        lines.append('| --- | --- | --- | ---: | ---: | ---: | ---: | --- |')
        for fname, fm in tr.get('fields', {}).items():
            flags_str = ', '.join(f"{k}:{v}" for k, v in sorted(fm.get('flags', {}).items()))
            lines.append(f"| `{fname}` | `{fm.get('rule_id','')}` | {fm.get('target_unit') or '-'} | {fm['total']} | {fm['non_numeric']} | {fm['converted']} | {fm['out_of_range']} | {flags_str} |")
        lines.append('')
    lines.extend([
        '## 3. Cleaning Gain Summary (vs Naive Direct Parsing)', '',
        f"- Deterministic unit conversions resolved: **{qr['conversions']}**",
        f"- Duplicate rows safely deduplicated with lineage: **{qr['removed_rows']}**",
        f"- Ambiguous/conflicting cells preserved for review (zero silent imputation): **{qr['review_cells']}**", '',
        '## 4. Soft Warnings & Retained Review Items', '',
    ])
    warns = qr.get('warnings', [])
    if not warns:
        lines.append('None. All observed cells satisfied explicit rules without ambiguity.')
    else:
        lines.extend(['| Table | Row Ref | Column | Flag | Reason |', '| --- | --- | --- | --- | --- |'])
        for w in warns[:50]:
            lines.append(f"| `{w.get('table_name','main')}` | `{w['row_ref']}` | `{w['column']}` | `{w['flag']}` | {w['reason']} |")
    lines.extend(['', '## 5. Input File Provenance (SHA-256)', '', '| Source File | SHA-256 |', '| --- | --- |'])
    for rel, sha in sorted(qr.get('inputs', {}).items()):
        lines.append(f"| `{rel}` | `{sha}` |")
    return '\n'.join(lines) + '\n'


def _reproduction(spec):
    here = Path(__file__)
    if globals().get('_BUNDLED_REPLAY'):
        return here.read_text(encoding='utf-8')
    recipe = {k: v for k, v in spec.items() if k != 'input'}
    parts = [
        '"""Replay with python -B reproduce_clean.py INPUT_DIRECTORY EMPTY_OUTPUT_DIRECTORY."""',
        'from __future__ import annotations',
        '_BUNDLED_REPLAY = True',
        'RECIPE_JSON = ' + repr(_json(recipe)),
    ]
    for module in ('table_probe', 'units_engine', 'guardrails', 'cleaning', 'workflow', 'delivery'):
        source = here.with_name(module + '.py').read_text(encoding='utf-8')
        local = ('#!/usr/bin/env', 'from __future__ import ', 'from table_probe import ', 'from units_engine import ',
                 'from guardrails import ', 'from cleaning import ', 'from workflow import ')
        parts.append('\n'.join(line for line in source.splitlines() if not line.startswith(local)))
    parts.append("""if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Rebuild from the original or replacement input directory')
    parser.add_argument('input_directory')
    parser.add_argument('output_directory')
    args = parser.parse_args()
    print(_json(deliver(json.loads(RECIPE_JSON), args.input_directory, args.output_directory)))""")
    return '\n\n'.join(parts) + '\n'


def _project(spec, products, case_obj=None):
    contract = spec.get('output_contract', DEFAULT_FILES)
    _only(contract, ' '.join(DEFAULT_FILES) + ' result inputs file_map', 'output_contract')
    if not contract:
        raise ValueError('Empty output_contract')
    files, paths = {}, {}
    multi = products.get('multi_table', False)

    if multi:
        cleaned_paths = {}
        for tname, tres in products['tables'].items():
            tpath = Path('cleaned') / f'{tname}_cleaned.csv'
            files[tpath] = _tabular(tres['cleaned_table'], None, '.csv')
            cleaned_paths[tname] = tpath.as_posix()
        paths['cleaned_tables'] = cleaned_paths

    for role, entry in contract.items():
        if role in ('result', 'file_map'):
            continue
        if role == 'cleaned_table' and multi:
            continue
        entry = {'path': entry} if isinstance(entry, str) else entry
        table = role in ('cleaned_table', 'change_log', 'record_map')
        _only(entry, 'path columns' if table else 'path', role)
        path = Path(entry['path'])
        suffix = path.suffix.lower()
        if table:
            body = _tabular(products[role], entry.get('columns'), suffix)
        elif role == 'reproduce' and suffix == '.py':
            body = _reproduction(spec)
        elif role == 'inputs' and suffix == '.json':
            body = _json(products['quality_report']['inputs'])
        elif role == 'quality_report' and suffix == '.json':
            body = _json(products[role])
        elif role == 'quality_report_md' and suffix in ('.md', '.txt'):
            body = _render_markdown_report(products)
        else:
            raise ValueError(f'Unexpected file type for {role}: {path}')
        if path in files:
            raise ValueError(f'Duplicate delivery path: {path}')
        files[path] = body
        paths[role] = path.as_posix()

    for target_rel, src_role in contract.get('file_map', {}).items():
        tp = Path(target_rel)
        if tp in files:
            continue
        if src_role in ('cleaned_table', 'change_log', 'record_map'):
            files[tp] = _tabular(products[src_role], None, tp.suffix.lower())
        elif src_role == 'quality_report':
            files[tp] = _json(products['quality_report'])
        elif src_role == 'quality_report_md':
            files[tp] = _render_markdown_report(products)
        elif src_role in products.get('tables', {}):
            files[tp] = _tabular(products['tables'][src_role]['cleaned_table'], None, tp.suffix.lower())
        else:
            raise ValueError(f'file_map unknown role or table: {src_role}')

    if 'result' in contract:
        r = contract['result']
        _only(r, 'path metadata links inline contract_fields', 'result')
        path = Path(r.get('path', 'result.json'))
        if path in files or path.suffix.lower() != '.json':
            raise ValueError('result needs a distinct .json path')
        result = dict(r.get('metadata', {}))
        result.setdefault('sources', sorted(products['quality_report'].get('inputs', {}).keys()))
        if 'uncertainty' not in result:
            wc = len(products['quality_report'].get('warnings', []))
            result['uncertainty'] = f'{wc} cell-level soft warning(s) retained for manual review; zero silent imputation.' if wc else 'All cells resolved deterministically under explicit rules; zero silent imputation.'
        for key, role in r.get('links', {}).items():
            if key in result:
                raise ValueError(f'Duplicate result key: {key}')
            if role == 'cleaned_table' and multi:
                result[key] = paths['cleaned_tables']
            elif role in paths:
                result[key] = paths[role]
        for key, role in r.get('inline', {}).items():
            if key in result:
                raise ValueError(f'Duplicate result key: {key}')
            result[key] = products[role]
        for key, val in r.get('contract_fields', {}).items():
            result[key] = val
        result = adapt_result_to_contract(result, case_obj)
        if not result:
            raise ValueError('Empty result after contract adaptation.')
        files[path] = _json(result)
        paths['result'] = path.as_posix()
    return files, paths


def deliver(spec, root, out, case_path=None, work_dir=None):
    root, out = Path(root).resolve(), Path(out).resolve()
    ensure_disjoint_dirs(root, None, out)
    case_obj = None
    cp = Path(case_path) if case_path else (root / 'case.json' if (root / 'case.json').is_file() else None)
    if cp and cp.is_file():
        try:
            loaded = json.loads(cp.read_text(encoding='utf-8-sig'))
            if isinstance(loaded, dict):
                case_obj = loaded
        except Exception:
            pass
    products = execute(spec, root)
    report = products['quality_report']
    files, role_paths = _project(spec, products, case_obj=case_obj)
    sources = {(root / name).resolve() for name in report['inputs']}
    for name in files:
        dest = out / name
        if name.anchor or '..' in name.parts or dest.resolve() != dest or not dest.is_relative_to(out) or dest in sources:
            raise ValueError(f'Unsafe output path: {name}')
    if out.exists() and any(out.iterdir()):
        existing = list(out.iterdir())
        if not (len(existing) == 1 and is_early_checkpoint_file(existing[0], work_dir)):
            raise ValueError(f'Use an empty output directory to protect prior results: {out}')
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp)
        for name, body in files.items():
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding='utf-8', newline='')
        req_roles = [k for k in ('cleaned_table', 'change_log', 'record_map', 'quality_report')
                     if k in spec.get('output_contract', DEFAULT_FILES)]
        errors = cross_check(products)
        errors.extend(check(
            products,
            required=req_roles,
            files=[stage / p for p in files],
            events=({'ref': e['row_ref'], 'field': e['column'], 'valid': e['valid'], 'value': e['cleaned_value']} for e in products['change_log']),
        ))
        if errors:
            raise ValueError(errors)
        for name in files:
            (out / name).parent.mkdir(parents=True, exist_ok=True)
            (stage / name).replace(out / name)
    written = [p.as_posix() for p in files]
    if not globals().get('_BUNDLED_REPLAY'):
        write_run_manifest(out, role_paths, written)
    return dict(files=written, multi_table=products.get('multi_table', False), input_rows=report['input_rows'],
                output_rows=report['output_rows'], removed_rows=report['removed_rows'],
                review_rows=report['review_rows'], review_cells=report['review_cells'])


def build(spec_path, out, input_dir=None, case_path=None):
    path = Path(spec_path).resolve()
    spec = read_spec(path)
    root = Path(input_dir) if input_dir else path.parent / spec['input']
    return deliver(spec, root, out, case_path=case_path, work_dir=path.parent)
