"""Deterministic field decisions, record disposition and output views."""
import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from cleaning import ABSENT, cell, fingerprint, rows, select, _unique, _WIDTH, _SCI_RE, _UNCERT_RE, _RANGE_RE, _split_inline_unit


def read_spec(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'), parse_float=str,
                      object_pairs_hook=_unique)


def _only(obj, names, context):
    if not isinstance(obj, dict):
        raise ValueError(f'{context}: expected an object')
    unexpected = set(obj).difference(names.split())
    if unexpected:
        raise ValueError(f'{context}: unknown option {sorted(unexpected)}')


def _names(items, label):
    if (not isinstance(items, list) or any(not isinstance(v, str) or not v for v in items)
            or len(set(items)) != len(items)):
        raise ValueError(f'{label}: expected distinct column names')
    return items


def _local_file(root, name):
    path = (root / name).resolve()
    if Path(name).is_absolute() or not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f'Expected a file under the input directory: {name}')
    return path


def _load(spec, root):
    data, paths, seen = [], {}, set()
    for src in spec['sources']:
        _only(src, 'path table sep skip encoding join_excess decimal', 'source')
        p = _local_file(root, src['path'])
        name = p.relative_to(root).as_posix()
        ident = (name, src.get('table'))
        if ident in seen:
            raise ValueError(f'Duplicate input table: {ident}')
        seen.add(ident)
        paths[name] = p
        options = {k: v for k, v in src.items() if k not in ('path', 'decimal')}
        loaded = list(rows(p, source=name, **options))
        if 'decimal' in src:
            if src['decimal'] not in ('.', ','):
                raise ValueError(f'source decimal must be . or ,: {name}')
            for lr in loaded:
                lr._decimal = src['decimal']
        data.extend(loaded)
    if not data:
        raise ValueError('Select data sources with records in clean-spec.json')
    if len({r.ref for r in data}) != len(data):
        raise ValueError('Ambiguous source references')
    for name in spec.get('evidence', []):
        p = _local_file(root, name)
        paths[p.relative_to(root).as_posix()] = p
    hashes = fingerprint(paths.values())
    return data, {k: hashes[str(p)] for k, p in paths.items()}


def _decisions(data, spec, keys):
    """Unknown priorities, absent identity and top ties never authorize deletion."""
    policy = spec.get('dedupe')
    norm = spec.get('normalize_key', {})
    steps = {'strip': str.strip, 'casefold': str.casefold,
             'nfkc': lambda s: unicodedata.normalize('NFKC', s)}
    if not isinstance(norm, dict) or set(norm) - set(keys):
        raise ValueError('normalize_key must name key columns')
    for ops in norm.values():
        if not isinstance(ops, list) or set(ops) - set(steps):
            raise ValueError('Use a list of strip, casefold or nfkc')
    ranks = {}
    if policy is not None:
        _only(policy, 'by priority rule tie_breaker', 'dedupe')
        if not keys or not policy.get('rule'):
            raise ValueError('dedupe needs key and rule')
        if policy.get('tie_breaker') not in (None, 'most_complete'):
            raise ValueError('tie_breaker must be most_complete')
        if policy.get('by') or policy.get('priority'):
            if not policy.get('by') or 'priority' not in policy:
                raise ValueError('dedupe needs by and priority together')
            order = _names(policy['priority'], 'priority')
            if not order:
                raise ValueError('List highest priority first')
            ranks = {v: -i for i, v in enumerate(order)}
        elif not policy.get('tie_breaker'):
            raise ValueError('dedupe needs by/priority or tie_breaker')

    grouped, decisions = defaultdict(list), {}
    for r in data:
        match = []
        for k in keys:
            part = '' if r.get(k) is None else str(r[k])
            for op in norm.get(k, []):
                part = steps[op](part)
            match.append(part)
        if not keys:
            decisions[r.ref] = ('keep', r.ref, '', 'source identity')
        elif not all(v.strip() for v in match):
            decisions[r.ref] = ('review', r.ref, '', 'incomplete key')
        else:
            grouped[tuple(match)].append(r)
    resolved = unresolved = 0
    for key, group in grouped.items():
        if len(group) == 1:
            r = group[0]
            decisions[r.ref] = ('keep', r.ref, '', 'unique key')
            continue
        rule = policy['rule'] if policy else ''
        reason = 'duplicate key without priority'
        if policy:
            by = policy.get('by')
            tie_breaker = policy.get('tie_breaker')
            if by and all(r.get(by) is not None and str(r[by]) in ranks for r in group):
                kept, _, ties = select(group, lambda r: key, lambda r: ranks[str(r[by])])
                if not ties:
                    winner = kept[0]
                    resolved += 1
                    for r in group:
                        action = 'keep' if r is winner else 'deduplicate'
                        why = f'{by}={r[by]}, winner {by}={winner[by]}'
                        decisions[r.ref] = (action, winner.ref, rule, why)
                    continue
                reason = 'tied top priority'
            elif by:
                reason = 'unknown priority'
            if tie_breaker == 'most_complete':
                def _comp_rank(r):
                    non_empty = sum(1 for v in r.values() if v is not None and v is not ABSENT and str(v).strip() != '')
                    digest = hashlib.sha256(json.dumps({k: (None if v is ABSENT else str(v)) for k, v in sorted(r.items())}, ensure_ascii=False).encode('utf-8')).hexdigest()
                    return (non_empty, digest)
                winner = max(group, key=_comp_rank)
                resolved += 1
                for r in group:
                    action = 'keep' if r is winner else 'deduplicate'
                    decisions[r.ref] = (action, winner.ref, rule, f'most_complete, winner={winner.ref}')
                continue
        unresolved += 1
        for r in group:
            decisions[r.ref] = ('review', r.ref, rule, reason)
    return decisions, resolved, unresolved


_METRIC = ('source rule rule_id basis unit unit_column units target_unit digits rounding low high stage '
           'marks missing_flags zero decimal scale offset fullwidth field_type documented_zero_code '
           'preserve_censored_bound preserve_trailing_zeros')
_NUMERIC = re.compile(r'[+\-−]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+\-]?\d+)?')


def _options(field, cfg, columns):
    _only(cfg, _METRIC, field)
    src = cfg.get('source', field)
    rule = cfg.get('rule_id', cfg.get('rule'))
    if not isinstance(cfg.get('fullwidth', False), bool):
        raise ValueError('fullwidth must be true or false')
    if 'rule' in cfg and 'rule_id' in cfg and cfg['rule'] != cfg['rule_id']:
        raise ValueError(f'{field}: rule and rule_id disagree')
    if not isinstance(rule, str) or not rule.strip() or src not in columns:
        raise ValueError(f'{field}: specify rule_id and a known source column')
    if 'basis' in cfg and (not isinstance(cfg['basis'], str) or not cfg['basis'].strip()):
        raise ValueError(f'{field}: basis must be non-empty when supplied')
    if 'unit_column' in cfg or 'units' in cfg:
        has_uc = 'unit_column' in cfg
        if ((has_uc and cfg.get('unit_column') not in columns) or not isinstance(cfg.get('units'), dict)
                or not cfg.get('target_unit') or {'unit', 'scale', 'offset'} & cfg.keys()):
            raise ValueError(f'{field}: use units with target_unit (and optional valid unit_column)')
        for unit, v in cfg['units'].items():
            if not unit.strip():
                raise ValueError(f'{field}: unspecified unit')
            if isinstance(v, dict):
                _only(v, 'scale offset', unit)
                if 'scale' not in v:
                    raise ValueError(f'{field}: scale required for {unit}')
    elif cfg.get('unit') != cfg.get('target_unit') and 'unit' in cfg and 'scale' not in cfg:
        raise ValueError(f'{field}: explicit scale required for a unit change')
    if not isinstance(cfg.get('marks', {}), dict):
        raise ValueError(f'{field}: marks must map tokens to flags')
    if 'low' in cfg and 'high' in cfg and Decimal(str(cfg['low'])) > Decimal(str(cfg['high'])):
        raise ValueError(f'{field}: reversed QC bounds')
    _names(cfg.get('missing_flags', []), 'missing_flags')
    return {k: v for k, v in cfg.items()
            if k not in ('source','unit_column','units','missing_flags','rule','rule_id','basis')}


def _observe(r, key, name, cfg, options):
    params = options.copy()
    if 'decimal' not in cfg and getattr(r, '_decimal', None):
        params['decimal'] = r._decimal
    src = cfg.get('source', name)
    if 'units' in cfg:
        params['units_map'] = cfg['units']
        if 'unit_column' in cfg:
            unit = r.get(cfg['unit_column'])
            factor = cfg['units'].get(str(unit).strip()) if unit is not None else None
            params['unit'] = unit
            params['col_unit'] = unit
            if isinstance(factor, dict):
                params.update(factor)
            else:
                params['scale'] = factor
        else:
            params['scale'] = None
    raw = r.get(src, ABSENT)
    event = cell(r, key, src, column=name,
                 rule=cfg.get('rule_id', cfg.get('rule')),
                 **params)
    if event.get('inline_unit') and not event.get('unit'):
        event['unit'] = event['inline_unit']
    # Decimal accepts separators like 1_2. No implicit cleaning of damaged numbers.
    if event['valid'] and cfg.get('field_type') != 'date':
        text = str(raw).strip()
        if cfg.get('fullwidth'):
            text = text.translate(_WIDTH)
        text, _ = _split_inline_unit(text, cfg.get('units'))
        dec_sep = params.get('decimal', '.')
        is_special = bool(_SCI_RE.match(text) or _UNCERT_RE.match(text) or _RANGE_RE.match(text))
        if (not is_special and not _NUMERIC.fullmatch(text)) or '_' in text or (dec_sep == ',' and '.' in text):
            event.update(valid=False, value='', flag='review', converted=False,
                         reason='unexpected number notation')
        elif event.get('unit') is not None and params.get('target_unit') is not None:
            event['converted'] |= str(event['unit']).strip() != params['target_unit']
    return event


def execute(spec, root):
    """Return a single set of rows, row decisions, observations and field summaries."""
    _only(spec, 'input sources evidence key keep fields dedupe normalize_key layout output_contract', 'spec')
    root = Path(root).resolve()
    keys = _names(spec.get('key', []), 'key')
    keep = _names(spec.get('keep', keys), 'keep')
    fields = spec['fields']
    if not isinstance(fields, dict) or not fields:
        raise ValueError('Fill fields with the measurement rules from the work order')
    layout = spec.get('layout', 'wide')
    if layout not in ('wide', 'long'):
        raise ValueError('layout must be wide or long')
    generated = (['field','value','flag','unit'] if layout == 'long' else
                 [c for name, cfg in fields.items() for c in ((name, name + '_flag', name + '_bound') if cfg.get('preserve_censored_bound') else (name, name + '_flag'))])
    _names(keep + generated, 'keep and output')
    data, inputs = _load(spec, root)
    columns = set().union(*(r.keys() for r in data))
    needed = set(keys + keep)
    if spec.get('dedupe') and spec['dedupe'].get('by'):
        needed.add(spec['dedupe']['by'])
    if needed - columns:
        raise ValueError(f'Unknown source columns: {sorted(needed - columns)}')
    options = {name: _options(name, cfg, columns) for name, cfg in fields.items()}
    decisions, resolved, unresolved = _decisions(data, spec, keys)
    clean, log, mapping, output_rows = [], [], [], {}
    summaries = {k: dict(total=0, non_numeric=0, converted=0, changed=0,
                         out_of_range=0, missing=0, flags=Counter(),
                         target_unit=v.get('target_unit'),
                         rule_id=v.get('rule_id', v.get('rule')),
                         basis=v.get('basis'))
                 for k, v in fields.items()}
    for r in data:
        action, winner, rule, reason = decisions[r.ref]
        key = {k: r.get(k) for k in keys} if keys else {'ref': r.ref}
        identity = dict(row_ref=r.ref, source_file=r.source, source_table=r.table,
                        source_row=r.number, key=key)
        mapping.append(dict(identity, action=action, winner_ref=winner,
                            rule_id=rule, reason=reason))
        if action == 'deduplicate':
            continue
        base = {k: r.get(k) for k in keep}
        start = len(clean) + 1
        for name, cfg in fields.items():
            e = _observe(r, key, name, cfg, options[name])
            value, flag = e['value'], e['flag']
            if layout == 'long':
                clean.append(dict(base, field=name, value=value, flag=flag, unit=e['target_unit']))
                pos = len(clean)
            else:
                base[name], base[name+'_flag'] = value, flag
                if cfg.get('preserve_censored_bound'):
                    base[name+'_bound'] = e.get('bound', '')
                pos = start
            before = '' if e['raw'] is None else str(e['raw'])
            changed = before != value or e['converted']
            log.append(dict(identity, output_row=pos, column=name, source_column=e['source_field'],
                            kind=e['kind'], raw_value=e['raw'], cleaned_value=value,
                            source_unit=e['unit'], target_unit=e['target_unit'],
                            flag=flag, converted=e['converted'], changed=changed,
                            valid=e['valid'], rule_id=e['rule'], basis=cfg.get('basis'),
                            missing=not e['valid'] and flag in cfg.get('missing_flags', []),
                            reason=e['reason']))
            m = summaries[name]
            m['total'] += 1
            m['non_numeric'] += int(not e['valid'])
            m['converted'] += int(e['converted'])
            m['changed'] += int(changed)
            m['out_of_range'] += int(flag in ('low','high') and e['valid'])
            m['missing'] += int(log[-1]['missing'])
            m['flags'][flag] += 1
        if layout == 'wide':
            clean.append(base)
        output_rows[r.ref] = list(range(start, len(clean)+1))
    for entry in mapping:
        entry['output_rows'] = output_rows[entry['winner_ref']]
    for name, m in summaries.items():
        m['non_numeric_rate'] = m['non_numeric'] / m['total']
        if 'missing_flags' in fields[name]:
            m['missing_rate'] = m['missing'] / m['total']
        else:
            del m['missing']
    warnings = [dict(row_ref=e['row_ref'], column=e['column'], flag=e['flag'], reason=e['reason'])
                for e in log if e['flag'] == 'review' or 'AMBIGUOUS_DATE' in e['reason']]
    report = dict(input_rows=len(data), retained_rows=len(output_rows),
                  output_rows=len(clean), removed_rows=len(data)-len(output_rows),
                  resolved_groups=resolved, unresolved_groups=unresolved,
                  review_rows=sum(m['action']=='review' for m in mapping),
                  review_cells=sum(e['flag']=='review' for e in log),
                  observed_cells=len(log), changed_cells=sum(e['changed'] for e in log),
                  conversions=sum(e['converted'] for e in log),
                  warnings=warnings, fields=summaries, inputs=inputs)
    return dict(cleaned_table=clean, change_log=log, record_map=mapping, quality_report=report)


def cross_check(products, field_count, layout):
    """Match each event to one source and one output coordinate, without inferring intent."""
    clean, log, mapping, report = (products[k] for k in
        ('cleaned_table', 'change_log', 'record_map', 'quality_report'))
    rows_by_ref = {r['row_ref']:r for r in mapping}
    fields = report['fields']
    retained = sum(r['action'] != 'deduplicate' for r in mapping)
    stride = field_count if layout == 'long' else 1
    if (len(rows_by_ref) != len(mapping) or len(fields) != field_count
            or len(clean) != retained * stride or len(log) != retained * field_count):
        return ['inconsistent source, row or field count']
    cursor = 1
    for r in mapping:
        winner = rows_by_ref.get(r['winner_ref'])
        if r['action'] == 'deduplicate':
            if not winner or winner['action'] != 'keep' or winner['output_rows'] != r['output_rows']:
                return ['invalid deduplication target']
        else:
            if (r['action'] not in ('keep','review') or winner is not r
                    or r['output_rows'] != list(range(cursor, cursor + stride))):
                return ['invalid retained row mapping']
            cursor += stride
    seen, stats, flags = set(), defaultdict(Counter), defaultdict(Counter)
    positions = {k:i if layout == 'long' else 0 for i,k in enumerate(fields)}
    for e in log:
        ref, name, pos = e['row_ref'], e['column'], e['output_row']
        r = rows_by_ref.get(ref)
        if (not r or r['action'] == 'deduplicate' or name not in positions
                or (ref,name) in seen or pos != r['output_rows'][positions[name]]
                or any(e[k] != r[k] for k in ('key','source_file','source_table','source_row'))):
            return ['event source or output coordinate mismatch']
        seen.add((ref,name))
        out = clean[pos-1]
        values = (dict(field=name, value=e['cleaned_value'], flag=e['flag'], unit=e['target_unit'])
                  if layout == 'long' else {name:e['cleaned_value'], name+'_flag':e['flag']})
        if (any(out.get(k, ABSENT) != v for k,v in values.items())
                or any(out[k] != v for k,v in e['key'].items() if k in out and k not in values)
                or e['rule_id'] != fields[name]['rule_id'] or e['basis'] != fields[name]['basis']):
            return ['output value, sample or field rule mismatch']
        f = stats[name]
        f['total'] += 1
        f['non_numeric'] += not e['valid']
        f['out_of_range'] += e['valid'] and e['flag'] in ('low','high')
        for k in ('missing','converted','changed'):
            f[k] += e[k]
        flags[name][e['flag']] += 1
    for name,m in fields.items():
        if (dict(flags[name]) != dict(m['flags']) or
                any(v != m.get(k) for k,v in stats[name].items() if k!='missing' or k in m)):
            return ['field counts disagree with events']
    counts = dict(input_rows=len(mapping), retained_rows=retained, removed_rows=len(mapping)-retained,
                  output_rows=len(clean), observed_cells=len(log),
                  review_rows=sum(r['action']=='review' for r in mapping),
                  review_cells=sum(f['review'] for f in flags.values()),
                  conversions=sum(f['converted'] for f in stats.values()),
                  changed_cells=sum(f['changed'] for f in stats.values()))
    return [k+' disagrees with events' for k,v in counts.items() if report.get(k) != v]
