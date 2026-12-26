"""Sandbox anti-pollution guardrails: 3-dir isolation, source snapshot, contract-aware checkpoint, schema adapter, and run manifest."""
from __future__ import annotations
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

_ABSENT = object()


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ensure_disjoint_dirs(input_dir: Path, work_dir: Path | None = None, out_dir: Path | None = None) -> None:
    """Reject identical or nested input/work/output directories to prevent raw-data mutation or pollution."""
    pairs = []
    inp = Path(input_dir).resolve()
    if work_dir is not None:
        pairs.append(('input', inp, 'work', Path(work_dir).resolve()))
    if out_dir is not None:
        pairs.append(('input', inp, 'output', Path(out_dir).resolve()))
    if work_dir is not None and out_dir is not None:
        pairs.append(('work', Path(work_dir).resolve(), 'output', Path(out_dir).resolve()))
    for n1, p1, n2, p2 in pairs:
        if p1 == p2 or p1.is_relative_to(p2) or p2.is_relative_to(p1):
            raise ValueError(f'Directories must be disjoint (not equal or nested): {n1}={p1} vs {n2}={p2}')


def write_source_snapshot(input_dir: Path, work_dir: Path, rel_paths: list[str]) -> dict[str, str]:
    inp = Path(input_dir).resolve()
    snap = {rel: sha256_file(inp / rel) for rel in sorted(set(rel_paths)) if (inp / rel).is_file()}
    (Path(work_dir) / 'source-snapshot.json').write_text(json.dumps(snap, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return snap


def verify_source_snapshot(input_dir: Path, work_dir: Path) -> list[str]:
    sp = Path(work_dir) / 'source-snapshot.json'
    if not sp.is_file():
        return []
    inp = Path(input_dir).resolve()
    snap = json.loads(sp.read_text(encoding='utf-8-sig'))
    errs = []
    for rel, expected in snap.items():
        fp = (inp / rel).resolve()
        if not fp.is_file():
            errs.append(f'Source file removed since init: {rel}')
        elif sha256_file(fp) != expected:
            errs.append(f'Source file mutated since init: {rel}')
    return errs


def _resolve_ref(schema: dict, root_schema: dict) -> dict:
    seen = set()
    cur = schema
    while isinstance(cur, dict) and '$ref' in cur and cur['$ref'] not in seen:
        ref = cur['$ref']
        seen.add(ref)
        if not isinstance(ref, str) or not ref.startswith('#/'):
            break
        node: Any = root_schema
        for part in ref[2:].split('/'):
            node = node.get(part) if isinstance(node, dict) else None
        if isinstance(node, dict):
            cur = {**node, **{k: v for k, v in cur.items() if k != '$ref'}}
        else:
            break
    if isinstance(cur, dict):
        for comb in ('anyOf', 'oneOf'):
            if isinstance(cur.get(comb), list):
                for opt in cur[comb]:
                    ropt = _resolve_ref(opt, root_schema)
                    if isinstance(ropt, dict) and (ropt.get('type') == 'object' or 'properties' in ropt):
                        return ropt
    return cur


def extract_contract_schema(case_obj: dict | None) -> dict:
    """Inspect case.json output_contract and return normalized metadata."""
    if not isinstance(case_obj, dict):
        return {'needs_result_json': False, 'allowed_keys': None, 'closed': False, 'required': [], 'files': []}
    oc = case_obj.get('output_contract')
    if oc is None:
        return {'needs_result_json': True, 'allowed_keys': None, 'closed': False, 'required': [], 'files': []}
    if isinstance(oc, dict):
        # JSON Schema form
        if 'properties' in oc or '$schema' in oc or '$ref' in oc or 'anyOf' in oc or 'oneOf' in oc:
            resolved = _resolve_ref(oc, oc)
            props = resolved.get('properties') if isinstance(resolved.get('properties'), dict) else {}
            return {
                'needs_result_json': True,
                'allowed_keys': set(props.keys()) if props else None,
                'closed': resolved.get('additionalProperties') is False,
                'required': list(resolved.get('required', [])) if isinstance(resolved.get('required'), list) else [],
                'files': [],
            }
        # File-map or explicit artifact dict
        vals = [str(v) for v in oc.values() if isinstance(v, str)]
        keys = list(oc.keys())
        needs_res = ('result' in oc or 'result.json' in vals or 'case_id' in oc or 'status' in oc or not vals)
        return {'needs_result_json': needs_res, 'allowed_keys': None, 'closed': False, 'required': keys if 'case_id' in oc else [], 'files': vals}
    if isinstance(oc, list):
        items = [str(x) for x in oc]
        has_paths = any('.' in x or '/' in x for x in items)
        needs_res = (not has_paths) or any(x.endswith('result.json') for x in items)
        return {'needs_result_json': needs_res, 'allowed_keys': None if has_paths else set(items), 'closed': False, 'required': [] if has_paths else items, 'files': items if has_paths else []}
    return {'needs_result_json': True, 'allowed_keys': None, 'closed': False, 'required': [], 'files': []}


def write_early_checkpoint(out_dir: Path, work_dir: Path, case_obj: dict | None, sources: list[str]) -> str | None:
    """Write a clean, contract-compliant early partial result.json ONLY when contract expects result.json and out_dir is empty."""
    meta = extract_contract_schema(case_obj)
    if not meta['needs_result_json']:
        return None
    out = Path(out_dir).resolve()
    if out.exists() and any(out.iterdir()):
        return None
    out.mkdir(parents=True, exist_ok=True)
    ckpt: dict[str, Any] = {
        'case_id': (case_obj or {}).get('case_id', 'unknown'),
        'status': 'partial',
        'sources': sorted(sources),
        'uncertainty': 'Early init checkpoint before declarative build completes.',
    }
    ckpt = adapt_result_to_contract(ckpt, case_obj)
    res_path = out / 'result.json'
    body = json.dumps(ckpt, ensure_ascii=False, indent=2) + '\n'
    res_path.write_text(body, encoding='utf-8')
    (Path(work_dir) / '.checkpoint_sha').write_text(sha256_file(res_path) + '\n', encoding='utf-8')
    return str(res_path)


def is_early_checkpoint_file(path: Path, work_dir: Path | None = None) -> bool:
    if not path.is_file() or path.name != 'result.json':
        return False
    if work_dir is not None:
        cp = Path(work_dir) / '.checkpoint_sha'
        if cp.is_file() and sha256_file(path) == cp.read_text(encoding='utf-8').strip():
            return True
    try:
        obj = json.loads(path.read_text(encoding='utf-8-sig'))
        return isinstance(obj, dict) and obj.get('status') == 'partial' and 'Early init checkpoint' in str(obj.get('uncertainty', ''))
    except Exception:
        return False


def adapt_result_to_contract(result_obj: dict[str, Any], case_obj: dict | None) -> dict[str, Any]:
    """Strip disallowed extra top-level keys when case.json declares additionalProperties: false."""
    meta = extract_contract_schema(case_obj)
    if meta['closed'] and meta['allowed_keys']:
        return {k: v for k, v in result_obj.items() if k in meta['allowed_keys']}
    return result_obj


def write_run_manifest(out_dir: Path, role_paths: dict[str, Any], written_files: list[str]) -> dict[str, Any]:
    out = Path(out_dir).resolve()
    manifest = {
        'roles': role_paths,
        'files': {rel: sha256_file(out / rel) for rel in sorted(written_files) if (out / rel).is_file()},
    }
    (out / 'run-manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return manifest


def cross_check(products: dict) -> list[str]:
    """Full cross-check: keys, rule_id/basis, per-field 6-stat counts, and global 9-count conservation."""
    errors = []
    for tname, res in products.get('tables', {'main': products}).items():
        clean, log, mapping, report = (res[k] for k in ('cleaned_table', 'change_log', 'record_map', 'quality_report'))
        fc, lay = res.get('field_count', len(report['fields'])), res.get('layout', 'wide')
        rows_by_ref = {r['row_ref']: r for r in mapping}
        fields = report['fields']
        retained = sum(r['action'] != 'deduplicate' for r in mapping)
        stride = fc if lay == 'long' else 1
        if len(rows_by_ref) != len(mapping) or len(fields) != fc or len(clean) != retained * stride or len(log) != retained * fc:
            errors.append(f'{tname}: inconsistent source, row or field count')
            continue
        cursor = 1
        for r in mapping:
            winner = rows_by_ref.get(r['winner_ref'])
            if r['action'] == 'deduplicate':
                if not winner or winner['action'] != 'keep' or winner['output_rows'] != r['output_rows']:
                    errors.append(f'{tname}: invalid deduplication target')
            else:
                if r['action'] not in ('keep', 'review') or winner is not r or r['output_rows'] != list(range(cursor, cursor + stride)):
                    errors.append(f'{tname}: invalid retained row mapping')
                cursor += stride
        seen, stats, flags = set(), defaultdict(Counter), defaultdict(Counter)
        positions = {k: i if lay == 'long' else 0 for i, k in enumerate(fields)}
        for e in log:
            ref, name, pos = e['row_ref'], e['column'], e['output_row']
            r = rows_by_ref.get(ref)
            if (not r or r['action'] == 'deduplicate' or name not in positions or (ref, name) in seen
                    or pos != r['output_rows'][positions[name]]
                    or any(e[k] != r[k] for k in ('key', 'source_file', 'source_table', 'source_row'))):
                errors.append(f'{tname}: event source or output coordinate mismatch')
                break
            seen.add((ref, name))
            out = clean[pos - 1]
            values = (dict(field=name, value=e['cleaned_value'], flag=e['flag'], unit=e['target_unit'])
                      if lay == 'long' else {name: e['cleaned_value'], name + '_flag': e['flag']})
            if (any(out.get(k, _ABSENT) != v for k, v in values.items())
                    or any(out[k] != v for k, v in e['key'].items() if k in out and k not in values)
                    or e['rule_id'] != fields[name]['rule_id'] or e['basis'] != fields[name]['basis']):
                errors.append(f'{tname}: output value, key or rule_id/basis mismatch at {ref}:{name}')
                break
            f = stats[name]
            f['total'] += 1
            f['non_numeric'] += int(not e['valid'])
            f['out_of_range'] += int(e['valid'] and e['flag'] in ('low', 'high'))
            for k in ('missing', 'converted', 'changed'):
                f[k] += int(e[k])
            flags[name][e['flag']] += 1
        for name, m in fields.items():
            if dict(flags[name]) != dict(m['flags']) or any(v != m.get(k) for k, v in stats[name].items() if k != 'missing' or k in m):
                errors.append(f'{tname}: field stats disagree with events for {name}')
        counts = dict(input_rows=len(mapping), retained_rows=retained, removed_rows=len(mapping) - retained,
                      output_rows=len(clean), observed_cells=len(log), review_rows=sum(r['action'] == 'review' for r in mapping),
                      review_cells=sum(f['review'] for f in flags.values()), conversions=sum(f['converted'] for f in stats.values()),
                      changed_cells=sum(f['changed'] for f in stats.values()))
        errors.extend(f'{tname}: {k} disagrees with events' for k, v in counts.items() if report.get(k) != v)
    return errors
