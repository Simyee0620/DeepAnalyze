"""Composable scientific cleaning primitives (pure Python 3.9+ stdlib, exact Fraction affine math)."""
from __future__ import annotations
import csv
import hashlib
import io
import json
import re
import sqlite3
import unicodedata
from collections import defaultdict
from decimal import Decimal, InvalidOperation, localcontext, ROUND_HALF_UP
from fractions import Fraction
from pathlib import Path
from table_probe import probe_encoding, _detect_preamble_and_delimiter, read_xlsx_rows
from units_engine import canonical_unit, resolve_conversion_fraction, split_inline_unit

ABSENT = object()
_WIDTH = str.maketrans('０１２３４５６７８９．＋－，Ｅｅ', '0123456789.+-,Ee')
_SUPERS = str.maketrans('\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079\u207a\u207b', '0123456789+-')
_SCI_RE = re.compile(r'^([+\-\u2212]?\d+(?:[.,]\d+)?)\s*[\u00d7\u2715\u00b7\*]\s*10(?:\^|\*\*)?([+\-\u2212\u2070\u00b9\u00b2\u00b3\u2074-\u2079\u207a\u207b0-9]+)$')
_THOUSANDS_RE = re.compile(r'^[+\-\u2212]?\d{1,3}(?:,\d{3})+(?:\.\d+)?(?:[eE][+\-]?\d+)?$')
_CENSOR_RE = re.compile(r'^(<=|<|>=|>)\s*(.+)$')
_UNCERT_RE = re.compile(r'^(.+?)\s*(?:±|\+/-)\s*(.+)$')
_RANGE_RE = re.compile(r'^(.+?)\s*(?:–|—|~|\bto\b)\s*(.+)$')
_MONTHS = {'jan': 1, 'feb': 2, 'mar': 3, 'apr': 4, 'may': 5, 'jun': 6, 'jul': 7, 'aug': 8, 'sep': 9, 'oct': 10, 'nov': 11, 'dec': 12}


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
    """Preserve logical record numbers, source tokens, JSON key presence, SQLite tables, and .xlsx sheets."""
    p = Path(path)
    name = source or p.name
    suffix = p.suffix.lower()
    if suffix in ('.db', '.sqlite', '.sqlite3'):
        if not table:
            raise ValueError('Specify table= explicitly')
        db = sqlite3.connect(p.resolve().as_uri() + '?mode=ro', uri=True)
        try:
            cur = db.execute('SELECT * FROM "' + table.replace('"', '""') + '"')
            for n, values in enumerate(cur, 1):
                yield Row(zip((d[0] for d in cur.description), values), name, n, table)
        finally:
            db.close()
        return
    if suffix == '.xlsx':
        header, data = read_xlsx_rows(p, sheet_name=table)
        if header and len(header) != len(set(header)):
            raise ValueError(f'{name}: repeated column names')
        for n, item in enumerate(data, 1):
            if len(item) != len(header):
                raise ValueError(f'{name}:{n} expected {len(header)} fields, saw {len(item)}')
            yield Row(dict(zip(header, item)), name, n, table)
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
                items = next((obj[k] for k in ('rows', 'records', 'data', 'items') if isinstance(obj.get(k), list)), [obj])
            else:
                items = obj
        if isinstance(items, (dict, str)):
            raise ValueError('Expected records')
    else:
        offset, delimiter = _detect_preamble_and_delimiter(text.splitlines(), suffix)
        stream = io.StringIO(text, newline='')
        for _ in range(offset if skip is None else skip):
            stream.readline()
        items = csv.reader(stream, delimiter=sep or delimiter, strict=True)
        header = next(items, None)
    if header is not None and len(header) != len(set(header)):
        raise ValueError(f'{name}: repeated column names')
    if join_excess is not None and (not isinstance(join_excess, dict) or not header or suffix not in ('.csv', '.tsv', '.txt', '.dat') or repair):
        raise ValueError('join_excess requires a delimited table and explicit row mapping')
    for n, item in enumerate(items, 1):
        if not isinstance(item, dict):
            if not isinstance(item, list) or header is None:
                raise ValueError(f'{name}:{n} needs field names')
            if len(item) == len(header) + 1 and join_excess and str(n) in join_excess:
                col = header.index(join_excess[str(n)])
                item[col:col + 2] = [(sep or delimiter).join(item[col:col + 2])]
            if len(item) != len(header) and repair:
                item = repair(item, n)
            if len(item) != len(header):
                raise ValueError(f'{name}:{n} expected {len(header)} fields, saw {len(item)}')
            item = dict(zip(header, item))
        yield Row(item, name, n, table)


def select(records, key, rank):
    data = list(records)
    groups = defaultdict(list)
    for i, r in enumerate(data):
        k = key(r)
        parts = k if isinstance(k, tuple) else (k,)
        if any(v is None or v is ABSENT or not str(v).strip() for v in parts):
            raise ValueError(f'Incomplete key at record {i + 1}')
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
        dropped.update((i, winner) for i in ix if i != winner)
    return ([r for i, r in enumerate(data) if i not in dropped], [(data[i], data[w]) for i, w in sorted(dropped.items())], ties)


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


def normalize_key_value(val, rules=None, aliases=None):
    s = '' if val is None or val is ABSENT else str(val)
    for op in (rules or ()):
        if op == 'strip':
            s = s.strip()
        elif op == 'casefold':
            s = s.casefold()
        elif op == 'nfkc':
            s = unicodedata.normalize('NFKC', s)
        elif op == 'collapse_spaces':
            s = re.sub(r'\s+', ' ', s).strip()
        elif op in ('strip_separators', 'alnum_only'):
            s = re.sub(r'[\s\-_/]+', '', s)
        else:
            raise ValueError(f'Unknown key normalization rule: {op}')
    if aliases and s in aliases:
        s = str(aliases[s])
    return s


def _norm_num_str(s, decimal='.'):
    t = s.strip().replace('\u2212', '-')
    if decimal == '.' and _THOUSANDS_RE.fullmatch(t):
        t = t.replace(',', '')
    m = _SCI_RE.match(t)
    if m:
        t = f"{m.group(1)}e{m.group(2).translate(_SUPERS).replace(chr(0x2212), '-')}"
    return t.replace(decimal, '.')


def _apply_affine(d: Decimal, a_frac: Fraction, b_frac: Fraction, digits, rounding, preserve_trailing=False):
    """Evaluate d * a + b exactly in Fraction first to eliminate rational rounding drift (e.g. 212 F -> exact 100 C)."""
    exact = Fraction(d) * a_frac + b_frac
    with localcontext() as ctx:
        ctx.prec = max(40, abs(digits or 0) + 28)
        target = Decimal(exact.numerator) / Decimal(exact.denominator)
        final = target if digits is None else target.quantize(Decimal(1).scaleb(-digits), rounding=rounding)
    shown = format(final, 'f')
    if digits is None and '.' in shown and (a_frac != 1 or b_frac != 0) and not preserve_trailing:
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


def _to_frac(v) -> Fraction:
    return v if isinstance(v, Fraction) else Fraction(Decimal(str(v)))


def _lookup_unit(unit_str, units_map, target_unit, auto_units):
    if units_map:
        if unit_str in units_map:
            fac = units_map[unit_str]
            return (_to_frac(fac['scale']), _to_frac(fac.get('offset', 0))) if isinstance(fac, dict) else (_to_frac(fac), Fraction(0))
        cu = canonical_unit(unit_str)
        for k, fac in units_map.items():
            if canonical_unit(k) == cu:
                return (_to_frac(fac['scale']), _to_frac(fac.get('offset', 0))) if isinstance(fac, dict) else (_to_frac(fac), Fraction(0))
    if auto_units and target_unit:
        return resolve_conversion_fraction(unit_str, target_unit)
    return None


def measure(raw, *, marks=None, scale=1, offset=0, digits=None, rounding=ROUND_HALF_UP,
            low=None, high=None, stage='target', decimal='.', zero='ok', converted=None, fullwidth=False,
            documented_zero_code=False, preserve_censored_bound=False, preserve_trailing_zeros=False,
            field_type=None, units_map=None, col_unit=None, default_unit=None, target_unit=None, auto_units=False):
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

    # Resolve inline unit (including dual-sided unit expressions like "25.0 ℃ ± 0.5 ℃" or "10 mg/L – 20 mg/L")
    s_stripped, inline_u = split_inline_unit(s, units_map, auto_si=bool(auto_units))
    effective_u = None
    if inline_u is not None:
        cu = None if col_unit is None else str(col_unit).strip()
        if cu and canonical_unit(cu) != canonical_unit(inline_u):
            return dict(rec, flag='review', reason=f'UNIT_CONFLICT: inline {inline_u!r} != column {cu!r}')
        s = s_stripped
        effective_u = inline_u
        rec['inline_unit'] = inline_u
    elif col_unit is not None and str(col_unit).strip():
        effective_u = str(col_unit).strip()
    elif default_unit is not None and str(default_unit).strip():
        effective_u = str(default_unit).strip()

    a_frac = b_frac = None
    if effective_u is not None:
        conv = _lookup_unit(effective_u, units_map, target_unit, auto_units)
        if conv is not None:
            a_frac, b_frac = conv
        elif inline_u is not None or units_map is not None or auto_units:
            return dict(rec, flag='review', reason=f'unit mapping unresolved for {effective_u!r}')
    else:
        if scale is None or offset is None:
            return dict(rec, flag='review', reason='unit mapping unresolved')
        a_frac, b_frac = _to_frac(scale), _to_frac(offset)
    if a_frac == 0:
        raise ValueError('Expected nonzero scale')
    is_conv = (a_frac != 1 or b_frac != 0) if converted is None else bool(converted)

    cm = _CENSOR_RE.match(s)
    if cm:
        op, rhs = cm.group(1), cm.group(2)
        try:
            bx = Decimal(_norm_num_str(rhs, decimal))
            if bx.is_finite():
                _, _, bshown = _apply_affine(bx, a_frac, b_frac, digits, rounding, preserve_trailing_zeros)
                cflag = 'below_lod' if op in ('<', '<=') else 'above_uloq'
                out = dict(rec, flag=cflag, converted=is_conv, reason=f'censored {op} {bx} -> {op} {bshown}', censored_bound=f'{op}{bshown}')
                if preserve_censored_bound:
                    out['bound'] = f'{op}{bshown}'
                return out
        except InvalidOperation:
            pass

    for regex, is_uncert in ((_UNCERT_RE, True), (_RANGE_RE, False)):
        m = regex.match(s)
        if not m:
            continue
        lhs_s, rhs_s = m.group(1).strip(), m.group(2).strip()
        lhs_num, lhs_u = split_inline_unit(lhs_s, units_map, auto_si=bool(auto_units))
        rhs_num, rhs_u = split_inline_unit(rhs_s, units_map, auto_si=bool(auto_units))
        if lhs_u and inline_u and canonical_unit(lhs_u) != canonical_unit(inline_u):
            return dict(rec, flag='review', reason=f'UNIT_CONFLICT: {lhs_u!r} vs {inline_u!r}')
        if lhs_u and rhs_u and canonical_unit(lhs_u) != canonical_unit(rhs_u):
            return dict(rec, flag='review', reason=f'UNIT_CONFLICT: {lhs_u!r} vs {rhs_u!r}')
        try:
            x1, x2 = Decimal(_norm_num_str(lhs_num, decimal)), Decimal(_norm_num_str(rhs_num, decimal))
            if x1.is_finite() and x2.is_finite() and (not is_uncert or x2 >= 0):
                t1, f1, s1 = _apply_affine(x1, a_frac, b_frac, digits, rounding, preserve_trailing_zeros)
                if is_uncert:
                    _, _, s2 = _apply_affine(x2, abs(a_frac), Fraction(0), digits, rounding, preserve_trailing_zeros)
                    shown = f'{s1} ± {s2}'
                    flag = zero if x1 == 0 else 'ok'
                    cv = {'raw': x1, 'target': t1, 'rounded': f1}[stage]
                    if low is not None and cv < Decimal(str(low)): flag = 'low'
                    if high is not None and cv > Decimal(str(high)): flag = 'high'
                    return dict(rec, value=shown, flag=flag, valid=True, target=t1, reason=f'uncertainty {x1}±{x2} -> {shown}', converted=is_conv)
                _, _, s2 = _apply_affine(x2, a_frac, b_frac, digits, rounding, preserve_trailing_zeros)
                return dict(rec, value=f'{s1} – {s2}', flag='ok', valid=True, reason=f'interval {x1}–{x2} -> {s1}–{s2}', converted=is_conv)
        except InvalidOperation:
            pass

    try:
        x = Decimal(_norm_num_str(s, decimal))
    except InvalidOperation:
        return dict(rec, flag='review', reason='not a scalar, retain source')
    if not x.is_finite():
        return dict(rec, flag='invalid', reason='non-finite')
    target, final, shown = _apply_affine(x, a_frac, b_frac, digits, rounding, preserve_trailing_zeros)
    v = {'raw': x, 'target': target, 'rounded': final}[stage]
    flag = zero if x == 0 else 'ok'
    if low is not None and v < Decimal(str(low)):
        flag = 'low'
    if high is not None and v > Decimal(str(high)):
        flag = 'high'
    why = f'{x} × {a_frac} + {b_frac} = {target}'
    if digits is not None:
        why += f', {rounding}({digits})'
    if low is not None or high is not None:
        why += f', QC {stage} {v} in [{low},{high}]? {flag}'
    rec.update(value=shown, flag=flag, valid=True, target=target, reason=why, converted=is_conv)
    return rec


def cell(row, key, field, *, rule, column=None, unit=None, target_unit=None, **options):
    fact = measure(row.get(field, ABSENT), target_unit=target_unit, **options)
    return dict(fact, ref=row.ref, key=key, field=column or field, source_field=field,
                unit=fact.get('inline_unit') or unit, target_unit=target_unit, rule=rule)


def check(result, *, required=(), files=(), counts=(), events=()):
    errors = [f'missing key {k}' for k in required if k not in result]
    for path in files:
        p = Path(path)
        try:
            with p.open('rb') as f:
                if not f.read(1):
                    errors.append(f'empty file {p}')
            if p.suffix.lower() == '.json':
                json.loads(p.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError) as exc:
            errors.append(str(exc))
    errors.extend(f'count {a} != {b}' for a, b in counts if a != b)
    errors.extend(f"imputed {e.get('ref', '')} {e.get('field', '')}" for e in events
                  if e.get('valid') is False and e.get('value') not in ('', None))
    return errors
