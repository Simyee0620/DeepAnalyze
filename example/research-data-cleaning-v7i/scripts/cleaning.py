"""Small, composable helpers for a case-specific Python cleaning script. Python 3.11+."""
import csv
import hashlib
import io
import json
import re
import sqlite3
from collections import defaultdict
from decimal import Decimal, InvalidOperation, localcontext, ROUND_HALF_UP
from pathlib import Path
from table_probe import probe_encoding, _detect_preamble_and_delimiter

ABSENT = object()


class Token(str):
    """A JSON number with its original exponent and trailing zeros."""


class Row(dict):
    def __init__(self, values, filename, number, table=None):
        super().__init__(values)
        self.source, self.table, self.number = filename, table, number
        self.ref = filename + (f'/{table}' if table else '') + f':{number}'


def fingerprint(paths):
    return {str(p): hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in paths}


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('Repeated JSON key, resolve from source before use')
    return obj


def rows(path, *, sep=None, encoding=None, skip=None, table=None, repair=None, source=None, join_excess=None):
    """Preserve logical record numbers, source tokens and JSON key presence."""
    p = Path(path)
    name = source or p.name
    suffix = p.suffix.lower()
    if suffix in ('.db', '.sqlite', '.sqlite3'):
        if not table:
            raise ValueError('Specify table= explicitly')
        db = sqlite3.connect(p.resolve().as_uri() + '?mode=ro', uri=True)
        try:
            cur = db.execute('SELECT * FROM "' + table.replace('"','""') + '"')
            for n, values in enumerate(cur, 1):
                yield Row(zip((d[0] for d in cur.description),values), name, n, table)
        finally:
            db.close()
        return
    raw = p.read_bytes()
    if encoding:
        text = raw.decode(encoding).removeprefix('\ufeff')
    else:
        text, info = probe_encoding(raw)
        if info['replacement_char_count'] or info['mojibake_suspected']:
            raise ValueError(f'{name}: verify encoding, then specify encoding=')
    header = None
    if suffix in ('.json', '.jsonl', '.ndjson'):
        def load(s):
            return json.loads(s, parse_float=Token, parse_int=Token, object_pairs_hook=_unique)
        if suffix != '.json':
            items = (load(line) for line in text.splitlines() if line.strip())
        else:
            obj = load(text)
            if table:
                items = obj[table]
            elif isinstance(obj, dict):
                header = obj.get('columns')
                items = next((obj[k] for k in ('rows','records','data','items')
                              if isinstance(obj.get(k), list)), [obj])
            else:
                items = obj
        if isinstance(items, (dict, str)):
            raise ValueError('Expected records')
    else:
        offset, delimiter = _detect_preamble_and_delimiter(text.splitlines(),suffix)
        stream = io.StringIO(text, newline='')
        for _ in range(offset if skip is None else skip):
            stream.readline()
        items = csv.reader(stream, delimiter=sep or delimiter, strict=True)
        header = next(items, None)
    if header is not None and len(header) != len(set(header)):
        raise ValueError(f'{name}: repeated column names')
    # A work order may identify one split field on a particular logical row.
    if join_excess is not None and (not isinstance(join_excess, dict) or not header
            or suffix not in ('.csv','.tsv','.txt','.dat') or repair):
        raise ValueError('join_excess requires a delimited table and explicit row mapping')
    for n, item in enumerate(items, 1):
        if not isinstance(item, dict):
            if not isinstance(item, list) or header is None:
                raise ValueError(f'{name}:{n} needs field names')
            if len(item) == len(header)+1 and join_excess and str(n) in join_excess:
                col = header.index(join_excess[str(n)])
                item[col:col+2] = [(sep or delimiter).join(item[col:col+2])]
            if len(item) != len(header) and repair:
                item = repair(item, n)
            if len(item) != len(header):
                raise ValueError(f'{name}:{n} expected {len(header)} fields, saw {len(item)}')
            item = dict(zip(header,item))
        yield Row(item, name, n, table)


def select(records, key, rank):
    """Keep unique best ranked rows. Unresolved groups survive intact."""
    data = list(records)
    groups = defaultdict(list)
    for i,r in enumerate(data):
        k = key(r)
        parts = k if isinstance(k,tuple) else (k,)
        if any(v is None or v is ABSENT or not str(v).strip() for v in parts):
            raise ValueError(f'Incomplete key at record {i+1}')
        groups[k].append(i)
    dropped, ties = {}, []
    for ix in groups.values():
        if len(ix) < 2:
            continue
        ranks = [rank(data[i]) for i in ix]
        best = max(ranks)
        if ranks.count(best) != 1:
            ties.append([data[i] for i in ix])
            continue
        winner = ix[ranks.index(best)]
        dropped.update((i,winner) for i in ix if i != winner)
    return ([r for i,r in enumerate(data) if i not in dropped],
            [(data[i],data[w]) for i,w in sorted(dropped.items())],ties)


_WIDTH = str.maketrans('０１２３４５６７８９．＋－，Ｅｅ', '0123456789.+-,Ee')
_SUPERS = str.maketrans('\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079\u207a\u207b', '0123456789+-')
_SCI_RE = re.compile(r'^([+\-\u2212]?\d+(?:[.,]\d+)?)\s*[\u00d7\u2715\u00b7\*]\s*10(?:\^|\*\*)?([+\-\u2212\u2070\u00b9\u00b2\u00b3\u2074-\u2079\u207a\u207b0-9]+)$')
_CENSOR_RE = re.compile(r'^(<=|<|>=|>)\s*(.+)$')
_UNCERT_RE = re.compile(r'^(.+?)\s*(?:±|\+/-)\s*(.+)$')
_RANGE_RE = re.compile(r'^([+\-−]?\d+(?:[.,]\d+)?(?:[eE][+\-]?\d+)?)\s*(?:–|—|~|\bto\b)\s*([+\-−]?\d+(?:[.,]\d+)?(?:[eE][+\-]?\d+)?)$')
_MONTHS = {'jan':1,'feb':2,'mar':3,'apr':4,'may':5,'jun':6,'jul':7,'aug':8,'sep':9,'oct':10,'nov':11,'dec':12}


def safe_left_join(left_rows, right_rows, key_fn, *, right_prefix=''):
    """Left-join with strict 1:1/N:1 guard: reject duplicate right keys to prevent row explosion."""
    index = {}
    for r in right_rows:
        k = key_fn(r)
        if k in index:
            raise ValueError(f'Many-to-many join explosion rejected: duplicate right key {k!r}')
        index[k] = r
    merged = []
    for l in left_rows:
        row = dict(l)
        r = index.get(key_fn(l))
        if r is not None:
            for col, val in r.items():
                target = f'{right_prefix}{col}' if right_prefix and col in row else col
                if target not in row:
                    row[target] = val
        merged.append(row)
    return merged


def _split_inline_unit(s, units_map):
    if not units_map:
        return s, None
    for u in sorted((k for k in units_map if k.strip()), key=len, reverse=True):
        if s.endswith(u) and len(s) > len(u):
            prefix = s[:-len(u)]
            if prefix[-1].isspace() or prefix[-1] in '0123456789\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079':
                return prefix.strip(), u
    return s, None


def _norm_num_str(s, decimal='.'):
    t = s.strip().replace('−', '-')
    m = _SCI_RE.match(t)
    if m:
        t = f"{m.group(1)}e{m.group(2).translate(_SUPERS).replace('−', '-')}"
    return t.replace(decimal, '.')


def _fmt_dec(d, digits, rounding, scale, offset, preserve_trailing=False):
    with localcontext() as ctx:
        ctx.prec = max(40, sum(len(x.as_tuple().digits) + abs(x.as_tuple().exponent) for x in (d, scale, offset)) + abs(digits or 0) + 5)
        target = d * scale + offset
        final = target if digits is None else target.quantize(Decimal(1).scaleb(-digits), rounding=rounding)
    shown = format(final, 'f')
    if digits is None and '.' in shown and (scale != 1 or offset != 0) and not preserve_trailing:
        shown = shown.rstrip('0').rstrip('.')
    return target, final, shown


def _parse_date(s):
    t = s.strip()
    m = re.fullmatch(r'(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})', t)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f'{y:04d}-{mo:02d}-{d:02d}', None
    m = re.fullmatch(r'(\d{1,2})[-/\s]([A-Za-z]{3})[-/\s,](\d{4})', t)
    if m and m.group(2).lower() in _MONTHS:
        return f'{int(m.group(3)):04d}-{_MONTHS[m.group(2).lower()]:02d}-{int(m.group(1)):02d}', None
    m = re.fullmatch(r'(\d{1,2})[-/](\d{1,2})[-/](\d{4})', t)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if a <= 12 and b <= 12 and a != b:
            return None, 'AMBIGUOUS_DATE'
        mo, d = (a, b) if b > 12 else (b, a)
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f'{y:04d}-{mo:02d}-{d:02d}', None
    return None, 'invalid date'


def measure(raw, *, marks=None, scale=1, offset=0, digits=None, rounding=ROUND_HALF_UP,
            low=None, high=None, stage='target', decimal='.', zero='ok', converted=None, fullwidth=False,
            documented_zero_code=False, preserve_censored_bound=False, preserve_trailing_zeros=False,
            field_type=None, units_map=None, col_unit=None):
    """Explicit sentinels only. No guessed unit, grouping separator or imputation."""
    if stage not in ('raw', 'target', 'rounded') or decimal not in ('.', ','):
        raise ValueError('Unknown QC stage or decimal notation')
    original = None if raw is ABSENT else raw
    kind = ('absent' if raw is ABSENT else 'null' if raw is None else
            'number' if isinstance(raw, (Token, int, float, Decimal)) and not isinstance(raw, bool) else 'text')
    rec = dict(raw=original, kind=kind, value='', valid=False, converted=False)
    s = '' if raw is ABSENT or raw is None else str(raw).strip()
    token = raw if raw is ABSENT or raw is None else s
    if marks and token in marks:
        is_zero_token = False
        if not documented_zero_code and kind in ('number', 'text') and s:
            try:
                is_zero_token = Decimal(_norm_num_str(s, decimal)) == 0
            except InvalidOperation:
                is_zero_token = False
        if not is_zero_token:
            return dict(rec, flag=marks[token], reason=f'dictionary {kind} {s!r}')
    if not s:
        return dict(rec, flag='blank' if kind == 'text' else kind, reason=f'{kind} without number')
    if fullwidth:
        s = s.translate(_WIDTH)
    if field_type == 'date':
        iso, err = _parse_date(s)
        if err:
            return dict(rec, flag='review', reason=err)
        return dict(rec, value=iso, flag='ok', valid=True, converted=(s != iso), reason=f'date {s} -> {iso}')
    s_stripped, inline_u = _split_inline_unit(s, units_map)
    if inline_u is not None:
        cu = None if col_unit is None else str(col_unit).strip()
        if cu and cu != inline_u:
            return dict(rec, flag='review', reason=f'UNIT_CONFLICT: inline {inline_u!r} != column {cu!r}')
        s = s_stripped
        factor = units_map.get(inline_u)
        if isinstance(factor, dict):
            scale, offset = factor.get('scale'), factor.get('offset', 0)
        else:
            scale = factor
        rec['inline_unit'] = inline_u
    if scale is None or offset is None:
        return dict(rec, flag='review', reason='unit mapping unresolved')
    a, b = Decimal(str(scale)), Decimal(str(offset))
    if not (a.is_finite() and b.is_finite()) or not a:
        raise ValueError('Expected a finite nonzero scale and finite offset')
    cm = _CENSOR_RE.match(s)
    if cm:
        op, rhs = cm.group(1), cm.group(2)
        try:
            bx = Decimal(_norm_num_str(rhs, decimal))
            if bx.is_finite():
                _, _, bshown = _fmt_dec(bx, digits, rounding, a, b, preserve_trailing_zeros)
                cflag = 'below_lod' if op in ('<', '<=') else 'above_uloq'
                out = dict(rec, flag=cflag, converted=(a != 1 or b != 0),
                           reason=f'censored {op} {bx} -> {op} {bshown}', censored_bound=f'{op}{bshown}')
                if preserve_censored_bound:
                    out['bound'] = f'{op}{bshown}'
                return out
        except InvalidOperation:
            pass
    um = _UNCERT_RE.match(s)
    if um:
        try:
            cx = Decimal(_norm_num_str(um.group(1), decimal))
            ex = Decimal(_norm_num_str(um.group(2), decimal))
            if cx.is_finite() and ex.is_finite() and ex >= 0:
                ct, cf, cshown = _fmt_dec(cx, digits, rounding, a, b, preserve_trailing_zeros)
                _, _, eshown = _fmt_dec(ex, digits, rounding, abs(a), Decimal(0), preserve_trailing_zeros)
                shown = f'{cshown} ± {eshown}'
                flag = zero if cx == 0 else 'ok'
                cv = {'raw': cx, 'target': ct, 'rounded': cf}[stage]
                if low is not None and cv < Decimal(str(low)): flag = 'low'
                if high is not None and cv > Decimal(str(high)): flag = 'high'
                return dict(rec, value=shown, flag=flag, valid=True, target=ct,
                            reason=f'uncertainty {cx}±{ex} -> {shown}', converted=(a != 1 or b != 0) if converted is None else bool(converted))
        except InvalidOperation:
            pass
    rm = _RANGE_RE.match(s)
    if rm:
        try:
            lx, hx = Decimal(_norm_num_str(rm.group(1), decimal)), Decimal(_norm_num_str(rm.group(2), decimal))
            if lx.is_finite() and hx.is_finite():
                _, _, lshown = _fmt_dec(lx, digits, rounding, a, b, preserve_trailing_zeros)
                _, _, hshown = _fmt_dec(hx, digits, rounding, a, b, preserve_trailing_zeros)
                shown = f'{lshown} – {hshown}'
                return dict(rec, value=shown, flag='ok', valid=True,
                            reason=f'interval {lx}–{hx} -> {shown}', converted=(a != 1 or b != 0) if converted is None else bool(converted))
        except InvalidOperation:
            pass
    try:
        x = Decimal(_norm_num_str(s, decimal))
    except InvalidOperation:
        return dict(rec, flag='review', reason='not a scalar, retain source')
    if not x.is_finite():
        return dict(rec, flag='invalid', reason='non-finite')
    target, final, shown = _fmt_dec(x, digits, rounding, a, b, preserve_trailing_zeros)
    v = {'raw': x, 'target': target, 'rounded': final}[stage]
    flag = zero if x == 0 else 'ok'
    if low is not None and v < Decimal(str(low)):
        flag = 'low'
    if high is not None and v > Decimal(str(high)):
        flag = 'high'
    why = f'{x} × {a} + {b} = {target}'
    if digits is not None:
        why += f', {rounding}({digits})'
    if low is not None or high is not None:
        why += f', QC {stage} {v} in [{low},{high}]? {flag}'
    rec.update(value=shown, flag=flag, valid=True, target=target, reason=why,
               converted=(a != 1 or b != 0) if converted is None else bool(converted))
    return rec


def cell(row, key, field, *, rule, column=None, unit=None, target_unit=None, **options):
    """Create one immutable-in-use observation from the chosen source, before sorting."""
    fact = measure(row.get(field, ABSENT), **options)
    return dict(fact,ref=row.ref,key=key,field=column or field,source_field=field,
                unit=unit,target_unit=target_unit,rule=rule)


def products(events, *, drops=(), ties=()):
    """Pivot observations; one ledger record per cell and per-field counts on retained rows."""
    by_key, ledger, counts = {}, [], {}
    for e in events:
        col,k = e['field'],e['key']
        row = by_key.setdefault(k,dict(key=k))
        if col in row or col+'_flag' in row:
            raise ValueError(f'Ambiguous output identity: {k!r}, {col}')
        row[col],row[col+'_flag'] = e['value'],e['flag']
        ledger.append(dict(row_ref=e['ref'],key=k,column=col,raw_value=e['raw'],
                           cleaned_value=e['value'],action=e['flag'],rule_id=e['rule'],
                           reason=e['reason'],source_column=e['source_field'],kind=e['kind'],
                           source_unit=e['unit'],target_unit=e['target_unit']))
        m = counts.setdefault(col,dict(total=0,non_numeric=0,converted=0,flags={},changed=0))
        m['total'] += 1
        m['non_numeric'] += int(not e['valid'])
        m['converted'] += int(e['converted'])
        f=e['flag']
        m['flags'][f] = m['flags'].get(f,0)+1
        m['changed'] += int(str(e['raw'])!=e['value'] or e['converted'] or f!='ok')
    for m in counts.values():
        m['non_numeric_rate'] = m['non_numeric']/m['total']
    for loser,winner in drops:
        ledger.append(dict(row_ref=loser.ref, winner=winner.ref,
                           column='*',action='deduplicate',reason='explicit priority'))
    if drops or ties:
        if '_rows' in counts:
            raise ValueError('reserved summary name _rows already in use')
        counts['_rows'] = dict(removed=len(drops),output=len(by_key),unresolved_groups=len(ties),
                               resolved_groups=len({winner.ref for _,winner in drops}))
    return list(by_key.values()),ledger,counts


def check(result, *, required=(), files=(), counts=(), events=()):
    """Only concrete contradictions. Pass exact keys, promised paths and comparable counts."""
    errors = [f'missing key {k}' for k in required if k not in result]
    for path in files:
        p=Path(path)
        try:
            with p.open('rb') as f:
                if not f.read(1):
                    errors.append(f'empty file {p}')
            if p.suffix.lower()=='.json':
                json.loads(p.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError) as exc:
            errors.append(str(exc))
    errors.extend(f'count {a} != {b}' for a,b in counts if a!=b)
    errors.extend(f"imputed {e.get('ref','')} {e.get('field','')}" for e in events
                  if e.get('valid') is False and e.get('value') not in ('',None))
    return errors
