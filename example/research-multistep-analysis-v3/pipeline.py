#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
deterministic, auditable multistep scientific-data-analysis pipeline.

Runs one complete analysis chain inside the Playground runtime:
  input inventory -> import -> cleaning (missing / outliers / duplicates /
  types / units) -> statistics (assumption-gated tests) -> visualization
  (chart-decision rules) -> SQLite queries -> report -> result.json -> QC.

Design guarantees
-----------------
* Every data-changing action is recorded in a change log with rule id,
  reason, affected rows and before/after counts. Nothing is dropped silently.
* All downstream numbers come from computed values, never hand-typed.
* Each stage is isolated: a failure in one stage is recorded and the run
  continues, so a partial result is always produced.
* Reproducible: fixed seeds, recorded input hashes, recorded library
  versions, and a single `python3 pipeline.py` invocation.

Usage
-----
  python3 pipeline.py --case /input --work /app/work --out /app/output \
      [--rules /app/work/case_rules.json] [--no-figures] [--seed 0]

Exit codes: 0 complete or partial (see result.json status); 2 fatal.
"""

import argparse
import csv
import datetime as _dt
import hashlib
import io
import json
import math
import os
import random
import re
import sqlite3
import sys
import traceback

try:
    import numpy as np
except Exception as _e:  # pragma: no cover
    np = None
try:
    import pandas as pd
except Exception as _e:  # pragma: no cover
    pd = None
try:
    import scipy as _scipy
    from scipy import stats as _sp
except Exception as _e:  # pragma: no cover
    _scipy = None
    _sp = None
try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    _MPL = True
except Exception as _e:  # pragma: no cover
    _MPL = False

# --------------------------------------------------------------------------
# small utilities
# --------------------------------------------------------------------------

NA_TOKENS = {
    "", "na", "n/a", "nan", "null", "none", "nil", "n.d.", "nd", "#n/a",
    "#na", "-", "--", "—", "未检测", "未检出", "低于检出限", "无", "missing",
    "not detected", "not measured", "<lod", "lod",
}
SENTINEL_NUMERIC = {"-999", "-9999", "-99999", "999", "9999", "99999",
                    "-99", "-999.0", "-9999.0", "999.0", "9999.0"}
TABLE_EXT = {".csv", ".tsv", ".txt", ".tab", ".dat", ".xlsx", ".xls"}
DB_EXT = {".db", ".sqlite", ".sqlite3", ".db3"}
DOC_NAMES = {"case.json", "task.md", "task.json", "task.txt", "instruction.md",
             "instruction.txt", "readme.md"}
ENCODINGS = ("utf-8-sig", "utf-8", "gb18030", "latin-1")


def now_iso():
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ensure_dir(path):
    os.makedirs(path, exist_ok=True)
    return path


def sha256_file(path):
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None


def read_text_robust(path):
    """Read a text file trying several encodings; return (text, encoding)."""
    raw = None
    with open(path, "rb") as f:
        raw = f.read()
    for enc in ENCODINGS:
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace"), "utf-8(replace)"


def write_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, default=str)
    return path


def _map_df(df, func):
    """Elementwise map compatible with pandas >= 1.0."""
    if hasattr(df, "map"):
        return df.map(func)
    return df.applymap(func)  # pandas < 2.1


def _norm_cell(s):
    """Normalize a cell for near-duplicate comparison."""
    if s is None:
        return ""
    s = str(s).strip().lower()
    s = re.sub(r"\s+", " ", s)
    s = s.replace("\uff08", "(").replace("\uff09", ")").replace("\uff1a", ":")
    s = s.replace("\uff0c", ",").replace("\u3000", " ")
    for full, half in zip("０１２３４５６７８９ａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺ",
                           "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"):
        s = s.replace(full, half)
    return s


# --------------------------------------------------------------------------
# statistical core (pure numpy fallbacks; scipy used when available)
# --------------------------------------------------------------------------

def _lngamma(x):
    g = 7
    c = [0.99999999999980993, 676.5203681218851, -1259.1392167224028,
         771.32342877765313, -176.61502916214059, 12.507343278686905,
         -0.13857109526572012, 9.9843695780195716e-6, 1.5056327351493116e-7]
    if x < 0.5:
        return math.log(math.pi) - math.log(math.sin(math.pi * x)) - _lngamma(1.0 - x)
    x -= 1.0
    a = c[0]
    for i in range(1, g + 2):
        a += c[i] / (x + i)
    t = x + g + 0.5
    return 0.5 * math.log(2 * math.pi) + (x + 0.5) * math.log(t) - t + math.log(a)


def _gammainc_upper(s, x):
    """Regularized upper incomplete gamma Q(s, x) (Numerical Recipes)."""
    if x < 0 or s <= 0:
        return float("nan")
    if x == 0:
        return 1.0
    if x < s + 1.0:
        # series
        ap = s
        ssum = 1.0 / s
        delta = ssum
        for _ in range(200):
            ap += 1.0
            delta *= x / ap
            ssum += delta
            if abs(delta) < abs(ssum) * 1e-14:
                break
        return 1.0 - ssum * math.exp(-x + s * math.log(x) - _lngamma(s))
    # continued fraction
    b = x + 1.0 - s
    c = 1.0 / 1e-30
    d = 1.0 / b
    h = d
    for i in range(1, 200):
        an = -i * (i - s)
        b += 2.0
        d = an * d + b
        if abs(d) < 1e-30:
            d = 1e-30
        c = b + an / c
        if abs(c) < 1e-30:
            c = 1e-30
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-14:
            break
    return math.exp(-x + s * math.log(x) - _lngamma(s)) * h


def _betacf(a, b, x):
    eps = 1e-14
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < 1e-30:
        d = 1e-30
    d = 1.0 / d
    h = d
    for m in range(1, 200):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < 1e-30:
            d = 1e-30
        c = 1.0 + aa / c
        if abs(c) < 1e-30:
            c = 1e-30
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < 1e-30:
            d = 1e-30
        c = 1.0 + aa / c
        if abs(c) < 1e-30:
            c = 1e-30
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def betai(a, b, x):
    """Regularized incomplete beta I_x(a, b)."""
    if x < 0 or x > 1:
        return float("nan")
    if x == 0 or x == 1:
        return x
    bt = math.exp(_lngamma(a + b) - _lngamma(a) - _lngamma(b)
                  + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def t_sf(t, df):
    """Upper tail P(T > t) for t >= 0."""
    if df <= 0:
        return float("nan")
    if t < 0:
        return 1.0 - t_sf(-t, df)
    x = df / (df + t * t)
    return 0.5 * betai(df / 2.0, 0.5, x)


def t_ppf(p, df, tol=1e-10):
    """Quantile such that P(T > t) = p (bisection on t_sf)."""
    if df <= 0 or p <= 0 or p >= 1:
        return float("nan")
    lo, hi = 0.0, 1.0
    while t_sf(hi, df) > p:
        hi *= 2.0
        if hi > 1e6:
            break
    for _ in range(120):
        mid = (lo + hi) / 2.0
        if t_sf(mid, df) > p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def f_sf(F, d1, d2):
    """Upper tail P(F > F) of the F distribution."""
    if F <= 0:
        return 1.0
    x = d2 / (d2 + d1 * F)
    return betai(d2 / 2.0, d1 / 2.0, x)


def chi2_sf(x, k):
    if x < 0:
        return 1.0
    return _gammainc_upper(k / 2.0, x / 2.0)


def norm_sf(x):
    return 0.5 * math.erfc(x / math.sqrt(2.0))


def _arr(x):
    """Robust 1-d float array from a pandas column, dropping NaN."""
    a = np.asarray(x, dtype=float)
    a = a[~np.isnan(a)]
    return a


def rankdata(a):
    a = np.asarray(a, dtype=float)
    order = np.argsort(a, kind="mergesort")
    ranks = np.empty(len(a), dtype=float)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and a[order[j + 1]] == a[order[i]]:
            j += 1
        ranks[order[i:j + 1]] = (i + j) / 2.0 + 1.0
        i = j + 1
    return ranks


def mean_ci(x, alpha=0.05):
    x = _arr(x)
    n = len(x)
    if n < 2:
        return float("nan"), float("nan"), float("nan")
    m = x.mean()
    se = x.std(ddof=1) / math.sqrt(n)
    tq = t_ppf(alpha / 2.0, n - 1)
    return m, m - tq * se, m + tq * se


def cohen_d(x, y):
    x, y = _arr(x), _arr(y)
    n1, n2 = len(x), len(y)
    if n1 < 2 or n2 < 2:
        return float("nan")
    sp = math.sqrt(((n1 - 1) * x.var(ddof=1) + (n2 - 1) * y.var(ddof=1)) / (n1 + n2 - 2))
    if sp == 0:
        return float("nan")
    return (x.mean() - y.mean()) / sp


def welch_ttest(x, y):
    x, y = _arr(x), _arr(y)
    n1, n2 = len(x), len(y)
    out = {"test": "welch_t", "n1": int(n1), "n2": int(n2)}
    if n1 < 2 or n2 < 2:
        out.update({"error": "group size < 2", "statistic": None, "df": None, "p": None})
        return out
    v1, v2 = x.var(ddof=1), y.var(ddof=1)
    se = math.sqrt(v1 / n1 + v2 / n2)
    if se == 0:
        out.update({"statistic": 0.0, "df": None, "p": 1.0, "note": "no variance"})
        return out
    t = (x.mean() - y.mean()) / se
    df = (v1 / n1 + v2 / n2) ** 2 / ((v1 / n1) ** 2 / (n1 - 1) + (v2 / n2) ** 2 / (n2 - 1))
    p = min(1.0, 2.0 * t_sf(abs(t), df))
    out.update({"statistic": float(t), "df": float(df), "p": float(p),
                "effect_size": cohen_d(x, y), "effect_metric": "cohens_d"})
    return out


def student_ttest(x, y):
    x, y = _arr(x), _arr(y)
    n1, n2 = len(x), len(y)
    out = {"test": "student_t", "n1": int(n1), "n2": int(n2)}
    if n1 < 2 or n2 < 2:
        out.update({"error": "group size < 2", "statistic": None, "df": None, "p": None})
        return out
    sp2 = ((n1 - 1) * x.var(ddof=1) + (n2 - 1) * y.var(ddof=1)) / (n1 + n2 - 2)
    se = math.sqrt(sp2 * (1.0 / n1 + 1.0 / n2))
    if se == 0:
        out.update({"statistic": 0.0, "df": n1 + n2 - 2, "p": 1.0})
        return out
    t = (x.mean() - y.mean()) / se
    df = n1 + n2 - 2
    out.update({"statistic": float(t), "df": int(df),
                "p": float(min(1.0, 2.0 * t_sf(abs(t), df))),
                "effect_size": cohen_d(x, y), "effect_metric": "cohens_d"})
    return out


def mann_whitney_u(x, y):
    x, y = _arr(x), _arr(y)
    n1, n2 = len(x), len(y)
    out = {"test": "mann_whitney_u", "n1": int(n1), "n2": int(n2)}
    if n1 == 0 or n2 == 0:
        out.update({"error": "empty group", "statistic": None, "p": None})
        return out
    allv = np.concatenate([x, y])
    ranks = rankdata(allv)
    R1 = ranks[:n1].sum()
    U1 = R1 - n1 * (n1 + 1) / 2.0
    U2 = n1 * n2 - U1
    U = min(U1, U2)
    N = n1 + n2
    vals, counts = np.unique(allv, return_counts=True)
    tie = float(sum(c ** 3 - c for c in counts))
    sigma = math.sqrt(n1 * n2 * (N + 1) / 12.0 * (1.0 - tie / (N ** 3 - N))) if N > 1 else 1.0
    z = (U - n1 * n2 / 2.0) / sigma if sigma > 0 else 0.0
    p = float(min(1.0, 2.0 * norm_sf(abs(z))))
    rb = 1.0 - 2.0 * U / (n1 * n2) if n1 * n2 else float("nan")
    approx = "normal_approximation" if (n1 <= 20 or n2 <= 20) else None
    out.update({"statistic": float(U), "z": float(z), "p": p,
                "effect_size": rb, "effect_metric": "rank_biserial",
                "note": approx})
    return out


def shapiro_w(x):
    x = _arr(x)
    if _sp is not None:
        w, p = _sp.shapiro(x)
        return {"w": float(w), "p": float(p), "n": int(len(x))}
    return None


def levene_test(groups):
    if _sp is not None:
        gs = [_arr(g) for g in groups]
        if any(len(g) < 2 for g in gs):
            return None
        w, p = _sp.levene(*gs, center="median")
        return {"statistic": float(w), "p": float(p)}
    z = [np.abs(_arr(g) - np.median(_arr(g))) for g in groups]
    res = anova(z)
    return {"statistic": res.get("statistic"), "p": res.get("p")}


def anova(groups):
    gs = [_arr(g) for g in groups]
    gs = [g for g in gs if len(g) > 0]
    k = len(gs)
    out = {"test": "anova", "k": k}
    if k < 2:
        out.update({"error": "fewer than 2 groups", "statistic": None, "p": None})
        return out
    grand = np.concatenate(gs)
    N = len(grand)
    gm = grand.mean()
    ssb = sum(len(g) * (g.mean() - gm) ** 2 for g in gs)
    ssw = sum(float(((g - g.mean()) ** 2).sum()) for g in gs)
    dfb, dfw = k - 1, N - k
    if ssw == 0 or dfw <= 0:
        out.update({"statistic": None, "p": None, "note": "zero within-group variance"})
        return out
    F = (ssb / dfb) / (ssw / dfw)
    p = float(f_sf(F, dfb, dfw))
    out.update({"statistic": float(F), "df1": dfb, "df2": dfw, "p": p,
                "effect_size": ssb / (ssb + ssw), "effect_metric": "eta_squared"})
    return out


def kruskal_wallis(groups):
    gs = [_arr(g) for g in groups]
    gs = [g for g in gs if len(g) > 0]
    k = len(gs)
    out = {"test": "kruskal_wallis", "k": k}
    if k < 2:
        out.update({"error": "fewer than 2 groups", "statistic": None, "p": None})
        return out
    allv = np.concatenate(gs)
    N = len(allv)
    ranks = rankdata(allv)
    pos = 0
    H = 0.0
    for g in gs:
        ni = len(g)
        Ri = ranks[pos:pos + ni].sum()
        pos += ni
        H += Ri * Ri / ni
    H = 12.0 * H / (N * (N + 1)) - 3.0 * (N + 1)
    vals, counts = np.unique(allv, return_counts=True)
    C = 1.0 - float(sum(c ** 3 - c for c in counts)) / (N ** 3 - N) if N > 1 else 1.0
    if C > 0:
        H = H / C
    eps2 = max(0.0, (float(H) - k + 1) / (N - k)) if N > k else None
    out.update({"statistic": float(H), "df": k - 1, "p": float(chi2_sf(H, k - 1)),
                "effect_size": eps2, "effect_metric": "epsilon_squared"})
    return out


def tukey_hsd(groups, labels):
    if _sp is not None and hasattr(_sp, "tukey_hsd"):
        gs = [_arr(g) for g in groups]
        try:
            res = _sp.tukey_hsd(*gs)
            ci = res.confidence_interval()
            pairs = []
            for i in range(len(labels)):
                for j in range(i + 1, len(labels)):
                    pairs.append({
                        "pair": [labels[i], labels[j]],
                        "statistic": float(res.statistic[i, j]),
                        "p": float(res.pvalue[i, j]),
                        "ci": [float(ci.low[i, j]), float(ci.high[i, j])],
                    })
            return {"method": "tukey_hsd", "pairs": pairs}
        except Exception:
            return None
    return None


def dunn_test(groups, labels):
    gs = [_arr(g) for g in groups]
    gs = [g for g in gs if len(g) > 0]
    k = len(gs)
    if k < 2:
        return None
    allv = np.concatenate(gs)
    N = len(allv)
    ranks = rankdata(allv)
    mean_ranks, ns = [], []
    pos = 0
    for g in gs:
        ns.append(len(g))
        mean_ranks.append(float(ranks[pos:pos + len(g)].mean()))
        pos += len(g)
    vals, counts = np.unique(allv, return_counts=True)
    tie = float(sum(c ** 3 - c for c in counts))
    denom = math.sqrt((N * (N + 1) / 12.0 - tie / (12.0 * (N - 1)))) if N > 1 else 1.0
    pairs = []
    m = k * (k - 1) / 2.0
    for i in range(k):
        for j in range(i + 1, k):
            se = denom * math.sqrt(1.0 / ns[i] + 1.0 / ns[j]) if denom > 0 else 1.0
            z = (mean_ranks[i] - mean_ranks[j]) / se if se > 0 else 0.0
            p_raw = 2.0 * norm_sf(abs(z))
            pairs.append({"pair": [labels[i], labels[j]], "statistic": float(z),
                          "p": float(p_raw), "p_bonferroni": float(min(1.0, p_raw * m))})
    return {"method": "dunn_bonferroni", "pairs": pairs}


def pearson_r(x, y):
    x, y = _arr(x), _arr(y)
    mask = ~(np.isnan(x) | np.isnan(y))
    x, y = x[mask], y[mask]
    n = len(x)
    out = {"test": "pearson", "n": int(n)}
    if n < 3 or x.std(ddof=1) == 0 or y.std(ddof=1) == 0:
        out.update({"error": "insufficient data or zero variance", "statistic": None, "p": None})
        return out
    r = float(np.corrcoef(x, y)[0, 1])
    t = r * math.sqrt((n - 2) / (1 - r * r)) if abs(r) < 1 else float("inf")
    p = 2.0 * t_sf(abs(t), n - 2) if math.isfinite(t) else 0.0
    out.update({"statistic": r, "p": float(p), "df": n - 2})
    return out


def spearman_r(x, y):
    x, y = _arr(x), _arr(y)
    mask = ~(np.isnan(x) | np.isnan(y))
    x, y = x[mask], y[mask]
    n = len(x)
    rx, ry = rankdata(x), rankdata(y)
    out = {"test": "spearman", "n": int(n)}
    if n < 3 or rx.std(ddof=1) == 0 or ry.std(ddof=1) == 0:
        out.update({"error": "insufficient data or zero variance", "statistic": None, "p": None})
        return out
    r = float(np.corrcoef(rx, ry)[0, 1])
    t = r * math.sqrt((n - 2) / (1 - r * r)) if abs(r) < 1 else float("inf")
    p = 2.0 * t_sf(abs(t), n - 2) if math.isfinite(t) else 0.0
    out.update({"statistic": r, "p": float(p), "df": n - 2})
    return out


def ols_fit(X, y):
    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=float)
    n, p = X.shape
    out = {"test": "ols", "n": int(n), "p_features": int(p)}
    if n <= p + 1:
        out.update({"error": "n too small for regression"})
        return out
    Xd = np.column_stack([np.ones(n), X])
    try:
        beta, _, _, _ = np.linalg.lstsq(Xd, y, rcond=None)
    except np.linalg.LinAlgError:
        out.update({"error": "singular design matrix"})
        return out
    yhat = Xd @ beta
    resid = y - yhat
    ssr = float((resid ** 2).sum())
    sst = float(((y - y.mean()) ** 2).sum())
    dof = n - p - 1
    r2 = 1.0 - ssr / sst if sst > 0 else float("nan")
    rmse = math.sqrt(ssr / n)
    mae = float(np.abs(resid).mean())
    try:
        sigma2 = ssr / dof
        cov = sigma2 * np.linalg.inv(Xd.T @ Xd)
        se = np.sqrt(np.diag(cov))
        tvals = beta / se
        pvals = [float(min(1.0, 2.0 * t_sf(abs(float(tv)), dof))) for tv in tvals]
    except Exception:
        se = [float("nan")] * (p + 1)
        pvals = [float("nan")] * (p + 1)
    out.update({
        "intercept": float(beta[0]), "coefficients": [float(b) for b in beta[1:]],
        "std_errors": [float(s) for s in se[1:]], "p_values": pvals[1:],
        "r_squared": float(r2), "rmse": float(rmse), "mae": float(mae), "df": dof,
    })
    return out


# --------------------------------------------------------------------------
# run state
# --------------------------------------------------------------------------

class Run:
    def __init__(self, case_dir, work_dir, out_dir, rules, seed, no_figures):
        self.case_dir = os.path.abspath(case_dir)
        self.work_dir = os.path.abspath(work_dir)
        self.out_dir = os.path.abspath(out_dir)
        self.rules = rules or {}
        self.seed = int(seed)
        self.no_figures = bool(no_figures)
        self.change_log = []
        self.anomalies = []
        self.stage_status = {}
        self.started = now_iso()
        self.env = self._env_info()
        random.seed(self.seed)
        if np is not None:
            np.random.seed(self.seed)
        for d in ("data", "figures", "evidence", "database"):
            ensure_dir(os.path.join(self.out_dir, d))

    def _env_info(self):
        env = {
            "python": sys.version.split()[0],
            "numpy": np.__version__ if np is not None else None,
            "pandas": pd.__version__ if pd is not None else None,
            "scipy": _scipy.__version__ if _scipy is not None else None,
            "matplotlib": matplotlib.__version__ if _MPL else None,
            "platform": sys.platform,
            "started_at": self.started,
            "seed": self.seed,
        }
        return env

    def log(self, msg):
        print("[pipeline]", msg, flush=True)

    def record(self, kind, msg):
        """Record a data-changing action in the change log."""
        entry = {"ts": now_iso(), "kind": kind, "message": msg}
        self.change_log.append(entry)
        self.log(f"change [{kind}] {msg}")

    def note_anomaly(self, item):
        self.anomalies.append(item)
        self.log("anomaly: " + str(item))

    def set_stage(self, name, status, detail=""):
        self.stage_status[name] = {"status": status, "detail": detail}
        self.log(f"stage {name}: {status} {detail}".strip())


# --------------------------------------------------------------------------
# input discovery and import
# --------------------------------------------------------------------------

def find_inputs(case_dir):
    """Classify files under case_dir."""
    docs, tables, dbs, jsons, others = [], [], [], [], []
    for root, dirs, files in os.walk(case_dir):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
        for fn in sorted(files):
            p = os.path.join(root, fn)
            if os.path.getsize(p) == 0:
                others.append(p)
                continue
            base = fn.lower()
            if base in DOC_NAMES:
                docs.append(p)
            elif any(base.endswith(e) for e in DB_EXT):
                dbs.append(p)
            elif base.endswith(".json"):
                if base in ("case.json", "task.json"):
                    docs.append(p)
                else:
                    jsons.append(p)
            elif any(base.endswith(e) for e in TABLE_EXT):
                tables.append(p)
            elif base.endswith((".yaml", ".yml", ".md", ".txt", ".rst")):
                docs.append(p)
            else:
                others.append(p)
    return {"docs": docs, "tables": tables, "dbs": dbs, "jsons": jsons, "others": others}


def read_case(case_dir):
    """Load case.json and task.md (or equivalents); return dict."""
    case = {}
    task_text = ""
    candidates = [os.path.join(case_dir, "case.json"), os.path.join(case_dir, "task.md")]
    for root, dirs, files in os.walk(case_dir):
        for fn in files:
            if fn.lower() in ("case.json", "task.md") and os.path.join(root, fn) not in candidates:
                candidates.append(os.path.join(root, fn))
    for p in candidates:
        if not os.path.exists(p):
            continue
        if p.lower().endswith(".json"):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    case.update(json.load(f))
            except Exception as e:
                case.setdefault("_case_json_error", str(e))
        elif p.lower().endswith(".md"):
            text, enc = read_text_robust(p)
            task_text = text
            case.setdefault("_task_file", p)
            case.setdefault("_task_encoding", enc)
    if "case_id" not in case:
        for key in ("id", "challenge_id", "task_id"):
            if key in case:
                case["case_id"] = case[key]
                break
    return case, task_text


def task_mentions(task_text, case):
    blob = (task_text or "") + " " + json.dumps(case, ensure_ascii=False, default=str)
    blob = blob.lower()
    def has(*keys):
        return any(k in blob for k in keys)
    return {
        "dedupe": has("dedupe", "duplicate", "重复", "去重", "deduplicat"),
        "missing": has("missing", "缺失", "nan", "n/a", "缺少", "空值", "处理缺失"),
        "outlier": has("outlier", "异常值", "异常点", "离群", "outlier"),
        "compare": has("compare", "comparison", "difference", "differ", "significant",
                       "significance", "group", "effect of", "test whether",
                       "差异", "比较", "显著", "差别", "区别", "是否相同", "影响", "组间"),
        "correlation": has("correlat", "association", "relationship", "related", "相关", "关联"),
        "regression": has("regress", "predict", "fit a model", "linear model", "estimate",
                          "预测", "回归", "拟合", "建模", "模型"),
        "distribution": has("distribut", "histogram", "density", "分布"),
        "visualize": has("plot", "chart", "figure", "graph", "visuali", "histogram", "scatter",
                         "boxplot", "box plot", "图", "可视化", "绘图"),
        "database": has("sql", "query", "database", "sqlite", "select ", "查询", "数据库"),
        "report": has("report", "summary", "报告", "总结", "说明"),
    }


def has_cjk(text):
    return bool(re.search(r"[\u4e00-\u9fff]", text or ""))


def task_language(task_text, case=None):
    blob = (task_text or "") + " " + json.dumps(case or {}, ensure_ascii=False, default=str)
    return "zh" if has_cjk(blob) else "en"


def fmt_num(x, sig=4):
    """Compact number formatting: ~sig significant digits, scientific for tiny/large."""
    if x is None:
        return "NA"
    try:
        v = float(x)
    except Exception:
        return str(x)
    if math.isnan(v):
        return "NA"
    if v == 0:
        return "0"
    av = abs(v)
    if av >= 1e6 or (av < 1e-3 and av > 0):
        return f"{v:.{max(sig-1, 1)}e}"
    if av >= 10:
        return f"{v:.{max(sig - len(str(int(av))), 0)}f}"
    return f"{v:.{sig}g}"


def bh_adjust(pvals):
    """Benjamini-Hochberg q values for a list of p values (None/NaN -> 1.0)."""
    m = len(pvals)
    if m == 0:
        return []
    clean = []
    for p in pvals:
        try:
            pv = float(p)
            if math.isnan(pv):
                pv = 1.0
        except Exception:
            pv = 1.0
        clean.append(min(1.0, max(0.0, pv)))
    order = sorted(range(m), key=lambda i: clean[i])
    q = [1.0] * m
    prev = 1.0
    for rank in range(m, 0, -1):
        idx = order[rank - 1]
        val = min(prev, clean[idx] * m / rank)
        q[idx] = val
        prev = val
    return q


def extract_mentioned_columns(text, columns):
    """Columns whose name (or underscore->space form, or concatenated multi-word
    form such as sepallength vs 'sepal length') appears as a token in the text."""
    low = (text or "").lower()
    if not low:
        return []
    norm = re.sub(r"[_\-]+", " ", low)
    toks = re.findall(r"[a-z0-9]+", low)
    ngrams = set()
    for i in range(len(toks)):
        for k in (1, 2, 3):
            if i + k <= len(toks):
                ngrams.add("".join(toks[i:i + k]))
    out = []
    for c in columns:
        cl = str(c).strip().lower()
        if not cl or cl.startswith("_"):
            continue
        cn = re.sub(r"[_\-]+", " ", cl)
        pat = r"(?<![a-z0-9])" + re.escape(cl) + r"(?![a-z0-9])"
        patn = r"(?<![a-z0-9])" + re.escape(cn) + r"(?![a-z0-9])"
        hit = re.search(pat, low) or (cn != cl and re.search(patn, norm))
        if not hit:
            compact = re.sub(r"[^a-z0-9]+", "", cl)
            if len(compact) >= 4 and compact in ngrams:
                hit = True
        if hit:
            out.append(c)
    return out


def sniff_delimiter(text):
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
        return dialect.delimiter
    except Exception:
        for sep in (",", ";", "\t", "|"):
            lines = text.splitlines()[:3]
            if lines and all(line.count(sep) > 0 for line in lines if line.strip()):
                return sep
        return ","


def _is_number_like(v):
    s = str(v).strip()
    if not s:
        return False
    return re.match(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$", s) is not None


def _parse_task_column_names(task_text, ncol):
    """Read an explicit column list from task.md prose, e.g.
    'The columns are sepal length, sepal width, petal length, petal width, class.'"""
    if not task_text:
        return None
    t = str(task_text)
    pats = [r"columns?\s*(?:are|is|named|include|:)\s*([^\n\.]+)",
            r"column\s+names?\s*(?:are|:)\s*([^\n\.]+)",
            r"列(?:名|名称为|包括|为)[：:\s]*([^\n。]+)"]
    for pat in pats:
        m = re.search(pat, t, re.IGNORECASE)
        if not m:
            continue
        seg = m.group(1).strip().strip("`'\"(). ")
        seg = re.sub(r"\s+and\s+", ", ", seg, flags=re.IGNORECASE)
        parts = [p.strip().strip("`'\"*").rstrip(".").strip()
                 for p in re.split(r"[,，;；、]+", seg)]
        parts = [re.sub(r"^(?:and|以及|和)\s+", "", p, flags=re.IGNORECASE).strip()
                 for p in parts]
        parts = [p for p in parts if p]
        if len(parts) == ncol:
            return parts
    return None


def load_table(path, run):
    """Load one tabular file into a string DataFrame plus metadata."""
    meta = {"path": path, "sha256": sha256_file(path), "bytes": os.path.getsize(path),
            "loader": None, "encoding": None, "delimiter": None}
    try:
        if path.lower().endswith((".xlsx", ".xls")):
            if pd is None:
                raise RuntimeError("pandas unavailable for Excel files")
            df = pd.read_excel(path, dtype=str, keep_default_na=False)
            meta["loader"] = "excel"
        else:
            text, enc = read_text_robust(path)
            meta["encoding"] = enc
            sep = sniff_delimiter(text)
            meta["delimiter"] = sep
            raw_rows = [r for r in csv.reader(io.StringIO(text), delimiter=sep)
                        if any(str(c).strip() for c in r)]
            headerless = False
            names = None
            if raw_rows and len(raw_rows[0]) >= 2:
                n_num = sum(1 for c in raw_rows[0] if _is_number_like(c))
                headerless = n_num >= 2 and n_num >= len(raw_rows[0]) / 2.0
            if headerless:
                names = _parse_task_column_names(getattr(run, "task_text", ""), len(raw_rows[0]))
                if names:
                    meta["columns_source"] = "task"
                else:
                    names = ["col_" + str(i + 1) for i in range(len(raw_rows[0]))]
                    meta["columns_source"] = "generated"
                meta["headerless"] = True
            if pd is None:
                if not raw_rows:
                    raise RuntimeError("empty file")
                if headerless:
                    header = names
                    data = raw_rows
                else:
                    header = [str(c).strip() for c in raw_rows[0]]
                    data = raw_rows[1:]
                df = pd.DataFrame(data, columns=header) if data else pd.DataFrame(columns=header)
                df = _map_df(df, lambda v: str(v) if v is not None else "")
            else:
                if headerless:
                    df = pd.read_csv(io.StringIO(text), sep=sep, dtype=str, header=None,
                                     names=names, keep_default_na=False, skipinitialspace=False)
                else:
                    df = pd.read_csv(io.StringIO(text), sep=sep, dtype=str,
                                     keep_default_na=False, skipinitialspace=False)
                df.columns = [str(c).strip() for c in df.columns]
            meta["loader"] = "csv(" + (sep or ",") + (",headerless" if headerless else "") + ")"
        meta["rows_raw"] = int(len(df))
        meta["columns_raw"] = list(df.columns)
        return df, meta
    except Exception as e:
        run.note_anomaly({"file": path, "stage": "import", "error": str(e)})
        return None, meta


def load_json_data(path, run):
    meta = {"path": path, "sha256": sha256_file(path), "bytes": os.path.getsize(path)}
    base = os.path.basename(path).lower()
    if re.search(r"(rule|config|contract|schema|meta|interface)", base):
        meta["skipped"] = "config-like json (not a data table)"
        return None, meta
    try:
        with open(path, "r", encoding="utf-8") as f:
            obj = json.load(f)
        if isinstance(obj, list):
            records = obj
        elif isinstance(obj, dict):
            for key in ("data", "records", "rows", "values", "results"):
                if isinstance(obj.get(key), list):
                    records = obj[key]
                    break
            else:
                records = [obj]
        else:
            records = [{"value": obj}]
        def _cell(v):
            if isinstance(v, (dict, list, tuple)):
                return json.dumps(v, ensure_ascii=False, default=str)
            return v
        df = pd.DataFrame([{k: _cell(v) for k, v in r.items()} if isinstance(r, dict) else r
                           for r in records])
        meta["rows_raw"] = int(len(df))
        meta["columns_raw"] = list(df.columns)
        return df, meta
    except Exception as e:
        run.note_anomaly({"file": path, "stage": "import_json", "error": str(e)})
        return None, meta


def is_sqlite(path):
    try:
        with open(path, "rb") as f:
            return f.read(16) == b"SQLite format 3\x00"
    except Exception:
        return False


# --------------------------------------------------------------------------
# dictionary parsing (best effort)
# --------------------------------------------------------------------------

def _dict_row_to_entry(entry, name, description, unit, missing, rng):
    if not name:
        return
    e = entry.setdefault(str(name).strip(), {})
    if description:
        e["description"] = str(description)
    if unit:
        e["unit"] = str(unit)
    if missing:
        toks = [t.strip() for t in re.split(r"[,;，；、\s]+", str(missing)) if t.strip()]
        e["missing_codes"] = sorted(set((e.get("missing_codes") or []) + toks))
    if rng:
        e["valid_range"] = str(rng)


def parse_dictionary(run, docs):
    """Look for data-dictionary documents and extract field rules.

    Supports CSV dictionaries, JSON schema/dictionaries, markdown pipe tables,
    and simple `field: description` lines (English or Chinese headers).
    """
    d = {"found": False, "files": [], "columns": {}}
    for p in docs:
        base = os.path.basename(p).lower()
        if not any(k in base for k in ("dict", "dictionary", "codebook", "字典", "字段", "code_book")):
            continue
        d["found"] = True
        d["files"].append(p)
        text, _ = read_text_robust(p)
        low = p.lower()

        # --- JSON dictionary / schema --------------------------------
        if low.endswith(".json"):
            try:
                obj = json.loads(text)
                cols = obj.get("columns") or obj.get("fields") or obj.get("properties") or obj
                if isinstance(cols, dict):
                    for name, spec in cols.items():
                        if isinstance(spec, dict):
                            _dict_row_to_entry(d["columns"], name,
                                               spec.get("description") or spec.get("desc"),
                                               spec.get("unit"),
                                               spec.get("missing_codes") or spec.get("missing"),
                                               spec.get("valid_range") or spec.get("range"))
                elif isinstance(cols, list):
                    for spec in cols:
                        if isinstance(spec, dict):
                            _dict_row_to_entry(d["columns"],
                                               spec.get("field") or spec.get("column") or spec.get("name"),
                                               spec.get("description") or spec.get("desc"),
                                               spec.get("unit"),
                                               spec.get("missing_codes") or spec.get("missing"),
                                               spec.get("valid_range") or spec.get("range"))
                continue
            except Exception:
                pass

        # --- CSV dictionary ------------------------------------------
        if low.endswith(".csv"):
            try:
                rows = list(csv.DictReader(io.StringIO(text)))
                for r in rows:
                    name = (r.get("field") or r.get("column") or r.get("name") or r.get("字段") or "").strip()
                    _dict_row_to_entry(d["columns"], name,
                                       r.get("description") or r.get("说明") or r.get("desc"),
                                       r.get("unit") or r.get("单位"),
                                       r.get("missing_codes") or r.get("missing") or r.get("缺失码"),
                                       r.get("valid_range") or r.get("范围") or r.get("range"))
                continue
            except Exception:
                pass

        # --- markdown pipe tables ------------------------------------
        lines = text.splitlines()
        i = 0
        while i < len(lines):
            ln = lines[i].strip()
            if ln.startswith("|") and ln.count("|") >= 3 and i + 1 < len(lines) and \
                    re.match(r"^\|?[\s:\-|]+\|?$", lines[i + 1].strip()) and "-" in lines[i + 1]:
                header = [h.strip().lower() for h in ln.strip("|").split("|")]
                # locate column-name header
                name_idx = None
                for cand in ("field", "column", "name", "variable", "字段", "变量", "列名"):
                    if cand in header:
                        name_idx = header.index(cand)
                        break
                if name_idx is None:
                    name_idx = 0
                def _hidx(cands):
                    for c in cands:
                        if c in header:
                            return header.index(c)
                    return None
                desc_i = _hidx(("description", "desc", "说明", "描述", "含义"))
                unit_i = _hidx(("unit", "units", "单位"))
                miss_i = _hidx(("missing_codes", "missing", "missing_code", "缺失码", "缺失值"))
                rng_i = _hidx(("valid_range", "range", "范围", "有效范围"))
                j = i + 2
                while j < len(lines) and lines[j].strip().startswith("|"):
                    cells = [c.strip() for c in lines[j].strip().strip("|").split("|")]
                    if len(cells) > name_idx and cells[name_idx] and not re.match(r"^[-: ]+$", cells[name_idx]):
                        name = cells[name_idx].strip("`* ")
                        _dict_row_to_entry(d["columns"], name,
                                           cells[desc_i] if desc_i is not None and desc_i < len(cells) else None,
                                           cells[unit_i] if unit_i is not None and unit_i < len(cells) else None,
                                           cells[miss_i] if miss_i is not None and miss_i < len(cells) else None,
                                           cells[rng_i] if rng_i is not None and rng_i < len(cells) else None)
                    j += 1
                i = j
                continue
            i += 1

        # --- keyword heuristic on remaining lines --------------------
        for line in text.splitlines():
            m = re.match(r"^[\s*|-]*([A-Za-z_][\w\.\- ]{0,40}?)\s*[:：\-|]\s*(.+)$", line.strip())
            if not m:
                continue
            col, rest = m.group(1).strip(), m.group(2).strip()
            if col.lower() in ("field", "column", "字段", "变量"):
                continue
            entry = d["columns"].setdefault(col, {})
            entry["description"] = (entry.get("description") or "") + " " + rest
            for tok in re.findall(r"-?\d{3,}(?:\.\d+)?", rest):
                entry.setdefault("missing_codes", []).append(tok)
    # clean up: drop empty descriptions
    for k, v in d["columns"].items():
        if isinstance(v.get("description"), str):
            v["description"] = v["description"].strip()
    return d


# --------------------------------------------------------------------------
# cleaning
# --------------------------------------------------------------------------

def _is_numeric_series(s):
    conv = pd.to_numeric(s, errors="coerce")
    return float(conv.notna().mean()) >= 0.8


def clean_table(df, meta, run, mentions, dictionary):
    """Return cleaned DataFrame and a per-table cleaning report.

    Provenance: original 1-based row numbers are kept in `_row_id`; every
    cell/value change is appended to rep["cell_changes"] with the original
    value and the rule that changed it; flagged outliers get a boolean
    `_flag_outlier_<col>` column (0/1) so affected rows are visible in the
    cleaned table itself.
    """
    rep = {"file": meta["path"], "rows_raw": meta["rows_raw"],
           "rows_cleaned": None, "actions": [], "cell_changes": []}
    n0 = len(df)
    rules = run.rules
    per_col = rules.get("per_column", {}) or {}
    changes = rep["cell_changes"]

    def add_change(row_id, column, original, cleaned, rule_id, reason):
        changes.append({"row_id": int(row_id), "column": str(column),
                        "original": "" if original is None else str(original),
                        "cleaned": str(cleaned), "rule_id": rule_id, "reason": reason})

    if "_row_id" not in df.columns:
        df.insert(0, "_row_id", list(range(1, len(df) + 1)))
    data_cols = [c for c in df.columns if c != "_row_id"]

    dict_missing = {}
    for col, info in (dictionary.get("columns") or {}).items():
        codes = info.get("missing_codes") or []
        if codes:
            dict_missing[col] = set(str(x).strip().lower() for x in codes if str(x).strip())

    missing_tokens = set(NA_TOKENS) | set(str(t).strip().lower() for t in (rules.get("missing_tokens") or []))
    if mentions.get("missing"):
        for _c, _codes in dict_missing.items():
            missing_tokens |= _codes
    conv_sentinels = bool(mentions.get("missing")) and bool(rules.get("convert_sentinels", True))

    # --- missing-token accounting -------------------------------------
    missing_scan = {}
    n_missing_before = 0
    for col in data_cols:
        toks = set(missing_tokens) | set(str(t).strip().lower()
                                          for t in (per_col.get(col, {}).get("missing_tokens") or []))
        mask = df[col].map(lambda v: isinstance(v, str) and v.strip().lower() in toks).astype(bool)
        n_hit = int(mask.sum())
        if n_hit:
            counts = {}
            for v in df.loc[mask, col]:
                key = v.strip().lower()
                counts[key] = counts.get(key, 0) + 1
            missing_scan[col] = counts
            for i in df.index[mask]:
                add_change(df.at[i, "_row_id"], col, df.at[i, col], "NaN",
                           "missing_token_to_nan", "missing token matched")
            df.loc[mask, col] = float("nan")
            n_missing_before += n_hit
    rep["missing_tokens_found"] = missing_scan
    if n_missing_before:
        rep["actions"].append({"rule": "missing_token_to_nan",
                               "detail": f"{n_missing_before} cells mapped to NaN across "
                                         f"{len(missing_scan)} columns",
                               "rows_affected": n_missing_before})
        run.record("missing", f"{n_missing_before} missing-token cells mapped to NaN "
                              f"({json.dumps(missing_scan, ensure_ascii=False)})")

    # --- sentinel numeric codes ---------------------------------------
    sentinel_report = {}
    for col in data_cols:
        mask = df[col].map(lambda v: isinstance(v, str) and v.strip() in SENTINEL_NUMERIC).astype(bool)
        n_hit = int(mask.sum())
        if n_hit:
            sentinel_report[col] = n_hit
            if conv_sentinels:
                for i in df.index[mask]:
                    add_change(df.at[i, "_row_id"], col, df.at[i, col], "NaN",
                               "sentinel_numeric_to_nan", "sentinel numeric code")
                df.loc[mask, col] = float("nan")
    if sentinel_report:
        rep["sentinel_numeric_found"] = sentinel_report
        if conv_sentinels:
            n_conv = int(sum(sentinel_report.values()))
            rep["actions"].append({"rule": "sentinel_numeric_to_nan",
                                   "detail": f"{n_conv} sentinel cells (-999/999/...) mapped to NaN "
                                             f"in columns {sorted(sentinel_report)}",
                                   "rows_affected": n_conv})
            run.record("missing", "sentinel numeric codes converted to NaN: " +
                       json.dumps(sentinel_report))
        else:
            rep["actions"].append({"rule": "sentinel_numeric_flagged_only",
                                   "detail": f"sentinel codes found but kept (task did not authorize conversion): "
                                             f"{sorted(sentinel_report)}"})

    # --- duplicates ----------------------------------------------------
    dup_exact = bool(df.duplicated(subset=data_cols).any())
    ndup_exact = int(df.duplicated(subset=data_cols).sum())
    norm = _map_df(df[data_cols], lambda v: _norm_cell(v) if not (isinstance(v, float) and math.isnan(v)) else "")
    ndup_near = int(norm.duplicated().sum()) - ndup_exact
    rep["duplicates"] = {"exact_groups": ndup_exact, "near_groups": max(ndup_near, 0)}
    dedupe_cfg = rules.get("dedupe", {}) or {}
    mode = dedupe_cfg.get("mode") or ("exact" if mentions.get("dedupe") else "off")
    if mode == "exact":
        mask = df.duplicated(subset=data_cols, keep="first")
        dropped_ids = [int(x) for x in df.loc[mask, "_row_id"].tolist()]
        kept_ids = [int(x) for x in df.loc[~mask, "_row_id"].tolist()]
        df = df[~mask].reset_index(drop=True)
        rep["actions"].append({"rule": "dedupe_exact", "rows_dropped": int(mask.sum()),
                               "dropped_row_ids": dropped_ids[:200],
                               "detail": "exact duplicate rows removed, first occurrence kept"})
        rep["duplicate_resolution"] = {"dropped_row_ids": dropped_ids[:200],
                                       "kept_row_ids": kept_ids[:200],
                                       "n_dropped": len(dropped_ids), "n_kept": len(kept_ids)}
        run.record("dedupe", f"exact duplicates dropped: {int(mask.sum())} rows (row_ids {dropped_ids[:20]})")
    elif mode == "key":
        keys = dedupe_cfg.get("keys") or []
        keep = dedupe_cfg.get("keep", "first")
        if keys:
            missing_keys = [k for k in keys if k not in df.columns]
            if missing_keys:
                run.note_anomaly({"stage": "dedupe", "file": meta["path"],
                                  "error": "dedupe keys not found: " + str(missing_keys)})
            else:
                mask = df.duplicated(subset=keys, keep=keep)
                dropped_ids = [int(x) for x in df.loc[mask, "_row_id"].tolist()]
                kept_ids = [int(x) for x in df.loc[~mask, "_row_id"].tolist()]
                df = df[~mask].reset_index(drop=True)
                rep["actions"].append({"rule": "dedupe_key", "keys": keys,
                                       "rows_dropped": int(mask.sum()),
                                       "dropped_row_ids": dropped_ids[:200],
                                       "detail": f"rows duplicated on {keys} removed, keep={keep}"})
                rep["duplicate_resolution"] = {"keys": keys, "dropped_row_ids": dropped_ids[:200],
                                               "kept_row_ids": kept_ids[:200],
                                               "n_dropped": len(dropped_ids), "n_kept": len(kept_ids)}
                run.record("dedupe", f"key duplicates ({keys}) dropped: {int(mask.sum())} rows "
                                     f"(row_ids {dropped_ids[:20]})")
        else:
            rep["actions"].append({"rule": "dedupe_key_no_keys", "detail": "mode=key but no keys given; no rows removed"})
    else:
        rep["actions"].append({"rule": "dedupe_off",
                               "detail": f"duplicates reported only ({ndup_exact} exact, "
                                         f"{max(ndup_near,0)} near) — no rows removed"})

    # --- type coercion -------------------------------------------------
    coercion = {}
    for col in df.columns:
        s = df[col]
        if _is_numeric_series(s):
            df[col] = pd.to_numeric(s, errors="coerce")
            coercion[col] = "numeric"
        else:
            df[col] = s.astype(str)
            coercion[col] = "string"
    rep["coercion"] = coercion

    # --- outliers ------------------------------------------------------
    outlier_report = {}
    numeric_cols = [c for c, t in coercion.items() if t == "numeric" and c != "_row_id"]
    for col in numeric_cols:
        s = df[col].dropna()
        if len(s) < 8 or s.nunique() <= 10:
            continue  # too few observations or discrete values: IQR/MAD not meaningful
        q1, q3 = s.quantile(0.25), s.quantile(0.75)
        iqr = q3 - q1
        med = s.median()
        mad = (s - med).abs().median()
        iqr_ok = iqr > 0
        mad_ok = mad > 0 and (not iqr_ok or mad >= 0.5 * iqr)
        if not iqr_ok and not mad_ok:
            continue  # constant-ish column: outlier flags are meaningless

        def _is_outlier(v):
            if isinstance(v, float) and math.isnan(v):
                return False
            iqr_out = iqr_ok and (v < q1 - 1.5 * iqr or v > q3 + 1.5 * iqr)
            mad_out = mad_ok and abs(v - med) > 3.5 * 1.4826 * mad
            return bool(iqr_out or mad_out)

        flags = df[col].map(_is_outlier)
        n_flags = int(flags.sum())
        if n_flags:
            df["_flag_outlier_" + col] = flags.astype(int).values
            row_ids = [int(x) for x in df.loc[flags, "_row_id"].tolist()]
            outlier_report[col] = {"n_flags": n_flags, "row_ids": row_ids[:500],
                                   "row_ids_total": n_flags,
                                   "method": "IQR(1.5) union MAD(3.5), MAD only when mad >= 0.5*IQR"}
    rep["outliers"] = outlier_report
    action = rules.get("outlier_action") or "keep"
    if outlier_report and action in ("drop", "cap"):
        for col in list(outlier_report.keys()):
            if col not in df.columns:
                continue
            s = df[col].dropna()
            q1, q3 = s.quantile(0.25), s.quantile(0.75)
            iqr = q3 - q1
            if iqr <= 0:
                continue
            lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
            if action == "drop":
                mask = (df[col] < lo) | (df[col] > hi)
                dropped_ids = [int(x) for x in df.loc[mask, "_row_id"].tolist()]
                df = df[~mask].reset_index(drop=True)
                rep["actions"].append({"rule": "outlier_drop", "column": col,
                                       "rows_dropped": int(mask.sum()),
                                       "dropped_row_ids": dropped_ids[:200]})
                run.record("outlier", f"{col}: {len(dropped_ids)} outlier rows dropped (IQR 1.5, "
                                      f"row_ids {dropped_ids[:20]})")
            else:
                mask = (df[col] < lo) | (df[col] > hi)
                n = int(mask.sum())
                for i in df.index[mask]:
                    old = df.at[i, col]
                    new = float(lo) if old < lo else float(hi)
                    add_change(df.at[i, "_row_id"], col, old, new, "outlier_cap",
                               "winsorized to IQR bound")
                df[col] = df[col].clip(lower=lo, upper=hi)
                rep["actions"].append({"rule": "outlier_cap", "column": col,
                                       "cells_capped": n, "bounds": [float(lo), float(hi)]})
                run.record("outlier", f"{col}: {n} cells winsorized to [{lo:.6g}, {hi:.6g}]")
    else:
        rep["actions"].append({"rule": "outlier_keep",
                               "detail": f"outliers flagged in {len(outlier_report)} columns and kept; "
                                         f"action={action}"})

    # --- imputation (only when authorized) ------------------------------
    impute = rules.get("impute") or {}
    if impute:
        method = impute.get("method")
        for col in [c for c in df.columns if c != "_row_id"]:
            if not df[col].isna().any():
                continue
            mask = df[col].isna()
            n_miss = int(mask.sum())
            miss_ids = [int(x) for x in df.loc[mask, "_row_id"].tolist()]
            if method == "constant":
                fillval = impute.get("value", 0)
                df[col] = df[col].fillna(fillval)
                for rid in miss_ids:
                    add_change(rid, col, "NaN", fillval, f"impute_{method}", "authorized imputation")
            elif method == "median":
                fillval = float(df[col].median())
                df[col] = df[col].fillna(fillval)
                for rid in miss_ids:
                    add_change(rid, col, "NaN", fillval, f"impute_{method}", "authorized imputation")
            elif method == "group_median":
                gcol = impute.get("group")
                if gcol in df.columns:
                    df[col] = df.groupby(gcol)[col].transform(lambda s: s.fillna(s.median()))
                    for rid, val in zip(miss_ids, df.loc[mask, col].tolist()):
                        add_change(rid, col, "NaN", val, f"impute_{method}", f"group median by {gcol}")
                else:
                    fillval = float(df[col].median())
                    df[col] = df[col].fillna(fillval)
                    for rid in miss_ids:
                        add_change(rid, col, "NaN", fillval, f"impute_{method}", "authorized imputation")
                    run.note_anomaly({"stage": "impute", "error": f"group column {gcol} not found, used median"})
            else:
                run.note_anomaly({"stage": "impute", "error": f"unknown method {method}; no imputation applied"})
                continue
            rep["actions"].append({"rule": f"impute_{method}", "column": col,
                                   "cells_filled": n_miss,
                                   "filled_row_ids": miss_ids[:200],
                                   "detail": f"{n_miss} missing cells filled ({method})"})
            run.record("impute", f"{col}: {n_miss} missing cells filled by {method} "
                                 f"(row_ids {miss_ids[:20]})")

    # --- unit conversion (only when authorized) -------------------------
    for col, spec in (rules.get("unit_conversions") or {}).items():
        if col not in df.columns:
            run.note_anomaly({"stage": "units", "error": f"column {col} not found for unit conversion"})
            continue
        factor = spec.get("factor")
        target = spec.get("target_unit", "")
        if factor is None:
            continue
        new_col = f"{col}_{target}" if target else f"{col}_converted"
        df[new_col] = pd.to_numeric(df[col], errors="coerce") * float(factor)
        rep["actions"].append({"rule": "unit_conversion", "column": col, "new_column": new_col,
                               "factor": factor, "target_unit": target})
        run.record("units", f"{col} -> {new_col} (factor {factor}, unit {target})")

    rep["rows_cleaned"] = int(len(df))
    rep["rows_net_change"] = int(len(df)) - n0
    rep["missing_after"] = {c: int(v) for c, v in df.isna().sum().items() if v}
    return df, rep


# --------------------------------------------------------------------------
# statistics
# --------------------------------------------------------------------------

def _col(df, name):
    return df[name] if name in df.columns else None


def fmt_p(p):
    """Compact p-value for captions."""
    if p is None:
        return "None"
    p = float(p)
    if p < 0.001:
        return f"{p:.2e}"
    return f"{p:.4f}"


def _is_id_col(df, col):
    """Heuristic: column looks like a record identifier, not a measure."""
    low = str(col).lower()
    if re.search(r"(^|_)(id|idx|index|no|number|编号|序号)$", low):
        return True
    if pd.api.types.is_numeric_dtype(df[col]):
        s = df[col].dropna()
        if len(s) > 3 and s.is_unique and s.nunique() == len(s):
            sv = s.sort_values().values
            if float(np.corrcoef(np.arange(len(sv)), sv)[0, 1]) > 0.999:
                return True
    return False


def _is_id_col_from_meta(col, rep=None):
    low = str(col).lower()
    return bool(re.search(r"(^|_)(id|idx|index|no|number|编号|序号)$", low))


def guess_group_col(df, prefer=None):
    """Pick a grouping column. Columns named in the task (prefer) win first,
    then categorical columns, then low-cardinality numeric columns."""
    prefer = set(prefer or [])
    best, best_score = None, None
    for c in df.columns:
        if str(c).startswith("_") or _is_id_col(df, c):
            continue
        nuniq = df[c].nunique(dropna=True)
        if c in prefer and 2 <= nuniq <= 50:
            score = (0, nuniq)
        elif pd.api.types.is_numeric_dtype(df[c]):
            if not (2 <= nuniq <= 12):
                continue
            score = (2, -nuniq)
        else:
            if not (2 <= nuniq <= 20):
                continue
            score = (1, -nuniq)
        if best_score is None or score < best_score:
            best, best_score = c, score
    return best


def measure_candidates(df):
    """Numeric, non-ID, non-internal columns, in order of appearance."""
    return [c for c in df.columns
            if not str(c).startswith("_")
            and pd.api.types.is_numeric_dtype(df[c]) and not _is_id_col(df, c)]


def pick_measure_cols(df, task_text, rules, limit=8, exclude=None):
    """Ordered measure columns: explicit rules > columns named in the task >
    all remaining numeric candidates. The grouping column is never a measure."""
    exclude = set(exclude or [])
    if rules.get("measure_cols"):
        return [c for c in rules["measure_cols"] if c in df.columns and c not in exclude]
    cands = [c for c in measure_candidates(df) if c not in exclude]
    mentioned = extract_mentioned_columns(task_text, cands)
    if mentioned:
        return mentioned[:limit]
    return cands[:limit]


def infer_regression_target(df, run, task_text, case):
    """Decide the regression target: explicit config first, then target columns
    named near a predict/regress keyword in the task, then any column named in
    the task, then name heuristics, then the last numeric non-ID column."""
    t = (run.rules.get("regression") or {}).get("target")
    if t:
        return t
    for key in ("target", "target_column", "response", "y"):
        v = case.get(key)
        if isinstance(v, str) and v in df.columns:
            return v
    text = task_text or ""
    cands = measure_candidates(df)
    mentioned = extract_mentioned_columns(text, cands)
    kws = ("predict", "prediction", "regress", "fit", "estimate", "model",
           "预测", "回归", "拟合", "估计", "模型")
    for c in mentioned:
        cl = str(c).lower()
        cn = cl.replace("_", " ")
        for kw in kws:
            for m in re.finditer(re.escape(kw), text, re.IGNORECASE):
                seg = text[m.end():m.end() + 100].lower().replace("_", " ")
                if re.search(r"(?<![a-z0-9])" + re.escape(cn) + r"(?![a-z0-9])", seg):
                    return c
    # fuzzy token overlap: phrase right after a predict/regress keyword vs
    # normalized column-name tokens (handles long real names with units, e.g.
    # "concrete compressive strength" -> "Concrete compressive strength(MPa, ...)")
    stop_toks = {"of", "in", "a", "an", "the", "component", "kg", "mixture",
                 "mpa", "megapascals", "day", "days", "per", "and", "or", "to", "by"}
    best_fuzzy = None
    for kw in kws:
        for m in re.finditer(re.escape(kw), text, re.IGNORECASE):
            seg = text[m.end():m.end() + 80].lower()
            seg_tokens = set(re.findall(r"[a-z0-9]+", seg))
            for c in cands:
                ctoks = [t for t in re.findall(r"[a-z0-9]+", str(c).lower())
                         if t not in stop_toks]
                if not ctoks:
                    continue
                hit = sum(1 for t in ctoks if t in seg_tokens)
                frac = hit / len(ctoks)
                single_ok = (len(ctoks) == 1 and hit == 1 and
                             re.search(r"(?<![a-z0-9])" + re.escape(ctoks[0]) + r"(?![a-z0-9])", seg))
                if hit >= 2 or (len(ctoks) <= 2 and single_ok):
                    score = (m.start(), -frac)
                    if best_fuzzy is None or score < best_fuzzy[0]:
                        best_fuzzy = (score, c)
    if best_fuzzy is not None:
        return best_fuzzy[1]
    for c in df.columns:
        if str(c).startswith("_"):
            continue
        if re.search(r"(target|response|strength|outcome|label|目标|标签)\b", str(c), re.IGNORECASE):
            return c
    if mentioned:
        return mentioned[-1]
    m = re.search(r"\b(?:predict|model|regress)\s+(\w+)", text, re.IGNORECASE)
    if m and m.group(1) in df.columns:
        return m.group(1)
    for c in df.columns:
        if str(c).startswith("_"):
            continue
        if re.search(r"(target|response|strength|y)\b", str(c), re.IGNORECASE):
            return c
    return cands[-1] if cands else None


def descriptive(df, group_col=None, measure_cols=None):
    out = {}
    numeric_cols = [c for c in df.columns
                    if not str(c).startswith("_") and pd.api.types.is_numeric_dtype(df[c])]
    if measure_cols is None:
        measure_cols = measure_candidates(df)[:8]
    measure_cols = [c for c in measure_cols if c in df.columns and pd.api.types.is_numeric_dtype(df[c])]
    for col in measure_cols:
        s = df[col]
        m, lo, hi = mean_ci(s)
        out[col] = {"n": int(s.notna().sum()), "missing": int(s.isna().sum()),
                    "mean": float(s.mean()), "sd": float(s.std(ddof=1)),
                    "median": float(s.median()), "q1": float(s.quantile(0.25)),
                    "q3": float(s.quantile(0.75)), "min": float(s.min()),
                    "max": float(s.max()), "ci95_low": float(lo), "ci95_high": float(hi)}
    if group_col and group_col in df.columns:
        groups = {}
        for g, sub in df.groupby(group_col, dropna=True):
            gstat = {}
            for col in measure_cols:
                s = sub[col]
                m, lo, hi = mean_ci(s)
                gstat[col] = {"n": int(s.notna().sum()), "mean": float(s.mean()),
                              "sd": float(s.std(ddof=1)), "median": float(s.median()),
                              "ci95_low": float(lo), "ci95_high": float(hi)}
            groups[str(g)] = gstat
        out["_by_group"] = groups
    return out


def run_compare(df, group_col, measure_col, run):
    if measure_col not in df.columns or not pd.api.types.is_numeric_dtype(df[measure_col]):
        run.note_anomaly({"stage": "statistics",
                          "error": f"measure column {measure_col} missing or non-numeric; comparison skipped"})
        return {"kind": "compare_groups", "error": f"measure column {measure_col} missing or non-numeric"}
    sub = df[[group_col, measure_col]].dropna()
    groups = {str(g): _arr(v) for g, v in sub.groupby(group_col)[measure_col]}
    labels = list(groups.keys())
    k = len(labels)
    res = {"kind": "compare_groups", "group_col": group_col, "measure_col": measure_col,
           "alpha": 0.05, "groups": labels}
    if k < 2:
        res["error"] = f"fewer than 2 groups found in {group_col}"
        return res
    for lb in labels:
        m, lo, hi = mean_ci(groups[lb])
        res.setdefault("group_summary", {})[lb] = {
            "n": int(len(groups[lb])), "mean": float(m), "ci95": [float(lo), float(hi)],
            "median": float(np.median(groups[lb])), "sd": float(np.std(groups[lb], ddof=1))}
    normals = {lb: shapiro_w(groups[lb]) for lb in labels if len(groups[lb]) >= 3}
    res["assumptions"] = {"shapiro": normals, "levene": None}
    lev = levene_test([groups[lb] for lb in labels])
    res["assumptions"]["levene"] = lev
    normal_ok = all(v is None or v["p"] >= 0.05 for v in normals.values())
    homog_ok = lev is None or lev["p"] >= 0.05
    if k == 2:
        if not normal_ok:
            test = mann_whitney_u(groups[labels[0]], groups[labels[1]])
        elif not homog_ok:
            test = welch_ttest(groups[labels[0]], groups[labels[1]])
        else:
            test = student_ttest(groups[labels[0]], groups[labels[1]])
        res["test"] = test
        res["decision"] = {"normal_ok": bool(normal_ok), "homoscedastic_ok": bool(homog_ok),
                           "rule": "non-normal -> Mann-Whitney U; heteroscedastic -> Welch t; else Student t"}
    else:
        if normal_ok and homog_ok:
            test = anova([groups[lb] for lb in labels])
            res["posthoc"] = tukey_hsd([groups[lb] for lb in labels], labels) or \
                dunn_test([groups[lb] for lb in labels], labels)
        else:
            test = kruskal_wallis([groups[lb] for lb in labels])
            res["posthoc"] = dunn_test([groups[lb] for lb in labels], labels)
        res["test"] = test
        res["decision"] = {"normal_ok": bool(normal_ok), "homoscedastic_ok": bool(homog_ok),
                           "rule": "normal+homoscedastic -> ANOVA(+Tukey); else Kruskal-Wallis(+Dunn/Bonferroni)"}
    return res


def run_correlation(df, run):
    numeric_cols = [c for c in df.columns
                    if not str(c).startswith("_") and pd.api.types.is_numeric_dtype(df[c])
                    and df[c].nunique(dropna=True) > 2]
    pairs = run.rules.get("correlation_pairs") or []
    if not pairs:
        pairs = [(numeric_cols[i], numeric_cols[j]) for i in range(len(numeric_cols))
                 for j in range(i + 1, len(numeric_cols))]
        pairs = pairs[:12]
    results = []
    for a, b in pairs:
        if a not in df.columns or b not in df.columns:
            run.note_anomaly({"stage": "correlation", "error": f"missing column {a} or {b}"})
            continue
        results.append({"pair": [a, b], "pearson": pearson_r(df[a], df[b]),
                        "spearman": spearman_r(df[a], df[b])})
    return {"kind": "correlation", "pairs": results}


def run_regression(df, run, target):
    if not target:
        return None
    if target not in df.columns:
        run.note_anomaly({"stage": "regression", "error": f"target column {target} not found"})
        return None
    features = [c for c in measure_candidates(df)
                if c != target and df[c].nunique(dropna=True) > 2]
    if not features:
        run.note_anomaly({"stage": "regression", "error": "no numeric features for regression"})
        return None
    sub = df[features + [target]].dropna()
    y = sub[target].values.astype(float)
    X = sub[features].values.astype(float)
    res = {"kind": "regression", "target": target, "features": features,
           "n_used": int(len(y)), "n_raw": int(len(df))}
    fit = ols_fit(X, y)
    fit["features"] = features
    res["fit"] = fit
    if len(y) >= 80:
        rng = np.random.RandomState(run.seed)
        idx = rng.permutation(len(y))
        n_tr = int(0.7 * len(y))
        tr, te = idx[:n_tr], idx[n_tr:]
        trfit = ols_fit(X[tr], y[tr])
        yhat = np.column_stack([np.ones(len(te)), X[te]]) @ np.array(
            [trfit["intercept"]] + trfit["coefficients"])
        ssr = float(((y[te] - yhat) ** 2).sum())
        sst = float(((y[te] - y[te].mean()) ** 2).sum())
        res["holdout"] = {"n_train": int(n_tr), "n_test": int(len(te)),
                          "r_squared": float(1 - ssr / sst) if sst > 0 else None,
                          "rmse": float(math.sqrt(ssr / len(te))),
                          "mae": float(np.abs(y[te] - yhat).mean())}
    return res


# --------------------------------------------------------------------------
# figures
# --------------------------------------------------------------------------

def make_figures(df, stats, run, mentions, group_col, measure_col):
    if run.no_figures or not _MPL:
        return []
    figs = []
    figdir = os.path.join(run.out_dir, "figures")
    spec = run.rules.get("figures") or []
    if not spec:
        if mentions.get("compare") and group_col and measure_col:
            spec = [{"type": "compare_groups", "x": group_col, "y": measure_col}]
        elif (stats.get("regression") or {}).get("fit") and stats["regression"].get("features"):
            tgt = stats["regression"]["target"]
            feat = stats["regression"]["features"][0]
            spec = [{"type": "scatter", "x": feat, "y": tgt, "fit": True}]
        elif mentions.get("correlation"):
            numeric_cols = [c for c in df.columns
                            if not str(c).startswith("_") and pd.api.types.is_numeric_dtype(df[c])
                            and df[c].nunique(dropna=True) > 2]
            if len(numeric_cols) >= 3:
                spec = [{"type": "heatmap", "columns": numeric_cols[:6]}]
            elif len(numeric_cols) == 2:
                spec = [{"type": "scatter", "x": numeric_cols[0], "y": numeric_cols[1]}]
        if mentions.get("distribution"):
            numeric_cols = [c for c in df.columns
                            if not str(c).startswith("_") and pd.api.types.is_numeric_dtype(df[c])][:4]
            spec = spec + [{"type": "histogram", "column": c} for c in numeric_cols]
        if not spec and mentions.get("visualize"):
            numeric_cols = [c for c in df.columns
                            if not str(c).startswith("_") and pd.api.types.is_numeric_dtype(df[c])][:3]
            spec = [{"type": "histogram", "column": c} for c in numeric_cols]
    if not spec:
        return figs
    for i, s in enumerate(spec):
        try:
            ftype = s.get("type")
            if ftype == "compare_groups":
                x, y = s.get("x", group_col), s.get("y", measure_col)
                if x not in df.columns or y not in df.columns:
                    run.note_anomaly({"stage": "figures", "error": f"compare_groups: missing {x} or {y}"})
                    continue
                sub = df[[x, y]].dropna()
                order = sorted(sub[x].unique(), key=str)
                plt.figure(figsize=(6.4, 4.6))
                data = [sub[sub[x] == g][y].values for g in order]
                try:
                    bp = plt.boxplot(data, tick_labels=[str(g) for g in order],
                                     patch_artist=True, widths=0.5, showmeans=True)
                except (TypeError, AttributeError):  # matplotlib < 3.9
                    bp = plt.boxplot(data, labels=[str(g) for g in order],
                                     patch_artist=True, widths=0.5, showmeans=True)
                for patch in bp["boxes"]:
                    patch.set_facecolor("#cfe2f3")
                for g, arr in zip(order, data):
                    jitter = (np.random.RandomState(run.seed + order.index(g)).rand(len(arr)) - 0.5) * 0.24
                    plt.scatter(np.full(len(arr), order.index(g) + 1) + jitter, arr,
                                s=18, alpha=0.7, color="#1f4e79", edgecolors="none", zorder=3)
                plt.xlabel(x); plt.ylabel(y)
                test = stats.get("compare", {}).get("test", {})
                cap = (f"Comparison of {y} across {x}. n={int(sub[y].notna().sum())}. "
                       f"{test.get('test', '')} p={fmt_p(test.get('p'))}")
                plt.title(cap, fontsize=9)
                cap_txt = cap + (f", effect {test.get('effect_metric','')}={test.get('effect_size')}" if test.get("effect_size") is not None else "")
            elif ftype == "scatter":
                x, y = s.get("x"), s.get("y")
                if x not in df.columns or y not in df.columns:
                    continue
                sub = df[[x, y]].dropna()
                plt.figure(figsize=(6.4, 4.6))
                plt.scatter(sub[x], sub[y], s=22, alpha=0.75, color="#1f4e79")
                if s.get("fit"):
                    try:
                        a, b = np.polyfit(sub[x], sub[y], 1)
                        xs = np.linspace(sub[x].min(), sub[x].max(), 50)
                        plt.plot(xs, a * xs + b, color="#c00000", lw=1.5)
                    except Exception:
                        pass
                plt.xlabel(x); plt.ylabel(y)
                if pd.api.types.is_numeric_dtype(sub[x]) and pd.api.types.is_numeric_dtype(sub[y]):
                    pr = pearson_r(sub[x], sub[y])
                    cap = f"Scatter of {y} vs {x}. n={len(sub)}. Pearson r={pr.get('statistic')}, p={fmt_p(pr.get('p'))}"
                else:
                    cap = f"Scatter of {y} vs {x}. n={len(sub)}"
                cap_txt = cap
                plt.title(cap, fontsize=9)
            elif ftype == "histogram":
                col = s.get("column")
                if col not in df.columns:
                    continue
                s2 = df[col].dropna()
                plt.figure(figsize=(6.4, 4.2))
                plt.hist(s2, bins="auto", color="#1f4e79", alpha=0.85, edgecolor="white")
                plt.xlabel(col); plt.ylabel("count")
                cap = f"Histogram of {col}. n={len(s2)}"
                cap_txt = cap
                plt.title(cap, fontsize=9)
            elif ftype == "line":
                x, y = s.get("x"), s.get("y")
                if x not in df.columns or y not in df.columns:
                    continue
                sub = df[[x, y]].dropna()
                plt.figure(figsize=(6.4, 4.2))
                plt.plot(sub[x], sub[y], marker="o", markersize=3, lw=1.2, color="#1f4e79")
                plt.xlabel(x); plt.ylabel(y)
                cap = f"Line plot of {y} over {x}. n={len(sub)}"
                cap_txt = cap
                plt.title(cap, fontsize=9)
            elif ftype == "heatmap":
                cols = [c for c in s.get("columns", []) if c in df.columns]
                if len(cols) < 2:
                    continue
                sub = df[cols].apply(pd.to_numeric, errors="coerce")
                corr = sub.corr()
                plt.figure(figsize=(max(5, len(cols) * 1.1), max(4, len(cols) * 0.9)))
                im = plt.imshow(corr.values, cmap="RdBu_r", vmin=-1, vmax=1)
                plt.colorbar(im, label="Pearson r")
                plt.xticks(range(len(cols)), cols, rotation=45, ha="right")
                plt.yticks(range(len(cols)), cols)
                for i in range(len(cols)):
                    for j in range(len(cols)):
                        plt.text(j, i, f"{corr.values[i, j]:.2f}", ha="center", va="center", fontsize=8)
                cap = f"Correlation matrix (Pearson r), n={int(sub.notna().all(axis=1).sum())} complete rows"
                cap_txt = cap
            else:
                continue
            fname = f"fig{i+1:02d}_{ftype}.png"
            fpath = os.path.join(figdir, fname)
            plt.tight_layout()
            plt.savefig(fpath, dpi=150)
            plt.close("all")
            with open(os.path.join(figdir, f"fig{i+1:02d}_{ftype}.caption.txt"), "w", encoding="utf-8") as f:
                f.write(cap_txt + "\n")
            figs.append({"file": os.path.join("figures", fname), "type": ftype,
                         "caption": cap_txt, "spec": s,
                         "bytes": os.path.getsize(fpath)})
        except Exception as e:
            run.note_anomaly({"stage": "figures", "error": f"figure {s} failed: {e}"})
    return figs


# --------------------------------------------------------------------------
# sqlite
# --------------------------------------------------------------------------

def query_sqlite(db_path, run, mentions, task_text):
    """Inspect a SQLite database and run requested queries."""
    out = {"file": db_path, "sha256": sha256_file(db_path)}
    try:
        if not is_sqlite(db_path):
            out["error"] = "file is not an SQLite database"
            run.note_anomaly({"stage": "sqlite", "file": db_path, "error": out["error"]})
            return out
        uri = "file:" + db_path.replace("\\", "/") + "?mode=ro"
        con = sqlite3.connect(uri, uri=True)
        cur = con.cursor()
        tables = [r[0] for r in cur.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        out["tables"] = {}
        for t in tables:
            cols = [{"name": r[1], "type": r[2]} for r in cur.execute(f"PRAGMA table_info({t})")]
            n = cur.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            try:
                sample = [list(r) for r in cur.execute(f"SELECT * FROM {t} LIMIT 5")]
            except Exception:
                sample = None
            out["tables"][t] = {"columns": cols, "row_count": n, "sample": sample}
        queries = list(run.rules.get("sql_queries") or [])
        for m in re.finditer(r"```(?:sql|sqlite)\s*\n(.*?)```", task_text or "",
                             re.IGNORECASE | re.DOTALL):
            queries.append(m.group(1).strip())
        out["query_results"] = []
        qdir = os.path.join(run.out_dir, "database")
        for qi, q in enumerate(queries):
            try:
                cur.execute(q)
                rows = cur.fetchall()
                names = [d[0] for d in cur.description] if cur.description else []
                fname = f"{os.path.splitext(os.path.basename(db_path))[0]}_q{qi+1}.csv"
                with open(os.path.join(qdir, fname), "w", newline="", encoding="utf-8") as f:
                    w = csv.writer(f)
                    if names:
                        w.writerow(names)
                    w.writerows(rows)
                out["query_results"].append({"query": q, "rows": len(rows),
                                             "columns": names, "file": os.path.join("database", fname)})
            except Exception as e:
                out["query_results"].append({"query": q, "error": str(e)})
                run.note_anomaly({"stage": "sqlite", "file": db_path, "error": f"query failed: {e}"})
        con.close()
        return out
    except Exception as e:
        out["error"] = str(e)
        run.note_anomaly({"stage": "sqlite", "file": db_path, "error": str(e)})
        return out


# --------------------------------------------------------------------------
# report and result assembly
# --------------------------------------------------------------------------

def build_report(case, task_text, tables_rep, stats, figs, db_results, qc, run):
    zh = task_language(task_text, case) == "zh"
    def t(en, cn):
        return cn if zh else en
    lines = []
    lines.append("# " + t("Analysis report", "分析报告"))
    lines.append("")
    lines.append(f"- case_id: `{case.get('case_id', 'UNKNOWN')}`")
    lines.append(f"- {t('generated', '生成时间')}: {now_iso()} ({t('pipeline v2.1.1', '流水线 v2.1.1')}, seed {run.seed})")
    lines.append("")
    lines.append("## 1. " + t("Objective", "研究目标"))
    obj = case.get("title") or case.get("task") or (task_text.strip().splitlines()[0] if task_text else "")
    lines.append(str(obj)[:700])
    lines.append("")
    lines.append("## 2. " + t("Data inventory", "数据清单"))
    for rep in tables_rep:
        m = rep.get("meta", {})
        lines.append(f"- `{m.get('path')}`: {m.get('rows_raw')} {t('rows', '行')} x "
                     f"{len(m.get('columns_raw') or [])} {t('columns', '列')}, sha256 "
                     f"`{(m.get('sha256') or '')[:16]}...`")
    for d in db_results:
        lines.append(f"- SQLite `{d.get('file')}`: {t('tables', '数据表')} "
                     f"{list((d.get('tables') or {}).keys())}")
    lines.append("")
    lines.append("## 3. " + t("Cleaning summary", "清洗摘要"))
    for rep in tables_rep:
        lines.append(f"### `{os.path.basename(str(rep.get('file', '')))}`")
        dup = rep.get("duplicates", {})
        lines.append(f"- {t('duplicates reported', '重复检测')}: {dup.get('exact_groups', 0)} "
                     f"{t('exact', '完全重复')}, {dup.get('near_groups', 0)} {t('near', '近似重复')}")
        for a in rep.get("actions", []):
            lines.append(f"- {t('rule', '规则')} `{a.get('rule')}`: {a.get('detail')}")
        if rep.get("outliers"):
            for c, o in rep["outliers"].items():
                rid = o.get("row_ids") or []
                lines.append(f"- {t('outliers flagged in', '异常值标记列')} `{c}`: {o['n_flags']} "
                             f"{t('rows (kept, listed in _flag_outlier_%s)', '行（保留，见 _flag_outlier_%s 列）') % c}"
                             f"; row_id {rid[:12]}")
        for c, cnt in (rep.get("missing_after") or {}).items():
            lines.append(f"- {t('remaining missing in', '清洗后仍缺失')} `{c}`: {cnt}")
        cc = rep.get("cell_changes") or []
        if cc:
            lines.append(f"- {t('cell-level change records', '单元级变更记录')}: {len(cc)} "
                         f"-> `evidence/cleaning_changes.csv`")
    lines.append("")
    lines.append("## 4. " + t("Statistical results", "统计结果"))
    if stats.get("descriptive"):
        lines.append("### " + t("Descriptive statistics", "描述统计"))
        lines.append("")
        if zh:
            lines.append("| 变量 | n | 均值 | 标准差 | 中位数 | 95% CI |")
        else:
            lines.append("| variable | n | mean | sd | median | 95% CI |")
        lines.append("|-|-|-|-|-|-|")
        for col, s in stats["descriptive"].items():
            if str(col).startswith("_"):
                continue
            lines.append(f"| {col} | {s['n']} | {fmt_num(s['mean'])} | {fmt_num(s['sd'])} | "
                         f"{fmt_num(s['median'])} | [{fmt_num(s['ci95_low'])}, {fmt_num(s['ci95_high'])}] |")
        lines.append("")
    cmps = stats.get("comparisons") or ([stats["compare"]] if stats.get("compare") else [])
    if cmps:
        lines.append("### " + t("Group comparison", "组间比较"))
        lines.append("")
        if zh:
            lines.append("| 指标 | 检验 | 统计量 | df | p | p (BH) | 效应量 |")
        else:
            lines.append("| measure | test | statistic | df | p | p (BH) | effect size |")
        lines.append("|-|-|-|-|-|-|-|")
        for c in cmps:
            if "error" in c:
                lines.append(f"| {c.get('measure_col')} | ERROR: {c['error']} | | | | | |")
                continue
            tt = c.get("test", {})
            eff = tt.get("effect_size")
            eff_s = f"{fmt_num(eff)} ({tt.get('effect_metric')})" if eff is not None else "NA"
            lines.append(f"| {c.get('measure_col')} | {tt.get('test')} | {fmt_num(tt.get('statistic'))} | "
                         f"{fmt_num(tt.get('df'))} | {fmt_p(tt.get('p'))} | {fmt_p(c.get('p_bh'))} | {eff_s} |")
        lines.append("")
        c0 = cmps[0]
        if "error" not in c0:
            if c0.get("decision"):
                lines.append(f"- {t('test choice rule', '检验选择规则')}: {c0['decision']['rule']} "
                             f"(normal_ok={c0['decision'].get('normal_ok')}, "
                             f"homoscedastic_ok={c0['decision'].get('homoscedastic_ok')})")
            if stats.get("multiplicity"):
                lines.append(f"- {t('multiplicity correction', '多重比较校正')}: "
                             f"{stats['multiplicity'].get('method')} (m={stats['multiplicity'].get('m')})")
            for c in cmps:
                if c.get("posthoc"):
                    for pr in c["posthoc"].get("pairs", [])[:12]:
                        lines.append(f"- {t('post-hoc', '事后检验')} {c.get('measure_col')} {pr['pair']}: "
                                     f"p={fmt_p(pr.get('p'))}"
                                     + (f", Bonferroni p={fmt_p(pr.get('p_bonferroni'))}"
                                        if pr.get('p_bonferroni') is not None else ""))
            if c0.get("assumptions"):
                for lb, sh in (c0["assumptions"].get("shapiro") or {}).items():
                    if sh:
                        lines.append(f"- Shapiro-Wilk {lb}: W={fmt_num(sh.get('w'))}, p={fmt_p(sh.get('p'))}")
                lev = c0["assumptions"].get("levene")
                if lev:
                    lines.append(f"- Levene: statistic={fmt_num(lev.get('statistic'))}, p={fmt_p(lev.get('p'))}")
    if stats.get("correlation"):
        lines.append("### " + t("Correlation", "相关性"))
        lines.append("")
        lines.append("| pair | Pearson r | p | Spearman rho | p | n |")
        lines.append("|-|-|-|-|-|-|")
        for pr in stats["correlation"].get("pairs", []):
            pe, sp = pr["pearson"], pr["spearman"]
            lines.append(f"| {pr['pair'][0]} ~ {pr['pair'][1]} | {fmt_num(pe.get('statistic'))} | "
                         f"{fmt_p(pe.get('p'))} | {fmt_num(sp.get('statistic'))} | {fmt_p(sp.get('p'))} | "
                         f"{pe.get('n', sp.get('n'))} |")
        lines.append("")
    if stats.get("regression"):
        r = stats["regression"]
        f = r.get("fit", {})
        lines.append("### " + t("Regression", "回归分析"))
        lines.append("")
        lines.append(f"- OLS: target `{r['target']}`, features {r['features']}, n={r['n_used']}")
        if "error" in f:
            lines.append(f"- ERROR: {f['error']}")
        else:
            lines.append(f"- R2={fmt_num(f.get('r_squared'))}, RMSE={fmt_num(f.get('rmse'))}, "
                         f"MAE={fmt_num(f.get('mae'))}")
            lines.append("")
            lines.append("| feature | coefficient | std error | p |")
            lines.append("|-|-|-|-|")
            for i, name in enumerate(r.get("features", [])):
                coef = (f.get("coefficients") or [None])[i] if i < len(f.get("coefficients") or []) else None
                se = (f.get("std_errors") or [None])[i] if i < len(f.get("std_errors") or []) else None
                pv = (f.get("p_values") or [None])[i] if i < len(f.get("p_values") or []) else None
                lines.append(f"| {name} | {fmt_num(coef)} | {fmt_num(se)} | {fmt_p(pv)} |")
            lines.append(f"| (intercept) | {fmt_num(f.get('intercept'))} | | |")
        if r.get("holdout"):
            h = r["holdout"]
            lines.append("")
            lines.append(f"- 70/30 holdout (n_test={h['n_test']}): R2={fmt_num(h.get('r_squared'))}, "
                         f"RMSE={fmt_num(h.get('rmse'))}, MAE={fmt_num(h.get('mae'))}")
    lines.append("")
    lines.append("## 5. " + t("Figures", "图表"))
    if not figs:
        lines.append("- " + t("none", "无"))
    for f in figs:
        rel = f["file"].replace("\\", "/")
        lines.append(f"- ![{f.get('type')}]({rel}) — {f['caption']}")
    lines.append("")
    lines.append("## 6. " + t("Database results", "数据库结果"))
    if not db_results:
        lines.append("- " + t("none", "无"))
    for d in db_results:
        if d.get("error"):
            lines.append(f"- {d.get('file')}: ERROR {d['error']}")
        for qr in d.get("query_results", []):
            if "error" in qr:
                lines.append(f"- query FAILED: {qr['error']}")
            else:
                lines.append(f"- query `{qr['query']}` -> {qr['rows']} rows: {qr['file']}")
    lines.append("")
    lines.append("## 7. " + t("Quality checks", "质量自检"))
    for check in qc.get("checks", []):
        lines.append(f"- [{check['status']}] {check['name']}: {check.get('detail', '')}")
    lines.append("")
    lines.append("## 8. " + t("Anomalies and limitations", "异常与局限"))
    for a in run.anomalies:
        lines.append(f"- {a}")
    for u in run.rules.get("_uncertainty", []) or []:
        lines.append(f"- {u}")
    if not run.anomalies:
        lines.append("- " + t("none recorded", "无"))
    lines.append("")
    lines.append("## 9. " + t("Reproducibility", "复现信息"))
    lines.append(f"- command: `python3 pipeline.py --case {run.case_dir} --work {run.work_dir} "
                 f"--out {run.out_dir} --seed {run.seed}`")
    lines.append(f"- environment: python={run.env['python']}, pandas={run.env['pandas']}, "
                 f"numpy={run.env['numpy']}, scipy={run.env['scipy']}, matplotlib={run.env['matplotlib']}")
    for rep in tables_rep:
        m = rep.get("meta", {})
        lines.append(f"- input `{m.get('path')}` sha256: {m.get('sha256')}")
    lines.append("- change log: evidence/change_log.jsonl; cell changes: evidence/cleaning_changes.csv; "
                 "rules: evidence/cleaning_rules.json; QC: evidence/qc_report.json")
    return "\n".join(lines) + "\n"


CONTRACT_KEYS = ("output_contract", "contract", "result_fields", "required_fields",
                 "output_fields", "expected_output")


def collect_contract_fields(case):
    """Collect contract field names from common case.json shapes."""
    fields = {}
    for key in CONTRACT_KEYS:
        v = case.get(key)
        if isinstance(v, dict):
            for k, desc in v.items():
                if str(k).startswith("_"):
                    continue
                fields.setdefault(str(k), desc if isinstance(desc, str)
                                  else json.dumps(desc, ensure_ascii=False, default=str))
        elif isinstance(v, list):
            for item in v:
                if isinstance(item, str):
                    fields.setdefault(item, "")
                elif isinstance(item, dict) and (item.get("name") or item.get("field")):
                    name = str(item.get("name") or item.get("field"))
                    fields.setdefault(name, str(item.get("description") or item.get("type") or ""))
    return fields


def auto_fill_contract(result, contract_fields, tables_rep, stats, figs, db_results, run):
    """Fill top-level contract fields from computed outputs where an alias matches."""
    cleaned = [os.path.relpath(r["cleaned_path"], run.out_dir).replace("\\", "/")
               for r in tables_rep if r.get("cleaned_path")]
    fig_paths = [f["file"].replace("\\", "/") for f in figs]
    aliases = {
        "cleaned_data": cleaned[0] if cleaned else None,
        "cleaned_table": cleaned[0] if cleaned else None,
        "cleaned_file": cleaned[0] if cleaned else None,
        "cleaned_csv": cleaned[0] if cleaned else None,
        "cleaned_data_files": cleaned,
        "cleaned_tables": cleaned,
        "data_files": cleaned,
        "figures": fig_paths,
        "figure_paths": fig_paths,
        "figure_files": fig_paths,
        "plots": fig_paths,
        "charts": fig_paths,
        "statistics": stats,
        "stats": stats,
        "report": "report.md",
        "report_path": "report.md",
        "database": db_results,
        "db_results": db_results,
        "sql_results": db_results,
        "queries": db_results,
        "log": "evidence/change_log.jsonl",
        "change_log": "evidence/change_log.jsonl",
        "code": "pipeline.py",
        "script": "pipeline.py",
        "qc": "evidence/qc_report.json",
        "quality_checks": "evidence/qc_report.json",
    }
    filled = []
    for k in list(contract_fields):
        if k in ("case_id", "status", "summary", "results", "evidence",
                 "anomalies", "uncertainty"):
            continue
        if result.get(k) is None:
            kl = k.lower()
            val = aliases.get(kl)
            if val is not None:
                result[k] = val
                filled.append(k)
    return filled


def run_qc(run, tables_rep, stats, figs, result=None, contract_fields=None):
    checks = []
    ok = True

    def add(name, passed, detail=""):
        nonlocal ok
        checks.append({"name": name, "status": "pass" if passed else "fail", "detail": str(detail)})
        ok = ok and bool(passed)

    for rep in tables_rep:
        meta = rep.get("meta", {})
        n_raw = meta.get("rows_raw", 0)
        n_cleaned = rep.get("rows_cleaned", 0)
        dropped = sum(a.get("rows_dropped", 0) for a in rep.get("actions", []))
        add(f"row conservation {os.path.basename(meta.get('path', ''))}",
            (n_raw - dropped) == n_cleaned,
            f"raw={n_raw}, dropped={dropped}, cleaned={n_cleaned}")
        cp = rep.get("cleaned_path")
        exists = bool(cp) and os.path.exists(cp) and os.path.getsize(cp) > 0
        add(f"cleaned file exists {os.path.basename(str(cp or ''))}", exists,
            f"{os.path.getsize(cp) if os.path.exists(str(cp or '')) else 0} bytes")
        if exists and pd is not None:
            try:
                df2 = pd.read_csv(cp)
                desc = stats.get("descriptive", {}) or {}
                checked = 0
                for c0, st in desc.items():
                    if str(c0).startswith("_") or c0 not in df2.columns:
                        continue
                    if not pd.api.types.is_numeric_dtype(df2[c0]):
                        continue
                    m1 = st.get("mean")
                    m2 = float(df2[c0].mean())
                    match = (m1 is None) or abs(m1 - m2) < 1e-6 * max(1.0, abs(m2))
                    add(f"recompute mean {c0}", match, f"stats={fmt_num(m1)}, cleaned_csv={fmt_num(m2)}")
                    checked += 1
                if checked == 0 and not desc:
                    pass
            except Exception as e:
                add("recompute check", False, str(e))

    for f in figs:
        fp = os.path.join(run.out_dir, f["file"])
        exists = os.path.exists(fp) and os.path.getsize(fp) > 512
        add(f"figure file {f['file']}", exists,
            f"{os.path.getsize(fp) if os.path.exists(fp) else 0} bytes")

    if result is not None:
        for k in ("case_id", "status", "summary", "results", "evidence"):
            add(f"result.json field {k}",
                k in result and result.get(k) not in (None, "", {}, []),
                f"present={k in result}")
        if contract_fields:
            missing = [k for k, _ in contract_fields.items()
                       if k not in ("status", "summary", "results", "evidence", "anomalies",
                                    "uncertainty")
                       and result.get(k) is None]
            add("contract fields filled", len(missing) == 0,
                f"missing={missing}" if missing else f"{len(contract_fields)} fields")
    return {"checks": checks, "all_pass": ok, "n_checks": len(checks),
            "n_fail": int(sum(1 for c in checks if c["status"] != "pass"))}


def assemble_result(case, task_text, tables_rep, stats, figs, db_results, qc, run, status):
    cleaning_view = []
    for r in tables_rep:
        v = {k: val for k, val in r.items() if k != "cell_changes"}
        v["n_cell_changes"] = len(r.get("cell_changes") or [])
        cleaning_view.append(v)
    result = {
        "case_id": str(case.get("case_id") or case.get("id") or "UNKNOWN"),
        "status": status,
        "summary": {
            "objective": str(case.get("title") or case.get("task") or
                             (task_text.strip().splitlines()[0] if task_text else ""))[:700],
            "key_findings": [],
            "limitations": [str(a) for a in run.anomalies] or [],
        },
        "results": {
            "cleaning": cleaning_view,
            "statistics": stats,
            "database": db_results,
            "figures": figs,
            "report": "report.md",
        },
        "evidence": {
            "inputs": [{k: m.get(k) for k in ("path", "sha256", "bytes", "rows_raw")}
                       for m in (r.get("meta", {}) for r in tables_rep)] +
                      [{"path": d.get("file"), "sha256": d.get("sha256")} for d in db_results if "error" not in d],
            "rules": run.rules,
            "change_log": "evidence/change_log.jsonl",
            "cleaning_changes": "evidence/cleaning_changes.csv",
            "qc": qc,
            "environment": run.env,
            "pipeline": "pipeline.py v2.1.1",
        },
        "uncertainty": [str(d) for d in (stats.get("design", {}) or {}).get("needs_decision", [])],
        "anomalies": run.anomalies,
        "change_log": run.change_log,
    }
    # key findings from computed numbers
    cmps = stats.get("comparisons") or ([stats["compare"]] if stats.get("compare") else [])
    for c in cmps:
        tt = c.get("test", {}) or {}
        if tt.get("p") is not None:
            result["summary"]["key_findings"].append(
                f"{c.get('measure_col')} by {c.get('group_col')}: {tt.get('test')} "
                f"stat={fmt_num(tt.get('statistic'))}, p={fmt_p(tt.get('p'))}"
                + (f", p_bh={fmt_p(c.get('p_bh'))}" if c.get("p_bh") is not None else ""))
    if stats.get("regression"):
        f = stats["regression"].get("fit", {})
        if f.get("r_squared") is not None:
            result["summary"]["key_findings"].append(
                f"OLS on {stats['regression']['target']}: R2={fmt_num(f['r_squared'])}, "
                f"RMSE={fmt_num(f['rmse'])}, MAE={fmt_num(f.get('mae'))}")
    for pr in (stats.get("correlation") or {}).get("pairs", [])[:5]:
        pe = pr.get("pearson", {})
        if pe.get("statistic") is not None:
            result["summary"]["key_findings"].append(
                f"corr {pr['pair']}: Pearson r={fmt_num(pe['statistic'])}, p={fmt_p(pe['p'])}")
    # contract fields: placeholders -> auto-fill -> checklist
    contract = collect_contract_fields(case)
    for k in contract:
        if k not in result:
            result[k] = None
    filled = auto_fill_contract(result, contract, tables_rep, stats, figs, db_results, run)
    result["contract_checklist"] = [
        {"field": k, "required": True, "filled": result.get(k) is not None,
         "description": str(v)[:200]} for k, v in contract.items()
    ]
    result["_contract_fields_seen"] = sorted(contract.keys())
    result["_contract_fields_autofilled"] = filled
    return result


def write_run_summary(run, tables_rep, stats, figs, db_results, qc, status):
    lines = []
    lines.append(f"# Run summary — status {status}")
    lines.append(f"case_id: {run.result.get('case_id')}")
    lines.append("")
    lines.append("Inputs found:")
    for rep in tables_rep:
        m = rep.get("meta", {})
        lines.append(f"- table {m.get('path')} ({m.get('rows_raw')} rows)")
    for d in db_results:
        lines.append(f"- sqlite {d.get('file')} tables={list((d.get('tables') or {}).keys())}")
    if not tables_rep and not db_results:
        lines.append("- NO tabular or database inputs found")
    lines.append("")
    lines.append("Design (column roles chosen by the pipeline):")
    design = stats.get("design", {}) or {}
    lines.append(f"- group_col: {design.get('group_col')}")
    lines.append(f"- measure_cols: {design.get('measure_cols')}")
    lines.append(f"- columns mentioned in task: {design.get('mentioned_columns')}")
    if design.get("needs_decision"):
        lines.append("")
        lines.append("NEEDS YOUR DECISION (confirm or set in case_rules.json before finalizing):")
        for nd in design["needs_decision"]:
            lines.append(f"- {nd}")
    lines.append("")
    lines.append("Cleaning actions:")
    for rep in tables_rep:
        for a in rep.get("actions", []):
            lines.append(f"- [{a.get('rule')}] {a.get('detail')}")
    if not any(rep.get("actions") for rep in tables_rep):
        lines.append("- none")
    lines.append("")
    lines.append("Statistics:")
    cmps = stats.get("comparisons") or ([stats["compare"]] if stats.get("compare") else [])
    for c in cmps:
        tt = c.get("test", {}) or {}
        lines.append(f"- compare {c.get('measure_col')} by {c.get('group_col')}: "
                     f"{tt.get('test')} stat={fmt_num(tt.get('statistic'))} p={fmt_p(tt.get('p'))}"
                     + (f" p_bh={fmt_p(c.get('p_bh'))}" if c.get("p_bh") is not None else ""))
    if stats.get("regression"):
        f = stats["regression"].get("fit", {})
        lines.append(f"- regression target {stats['regression']['target']}: "
                     f"R2={fmt_num(f.get('r_squared'))} RMSE={fmt_num(f.get('rmse'))}")
    if stats.get("correlation"):
        lines.append(f"- {len(stats['correlation'].get('pairs', []))} correlation pairs computed")
    if not any(stats.get(k) for k in ("compare", "regression", "correlation")):
        lines.append("- none (task did not request inferential statistics)")
    lines.append("")
    lines.append(f"Figures: {len(figs)}")
    lines.append("")
    contract_check = (run.result or {}).get("contract_checklist") or []
    if contract_check:
        lines.append("Contract fields:")
        for c in contract_check:
            lines.append(f"- [{'filled' if c.get('filled') else 'MISSING'}] {c.get('field')}")
        lines.append("")
    lines.append("QC:")
    for check in qc.get("checks", []):
        lines.append(f"- [{check['status']}] {check['name']}")
    lines.append("")
    lines.append("Anomalies:")
    for a in run.anomalies:
        lines.append(f"- {a}")
    if not run.anomalies:
        lines.append("- none")
    lines.append("")
    lines.append("Next steps for the agent:")
    lines.append("1. Read any NEEDS YOUR DECISION items above; if needed edit case_rules.json and re-run.")
    lines.append("2. Check task.md for requirements not yet covered (specific SQL, figure, contract fields) and add one gap script if needed.")
    lines.append("3. Run: python3 /skills/weekly-skill/finalize.py --case /input --out /app/output")
    lines.append("4. Read /app/output/evidence/final_validation.json; fix any missing required field; re-run finalize.")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(description="deterministic multistep data analysis pipeline")
    ap.add_argument("--case", required=True, help="input case directory (e.g. /input)")
    ap.add_argument("--work", required=True, help="working directory")
    ap.add_argument("--out", required=True, help="output directory")
    ap.add_argument("--rules", default=None, help="optional case_rules.json")
    ap.add_argument("--no-figures", action="store_true", help="skip figure generation")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args(argv)

    if not os.path.isdir(args.case):
        print("FATAL: case directory not found: " + args.case, file=sys.stderr)
        return 2
    ensure_dir(args.work)
    ensure_dir(args.out)

    rules = {}
    if args.rules and os.path.exists(args.rules):
        try:
            with open(args.rules, "r", encoding="utf-8") as f:
                rules = json.load(f)
        except Exception as e:
            print("WARNING: could not load rules file: " + str(e), file=sys.stderr)

    run = Run(args.case, args.work, args.out, rules, args.seed, args.no_figures)
    run.log(f"case={run.case_dir} work={run.work_dir} out={run.out_dir} seed={run.seed}")

    # 1. discover
    found = find_inputs(run.case_dir)
    run.log(f"discovered: {len(found['tables'])} tables, {len(found['dbs'])} dbs, "
            f"{len(found['jsons'])} json, {len(found['docs'])} docs, {len(found['others'])} other")
    case, task_text = read_case(run.case_dir)
    run.task_text = task_text
    if not task_text and not case:
        run.note_anomaly({"stage": "case", "error": "no case.json / task.md found"})
    mentions = task_mentions(task_text, case)
    dictionary = parse_dictionary(run, found["docs"])
    run.log("task mentions: " + json.dumps({k: v for k, v in mentions.items() if v}))

    # 2. import
    tables, tables_rep = [], []
    for p in found["tables"]:
        df, meta = load_table(p, run)
        if df is not None and not df.empty:
            tables.append((p, df, meta))
        elif df is not None:
            tables.append((p, df, meta))
            run.note_anomaly({"stage": "import", "file": p, "error": "table is empty (0 rows)"})
    for p in found["jsons"]:
        df, meta = load_json_data(p, run)
        if df is not None:
            tables.append((p, df, meta))
    # SQLite-only fallback: when no tabular file loaded, analyze the largest
    # table of the available SQLite database(s) as the primary table.
    if not tables and found["dbs"]:
        best_db = None
        for dbp in found["dbs"]:
            try:
                if not is_sqlite(dbp):
                    continue
                con = sqlite3.connect("file:" + dbp.replace("\\", "/") + "?mode=ro", uri=True)
                cur = con.cursor()
                tnames = [r[0] for r in cur.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
                for tn in tnames:
                    try:
                        q = 'SELECT COUNT(*) FROM "' + str(tn).replace('"', '""') + '"'
                        nrows = cur.execute(q).fetchone()[0]
                    except Exception:
                        continue
                    if best_db is None or nrows > best_db[0]:
                        best_db = (int(nrows), dbp, str(tn))
                con.close()
            except Exception as e:
                run.log(f"sqlite fallback probe failed for {dbp}: {e}")
        if best_db is not None:
            nrows, dbp, tn = best_db
            try:
                con = sqlite3.connect("file:" + dbp.replace("\\", "/") + "?mode=ro", uri=True)
                df = pd.read_sql_query('SELECT * FROM "' + tn.replace('"', '""') + '"', con)
                con.close()
                df = _map_df(df, lambda v: "" if (v is None or (isinstance(v, float) and math.isnan(v)))
                             else str(v))
                meta = {"path": dbp, "sha256": sha256_file(dbp), "bytes": os.path.getsize(dbp),
                        "loader": "sqlite:" + tn, "encoding": None, "delimiter": None,
                        "rows_raw": int(len(df)), "columns_raw": list(df.columns),
                        "sqlite_table": tn}
                tables.append((dbp, df, meta))
                run.log(f"sqlite-only fallback: table {tn} from {dbp} ({len(df)} rows)")
            except Exception as e:
                run.note_anomaly({"stage": "import", "file": dbp,
                                  "error": "sqlite table load failed: " + str(e)})
    run.set_stage("import", "ok", f"{len(tables)} data tables loaded")

    # 3. clean
    for p, df, meta in tables:
        cdf, rep = clean_table(df, meta, run, mentions, dictionary)
        stem = os.path.splitext(os.path.basename(p))[0]
        cleaned_path = os.path.join(run.out_dir, "data", f"{stem}_cleaned.csv")
        cdf.to_csv(cleaned_path, index=False, encoding="utf-8")
        rep["meta"] = meta
        rep["cleaned_path"] = cleaned_path
        rep["cleaned_sha256"] = sha256_file(cleaned_path)
        tables_rep.append(rep)
    run.set_stage("cleaning", "ok", f"{len(tables_rep)} tables cleaned and written")

    # 4. statistics on primary table
    stats = {"descriptive": {}, "compare": None, "comparisons": [],
             "correlation": None, "regression": None}
    design = {"group_col": None, "measure_cols": [], "mentioned_columns": [],
              "needs_decision": [], "primary_table": None}
    primary = None
    primary_name = rules.get("primary_table")
    if primary_name:
        for rep in tables_rep:
            if os.path.basename(rep["meta"]["path"]) == primary_name or primary_name in rep["meta"]["path"]:
                primary = rep
                break
    if primary is None and tables_rep:
        primary = max(tables_rep, key=lambda r: r["meta"].get("rows_raw", 0))
    if primary is not None:
        try:
            df = pd.read_csv(primary["cleaned_path"])
            design["primary_table"] = primary["meta"]["path"]
            all_cols = [c for c in df.columns if not str(c).startswith("_")]
            mentioned = extract_mentioned_columns(task_text, all_cols)
            design["mentioned_columns"] = mentioned

            group_col = rules.get("group_col")
            if group_col is None:
                group_col = guess_group_col(df, prefer=mentioned)
            measure_cols = pick_measure_cols(df, task_text, rules, limit=8,
                                             exclude={group_col} if group_col else None)
            design["group_col"] = group_col
            design["measure_cols"] = measure_cols

            if mentions.get("compare") and group_col is not None and not rules.get("group_col"):
                g_cands = [c for c in all_cols
                           if c != group_col and not _is_id_col(df, c)
                           and 2 <= df[c].nunique(dropna=True) <= 20]
                if len(g_cands) >= 1:
                    design["needs_decision"].append(
                        f"grouping column chosen as '{group_col}' "
                        f"(other candidates: {g_cands[:6]}) — confirm or set group_col in case_rules.json")
            if mentions.get("compare") and len(measure_cols) > 1 and not rules.get("measure_cols"):
                design["needs_decision"].append(
                    f"measure columns to compare: {measure_cols[:int(rules.get('max_compare', 4))]} — "
                    f"set measure_cols in case_rules.json to restrict")

            if measure_cols:
                stats["descriptive"] = descriptive(df, group_col, measure_cols)

            if mentions.get("compare") or rules.get("statistics"):
                if group_col and measure_cols:
                    max_cmp = int(rules.get("max_compare", 4))
                    cmps = []
                    for mc in measure_cols[:max_cmp]:
                        cmps.append(run_compare(df, group_col, mc, run))
                    pvals = []
                    for r in cmps:
                        t = r.get("test") or {}
                        pv = t.get("p")
                        pvals.append(pv if pv is not None else 1.0)
                    qvals = bh_adjust(pvals)
                    for r, pv, qv in zip(cmps, pvals, qvals):
                        r["p_raw"] = pv
                        r["p_bh"] = qv
                    stats["comparisons"] = cmps
                    stats["compare"] = cmps[0]
                    stats["multiplicity"] = {"method": "benjamini_hochberg",
                                             "m": len(cmps),
                                             "note": "p_bh = BH-adjusted q across the compared measures"}
                else:
                    run.note_anomaly({"stage": "statistics",
                                      "error": "comparison requested but no group/measure column identified; "
                                               "set group_col/measure_cols in case_rules.json"})
            if mentions.get("correlation"):
                stats["correlation"] = run_correlation(df, run)
            if mentions.get("regression") or rules.get("regression"):
                target = infer_regression_target(df, run, task_text, case)
                if target:
                    stats["regression"] = run_regression(df, run, target)
                    if stats["regression"] is not None:
                        run.log(f"regression target inferred: {target}")
                else:
                    run.note_anomaly({"stage": "regression",
                                      "error": "regression requested but no target column identified; "
                                               "set regression.target in case_rules.json"})
            stats["design"] = design
            run.set_stage("statistics", "ok", "primary table: " + primary["meta"]["path"])
        except Exception as e:
            run.note_anomaly({"stage": "statistics", "error": str(e)})
            run.set_stage("statistics", "failed", str(e))
    else:
        run.note_anomaly({"stage": "statistics", "error": "no data table to analyze"})
        run.set_stage("statistics", "skipped")
        stats["design"] = design

    # 5. figures
    figs = []
    if primary is not None:
        try:
            df = pd.read_csv(primary["cleaned_path"])
            design = stats.get("design") or {}
            group_col = design.get("group_col") or rules.get("group_col") or guess_group_col(df)
            measure_cols = design.get("measure_cols") or pick_measure_cols(
                df, task_text, rules, exclude={group_col} if group_col else None)
            measure_col = measure_cols[0] if measure_cols else None
            figs = make_figures(df, stats, run, mentions, group_col, measure_col)
            run.set_stage("figures", "ok", f"{len(figs)} figures written")
        except Exception as e:
            run.note_anomaly({"stage": "figures", "error": str(e)})
            run.set_stage("figures", "failed", str(e))

    # 6. sqlite
    db_results = []
    for p in found["dbs"]:
        db_results.append(query_sqlite(p, run, mentions, task_text))
    if found["dbs"]:
        run.set_stage("sqlite", "ok", f"{len(db_results)} databases inspected")

    # 7. report + result + qc
    status = "complete"
    if any(s.get("status") == "failed" for s in run.stage_status.values()):
        status = "partial"
    if run.anomalies:
        status = "partial" if status == "complete" else status
    contract_fields = collect_contract_fields(case)
    run.result = assemble_result(case, task_text, tables_rep, stats, figs, db_results, {}, run, status)
    unresolved = [c["field"] for c in (run.result.get("contract_checklist") or [])
                  if c.get("required") and not c.get("filled")]
    if unresolved:
        status = "partial"
        run.note_anomaly({"stage": "contract",
                          "error": "contract fields not auto-filled; must be completed before finalizing: "
                                   + str(unresolved)})
        run.result["status"] = status
        run.result["anomalies"] = run.anomalies
        run.result["summary"]["limitations"] = [str(a) for a in run.anomalies] or []
    qc = run_qc(run, tables_rep, stats, figs, result=run.result, contract_fields=contract_fields)
    run.result["evidence"]["qc"] = qc
    report = build_report(case, task_text, tables_rep, stats, figs, db_results, qc, run)
    with open(os.path.join(run.out_dir, "report.md"), "w", encoding="utf-8") as f:
        f.write(report)
    with open(os.path.join(run.out_dir, "run_summary.md"), "w", encoding="utf-8") as f:
        f.write(write_run_summary(run, tables_rep, stats, figs, db_results, qc, status))
    write_json(os.path.join(run.out_dir, "statistics.json"), stats)
    write_json(os.path.join(run.out_dir, "evidence", "input_snapshot.json"),
               {"found": {k: v for k, v in found.items()},
                "dictionary": dictionary, "mentions": {k: v for k, v in mentions.items() if v}})
    write_json(os.path.join(run.out_dir, "evidence", "cleaning_rules.json"), rules)
    write_json(os.path.join(run.out_dir, "evidence", "environment.json"), run.env)
    write_json(os.path.join(run.out_dir, "evidence", "task_analysis.json"),
               {"language": task_language(task_text, case), "mentions": mentions,
                "design": stats.get("design", {}), "contract_fields": contract_fields,
                "task_text_file": case.get("_task_file")})
    with open(os.path.join(run.out_dir, "evidence", "change_log.jsonl"), "w", encoding="utf-8") as f:
        for e in run.change_log:
            f.write(json.dumps(e, ensure_ascii=False, default=str) + "\n")
    # cell-level provenance table
    with open(os.path.join(run.out_dir, "evidence", "cleaning_changes.csv"), "w",
              newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["table", "row_id", "column", "original", "cleaned", "rule_id", "reason"])
        for rep in tables_rep:
            base = os.path.basename(str(rep.get("file", "")))
            for ch in rep.get("cell_changes", []):
                w.writerow([base, ch.get("row_id"), ch.get("column"), ch.get("original"),
                            ch.get("cleaned"), ch.get("rule_id"), ch.get("reason")])
    # field mapping / role table
    with open(os.path.join(run.out_dir, "evidence", "field_mapping.csv"), "w",
              newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["table", "column", "role", "dtype", "unit", "dictionary_description",
                    "outlier_flag_column"])
        for rep in tables_rep:
            base = os.path.basename(str(rep.get("file", "")))
            meta = rep.get("meta", {})
            for col in meta.get("columns_raw") or []:
                if col == "_row_id" or str(col).startswith("_flag_outlier_"):
                    continue
                if col == design.get("group_col"):
                    role = "group"
                elif col in (design.get("measure_cols") or []):
                    role = "measure"
                elif _is_id_col_from_meta(col, rep):
                    role = "id"
                else:
                    role = "other"
                info = (dictionary.get("columns") or {}).get(col, {})
                flag = ("_flag_outlier_" + col) if col in (rep.get("outliers") or {}) else ""
                w.writerow([base, col, role, (rep.get("coercion") or {}).get(col, ""),
                            info.get("unit", ""), (info.get("description") or "")[:200], flag])
    with open(os.path.join(run.out_dir, "evidence", "run_log.txt"), "w", encoding="utf-8") as f:
        f.write(json.dumps({"stage_status": run.stage_status, "anomalies": run.anomalies,
                            "status": status}, ensure_ascii=False, indent=2, default=str) + "\n")
    write_json(os.path.join(run.out_dir, "evidence", "qc_report.json"), qc)
    write_json(os.path.join(run.out_dir, "result.json"), run.result)

    run.log(f"DONE status={status} | tables={len(tables_rep)} figures={len(figs)} "
            f"dbs={len(db_results)} anomalies={len(run.anomalies)} "
            f"qc_all_pass={qc['all_pass']} contract_unresolved={len(unresolved)}")
    print(json.dumps({"status": status, "case_id": run.result.get("case_id"),
                      "tables": len(tables_rep), "figures": len(figs),
                      "dbs": len(db_results), "anomalies": len(run.anomalies),
                      "qc_all_pass": qc["all_pass"], "contract_unresolved": unresolved},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
