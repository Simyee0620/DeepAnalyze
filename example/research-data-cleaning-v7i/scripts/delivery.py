"""Project one execution onto the job's delivery contract. No third-party imports."""
import argparse
import csv
import io
import json
import tempfile
from pathlib import Path

from cleaning import check
from workflow import execute, read_spec, cross_check, _only, _names

DEFAULT_FILES = dict(cleaned_table='cleaned.csv', change_log='change-log.csv',
                     record_map='record-map.csv', quality_report='quality-report.json',
                     reproduce='reproduce_clean.py')


def _json(value):
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n'


def _tabular(records, columns, suffix):
    if columns is None:
        columns = list(records[0])
    if isinstance(columns, list):
        columns = {k:k for k in _names(columns, 'columns')}
    if not isinstance(columns, dict) or not columns:
        raise ValueError('columns needs a list or an output-to-source mapping')
    projected = [{out: r[src] for out, src in columns.items()} for r in records]
    if suffix == '.json':
        return _json(projected)
    if suffix not in ('.csv', '.tsv'):
        raise ValueError('Use .csv, .tsv or .json for tabular delivery')
    stream = io.StringIO(newline='')
    writer = csv.writer(stream, delimiter='\t' if suffix == '.tsv' else ',', lineterminator='\n')
    writer.writerow(columns)
    for row in projected:
        writer.writerow(json.dumps(v, ensure_ascii=False, separators=(',', ':'))
                        if isinstance(v, (list, dict)) else v for v in row.values())
    return stream.getvalue()


def _reproduction(spec):
    """Create an ordinary, readable Python file with rules embedded as JSON data."""
    here = Path(__file__)
    if globals().get('_BUNDLED_REPLAY'):
        return here.read_text(encoding='utf-8')
    recipe = {k: v for k, v in spec.items() if k != 'input'}
    parts = ['"""Replay with python reproduce_clean.py INPUT_DIRECTORY EMPTY_OUTPUT_DIRECTORY."""',
             'from __future__ import annotations', '_BUNDLED_REPLAY = True',
             'RECIPE_JSON = ' + repr(_json(recipe))]
    for module in ('table_probe', 'cleaning', 'workflow', 'delivery'):
        source = here.with_name(module+'.py').read_text(encoding='utf-8')
        local = ('#!/usr/bin/env', 'from __future__ import ', 'from table_probe import ', 'from cleaning import ',
                 'from workflow import ')
        parts.append('\n'.join(line for line in source.splitlines() if not line.startswith(local)))
    parts.append("""if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Rebuild from the original or replacement input directory')
    parser.add_argument('input_directory')
    parser.add_argument('output_directory')
    args = parser.parse_args()
    print(_json(deliver(json.loads(RECIPE_JSON), args.input_directory, args.output_directory)))""")
    return '\n\n'.join(parts) + '\n'


def _project(spec, products):
    contract = spec.get('output_contract', DEFAULT_FILES)
    _only(contract, ' '.join(DEFAULT_FILES) + ' result inputs', 'output_contract')
    if not contract:
        raise ValueError('Empty output_contract')
    files, paths = {}, {}
    for role, entry in contract.items():
        if role == 'result':
            continue
        entry = {'path':entry} if isinstance(entry, str) else entry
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
        else:
            raise ValueError(f'Unexpected file type for {role}: {path}')
        if path in files:
            raise ValueError(f'Duplicate delivery path: {path}')
        files[path] = body
        paths[role] = path.as_posix()
    if 'result' in contract:
        r = contract['result']
        _only(r, 'path metadata links inline', 'result')
        path = Path(r.get('path', 'result.json'))
        if path in files or path.suffix.lower() != '.json':
            raise ValueError('result needs a distinct .json path')
        result = dict(r.get('metadata', {}))
        for option, values in [('links', paths), ('inline', products)]:
            for key, role in r.get(option, {}).items():
                if key in result:
                    raise ValueError(f'Duplicate result key: {key}')
                result[key] = values[role]
        if not result:
            raise ValueError('Empty result. Supply metadata, links or inline.')
        files[path] = _json(result)
    return files


def deliver(spec, root, out):
    root, out = Path(root).resolve(), Path(out).resolve()
    if out == root or root.is_relative_to(out):
        raise ValueError('Keep the delivery directory separate from raw data')
    products = execute(spec, root)
    report = products['quality_report']
    files = _project(spec, products)
    sources = {(root / name).resolve() for name in report['inputs']}
    for name in files:
        dest = out / name
        if (name.anchor or '..' in name.parts or dest.resolve() != dest or
                not dest.is_relative_to(out) or dest in sources):
            raise ValueError(f'Unsafe output path: {name}')
    if out.exists() and any(out.iterdir()):
        raise ValueError(f'Use an empty output directory to protect prior results: {out}')
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp)
        for name, body in files.items():
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding='utf-8', newline='')
        # One basic check, performed before any requested artifacts become visible.
        errors = cross_check(products, len(spec['fields']), spec.get('layout', 'wide'))
        errors.extend(check(products,
                       required=[k for k in DEFAULT_FILES
                                 if k != 'reproduce' and k in spec.get('output_contract', DEFAULT_FILES)],
                       files=[stage/p for p in files],
                       events=({'ref':e['row_ref'], 'field':e['column'], 'valid':e['valid'],
                                'value':e['cleaned_value']} for e in products['change_log'])))
        if errors:
            raise ValueError(errors)
        for name in files:
            (out / name).parent.mkdir(parents=True, exist_ok=True)
            (stage / name).replace(out / name)
    return dict(files=[p.as_posix() for p in files], input_rows=report['input_rows'],
                output_rows=report['output_rows'], removed_rows=report['removed_rows'],
                review_rows=report['review_rows'], review_cells=report['review_cells'])


def build(spec_path, out, input_dir=None):
    path = Path(spec_path).resolve()
    spec = read_spec(path)
    root = Path(input_dir) if input_dir else path.parent / spec['input']
    return deliver(spec, root, out)
