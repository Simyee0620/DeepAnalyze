"""Pure-stdlib SI dimensional unit algebra with exact Fraction arithmetic, case sensitivity, and anti-collision guards."""
from __future__ import annotations
import re
from fractions import Fraction

_PREFIXES = {
    'f': Fraction(1, 10**15), 'p': Fraction(1, 10**12), 'n': Fraction(1, 10**9),
    'u': Fraction(1, 10**6), 'm': Fraction(1, 10**3), 'c': Fraction(1, 10**2),
    'd': Fraction(1, 10), '': Fraction(1, 1), 'k': Fraction(10**3, 1),
    'M': Fraction(10**6, 1), 'G': Fraction(10**9, 1), 'T': Fraction(10**12, 1),
}

# Dim vector: (M, L, T, N, I, Theta, RatioKind) - RatioKind isolates %, ppm, ppb, ppt from silent cross-conversion
_ATOMS = {
    'g': (Fraction(1), (1, 0, 0, 0, 0, 0, 0)),
    't': (Fraction(10**6), (1, 0, 0, 0, 0, 0, 0)),
    'm': (Fraction(1), (0, 1, 0, 0, 0, 0, 0)),
    'L': (Fraction(1, 1000), (0, 3, 0, 0, 0, 0, 0)),
    'l': (Fraction(1, 1000), (0, 3, 0, 0, 0, 0, 0)),
    's': (Fraction(1), (0, 0, 1, 0, 0, 0, 0)),
    'min': (Fraction(60), (0, 0, 1, 0, 0, 0, 0)),
    'h': (Fraction(3600), (0, 0, 1, 0, 0, 0, 0)),
    'hr': (Fraction(3600), (0, 0, 1, 0, 0, 0, 0)),
    'd': (Fraction(86400), (0, 0, 1, 0, 0, 0, 0)),
    'mol': (Fraction(1), (0, 0, 0, 1, 0, 0, 0)),
    'M': (Fraction(1000), (0, -3, 0, 1, 0, 0, 0)),
    'A': (Fraction(1), (0, 0, 0, 0, 1, 0, 0)),
    'K': (Fraction(1), (0, 0, 0, 0, 0, 1, 0)),
    'W': (Fraction(1000), (1, 2, -3, 0, 0, 0, 0)),
    'J': (Fraction(1000), (1, 2, -2, 0, 0, 0, 0)),
    'N': (Fraction(1000), (1, 1, -2, 0, 0, 0, 0)),
    'Pa': (Fraction(1000), (1, -1, -2, 0, 0, 0, 0)),
    'bar': (Fraction(10**8), (1, -1, -2, 0, 0, 0, 0)),
    'atm': (Fraction(101325000), (1, -1, -2, 0, 0, 0, 0)),
    'V': (Fraction(1000), (1, 2, -3, 0, -1, 0, 0)),
    'Hz': (Fraction(1), (0, 0, -1, 0, 0, 0, 0)),
    'Da': (Fraction(1), (1, 0, 0, -1, 0, 0, 0)),
    # Dimensionless ratios strictly isolated (distinct RatioKind tags prevent silent % <-> ppm)
    '%': (Fraction(1), (0, 0, 0, 0, 0, 0, 1)),
    'permille': (Fraction(1), (0, 0, 0, 0, 0, 0, 2)),
    'ppm': (Fraction(1), (0, 0, 0, 0, 0, 0, 3)),
    'ppb': (Fraction(1), (0, 0, 0, 0, 0, 0, 4)),
    'ppt': (Fraction(1), (0, 0, 0, 0, 0, 0, 5)),
}

# 't' (metric tonne) MUST be in _NO_PREFIX so ft/pt/ct never collide as femto/pico/centi-ton
_NO_PREFIX = {'t', 'min', 'h', 'hr', 'd', 'bar', 'atm', 'K', '%', 'permille', 'ppm', 'ppb', 'ppt'}
_TEMP_ALIASES = {'C': 'C', '°C': 'C', '℃': 'C', 'degC': 'C', 'K': 'K', 'F': 'F', '°F': 'F', '℉': 'F', 'degF': 'F'}
_SUP_MAP = str.maketrans('⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻', '0123456789+-')
_SAFE_ATTACHED_SINGLE = {'%', '℃', '℉', '‰'}


def canonical_unit(u: str | None) -> str:
    """Normalize equivalent Unicode unit spellings (℃==°C, µ==μ, ²==^2) while keeping case (mW != MW)."""
    if u is None:
        return ''
    s = str(u).strip()
    if s in _TEMP_ALIASES:
        return _TEMP_ALIASES[s]
    s = s.replace('‰', 'permille').replace('\u00b5', 'u').replace('\u03bc', 'u').replace('·', '*').replace('⋅', '*')
    s = re.sub(r'([⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+)', lambda m: '^' + m.group(1).translate(_SUP_MAP), s)
    return s


def _parse_single_atom(tok: str) -> tuple[Fraction, tuple[int, ...]] | None:
    m = re.fullmatch(r'([A-Za-z%]+)(?:\^?([+\-]?\d+))?', tok)
    if not m:
        return None
    sym, exp_s = m.group(1), m.group(2)
    exp = int(exp_s) if exp_s else 1
    if sym in _ATOMS:
        f, dim = _ATOMS[sym]
        return (f ** exp if exp >= 0 else Fraction(1, 1) / (f ** (-exp))), tuple(d * exp for d in dim)
    if len(sym) >= 2 and sym[0] in _PREFIXES and sym[1:] in _ATOMS and sym[1:] not in _NO_PREFIX:
        pf = _PREFIXES[sym[0]]
        af, dim = _ATOMS[sym[1:]]
        tot = pf * af
        return (tot ** exp if exp >= 0 else Fraction(1, 1) / (tot ** (-exp))), tuple(d * exp for d in dim)
    return None


def parse_dimension(unit: str) -> tuple[Fraction, tuple[int, ...]] | None:
    """Parse compound unit including parentheses J/(mol*K) and chained slashes mg/L/d."""
    s = canonical_unit(unit)
    if not s or s in ('C', 'F'):
        return None
    # Split on '/' outside parentheses: a/b/c == a/(b*c)
    segments, depth, cur = [], 0, []
    for ch in s:
        if ch == '(':
            depth += 1
            cur.append(ch)
        elif ch == ')':
            depth -= 1
            if depth < 0:
                return None
            cur.append(ch)
        elif ch == '/' and depth == 0:
            segments.append(''.join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    if depth != 0:
        return None
    segments.append(''.join(cur).strip())
    if not segments or not segments[0]:
        return None

    def _collect(expr: str) -> list[str] | None:
        inner = expr.strip()
        while inner.startswith('(') and inner.endswith(')'):
            inner = inner[1:-1].strip()
        if '(' in inner or ')' in inner:
            return None
        toks = [t for t in re.split(r'[\*\s]+', inner) if t]
        return toks if toks else None

    num_tokens = _collect(segments[0])
    if not num_tokens:
        return None
    den_tokens: list[str] = []
    for seg in segments[1:]:
        dt = _collect(seg)
        if not dt:
            return None
        den_tokens.extend(dt)

    factor = Fraction(1, 1)
    dim = [0, 0, 0, 0, 0, 0, 0]
    for tok in num_tokens:
        parsed = _parse_single_atom(tok)
        if parsed is None:
            return None
        f, dv = parsed
        factor *= f
        dim = [a + b for a, b in zip(dim, dv)]
    for tok in den_tokens:
        parsed = _parse_single_atom(tok)
        if parsed is None:
            return None
        f, dv = parsed
        factor /= f
        dim = [a - b for a, b in zip(dim, dv)]
    return factor, tuple(dim)


def resolve_conversion_fraction(src_unit: str, target_unit: str) -> tuple[Fraction, Fraction] | None:
    """Return exact rational (scale_frac, offset_frac) with reversibility check, or None if incompatible."""
    if not src_unit or not target_unit:
        return None
    su, tu = canonical_unit(src_unit), canonical_unit(target_unit)
    if su == tu:
        return (Fraction(1), Fraction(0))
    if su in _TEMP_ALIASES and tu in _TEMP_ALIASES:
        sc, tc = _TEMP_ALIASES[su], _TEMP_ALIASES[tu]
        to_k = {
            'K': (Fraction(1), Fraction(0)),
            'C': (Fraction(1), Fraction(27315, 100)),
            'F': (Fraction(5, 9), Fraction(45967, 100) * Fraction(5, 9)),
        }
        a1, b1 = to_k[sc]
        a2, b2 = to_k[tc]
        scale, offset = a1 / a2, (b1 - b2) / a2
        assert (Fraction(1) / scale) * scale == 1
        return (scale, offset)
    p1, p2 = parse_dimension(src_unit), parse_dimension(target_unit)
    if p1 is None or p2 is None:
        return None
    f1, d1 = p1
    f2, d2 = p2
    if d1 != d2:
        return None
    scale = f1 / f2
    assert scale * (f2 / f1) == 1
    return (scale, Fraction(0))


_AUTO_UNIT_TAIL = re.compile(r'^(.*?(?:[0-9\u2070\u00b9\u00b2\u00b3\u2074-\u2079]))(\s*)([A-Za-z%℃℉°µμ‰][A-Za-z0-9/%℃℉°µμ‰\-\^²³⁰¹⁴⁵⁶⁷⁸⁹⁺⁻·\*\(\)]*)$')


def split_inline_unit(text: str, explicit_units: dict | None = None, auto_si: bool = False) -> tuple[str, str | None]:
    """Extract trailing unit case-sensitively; guard single-letter sample codes like 12C/10A unless separated by space."""
    if explicit_units:
        for u in sorted((k for k in explicit_units if k.strip()), key=len, reverse=True):
            if text.endswith(u) and len(text) > len(u):
                prefix = text[:-len(u)]
                if prefix[-1].isspace() or prefix[-1] in '0123456789\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079':
                    return prefix.strip(), u
    if auto_si:
        m = _AUTO_UNIT_TAIL.match(text)
        if m:
            prefix, space, cand = m.group(1).strip(), m.group(2), m.group(3).strip()
            # Guard against misreading sample IDs like "12C" or "10A" as temperature/current
            if len(cand) == 1 and not space and cand not in _SAFE_ATTACHED_SINGLE:
                return text, None
            if cand in _TEMP_ALIASES or parse_dimension(cand) is not None:
                return prefix, cand
    return text, None
