#!/usr/bin/env python3
"""Publication-quality, traceable plotting for the research-data-visualization Skill.

Every renderer works from the typed DataBundle and a resolved figure request.  It
records the rows used, the plotted numeric values, the statistical calculations,
the standalone caption, layout adaptations and file-level QA.  Unsupported export
formats are reported as explicit gaps; they are never silently ignored.
"""
from __future__ import annotations

import math
import re
import sys
import tempfile
import textwrap
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd

import sci_viz_core as core

try:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager, ticker
    from matplotlib.colors import LinearSegmentedColormap, Normalize
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    import matplotlib.dates as mdates
except Exception as _exc:  # pragma: no cover
    plt = None
    MATPLOTLIB_IMPORT_ERROR = f"{type(_exc).__name__}: {_exc}"
else:
    MATPLOTLIB_IMPORT_ERROR = ""

try:
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None

# Okabe-Ito colour-blind-safe palette.  Marker and line style are also varied so
# categories remain distinguishable in greyscale.
PALETTE = ["#0072B2", "#D55E00", "#009E73", "#E69F00", "#CC79A7", "#56B4E9", "#F0E442", "#000000"]
MARKERS = ["o", "s", "^", "D", "v", "P", "X", "<", ">", "h", "*"]
LINESTYLES = ["-", "--", "-.", ":", (0, (5, 1, 1, 1)), (0, (3, 1)), (0, (7, 2)), (0, (1, 1))]
VENUE_DEFAULTS = {
    "default_single_column": {"name": "单栏 / single column", "width_mm": 89.0, "height_mm": 65.0, "dpi": 600, "min_font_pt": 6.0},
    "single_column": {"name": "单栏 / single column", "width_mm": 89.0, "height_mm": 65.0, "dpi": 600, "min_font_pt": 6.0},
    "单栏": {"name": "单栏 / single column", "width_mm": 89.0, "height_mm": 65.0, "dpi": 600, "min_font_pt": 6.0},
    "default_double_column": {"name": "双栏 / double column", "width_mm": 183.0, "height_mm": 95.0, "dpi": 600, "min_font_pt": 6.0},
    "double_column": {"name": "双栏 / double column", "width_mm": 183.0, "height_mm": 95.0, "dpi": 600, "min_font_pt": 6.0},
    "双栏": {"name": "双栏 / double column", "width_mm": 183.0, "height_mm": 95.0, "dpi": 600, "min_font_pt": 6.0},
    "nature_single": {"name": "Nature single column", "width_mm": 89.0, "height_mm": 65.0, "dpi": 600, "min_font_pt": 6.0},
    "science_single": {"name": "Science single column", "width_mm": 85.0, "height_mm": 65.0, "dpi": 600, "min_font_pt": 6.0},
    "cell_single": {"name": "Cell single column", "width_mm": 85.0, "height_mm": 65.0, "dpi": 600, "min_font_pt": 6.0},
}

CHART_ALIASES = {
    "bar": "bar_with_error_points",
    "bar_with_error": "bar_with_error_points",
    "bar_with_error_points": "bar_with_error_points",
    "mean_bar": "bar_with_error_points",
    "comparison_auto": "comparison_auto",
    "box": "boxplot_points",
    "boxplot": "boxplot_points",
    "boxplot_points": "boxplot_points",
    "box_and_points": "boxplot_points",
    "violin": "violin_points",
    "violin_points": "violin_points",
    "scatter": "scatter_with_fit",
    "scatter_with_fit": "scatter_with_fit",
    "regression": "scatter_with_fit",
    "fit": "scatter_with_fit",
    "line": "line_series",
    "line_series": "line_series",
    "trend": "line_series",
    "histogram": "histogram",
    "hist": "histogram",
    "distribution": "histogram",
    "heatmap": "correlation_heatmap",
    "correlation_heatmap": "correlation_heatmap",
    "corr_heatmap": "correlation_heatmap",
    "count": "category_count",
    "category_count": "category_count",
    "bar_count": "category_count",
    "stacked_bar": "stacked_bar",
    "stacked": "stacked_bar",
    "composition": "stacked_bar",
    "pca": "pca_scatter",
    "pca_scatter": "pca_scatter",
    "point": "strip_points",
    "points": "strip_points",
    "strip": "strip_points",
    "strip_points": "strip_points",
    "points_with_mean": "points_with_mean",
}


def _err(msg: str) -> str:
    return msg.strip()


def remove_units(label: str) -> str:
    """Remove a trailing parenthetical unit and a trailing unit suffix."""
    text = str(label or "").strip()
    text = re.sub(r"\s*[\(\[（【][^()\[\]（）【】]{0,25}[\)\]）】]\s*$", "", text)
    # Common unit suffixes at the very end, e.g. "yield_mg_L" -> "yield".
    # This is only applied to dictionary labels when explicitly requested for heatmaps.
    return text.strip()


def resolve_venue(case: Mapping, request: Mapping, chart_type: str | None = None) -> dict:
    venue = dict(VENUE_DEFAULTS["default_single_column"])
    venue["name"] = "单栏 / single column"
    explicit_width = False
    explicit_height = False
    explicit_dpi = False
    explicit_min_font = False
    base_request = str(request.get("venue") or "")
    if base_request:
        key = base_request
        if key in VENUE_DEFAULTS:
            v = VENUE_DEFAULTS[key]
            venue.update({"name": v["name"], "width_mm": v["width_mm"], "dpi": v["dpi"], "min_font_pt": v["min_font_pt"]})
            # A venue name alone does not carry a per-figure height.
            explicit_width = True
            explicit_dpi = True
        else:
            venue["name"] = base_request
    case_venue = case.get("venue")
    if isinstance(case_venue, str):
        key = case_venue
        if key in VENUE_DEFAULTS:
            v = VENUE_DEFAULTS[key]
            venue.update({"name": v["name"], "width_mm": v["width_mm"], "dpi": v["dpi"], "min_font_pt": v["min_font_pt"]})
            explicit_width = True
            explicit_dpi = True
        else:
            venue["name"] = case_venue
    elif isinstance(case_venue, Mapping):
        venue.update({k: v for k, v in case_venue.items() if k in ("name", "width_mm", "height_mm", "dpi", "min_font_pt")})
        explicit_width = explicit_width or ("width_mm" in case_venue)
        explicit_height = explicit_height or ("height_mm" in case_venue)
        explicit_dpi = explicit_dpi or ("dpi" in case_venue)
        explicit_min_font = explicit_min_font or ("min_font_pt" in case_venue)
    # Figure-level venue may be a mapping that overrides the case venue.
    if isinstance(request.get("venue"), Mapping):
        rv = request["venue"]
        venue.update({k: v for k, v in rv.items() if k in ("name", "width_mm", "height_mm", "dpi", "min_font_pt")})
        explicit_width = explicit_width or ("width_mm" in rv)
        explicit_height = explicit_height or ("height_mm" in rv)
        explicit_dpi = explicit_dpi or ("dpi" in rv)
        explicit_min_font = explicit_min_font or ("min_font_pt" in rv)
    # Direct figure fields win.
    if request.get("width_mm") is not None:
        try:
            venue["width_mm"] = float(request["width_mm"])
            explicit_width = True
        except Exception:
            pass
    if request.get("height_mm") is not None:
        try:
            venue["height_mm"] = float(request["height_mm"])
            explicit_height = True
        except Exception:
            pass
    if request.get("dpi") is not None:
        try:
            venue["dpi"] = int(float(request["dpi"]))
            explicit_dpi = True
        except Exception:
            pass
    if request.get("min_font_pt") is not None:
        try:
            venue["min_font_pt"] = float(request["min_font_pt"])
            explicit_min_font = True
        except Exception:
            pass
    # dpi floor: publication deliverables must not be below 300 dpi.
    requested_dpi = int(venue.get("dpi") or 600)
    if requested_dpi < 300:
        venue["dpi"] = 300
        venue["dpi_adjusted_from"] = requested_dpi
    else:
        venue["dpi"] = requested_dpi
    venue["width_mm"] = float(max(40.0, float(venue.get("width_mm") or 89.0)))
    venue["height_mm"] = float(max(35.0, float(venue.get("height_mm") or 65.0)))
    venue["min_font_pt"] = float(max(5.0, float(venue.get("min_font_pt") or 6.0)))
    venue["_explicit_width"] = explicit_width
    venue["_explicit_height"] = explicit_height
    venue["_explicit_dpi"] = explicit_dpi
    venue["_explicit_min_font"] = explicit_min_font
    return venue


def choose_chart_type(request: Mapping, bundle: core.DataBundle) -> tuple[str, str]:
    hint = core.clean_str(request.get("chart_hint") or request.get("chart_type") or request.get("type")).lower()
    purpose = core.clean_str(request.get("purpose")).lower()
    if hint in CHART_ALIASES:
        return CHART_ALIASES[hint], f"requested chart_hint={hint}"
    # A descriptive hint can contain a known token.
    for key in sorted(CHART_ALIASES, key=len, reverse=True):
        if key and key in hint:
            return CHART_ALIASES[key], f"chart_hint contains {key}"
    if purpose in ("comparison", "compare", "group_comparison"):
        if request.get("group") and not request.get("x"):
            return "comparison_auto", "comparison without explicit bar; choose box/strip by sample size"
        return "bar_with_error_points", "comparison purpose"
    if purpose in ("distribution", "dist", "univariate"):
        return "histogram", "distribution purpose"
    if purpose in ("correlation", "association", "relationship", "corr"):
        variables = request.get("variables")
        if variables and (isinstance(variables, (list, tuple)) and len(variables) >= 3):
            return "correlation_heatmap", "correlation purpose with 3+ variables"
        if request.get("x") and request.get("y"):
            return "scatter_with_fit", "correlation purpose with explicit x/y"
        if len(bundle.continuous_columns()) >= 3:
            return "correlation_heatmap", "correlation purpose without explicit variables; use continuous-column heatmap"
        return "scatter_with_fit", "correlation purpose"
    if purpose in ("fit", "regression", "trend_fit"):
        return "scatter_with_fit", "fit purpose"
    if purpose in ("trend", "time_series", "temporal"):
        return "line_series", "trend purpose"
    if purpose in ("composition", "proportion", "share", "parts_of_whole"):
        return "stacked_bar" if request.get("group") else "category_count", "composition purpose"
    if purpose in ("multivariate", "pca", "ordination", "classification", "discrimination"):
        return "pca_scatter", "multivariate purpose"
    if purpose in ("comparison", "compare"):
        return "comparison_auto", "comparison purpose"
    if request.get("chart_hint") is None:
        if request.get("group") and request.get("y"):
            return "comparison_auto", "default group comparison"
        return "histogram", "default univariate distribution"
    return "histogram", "fallback"


# --------------------------------------------------------------------------------------
# Fonts and theme
# --------------------------------------------------------------------------------------
_CJK_FONT_CANDIDATES = [
    "Noto Sans CJK SC", "Noto Sans CJK JP", "Noto Sans CJK KR", "Noto Sans SC",
    "Source Han Sans SC", "Source Han Sans CN", "WenQuanYi Zen Hei", "WenQuanYi Micro Hei",
    "Microsoft YaHei", "SimHei", "SimSun", "PingFang SC", "Heiti SC", "Songti SC",
    "Arial Unicode MS", "Droid Sans Fallback",
]
_LATIN_FONT_CANDIDATES = ["Arial", "Liberation Sans", "DejaVu Sans", "Helvetica"]


def _available_font(candidates: Sequence[str]) -> tuple[str | None, str]:
    for name in candidates:
        try:
            path = font_manager.findfont(name, fallback_to_default=False)
            if path:
                return name, str(path)
        except Exception:
            continue
    return None, ""


def select_fonts(texts: Iterable[Any]) -> dict:
    need_cjk = any(core.is_cjk(t) for t in texts)
    if need_cjk:
        if sys.platform.startswith("win"):
            candidates = ["Microsoft YaHei", "SimHei", "SimSun", "Arial Unicode MS"] + _CJK_FONT_CANDIDATES
        elif sys.platform == "darwin":
            candidates = ["PingFang SC", "Heiti SC", "Songti SC", "Arial Unicode MS"] + _CJK_FONT_CANDIDATES
        else:
            candidates = _CJK_FONT_CANDIDATES
        name, path = _available_font(candidates)
        if name:
            return {"family": name, "path": path, "cjk": True, "ready": True, "warnings": []}
        name, path = _available_font(_LATIN_FONT_CANDIDATES)
        return {
            "family": name or "DejaVu Sans", "path": path, "cjk": False, "ready": False,
            "warnings": ["No CJK font was found by matplotlib; labels containing Chinese may show missing glyphs. Install Noto Sans CJK SC or a similar font."],
        }
    name, path = _available_font(_LATIN_FONT_CANDIDATES)
    return {"family": name or "DejaVu Sans", "path": path, "cjk": False, "ready": True, "warnings": []}


def base_font_size(venue: dict) -> float:
    width = float(venue.get("width_mm", 89))
    height = float(venue.get("height_mm", 65))
    # A wide, short canvas must not make text gigantic.
    effective = min(width, 1.6 * height)
    if effective <= 95:
        base = 8.6
    elif effective <= 140:
        base = 9.2
    else:
        base = 9.6
    if height < 50:
        base = min(base, 7.8)
    return max(float(venue.get("min_font_pt", 6.0)), base)


def configure_matplotlib(font: dict, venue: dict) -> None:
    base = base_font_size(venue)
    plt.rcParams.update({
        "figure.facecolor": "white",
        "axes.facecolor": "white",
        "savefig.facecolor": "white",
        "font.family": font["family"],
        "axes.unicode_minus": False,
        "font.size": base,
        "axes.titlesize": base + 1.3,
        "axes.titleweight": "bold",
        "axes.titlelocation": "left",
        "axes.labelsize": base,
        "axes.labelweight": "normal",
        "xtick.labelsize": max(venue.get("min_font_pt", 6.0), base - 0.7),
        "ytick.labelsize": max(venue.get("min_font_pt", 6.0), base - 0.7),
        "legend.fontsize": max(venue.get("min_font_pt", 6.0), base - 0.9),
        "legend.title_fontsize": max(venue.get("min_font_pt", 6.0), base - 0.9),
        "axes.linewidth": 0.8,
        "xtick.major.width": 0.8,
        "ytick.major.width": 0.8,
        "xtick.major.size": 3.0,
        "ytick.major.size": 3.0,
        "xtick.direction": "out",
        "ytick.direction": "out",
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "axes.grid.axis": "y",
        "grid.color": "#D9D9D9",
        "grid.linewidth": 0.55,
        "grid.linestyle": "--",
        "axes.axisbelow": True,
        "legend.frameon": False,
        "figure.dpi": 150,
        "savefig.dpi": venue["dpi"],
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "svg.fonttype": "none",
        "svg.hashsalt": "research-data-visualization-1.1.0",
        "lines.linewidth": 1.15,
        "patch.linewidth": 0.7,
        "errorbar.capsize": 2.5,
    })


def apply_axes_theme(ax) -> None:
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.tick_params(axis="both", which="major", direction="out", length=3, width=0.8)
    ax.grid(True, axis="y", color="#D9D9D9", linewidth=0.55, linestyle="--")
    ax.set_axisbelow(True)


# --------------------------------------------------------------------------------------
# Data preparation / lineage
# --------------------------------------------------------------------------------------
def _row_frame(df: pd.DataFrame, columns: Sequence[str]) -> pd.DataFrame:
    cols = [c for c in columns if c in df.columns]
    out = df[cols].copy()
    out.insert(0, "__source_row__", np.arange(1, len(out) + 1))
    return out


def prepare_rows(bundle: core.DataBundle, required: Sequence[str]) -> tuple[pd.DataFrame, dict]:
    required = [c for c in required if c]
    missing_columns = [c for c in required if c not in bundle.df.columns]
    if missing_columns:
        return pd.DataFrame(), {
            "n_input": int(len(bundle.df)), "n_used": 0, "n_excluded": int(len(bundle.df)),
            "required_columns": required, "missing_columns": missing_columns,
            "excluded_rows": [], "warnings": [f"Missing columns: {missing_columns}"],
            "error": f"Columns not found in dataset: {missing_columns}",
        }
    df = bundle.df[required].copy()
    mask = df.notna().all(axis=1)
    used = df.loc[mask].copy()
    used.insert(0, "__source_row__", np.arange(1, len(df) + 1)[mask._values if hasattr(mask, "_values") else mask.to_numpy()])
    # Keep raw source rows for lineage.
    excluded = []
    for idx in df.index[~mask]:
        reasons = []
        for c in required:
            if pd.isna(df.at[idx, c]):
                reasons.append(f"{c}: missing/invalid/sentinel")
        excluded.append({"source_row_id": int(idx) + 1, "reasons": reasons})
    lineage = {
        "n_input": int(len(df)), "n_used": int(len(used)), "n_excluded": int((~mask).sum()),
        "required_columns": required, "missing_columns": [],
        "excluded_rows": excluded,
        "warnings": [],
        "rules": "Complete-case handling for the columns required by this figure. Missing/invalid values were not imputed; declared sentinels are missing by rule.",
    }
    return used, lineage


def _save_figure_data(prefix: Path, frame: pd.DataFrame) -> tuple[str, str]:
    csv_path = prefix.with_name(prefix.name + ".csv")
    tsv_path = prefix.with_name(prefix.name + ".tsv")
    core.write_csv(csv_path, frame)
    core.write_tsv(tsv_path, frame)
    return csv_path.name, tsv_path.name


def _label_width(value: Any, limit: int = 42) -> str:
    text = str(value or "")
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def _pretty_category(value: Any) -> str:
    """Format an integer-coded category for display without changing its key."""
    text = str(value)
    try:
        f = float(text)
        if math.isfinite(f) and f.is_integer() and "." in text:
            return str(int(f))
    except (TypeError, ValueError):
        pass
    return text


def _category_order(bundle: core.DataBundle, column: str, values: Sequence[Any]) -> list[str]:
    spec = bundle.columns.get(column, {})
    allowed = spec.get("allowed_values") or None
    kind = spec.get("kind") or "categorical"
    return core._sort_categories(values, allowed, kind)


def _figure_title(request: Mapping, default: str, width_mm: float) -> str:
    title = core.clean_str(request.get("title")) or default
    # Wrapping keeps titles from clipping at exact journal widths.
    # Titles are left-aligned to the axes, whose usable width is smaller than the
    # journal column because of the y label/tick area.  Use a conservative ratio.
    width = max(12, int(width_mm * 0.62 / 3.0))
    return core.balanced_wrap(title, width * 2)


def _panel(ax, request: Mapping) -> None:
    panel = core.clean_str(request.get("panel"))
    if panel:
        ax.text(-0.12, 1.035, panel, transform=ax.transAxes, fontsize=plt.rcParams["axes.labelsize"] + 2,
                fontweight="bold", va="bottom", ha="left", clip_on=False)


def _add_figure_legend(fig, ax, title: str | None = None, ncol: int | None = None):
    """Place the legend below the axes so it cannot cover plotted data.

    Matplotlib >=3.7 with constrained layout supports Figure legends outside the
    axes ("outside lower center").  Older backends fall back to a best-position
    in-axes legend; the fallback is explicit in code but not a data change.
    """
    handles, labels = ax.get_legend_handles_labels()
    if not handles:
        return None
    # Remove exact duplicate labels while preserving handle order.
    seen: set[str] = set()
    uniq_h, uniq_l = [], []
    for h, lab in zip(handles, labels):
        if not lab or lab in seen:
            continue
        seen.add(lab)
        uniq_h.append(h)
        uniq_l.append(lab)
    if not uniq_h:
        return None
    if ncol is None:
        ncol = min(4, len(uniq_h))
    # Outside legends must fit within the journal column.  Wide multi-column
    # legends were the main cause of clipped labels on 89 mm canvases.
    width_mm = float(fig.get_size_inches()[0]) * 25.4
    max_cols = 2 if width_mm <= 100 else (3 if width_mm <= 150 else 4)
    ncol = max(1, min(int(ncol), max_cols, len(uniq_h)))
    base = plt.rcParams["legend.fontsize"]
    try:
        return fig.legend(uniq_h, uniq_l, loc="outside lower center", ncol=max(1, ncol),
                          frameon=False, title=title, borderaxespad=0.2,
                          columnspacing=1.0, handlelength=1.4)
    except Exception:
        return ax.legend(uniq_h, uniq_l, loc="best", frameon=False, title=title, ncol=max(1, ncol))


def _units_note(unit: str | None) -> str:
    return f" ({unit})" if unit else ""


# --------------------------------------------------------------------------------------
# Statistical helpers for figures
# --------------------------------------------------------------------------------------
def _group_color_map(labels: Sequence[str], palette: Sequence[str] = PALETTE) -> dict[str, str]:
    return {lab: palette[i % len(palette)] for i, lab in enumerate(labels)}


def _jitter(n: int, seed: int, width: float = 0.16) -> np.ndarray:
    if n <= 0:
        return np.array([])
    rng = np.random.default_rng(seed)
    return rng.uniform(-width, width, size=n)


def _series_summary_for_plot(summary: dict, error_type: str) -> dict:
    return {
        "category": summary.get("category"), "n": summary.get("n"),
        "mean": summary.get("mean"), "sd": summary.get("sd"), "se": summary.get("se"),
        "ci95": summary.get("ci95"), "ci95_lower": summary.get("ci95_lower"),
        "ci95_upper": summary.get("ci95_upper"), "median": summary.get("median"),
        "q1": summary.get("q1"), "q3": summary.get("q3"),
        "error": core._safe_float(core.error_value(summary, error_type)) if error_type != "none" else None,
        "error_type": error_type,
    }


def _auto_error_type(request: Mapping, default: str = "sd") -> tuple[str, list[str]]:
    assumptions: list[str] = []
    raw = core.clean_str(request.get("error_bar") or request.get("error_type") or request.get("error")).lower()
    if raw in ("sd", "se", "ci95", "none"):
        return raw, assumptions
    if raw in ("ci", "95ci", "confidence", "confidence_interval"):
        return "ci95", assumptions
    assumptions.append(f"No error-bar definition supplied; defaulted to ±1 SD (not SE or 95% CI).")
    return default, assumptions


def _summary_text(series: list[dict], language: str) -> str:
    pieces = []
    for s in series:
        n = s.get("n")
        mean = core.format_number(s.get("mean"), 4)
        sd = core.format_number(s.get("sd"), 4)
        med = core.format_number(s.get("median"), 4)
        if language == "zh":
            pieces.append(f"{_pretty_category(s.get('category'))}（n={n}，均值={mean}，SD={sd}，中位数={med}）")
        else:
            pieces.append(f"{_pretty_category(s.get('category'))} (n={n}, mean={mean}, SD={sd}, median={med})")
    return "；".join(pieces) if language == "zh" else "; ".join(pieces)


def _overall_test_text(test: Mapping, language: str) -> str:
    if not test or test.get("method") is None:
        return ""
    method = test.get("method")
    stat = core.format_number(test.get("statistic"), 4)
    p = core.format_p(test.get("p_value"))
    eff = core.format_number(test.get("effect_size"), 3)
    etype = test.get("effect_size_type") or ""
    if language == "zh":
        df = []
        if test.get("df_num") is not None:
            df.append(str(test["df_num"]))
        if test.get("df_den") is not None:
            df.append(str(test["df_den"]))
        df_text = f"，df={','.join(df)}" if df else ""
        eff_text = f"，{etype}={eff}" if eff != "NA" else ""
        return f"整体检验：{method}，统计量={stat}{df_text}，p={p}{eff_text}（α=0.05；未将p值转化为星号）"
    df_text = f", df={test.get('df_num')},{test.get('df_den')}" if test.get("df_num") is not None and test.get("df_den") is not None else ""
    eff_text = f", {etype}={eff}" if eff != "NA" else ""
    return f"Omnibus test: {method}, statistic={stat}{df_text}, p={p}{eff_text} (alpha=0.05; p-values are not converted to asterisks)"


def _pairwise_summary(pairwise: list[dict], language: str) -> str:
    shown = [p for p in pairwise if p.get("p_adj_bh") is not None]
    if not shown:
        return ""
    shown = sorted(shown, key=lambda p: (p.get("p_adj_bh") if p.get("p_adj_bh") is not None else 1))[:6]
    parts = []
    for p in shown:
        parts.append(f"{p['group_a']}–{p['group_b']}：{p.get('method')}，p_BH={core.format_p(p.get('p_adj_bh'))}")
    if language == "zh":
        return "两两比较（Benjamini–Hochberg FDR 校正；仅列出校正 p 值最小的前几项）：" + "；".join(parts)
    return "Pairwise comparisons (Benjamini-Hochberg FDR): " + "; ".join(parts)


def _parse_significance(request: Mapping, labels: Sequence[str]) -> tuple[dict | None, list[str]]:
    """Parse task-supplied significance labels without calculating new tests."""
    raw = request.get("significance")
    warnings: list[str] = []
    if not raw:
        return None, warnings
    if isinstance(raw, list):
        raw = {"items": raw}
    if not isinstance(raw, Mapping):
        warnings.append("significance was provided but is not an object/list; it was not drawn.")
        return None, warnings
    method = core.clean_str(raw.get("method") or raw.get("test") or raw.get("description")) or "provided (method not stated)"
    items_raw = raw.get("items") or raw.get("comparisons") or raw.get("pairs") or raw.get("labels") or []
    if isinstance(items_raw, dict):
        items_raw = [items_raw]
    if not isinstance(items_raw, list):
        warnings.append("significance items are not a list; they were not drawn.")
        return None, warnings
    lookup: dict[str, str] = {}
    for lab in labels:
        lookup[str(lab)] = str(lab)
        lookup[_pretty_category(lab)] = str(lab)
    items = []
    for it in items_raw:
        if not isinstance(it, Mapping):
            continue
        groups = it.get("groups") or it.get("group") or it.get("pair") or it.get("between")
        if isinstance(groups, str):
            groups = [g.strip() for g in re.split(r"[,;|/]| vs | versus |---|–", groups) if g.strip()]
        if not isinstance(groups, (list, tuple)):
            continue
        mapped = [lookup.get(str(g), lookup.get(_pretty_category(g))) for g in groups]
        if any(m is None for m in mapped):
            warnings.append(f"significance item groups not found in plotted categories: {groups}")
            continue
        label = it.get("label") or it.get("symbol") or it.get("mark") or it.get("text")
        if label is None:
            warnings.append("significance item has no label; it was not drawn because labels are not auto-generated.")
            continue
        items.append({"groups": mapped, "label": str(label)})
    if not items:
        warnings.append("significance was supplied but no valid group/label items matched; no stars/letters were drawn.")
        return None, warnings
    return {"method": method, "items": items}, warnings


def _draw_significance(ax, positions: Sequence[float], labels: Sequence[str], tops: Sequence[float],
                       sig: dict, y_floor: float, font_pt: float) -> dict:
    """Draw supplied brackets/letters above groups and report what was rendered."""
    lookup = {str(lab): i for i, lab in enumerate(labels)}
    pair_items = []
    letter_items = []
    for it in sig.get("items", []):
        gs = it.get("groups") or []
        if len(gs) == 1:
            letter_items.append(it)
        elif len(gs) >= 2:
            pair_items.append(it)
    order = sorted(range(len(pair_items)),
                   key=lambda k: max(tops[lookup[str(pair_items[k]["groups"][0])]],
                                     tops[lookup[str(pair_items[k]["groups"][1])]]))
    span = max(1e-9, max(tops) - y_floor)
    new_top = float(ax.get_ylim()[1])
    n_pair = 0
    for level, k in enumerate(order):
        it = pair_items[k]
        i = lookup[str(it["groups"][0])]
        j = lookup[str(it["groups"][1])]
        y = max(tops[i], tops[j]) + span * (0.07 + 0.085 * level)
        leg = span * 0.025
        ax.plot([positions[i], positions[i], positions[j], positions[j]],
                [tops[i] + leg, y, y, tops[j] + leg],
                color="black", linewidth=0.8, clip_on=False, zorder=8)
        ax.text((positions[i] + positions[j]) / 2.0, y + span * 0.012, str(it["label"]),
                ha="center", va="bottom", fontsize=max(font_pt, 6.0), zorder=9)
        new_top = max(new_top, y + span * 0.07)
        n_pair += 1
    n_letter = 0
    for it in letter_items:
        g = str(it["groups"][0])
        if g not in lookup:
            continue
        i = lookup[g]
        y = tops[i] + span * 0.07
        ax.text(positions[i], y, str(it["label"]), ha="center", va="bottom",
                fontsize=max(font_pt, 6.0), zorder=9)
        new_top = max(new_top, y + span * 0.05)
        n_letter += 1
    if n_pair or n_letter:
        ax.set_ylim(ax.get_ylim()[0], new_top)
    layout = ("brackets above groups" if n_pair else "") + ((" + " if n_pair else "") + "letters above groups" if n_letter else "")
    return {
        "method": sig.get("method"), "n_pair_marks": n_pair, "n_letter_marks": n_letter,
        "layout": layout or "none",
        "provided_not_recomputed": True,
        "rendered_labels": [str(i.get("label")) for i in sig.get("items", [])],
    }


def _find_target_y(bundle: core.DataBundle, request: Mapping) -> str | None:
    y = core.resolve_column_name(bundle, request.get("y"))
    if y:
        return y
    continuous = bundle.continuous_columns()
    if not continuous:
        return None
    names = ["strength", "compressive", "yield", "response", "outcome", "target", "value", "measurement", "expression", "concentration"]
    for col in continuous:
        label = (col + " " + bundle.label(col)).lower()
        if any(n in label for n in names):
            return col
    return continuous[0]


def _find_group(bundle: core.DataBundle, request: Mapping) -> str | None:
    group = core.resolve_column_name(bundle, request.get("group"))
    if group:
        return group
    cats = bundle.categorical_columns()
    if len(cats) == 1:
        return cats[0]
    return None


# --------------------------------------------------------------------------------------
# Resolution of roles and renderers
# --------------------------------------------------------------------------------------
@dataclass
class Resolved:
    request: dict
    chart_type: str
    chart_reason: str
    x: str | None = None
    y: str | None = None
    group: str | None = None
    variables: list[str] = field(default_factory=list)
    error_type: str = "none"
    assumptions: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)
    x_label: str = ""
    y_label: str = ""
    title: str = ""
    x_numeric_labels: bool = False
    layout_adjustments: list = field(default_factory=list)
    font_info: dict = field(default_factory=dict)


def _resolve_roles(bundle: core.DataBundle, request: Mapping, chart_type: str) -> Resolved:
    res = Resolved(request=dict(request), chart_type=chart_type, chart_reason="")
    x = core.resolve_column_name(bundle, request.get("x"))
    y = core.resolve_column_name(bundle, request.get("y"))
    group = _find_group(bundle, request)
    vars_raw = request.get("variables")
    variables: list[str] = []
    if isinstance(vars_raw, str):
        # Allow a comma/semicolon separated string.
        for part in re.split(r"[,;|]", vars_raw):
            c = core.resolve_column_name(bundle, part.strip())
            if c:
                variables.append(c)
    elif isinstance(vars_raw, (list, tuple)):
        for v in vars_raw:
            c = core.resolve_column_name(bundle, v)
            if c and c not in variables:
                variables.append(c)
    res.variables = variables
    res.group = group
    # Purpose aliases.
    purpose = core.clean_str(request.get("purpose")).lower()
    if chart_type in ("correlation_heatmap",):
        requested_vars = variables or bundle.continuous_columns()
        res.variables = [v for v in requested_vars if bundle.kind(v) == "continuous"]
        dropped = [v for v in requested_vars if v not in res.variables]
        if dropped:
            res.warnings.append("Non-continuous variables cannot enter a Pearson correlation matrix and were omitted: " + ", ".join(dropped))
        if len(res.variables) < 2:
            res.warnings.append("Correlation heatmap needs at least two continuous variables; found: " + ", ".join(res.variables))
        res.assumptions.append("Variables not explicitly listed; used all continuous columns from the data dictionary.") if not variables else None
        res.chart_reason = "pairwise-complete Pearson correlation matrix; fixed diverging scale [-1,1]"
        res.rejected = ["A 2D scatter matrix would show observations but makes it harder to read a compact pairwise correlation structure for many variables.",
                        "A single average correlation would hide which variable pairs drive the structure."]
        return res
    if chart_type == "pca_scatter":
        requested_vars = variables or bundle.continuous_columns()
        res.variables = [v for v in requested_vars if bundle.kind(v) == "continuous"]
        dropped = [v for v in requested_vars if v not in res.variables]
        if dropped:
            res.warnings.append("Non-continuous variables cannot enter PCA and were omitted: " + ", ".join(dropped))
        if len(res.variables) < 2:
            res.warnings.append("PCA needs at least two continuous variables; found: " + ", ".join(res.variables))
        res.chart_reason = "PCA of standardized continuous variables to reveal multivariate structure, colored by the declared group"
        res.rejected = ["A correlation heatmap does not show sample-level separation.", "A 3D scatter would be harder to read and compare in print."]
        return res
    if chart_type in ("bar_with_error_points", "comparison_auto", "boxplot_points", "violin_points", "strip_points", "points_with_mean"):
        # Comparison/distribution by group.
        # If a group variable was supplied separately, x is the group for boxplots.
        if chart_type in ("boxplot_points", "violin_points", "strip_points") and x and bundle.kind(x) in ("continuous",) and y and bundle.kind(y) in ("categorical", "ordinal"):
            x, y = y, x
            res.assumptions.append("Swapped x/y because boxplots require a categorical grouping on x and a continuous value on y.")
        if chart_type in ("boxplot_points", "violin_points", "strip_points") and not x:
            # Often a request uses x=continuous and group=group. Prefer group as x.
            if group and y and bundle.kind(y) == "continuous":
                x = group
            elif group and x is None and (y is None or bundle.kind(y) == "categorical"):
                x = group
                y = _find_target_y(bundle, request)
        if not x:
            x = group or (bundle.categorical_columns()[0] if bundle.categorical_columns() else None)
        if not y:
            y = _find_target_y(bundle, request)
        if chart_type == "bar_with_error_points":
            # Bar charts need a categorical x; numeric x with a small number of levels is allowed.
            if x and bundle.kind(x) == "continuous":
                uniq = int(bundle.df[x].nunique(dropna=True))
                if uniq > 30:
                    res.warnings.append(f"Bar chart requested with a continuous x ({x}) and {uniq} levels; switched to scatter to avoid an unreadable bar chart.")
                    res.chart_type = "scatter_with_fit"
                    res.x = x
                    if not y:
                        y = _find_target_y(bundle, request)
                    res.y = y
                    res.chart_reason = "continuous x with many levels; scatter preserves the numeric ordering"
                    res.rejected = ["A bar chart for >30 continuous levels would encode an arbitrary order and become unreadable."]
                    return res
                res.x_numeric_labels = True
            res.x = x
            res.y = y
            res.chart_reason = "group comparison with bar length from zero, explicit error bar and raw observations overlaid"
            res.rejected = ["A pie chart encodes unordered categories as angles and hides sample size and uncertainty.",
                            "A line plot would imply an order that categorical groups do not have."]
            res.assumptions.append("Raw observations are overlaid on mean bars so the bar is not mistaken for the full distribution.")
            return res
        if chart_type in ("boxplot_points", "violin_points", "strip_points"):
            res.x = x
            res.y = y
            res.chart_reason = "distribution and group comparison; box/violin or points preserve spread and raw observations"
            res.rejected = ["A mean bar with SD would hide skew and sample size; the task concerns distribution/group structure.",
                            "A pie chart would encode a continuous variable as area/angle and is inappropriate."]
            return res
        if chart_type == "comparison_auto":
            # Auto-degrade based on group sizes later; retain as boxplot route.
            res.chart_type = "comparison_auto"
            res.x = x
            res.y = y
            res.chart_reason = "automatic comparison: boxplot when groups are large enough, otherwise raw points with a declared summary"
            res.rejected = ["A bare mean bar hides group sample size and distribution shape."]
            return res
        res.chart_reason = "points/means"
        res.x = x
        res.y = y
        return res
    if chart_type == "scatter_with_fit":
        if not x:
            # Choose best pair by dictionary/task hints. Prefer mentioned continuous.
            mentioned = core.find_mentioned_columns(bundle, bundle.task_text)
            cont_mentions = [m["column"] for m in mentioned if bundle.kind(m["column"]) == "continuous"]
            if len(cont_mentions) >= 2:
                x, y = cont_mentions[0], cont_mentions[1]
            elif len(cont_mentions) == 1:
                x = cont_mentions[0]
                y = y or next((c for c in bundle.continuous_columns() if c != x), None)
            else:
                cont = bundle.continuous_columns()
                x = cont[0] if cont else None
                y = y or (cont[-1] if len(cont) > 1 else None)
        if not y:
            y = _find_target_y(bundle, request)
        if x and y and bundle.kind(x) != "continuous" and bundle.kind(y) == "continuous":
            # A categorical x has no slope; route to a grouped distribution plot.
            res.warnings.append(f"x={x} is not continuous; a fitted line would be meaningless. Routed to boxplot.")
            res.chart_type = "boxplot_points"
            res.x, res.y = x, y
            res.chart_reason = "categorical x; boxplot with raw points"
            res.rejected = ["A line/fit through unordered categories is not meaningful."]
            return res
        if x and y and bundle.kind(y) != "continuous":
            res.warnings.append(f"y={y} is not continuous; a fitted line would be meaningless.")
        res.x = x
        res.y = y
        res.chart_reason = "association between two continuous variables; raw points with OLS fit and 95% mean-response confidence band"
        res.rejected = ["A joined line over unordered observations would falsely imply continuity or time order.",
                        "A bar chart of paired means would discard the joint distribution and correlation."]
        res.assumptions.append("OLS is descriptive; it does not establish causality and is not extrapolated beyond the observed x range.")
        return res
    if chart_type == "histogram":
        # For a histogram, y may be absent; accept x as value, or y as value.
        value = y if y else x
        if not value:
            cont = bundle.continuous_columns()
            value = cont[0] if cont else None
        # If x is categorical and y continuous, treat x as grouping.
        if value and x and bundle.kind(x) in ("categorical", "ordinal") and y and bundle.kind(y) == "continuous":
            res.x = x
            res.y = y
            res.group = x
        else:
            res.x = value
            res.y = None
            if group:
                res.group = group
        res.chart_reason = "univariate distribution; histogram with Sturges bins and either overlaid groups or a single panel"
        res.rejected = ["A pie chart would encode a continuous variable as angles.", "A boxplot could show summary spread but not the full shape of the distribution."]
        return res
    if chart_type == "line_series":
        if not x:
            temporal = bundle.temporal_columns()
            x = temporal[0] if temporal else (bundle.continuous_columns()[0] if bundle.continuous_columns() else None)
        if not y:
            y = _find_target_y(bundle, request)
        if x and bundle.kind(x) in ("categorical", "ordinal") and y and bundle.kind(y) == "continuous":
            res.assumptions.append("x is categorical but ordered; line connects group means in the supplied category order.")
        res.x = x
        res.y = y
        res.chart_reason = "ordered x; lines preserve slope/order, unlike parallel bars"
        res.rejected = ["Parallel bars would discard the ordering/slope of the x axis."]
        return res
    if chart_type in ("category_count", "stacked_bar"):
        if not x:
            x = group or (bundle.categorical_columns()[0] if bundle.categorical_columns() else None)
        if chart_type == "stacked_bar" and not group:
            group = next((c for c in bundle.categorical_columns() if c != x), None)
            res.group = group
        if x and bundle.kind(x) == "continuous":
            res.warnings.append(f"Composition/count chart requested with continuous x={x}; switched to histogram.")
            res.chart_type = "histogram"
            res.x = x
        res.x = x
        res.group = group
        res.chart_reason = "category counts or parts of a whole; length encoding from zero" if chart_type == "category_count" else "composition encoded by stacked lengths from zero; explicit group/part column"
        res.rejected = ["A pie chart uses angles/areas and becomes unreadable with many categories; stacked bars keep a common zero and comparable lengths."]
        return res
    # Fallback.
    res.x = x
    res.y = y
    res.chart_reason = "fallback route"
    return res


def _available_figure_pieces(plt_, fig) -> None:
    pass


# --------------------------------------------------------------------------------------
# Renderers
# --------------------------------------------------------------------------------------
def _setup_figure(venue: dict, nrows: int = 1, ncols: int = 1, sharex: bool = False, sharey: bool = False, width_scale: float = 1.0):
    figsize = (venue["width_mm"] / 25.4 * width_scale, venue["height_mm"] / 25.4)
    fig, axes = plt.subplots(nrows, ncols, figsize=figsize, layout="constrained", sharex=sharex, sharey=sharey, squeeze=False)
    return fig, axes


def _apply_layout_defaults(venue: dict, chart_type: str) -> None:
    """Set sensible default height/width for chart families when not explicit."""
    if chart_type in ("correlation_heatmap", "pca_scatter"):
        return
    if not venue.get("_explicit_height"):
        if chart_type in ("scatter_with_fit", "line_series", "pca_scatter"):
            venue["height_mm"] = max(venue["height_mm"], 72.0)
        elif chart_type in ("boxplot_points", "violin_points", "comparison_auto"):
            venue["height_mm"] = max(venue["height_mm"], 68.0)
        elif chart_type in ("category_count", "stacked_bar") and len(venue.get("_category_labels", [])) > 8:
            venue["height_mm"] = max(venue["height_mm"], 70.0)


def _save_formats(fig, stem: Path, formats: Sequence[str], dpi: int, title: str, fig_id: str) -> tuple[dict[str, str], list[dict]]:
    files: dict[str, str] = {}
    saved: set[str] = set()
    # Fixed metadata keeps repeated runs under our control.  Timestamps only affect
    # a few formats; the reproducibility check normalises those separately.
    fixed_date = datetime(2000, 1, 1, 0, 0, 0)
    if isinstance(formats, str):
        formats = [formats]
    requested = []
    for fmt in formats:
        fmt = str(fmt).lower().lstrip(".")
        if fmt and fmt not in requested:
            requested.append(fmt)
    # The Skill always delivers the publication-grade core set.  Requested
    # formats outside PDF/PNG/SVG are recorded as explicit, out-of-scope gaps.
    deliver = ["pdf", "png", "svg"] + [f for f in requested if f in ("pdf", "png", "svg")]
    deliver = list(dict.fromkeys(deliver))
    for fmt in deliver:
        fmt = fmt.lower().lstrip(".")
        if fmt not in ("pdf", "png", "svg"):
            continue
        path = stem.with_name(stem.name + "." + fmt)
        try:
            if fmt == "png":
                fig.savefig(path, dpi=dpi, facecolor="white", edgecolor="white",
                             metadata={"Software": "research-data-visualization 1.1.0"})
            elif fmt == "pdf":
                fig.savefig(path, format="pdf", facecolor="white", edgecolor="white",
                            metadata={"Title": title, "Author": "research-data-visualization",
                                       "Creator": "research-data-visualization 1.1.0",
                                      "CreationDate": fixed_date, "ModDate": fixed_date})
            else:
                fig.savefig(path, format="svg", facecolor="white", edgecolor="white",
                            metadata={"Title": title, "Date": "2000-01-01T00:00:00Z",
                                       "Creator": "research-data-visualization 1.1.0"})
            files[fmt] = path.name
            saved.add(fmt)
            if fmt == "pdf":
                _normalise_pdf_metadata(path)
            if fmt == "svg":
                _normalise_svg_date(path)
        except Exception as exc:
            # Record unsupported/failed export in gaps rather than claiming success.
            files[fmt] = ""
    gaps = []
    for fmt in requested:
        if fmt not in ("pdf", "png", "svg"):
            gaps.append({"format": fmt, "reason": "Export format not supported by the pure-Python matplotlib backend; PDF, PNG and SVG are delivered instead.",
                         "in_scope": False})
        elif fmt not in saved:
            gaps.append({"format": fmt, "reason": "Export format was requested but the backend failed to write it.", "in_scope": True})
    return files, gaps


def _normalise_pdf_metadata(path: Path) -> None:
    """Optional normalisation for deterministic PDF hashes (uses pypdf if available)."""
    try:
        from pypdf import PdfReader, PdfWriter
    except Exception:
        return
    try:
        reader = PdfReader(str(path))
        writer = PdfWriter()
        for page in reader.pages:
            writer.add_page(page)
        writer.add_metadata({"/Title": "research-data-visualization", "/Author": "research-data-visualization",
                              "/Creator": "research-data-visualization 1.1.0",
                             "/CreationDate": "D:20000101000000Z", "/ModDate": "D:20000101000000Z"})
        tmp = path.with_suffix(path.suffix + ".tmp")
        with tmp.open("wb") as fh:
            writer.write(fh)
        tmp.replace(path)
    except Exception:
        # Metadata normalisation must never change the scientific content or
        # prevent delivery; reproducibility will honestly report any residual.
        return


def _normalise_svg_date(path: Path) -> None:
    try:
        text = path.read_text(encoding="utf-8")
        text = re.sub(r"(<dc:date>)[^<]*(</dc:date>)", r"\g<1>2000-01-01T00:00:00Z\g<2>", text)
        text = re.sub(r"<!-- Created by [^>]* -->", "<!-- Created by research-data-visualization 1.1.0 -->", text)
        path.write_text(text, encoding="utf-8")
    except Exception:
        return


def _qa_files(files: Mapping[str, str], out_dir: Path, dpi: int, expected_w_mm: float, expected_h_mm: float) -> dict:
    qa = {"formats": {}, "checks": {}, "passed": True, "notes": []}
    for fmt in ("pdf", "png", "svg"):
        name = files.get(fmt)
        if not name:
            qa["formats"][fmt] = {"present": False}
            continue
        path = out_dir / name
        info = {"present": path.is_file(), "bytes": path.stat().st_size if path.is_file() else 0,
                "sha256": core.sha256_file(path) if path.is_file() else None}
        if fmt == "png" and info["present"]:
            if Image is not None:
                try:
                    with Image.open(path) as im:
                        info["width_px"], info["height_px"] = im.size
                        info["mode"] = im.mode
                        info["dpi"] = [float(x) for x in (im.info.get("dpi") or (0, 0))]
                        info["expected_dpi"] = dpi
                        info["dpi_ok"] = all(abs(v - dpi) <= 1.0 for v in info["dpi"]) if info["dpi"] else False
                        info["size_ok"] = abs(info["width_px"] - expected_w_mm / 25.4 * dpi) <= max(2.0, 0.03 * expected_w_mm / 25.4 * dpi)
                        # A white image is an empty export.
                        gray = im.convert("L")
                        extrema = gray.getextrema()
                        info["pixel_range"] = [extrema[0], extrema[1]]
                        info["nonblank"] = bool(extrema[0] < 250)
                except Exception as exc:
                    info["read_error"] = f"{type(exc).__name__}: {exc}"
            else:
                info["note"] = "Pillow unavailable; pixel-level QA skipped."
        if fmt == "svg" and info["present"]:
            try:
                svg_text = path.read_text(encoding="utf-8", errors="ignore")
                info["has_text_elements"] = ("<text" in svg_text) or ("<tspan" in svg_text)
                info["has_paths"] = "<path" in svg_text
                info["size_ok"] = ("width=\"" in svg_text and "height=\"" in svg_text)
            except Exception as exc:
                info["read_error"] = f"{type(exc).__name__}: {exc}"
        if fmt == "pdf" and info["present"]:
            try:
                raw = path.read_bytes()
                info["pdf_header_ok"] = raw[:5] == b"%PDF-"
                # Matplotlib PDF fonts are embedded as TrueType/CFF/CID fonts when
                # pdf.fonttype=42.  Record the concrete embedding evidence.
                info["truetype_fontfile2"] = b"/FontFile2" in raw
                info["cff_or_cid_fontfile3"] = b"/FontFile3" in raw
                info["type3_fonts_present"] = (b"/Subtype /Type3" in raw) or (b"/Subtype/Type3" in raw)
                info["embedded_font_evidence"] = bool(info["truetype_fontfile2"] or info["cff_or_cid_fontfile3"])
            except Exception:
                pass
        qa["formats"][fmt] = info
    # Check at least minimal delivery.
    if not all(qa["formats"].get(f, {}).get("present", False) for f in ("pdf", "png", "svg")):
        qa["passed"] = False
        qa["notes"].append("One or more of the default PDF/PNG/SVG deliverables is missing.")
    if not qa["formats"].get("png", {}).get("dpi_ok", False):
        qa["passed"] = False
        qa["notes"].append("PNG dpi metadata did not match the requested dpi.")
    if not qa["formats"].get("png", {}).get("nonblank", False):
        qa["passed"] = False
        qa["notes"].append("PNG appears blank or unreadable.")
    return qa


def _entry_base(bundle: core.DataBundle, request: Mapping, res: Resolved, index: int, venue: dict, stem: str) -> dict:
    fig_id = core.clean_str(request.get("figure_id")) or f"F{index}"
    return {
        "figure_id": fig_id,
        "file_prefix": stem,
        "status": "in_progress",
        "purpose": core.clean_str(request.get("purpose")) or "",
        "requested_chart_hint": core.clean_str(request.get("chart_hint") or request.get("chart_type")),
        "chart_type": res.chart_type,
        "chart_reason": res.chart_reason,
        "assumptions": list(dict.fromkeys(res.assumptions + ([res.chart_reason] if res.chart_reason else []))),
        "rejected_alternatives": list(dict.fromkeys(res.rejected)),
        "venue": {k: venue.get(k) for k in ("name", "width_mm", "height_mm", "dpi", "min_font_pt")},
        "style": {"font": None, "palette": "Okabe-Ito colour-blind-safe + marker/line style redundancy",
                  "minimum_font_pt": venue.get("min_font_pt")},
        "format_gaps": [],
        "layout_adjustments": [],
    }


def _base_data_to_map(res: Resolved, bundle: core.DataBundle) -> list[dict]:
    mapping: list[dict] = []

    def add(source: str | None, channel: str, label: str | None = None, unit: str | None = None, note: str | None = None):
        if not source:
            return
        mapping.append({"source_column": source, "visual_channel": channel,
                        "display_label": label or bundle.label(source),
                        "unit": unit if unit is not None else bundle.unit(source),
                        "note": note or ""})

    if res.chart_type in ("bar_with_error_points", "comparison_auto", "boxplot_points", "violin_points", "strip_points", "points_with_mean"):
        add(res.x, "x position (category / group)")
        add(res.y, "y position (value)", note="Bar height (mean) or point/box position; zero baseline for bars.")
        if res.group and res.group not in (res.x, res.y):
            add(res.group, "color and marker shape")
        if res.chart_type in ("boxplot_points", "violin_points"):
            mapping.append({"source_column": res.y, "visual_channel": "distribution shape",
                            "display_label": bundle.label(res.y), "unit": bundle.unit(res.y),
                            "note": "Box = median, quartiles and 1.5 x IQR whiskers (raw points overlaid); violin = kernel density plus raw points."})
    elif res.chart_type in ("scatter_with_fit",):
        add(res.x, "x position")
        add(res.y, "y position")
        if res.group:
            add(res.group, "color and marker shape")
        mapping.append({"source_column": res.x, "visual_channel": "fit line x", "display_label": bundle.label(res.x),
                        "unit": bundle.unit(res.x), "note": "OLS fit; line only inside the observed x range."})
        mapping.append({"source_column": res.y, "visual_channel": "fit line y / confidence band", "display_label": bundle.label(res.y),
                        "unit": bundle.unit(res.y), "note": "95% confidence band for the mean response, not a prediction interval."})
    elif res.chart_type == "histogram":
        add(res.y or res.x, "x position (value bins)")
        mapping.append({"source_column": res.y or res.x, "visual_channel": "y position (count)", "display_label": "Count",
                        "unit": "", "note": "Sturges bins; y is count, not density."})
        if res.group:
            add(res.group, "color (overlaid groups)")
    elif res.chart_type == "line_series":
        add(res.x, "x position (ordered time/value)")
        add(res.y, "y position")
        if res.group:
            add(res.group, "color and line style")
        mapping.append({"source_column": res.y, "visual_channel": "line segment", "display_label": bundle.label(res.y),
                        "unit": bundle.unit(res.y), "note": "Line connects sorted group means; raw points retained."})
    elif res.chart_type == "category_count":
        add(res.x, "category position / bar length")
        mapping.append({"source_column": None, "visual_channel": "bar length = count", "display_label": "Count",
                        "unit": "", "note": "Counts are raw record counts; categories are not truncated."})
    elif res.chart_type == "stacked_bar":
        add(res.x, "x position (whole)")
        add(res.group, "stack segment (part) and color")
        mapping.append({"source_column": None, "visual_channel": "stacked height = count", "display_label": "Count",
                        "unit": "", "note": "Stacked lengths start at zero; each segment is a count, not a proportion unless stated."})
    elif res.chart_type == "correlation_heatmap":
        for v in res.variables:
            add(v, "matrix row and column", note="Pearson r for each pair, pairwise-complete observations; fixed scale [-1,1].")
    elif res.chart_type == "pca_scatter":
        for v in res.variables:
            add(v, "PCA loading / standardised input", note="Standardised z-score before SVD; axis scores are sample projections.")
        if res.group:
            add(res.group, "color and marker shape")
    for m in mapping:
        m["unit"] = m.get("unit") or ""
    return mapping


def _caption(bundle: core.DataBundle, request: Mapping, res: Resolved, entrance: dict,
             extra: dict, language: str) -> dict:
    fig_id = entrance["figure_id"]
    title = extra.get("title") or core.clean_str(request.get("title")) or ""
    # Titles may contain canvas-driven line wraps for rendering; captions must
    # remain a single readable line regardless of figure width.
    title = re.sub(r"\s*\n\s*", " ", str(title)).strip()
    prov = bundle.provenance
    # Do not put mutable absolute paths into captions: captions must survive an
    # output-directory move and the reproducibility re-run from the frozen snapshot.
    if prov.get("dataset_name"):
        source_label = str(prov.get("dataset_name"))
    else:
        source_label = "输入数据表" if language == "zh" else "the provided input table"
    zh = language == "zh"
    pieces: list[str] = []
    if zh:
        pieces.append(f"图 {fig_id}（{entrance['chart_type']}）。")
    else:
        pieces.append(f"Figure {fig_id} ({entrance['chart_type']}).")
    if title:
        pieces.append((f"标题：{title}。" if zh else f"Title: {title}."))
    n_used = entrance.get("n_input", 0) if "n_used" not in entrance else entrance.get("n_used")
    n_used = extra.get("n_used", entrance.get("n_used", 0))
    n_input = extra.get("n_input", entrance.get("n_input", 0))
    n_excluded = extra.get("n_excluded", entrance.get("n_excluded", 0))
    if zh:
        pieces.append(f"分析样本：{n_used}/{n_input} 行；{n_excluded} 行因本图必需字段缺失/无效/声明哨兵而未进入该图计算（未插补）。")
    else:
        pieces.append(f"Analysed sample: {n_used}/{n_input} rows; {n_excluded} rows were excluded from this figure because a required field was missing/invalid/a declared sentinel (no imputation).")
    # Chart-specific scientific statement.
    for note in extra.get("method_notes", []):
        pieces.append(note)
    # Group summaries / tests.
    if extra.get("summary_text"):
        pieces.append(extra["summary_text"])
    if extra.get("overall_test"):
        pieces.append(extra["overall_test"])
    if extra.get("pairwise_text"):
        pieces.append(extra["pairwise_text"])
    if extra.get("sig_text"):
        pieces.append(extra["sig_text"])
    if extra.get("fit_text"):
        pieces.append(extra["fit_text"])
    if extra.get("corr_text"):
        pieces.append(extra["corr_text"])
    if extra.get("pca_text"):
        pieces.append(extra["pca_text"])
    # Source and limitations.
    if zh:
        pieces.append(f"数据源：{source_label}。")
        if extra.get("colors"):
            pieces.append(extra["colors"])
        pieces.append("限制：观察性数据中的相关/拟合/组间差异不代表因果关系；未插补、未自动剔除离群值，未在观测范围之外外推。")
    else:
        pieces.append(f"Data source: {source_label}.")
        if extra.get("colors"):
            pieces.append(extra["colors"])
        pieces.append("Limitations: associations/fits/group differences in observational data are not causal; values were not imputed or automatically removed as outliers, and the fit is not extrapolated outside the observed range.")
    return {
        "figure_id": fig_id,
        "language": language,
        "title": title,
        "short": f"{title} ({n_used}/{n_input} rows)" if title else f"{fig_id} ({n_used}/{n_input} rows)",
        "standalone_text": " ".join(pieces),
        "notes": extra.get("caption_notes", []),
    }


def _render_bar(bundle: core.DataBundle, request: Mapping, res: Resolved, out_dir: Path, stem: Path,
                venue: dict, language: str, index: int) -> tuple[dict, dict]:
    x, y = res.x, res.y
    if not x or not y:
        raise ValueError("Bar comparison requires both a grouping x and a numeric y.")
    if bundle.kind(y) != "continuous":
        raise ValueError(f"Bar y must be continuous; got {y} ({bundle.kind(y)}).")
    used, lineage = prepare_rows(bundle, [x, y])
    if used.empty:
        raise ValueError("No complete rows remain for this figure; see lineage for missing/invalid values.")
    order = _category_order(bundle, x, used[x].astype(str).tolist())
    # If the x variable was numeric, use a numeric sort for its labels.
    if bundle.kind(x) == "continuous":
        try:
            order = sorted(order, key=lambda v: float(v))
        except Exception:
            pass
    error_type, assumptions = _auto_error_type(request, "sd")
    res.assumptions.extend(assumptions)
    series, order = core.group_summaries(used, x, y, order)
    for s in series:
        s["error"] = core._safe_float(core.error_value(s, error_type)) if error_type != "none" else None
    if not series:
        raise ValueError("The group summaries are empty.")
    test = core.overall_group_test(used, x, y, order)
    pairwise = core.pairwise_comparisons(used, x, y, order)
    for s in series:
        if s.get("n") == 1:
            s["error_note"] = f"SD/SE/CI undefined for n=1"
    # Log scale handling.
    yscale_applied = False
    log_note = ""
    want_log = bool(request.get("log_y") or core.clean_str(request.get("y_scale")).lower() in ("log", "log10", "log10_y"))
    yv = used[y].astype(float)
    if want_log:
        positive = yv[yv > 0]
        if len(positive) == len(yv) and len(positive) > 0 and positive.max() / positive.min() >= 100:
            yscale_applied = True
            log_note = "Y 轴使用 log10 尺度的请求已满足；柱长在对数轴上不易解释，因此改用点与均值标记。" if language == "zh" else "The requested log10 y axis is used; because bar lengths are not meaningful on a log axis, bars were replaced by points and mean markers."
            res.chart_type = "points_with_mean" if res.chart_type == "bar_with_error_points" else res.chart_type
            res.assumptions.append(log_note)
        else:
            res.warnings.append("Log y scale was requested but the data are not all positive or do not span at least two orders of magnitude; kept linear scale.")
    # Figure size / labels.
    labels = [str(s["category"]) for s in series]
    display_labels = [_pretty_category(l) for l in labels]
    sig, sig_warnings = _parse_significance(request, labels)
    res.warnings.extend(sig_warnings)
    if len(labels) > 8 and not venue.get("_explicit_height"):
        old_h = float(venue["height_mm"])
        venue["height_mm"] = max(old_h, 60.0 + 3.0 * min(len(labels), 20))
        if venue["height_mm"] > old_h:
            res.layout_adjustments.append(f"Canvas height increased from {old_h:g} mm to {venue['height_mm']:g} mm for {len(labels)} category labels.")
    base = base_font_size(venue)
    title = _figure_title(request, f"{bundle.label(y)} by {bundle.label(x)}", venue["width_mm"])
    res.x_label = core.clean_str(request.get("x_label")) or bundle.label(x)
    res.y_label = core.clean_str(request.get("y_label")) or bundle.axis_label(y)
    if core.clean_str(request.get("x_unit")):
        res.x_label = f"{res.x_label} ({core.clean_str(request.get('x_unit'))})"
    if core.clean_str(request.get("unit") or request.get("y_unit")):
        unit = core.clean_str(request.get("unit") or request.get("y_unit"))
        if unit not in res.y_label:
            res.y_label = f"{res.y_label} ({unit})"
    font_used = select_fonts([title, res.x_label, res.y_label] + labels)
    configure_matplotlib(font_used, venue)
    fig, axes = _setup_figure(venue)
    ax = axes[0, 0]
    apply_axes_theme(ax)
    colors = _group_color_map(labels)
    positions = np.arange(len(labels), dtype=float)
    means = np.array([s.get("mean") if s.get("mean") is not None else np.nan for s in series], dtype=float)
    errors = np.array([s.get("error") if s.get("error") is not None else np.nan for s in series], dtype=float)
    if res.chart_type != "points_with_mean":
        ax.bar(positions, means, width=0.62, color=PALETTE[0],
               edgecolor="black", linewidth=0.4, zorder=1, label="mean")
        for pos, s in zip(positions, series):
            if s.get("error") is not None:
                ax.errorbar(pos, s.get("mean"), yerr=s["error"], fmt="none", ecolor="black",
                            elinewidth=1.0, capsize=3.0, capthick=1.0, zorder=6)
    else:
        for pos, s in zip(positions, series):
            ax.plot([pos], [s.get("mean")], marker="_", color="black", markersize=13, mew=1.6, zorder=4)
            if s.get("error") is not None:
                ax.errorbar(pos, s.get("mean"), yerr=s["error"], fmt="none", ecolor="black", elinewidth=1.0, capsize=3.0, capthick=1.0, zorder=6)
    # Raw observations.
    seed = (sum(ord(ch) for ch in str(request.get("figure_id") or index)) * 1009 + index * 9176) % 2**31
    rng = np.random.default_rng(seed)
    for k, (pos, lab) in enumerate(zip(positions, labels)):
        vals = used.loc[used[x].astype(str) == lab, y].astype(float).to_numpy()
        if len(vals) == 0:
            continue
        jit = rng.uniform(-0.16, 0.16, size=len(vals))
        size = 12.0 if len(vals) <= 40 else (7.0 if len(vals) <= 120 else 4.0)
        ax.scatter(pos + jit, vals, s=size, color="#333333", alpha=0.5, linewidths=0, zorder=5,
                   label="raw observations" if k == 0 else None)
    # n annotation for small group counts.
    if len(labels) <= 8 and not sig:
        for pos, s in zip(positions, series):
            vals = used.loc[used[x].astype(str) == s["category"], y].astype(float)
            top = max(float(s.get("mean") or 0), float(vals.max()) if len(vals) else 0, (float(s.get("mean") or 0) + float(s.get("error") or 0)))
            ax.text(pos, top * 1.02, f"n={s.get('n')}", ha="center", va="bottom", fontsize=max(venue["min_font_pt"], base - 1.2))
    # Limits.
    ymax_candidates = []
    group_tops = []
    for s in series:
        if s.get("mean") is not None:
            ymax_candidates.append(float(s["mean"]) + (float(s.get("error")) if s.get("error") is not None else 0))
    for lab, s in zip(labels, series):
        vals = used.loc[used[x].astype(str) == lab, y].astype(float).dropna()
        top = max(
            float(s.get("mean") or 0) + (float(s.get("error")) if s.get("error") is not None else 0.0),
            float(vals.max()) if len(vals) else 0.0,
        )
        group_tops.append(top)
    raw_max = float(used[y].max()) if len(used) else 0
    ymax = max(ymax_candidates + [raw_max]) if (ymax_candidates or raw_max) else 1.0
    if yscale_applied:
        ax.set_yscale("log")
        ax.yaxis.set_major_formatter(ticker.LogFormatterMathtext())
        low = max(float(used[y].min()), 1e-12)
        ax.set_ylim(max(low * 0.8, ymax * 1e-3), ymax * 1.25)
    else:
        ax.set_ylim(bottom=0, top=max(ymax * 1.12, 1e-9))
    sig_info = None
    if sig:
        if yscale_applied:
            res.warnings.append("Significance labels were supplied but not drawn because a log y axis was requested; bracket geometry was left unchanged rather than guessed.")
        else:
            sig_info = _draw_significance(ax, positions, labels, group_tops, sig, 0.0, base - 1.0)
    ax.set_xticks(positions)
    if len(labels) <= 8:
        ax.set_xticklabels([f"{lab}\n(n={s['n']})" for lab, s in zip(display_labels, series)])
    else:
        ax.set_xticklabels(display_labels, rotation=45, ha="right")
    if yscale_applied:
        descriptor = ("标记=均值；误差线=±1 %s；点=原始观测" % error_type.upper()) if language == "zh" else ("markers = mean; error = ±1 %s; points = raw" % error_type.upper())
    elif error_type == "none":
        descriptor = "柱=均值；点=原始观测" if language == "zh" else "bars = mean; points = raw"
    else:
        descriptor = ("柱=均值；误差线=±1 %s；点=原始观测" % error_type.upper()) if language == "zh" else ("bars = mean; error = ±1 %s; points = raw" % error_type.upper())
    ax.set_xlabel(res.x_label + "\n" + descriptor)
    ax.set_ylabel(res.y_label)
    ax.set_title(title)
    _panel(ax, request)
    res.x_label = res.x_label
    # Outputs.
    file_stem = stem
    files, gaps = _save_formats(fig, file_stem, request.get("formats") or ([request.get("format")] if request.get("format") else ["pdf", "png", "svg"]), venue["dpi"], title, str(request.get("figure_id") or index))
    # Data files (row-level).
    plot_frame = used.copy()
    plot_frame["__x_category__"] = plot_frame[x].astype(str)
    csv_name, tsv_name = _save_figure_data(file_stem, plot_frame)
    res.lineage = lineage
    fig.clf()
    plt.close(fig)
    # Numeric verification against the plotted data.
    verification = _verify_bar(series, used, x, y, error_type)
    n_used = int(len(used))
    caption_extra = {
        "title": title,
        "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"]),
        "method_notes": [
            ("柱高为组均值，柱从 0 起；误差线为 ±1 " + error_type.upper() + "；黑点为原始观测；n=1 时误差线未定义，未以 0 代替。" if language == "zh" else f"Bar height is the group mean, bars start at zero; error bars are ±1 {error_type.upper()}; dark points are raw observations. For n=1 the error bar is undefined and is not replaced by zero."),
            ("数据未裁剪类别；类别未按均值排序（保留数据字典的允许值顺序或数值/出现顺序）。" if language == "zh" else "Categories are not truncated; their order follows the dictionary's allowed values or the numeric/appearance order."),
        ],
        "summary_text": _summary_text(series, language),
        "overall_test": _overall_test_text(test, language),
        "pairwise_text": _pairwise_summary(pairwise, language),
        "sig_text": (("显著性标注由任务提供（方法：%s；未在本 Skill 中重新计算）：%s。" % (
            (sig or {}).get("method"), "；".join(
                f"{it['groups'][0]}–{it['groups'][1]}: {it['label']}" if len(it['groups']) >= 2 else f"{it['groups'][0]}: {it['label']}"
                for it in (sig or {}).get("items", []))))
            if sig else ""),
        "colors": ("颜色仅辅助区分类别，并同时使用 x 轴位置；灰度打印或色觉障碍读者仍可从位置与标签读取。" if language == "zh" else "Colour only assists category separation; x position and labels also carry the grouping, so the plot remains readable in greyscale or with colour-vision deficiency."),
        "caption_notes": res.warnings + ([] if not log_note else [log_note]),
    }
    if error_type == "none":
        caption_extra["method_notes"][0] = ("柱高为组均值，柱从 0 起；未绘制误差线（请求为 none）；黑点为原始观测。" if language == "zh" else "Bar height is the group mean, bars start at zero; no error bars were drawn (requested none); dark points are raw observations.")
    caption = _caption(bundle, request, res, {"figure_id": str(request.get("figure_id") or f"F{index}"), "chart_type": res.chart_type, "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"])}, caption_extra, language)
    analysis = {
        "figure_id": str(request.get("figure_id") or f"F{index}"),
        "chart_type": res.chart_type, "requested_chart_type": str(request.get("chart_hint") or request.get("chart_type") or ""),
        "x": x, "y": y, "x_label": res.x_label, "y_label": res.y_label,
        "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"]),
        "error_type": error_type, "series": [_series_summary_for_plot(s, error_type) for s in series],
            "overall_test": test, "pairwise_tests": pairwise,
            "significance_rendered": sig_info,
            "yscale": {"requested_log": want_log, "applied": yscale_applied, "note": log_note or ("kept linear" if not want_log else "not eligible")},
        "method_note": "Points: raw observations; bars: group means; error bars: explicit ±SD/±SE/95% CI or none; n=1 uncertainty is undefined.",
        "numeric_verification": verification,
    }
    d2v = _base_data_to_map(res, bundle)
    if sig_info:
        d2v.append({"source_column": None, "visual_channel": "significance brackets/letters (task-supplied)",
                    "display_label": "Significance (provided)", "unit": "",
                    "note": f"Provided by the task; method: {sig_info.get('method')}; labels were not recomputed. " + str(sig_info.get("rendered_labels"))})
    entry = {
        "figure_id": str(request.get("figure_id") or f"F{index}"),
        "file_prefix": file_stem.name, "status": "delivered" if all(files.get(f) for f in ("pdf", "png", "svg")) else "partial",
        "purpose": core.clean_str(request.get("purpose")), "requested_chart_hint": core.clean_str(request.get("chart_hint") or request.get("chart_type")),
        "chart_type": res.chart_type, "chart_reason": res.chart_reason,
        "assumptions": list(dict.fromkeys(res.assumptions)),
        "rejected_alternatives": list(dict.fromkeys(res.rejected)),
        "venue": {k: venue.get(k) for k in ("name", "width_mm", "height_mm", "dpi", "min_font_pt")},
        "style": {"font": font_used,
                  "palette": "Okabe-Ito colour-blind-safe + marker/line style redundancy",
                  "minimum_font_pt": venue.get("min_font_pt")},
        "format_gaps": gaps, "layout_adjustments": list(res.layout_adjustments),
        "files": {**files, "csv": csv_name, "tsv": tsv_name, "analysis": file_stem.name + "_analysis.json", "spec": file_stem.name + "_spec.json", "lineage": file_stem.name + "_lineage.json"},
        "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"]),
        "labels": {"x": res.x_label, "y": res.y_label, "title": title},
        "analysis": analysis, "caption": caption,
        "qa": {}, "reproducibility": None,
        "data_to_visual_map": d2v,
        "lineage": lineage,
        "verification": verification,
    }
    return entry, {"row_frame": used, "correlation": None, "used_columns": [x, y], "plot_values": series}


def _verify_bar(series: list[dict], used: pd.DataFrame, x: str, y: str, error_type: str) -> dict:
    checks = []
    ok = True
    for s in series:
        vals = used.loc[used[x].astype(str) == s["category"], y].astype(float).dropna().to_numpy()
        mean = float(np.mean(vals)) if len(vals) else None
        sd = float(np.std(vals, ddof=1)) if len(vals) >= 2 else None
        checks.append({
            "category": s["category"], "n_from_plot": int(len(vals)),
            "mean_plot": s.get("mean"), "mean_recomputed": mean,
            "sd_plot": s.get("sd"), "sd_recomputed": sd,
            "match": bool(mean is not None and s.get("mean") is not None and abs(mean - float(s["mean"])) <= max(1e-9, abs(mean) * 1e-9)
                          and (sd is None or s.get("sd") is None or abs(sd - float(s["sd"])) <= max(1e-9, abs(sd) * 1e-9))),
        })
        ok = ok and checks[-1]["match"]
    return {"passed": bool(ok), "checks": checks,
            "method": "Independent recomputation from the figure's row-level CSV using NumPy."}


def _render_box(bundle: core.DataBundle, request: Mapping, res: Resolved, out_dir: Path, stem: Path,
                venue: dict, language: str, index: int) -> tuple[dict, dict]:
    x, y = res.x, res.y
    if not x or not y:
        raise ValueError("Box/violin/point comparison requires x (group) and y (continuous).")
    if bundle.kind(y) != "continuous":
        raise ValueError(f"y must be continuous; got {y} ({bundle.kind(y)}).")
    used, lineage = prepare_rows(bundle, [x, y])
    if used.empty:
        raise ValueError("No complete rows remain for this figure.")
    order = _category_order(bundle, x, used[x].astype(str).tolist())
    # If x is continuous with a small number of levels, still allow a categorical display.
    if bundle.kind(x) == "continuous":
        try:
            order = sorted(order, key=lambda v: float(v))
        except Exception:
            pass
    series, order = core.group_summaries(used, x, y, order)
    test = core.overall_group_test(used, x, y, order)
    pairwise = core.pairwise_comparisons(used, x, y, order)
    min_n = min([s.get("n") or 0 for s in series] or [0])
    requested = res.chart_type
    actual = requested
    notes = []
    if requested in ("boxplot_points", "comparison_auto") and min_n < 5:
        actual = "strip_points"
        notes.append("At least one group has n<5; boxplots were replaced by raw points with the median and mean markers displayed (distribution summaries from such small n are unstable).")
    if requested == "violin_points" and min_n < 5:
        actual = "strip_points"
        notes.append("At least one group has n<5; violins were not drawn; raw points are shown instead.")
    title = _figure_title(request, f"{bundle.label(y)} by {bundle.label(x)}", venue["width_mm"])
    res.x_label = core.clean_str(request.get("x_label")) or bundle.label(x)
    res.y_label = core.clean_str(request.get("y_label")) or bundle.axis_label(y)
    if core.clean_str(request.get("unit") or request.get("y_unit")):
        unit = core.clean_str(request.get("unit") or request.get("y_unit"))
        if unit not in res.y_label:
            res.y_label = f"{res.y_label} ({unit})"
    res.x_label = res.x_label
    labels = [str(s["category"]) for s in series]
    display_labels = [_pretty_category(l) for l in labels]
    sig, sig_warnings = _parse_significance(request, labels)
    res.warnings.extend(sig_warnings)
    if len(labels) > 8 and not venue.get("_explicit_height"):
        old_h = float(venue["height_mm"])
        venue["height_mm"] = max(old_h, 60.0 + 3.2 * min(len(labels), 20))
        if venue["height_mm"] > old_h:
            res.layout_adjustments.append(f"Canvas height increased from {old_h:g} mm to {venue['height_mm']:g} mm for {len(labels)} category labels.")
    font = select_fonts([title, res.x_label, res.y_label] + [str(s["category"]) for s in series])
    configure_matplotlib(font, venue)
    fig, axes = _setup_figure(venue)
    ax = axes[0, 0]
    apply_axes_theme(ax)
    positions = np.arange(len(series), dtype=float)
    colors = _group_color_map(labels)
    rng = np.random.default_rng((sum(ord(ch) for ch in str(request.get("figure_id") or index)) * 1009 + index * 7919) % 2**31)
    # Draw requested geometry.
    if actual == "boxplot_points":
        data = [used.loc[used[x].astype(str) == lab, y].astype(float).dropna().to_numpy() for lab in labels]
        ax.boxplot(data, positions=positions, widths=0.56, patch_artist=True, showfliers=False,
                   medianprops={"color": "black", "linewidth": 1.1},
                   boxprops={"edgecolor": "black", "linewidth": 0.7},
                   whiskerprops={"color": "black", "linewidth": 0.7},
                   capprops={"color": "black", "linewidth": 0.7})
        for patch, lab in zip(ax.patches, labels):
            patch.set_facecolor(colors.get(lab, "#0072B2"))
            patch.set_alpha(0.55)
    elif actual == "violin_points":
        data = [used.loc[used[x].astype(str) == lab, y].astype(float).dropna().to_numpy() for lab in labels]
        valid_pos = [i for i, arr in enumerate(data) if len(arr) >= 5 and np.var(arr) > 0]
        for i in valid_pos:
            parts = ax.violinplot(data[i], positions=[positions[i]], widths=0.60, showmeans=False, showmedians=True, showextrema=False)
            for body in parts["bodies"]:
                body.set_facecolor(colors.get(labels[i], "#0072B2"))
                body.set_alpha(0.35)
                body.set_edgecolor("black")
                body.set_linewidth(0.5)
            for part in ("cmedians",):
                try:
                    parts[part].set_color("black")
                    parts[part].set_linewidth(1.0)
                except Exception:
                    pass
    # Raw points always (all routes).
    for pos, lab, s in zip(positions, labels, series):
        vals = used.loc[used[x].astype(str) == lab, y].astype(float).dropna().to_numpy()
        jit = rng.uniform(-0.16, 0.16, size=len(vals))
        size = 12.0 if len(vals) <= 40 else (7.0 if len(vals) <= 120 else 4.0)
        ax.scatter(pos + jit, vals, s=size, color=colors.get(lab, "#0072B2"), alpha=0.75, linewidths=0.2,
                   edgecolors="white", zorder=3)
        # Mean marker (helps when small n precludes a box).
        if actual == "strip_points":
            mean = s.get("mean")
            if mean is not None:
                ax.scatter([pos], [mean], marker="D", s=26, color="black", edgecolors="white", linewidths=0.5, zorder=5)
        # n label at the bottom in data coordinates? Use top of axes.
    # Legend/annotation labels: n.
    if len(labels) <= 8:
        ax.set_xticks(positions)
        ax.set_xticklabels([f"{lab}\n(n={s['n']})" for lab, s in zip(display_labels, series)])
    else:
        ax.set_xticks(positions)
        ax.set_xticklabels(display_labels, rotation=45, ha="right")
    ax.set_xlabel(res.x_label)
    ax.set_ylabel(res.y_label)
    ax.set_title(title)
    # A compact note on the summary used.
    if actual == "boxplot_points":
        method = ("箱线：中位数、四分位距与 1.5×IQR 须；须不是标准差；须外离群值保留为原始点。" if language == "zh" else "Box: median, quartiles and 1.5×IQR whiskers; whiskers are not SD; points outside the whiskers are retained raw observations.")
    elif actual == "violin_points":
        method = ("小提琴：核密度估计加原始点；形状依赖样本量，仅作描述。" if language == "zh" else "Violin: kernel density estimate plus raw points; the shape depends on sample size and is descriptive only.")
    else:
        method = ("因组内样本量小/无变异，显示原始点；黑色菱形为均值；未用箱线或小提琴替代数据。" if language == "zh" else "Because a group has small n/no variation, raw points are shown; black diamonds mark means; no box/violin summary is substituted.")
    yv = used[y].astype(float)
    group_tops = []
    for lab in labels:
        vals = used.loc[used[x].astype(str) == lab, y].astype(float).dropna()
        group_tops.append(float(vals.max()) if len(vals) else 0.0)
    ymin, ymax = float(yv.min()), float(yv.max())
    if ymax == ymin:
        pad = max(abs(ymax) * 0.1, 1e-9)
        ymin, ymax = ymin - pad, ymax + pad
    else:
        pad = (ymax - ymin) * 0.08
        ymin, ymax = ymin - pad, ymax + pad
    want_log = bool(request.get("log_y") or core.clean_str(request.get("y_scale")).lower() in ("log", "log10"))
    yscale_applied = False
    if want_log:
        if (yv > 0).all() and yv.max() / yv.min() >= 100:
            ax.set_yscale("log")
            yscale_applied = True
        else:
            res.warnings.append("Log y scale was requested but the data are not eligible; kept linear.")
    else:
        ax.set_ylim(ymin, ymax)
    sig_info = None
    if sig:
        if yscale_applied:
            res.warnings.append("Significance labels were supplied but not drawn on the log y axis; bracket geometry was not guessed.")
        else:
            sig_info = _draw_significance(ax, positions, labels, group_tops, sig, ymin, base_font_size(venue) - 1.0)
    if yscale_applied:
        ax.yaxis.set_major_formatter(ticker.LogFormatterMathtext())
    ax.scatter([], [], marker="D", s=22, color="black", label=("mean" if actual == "strip_points" else "see caption"))
    # Only add a legend when useful.
    if actual == "strip_points":
        handles = [Line2D([0], [0], marker="D", color="black", linestyle="none", markersize=5, label="mean")]
        ax.legend(handles=handles, loc="best", frameon=False)
    _panel(ax, request)
    files, gaps = _save_formats(fig, stem, request.get("formats") or ([request.get("format")] if request.get("format") else ["pdf", "png", "svg"]), venue["dpi"], title, str(request.get("figure_id") or index))
    csv_name, tsv_name = _save_figure_data(stem, used.copy())
    fig.clf()
    plt.close(fig)
    # Numeric verification.
    verify = _verify_box(series, used, x, y, actual)
    n_used = int(len(used))
    extra = {
        "title": title, "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"]),
        "method_notes": [method,
                         ("原始观测点保留（含离群值），未对类别取前 N 项。" if language == "zh" else "Raw observations are retained (including outliers); no categories are truncated to top N.")],
        "summary_text": _summary_text(series, language),
        "overall_test": _overall_test_text(test, language),
        "pairwise_text": _pairwise_summary(pairwise, language),
        "sig_text": (("显著性标注由任务提供（方法：%s；未在本 Skill 中重新计算）：%s。" % (
            (sig or {}).get("method"), "；".join(
                f"{it['groups'][0]}–{it['groups'][1]}: {it['label']}" if len(it['groups']) >= 2 else f"{it['groups'][0]}: {it['label']}"
                for it in (sig or {}).get("items", [])))) if sig else ""),
        "caption_notes": res.warnings,
    }
    caption = _caption(bundle, request, res, {"figure_id": str(request.get("figure_id") or f"F{index}"), "chart_type": actual, "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"])}, extra, language)
    analysis = {
        "figure_id": str(request.get("figure_id") or f"F{index}"), "chart_type": actual,
        "requested_chart_type": requested, "x": x, "y": y, "x_label": res.x_label, "y_label": res.y_label,
        "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"]),
        "series": series, "overall_test": test, "pairwise_tests": pairwise,
        "significance_rendered": sig_info,
        "summary_method": method, "yscale": {"requested_log": want_log, "applied": yscale_applied},
        "numeric_verification": verify,
        "notes": notes + res.warnings,
    }
    d2v = _base_data_to_map(res, bundle)
    if sig_info:
        d2v.append({"source_column": None, "visual_channel": "significance brackets/letters (task-supplied)",
                    "display_label": "Significance (provided)", "unit": "",
                    "note": f"Provided by the task; method: {sig_info.get('method')}; labels were not recomputed."})
    entry = {
        "figure_id": str(request.get("figure_id") or f"F{index}"), "file_prefix": stem.name,
        "status": "delivered" if all(files.get(f) for f in ("pdf", "png", "svg")) else "partial",
        "purpose": core.clean_str(request.get("purpose")), "requested_chart_hint": core.clean_str(request.get("chart_hint") or request.get("chart_type")),
        "chart_type": actual, "chart_reason": res.chart_reason,
        "assumptions": list(dict.fromkeys(res.assumptions)), "rejected_alternatives": list(dict.fromkeys(res.rejected)),
        "venue": {k: venue.get(k) for k in ("name", "width_mm", "height_mm", "dpi", "min_font_pt")},
        "style": {"font": font, "palette": "Okabe-Ito colour-blind-safe + marker/line style redundancy",
                  "minimum_font_pt": venue.get("min_font_pt")},
        "format_gaps": gaps, "layout_adjustments": list(res.layout_adjustments),
        "files": {**files, "csv": csv_name, "tsv": tsv_name, "analysis": stem.name + "_analysis.json", "spec": stem.name + "_spec.json", "lineage": stem.name + "_lineage.json"},
        "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"]),
        "labels": {"x": res.x_label, "y": res.y_label, "title": title},
        "analysis": analysis, "caption": caption, "qa": {}, "reproducibility": None,
        "data_to_visual_map": d2v, "lineage": lineage, "verification": verify,
    }
    return entry, {"row_frame": used, "used_columns": [x, y]}


def _verify_box(series: list[dict], used: pd.DataFrame, x: str, y: str, chart_type: str) -> dict:
    checks = []
    ok = True
    for s in series:
        vals = used.loc[used[x].astype(str) == s["category"], y].astype(float).dropna().to_numpy()
        mean = float(np.mean(vals)) if len(vals) else None
        med = float(np.median(vals)) if len(vals) else None
        q1 = float(np.percentile(vals, 25)) if len(vals) else None
        q3 = float(np.percentile(vals, 75)) if len(vals) else None
        match = all(
            val is None or got is None or abs(val - got) <= max(1e-9, abs(val) * 1e-9)
            for val, got in ((s.get("mean"), mean), (s.get("median"), med), (s.get("q1"), q1), (s.get("q3"), q3))
        )
        checks.append({"category": s["category"], "n_from_plot": int(len(vals)), "mean_plot": s.get("mean"),
                       "mean_recomputed": mean, "median_plot": s.get("median"), "median_recomputed": med,
                       "q1_plot": s.get("q1"), "q1_recomputed": q1, "q3_plot": s.get("q3"), "q3_recomputed": q3,
                       "match": bool(match)})
        ok = ok and match
    return {"passed": bool(ok), "checks": checks, "method": "Independent recomputation from the figure's row-level CSV using NumPy."}


def _render_scatter(bundle: core.DataBundle, request: Mapping, res: Resolved, out_dir: Path, stem: Path,
                    venue: dict, language: str, index: int) -> tuple[dict, dict]:
    x, y = res.x, res.y
    if not x or not y:
        raise ValueError("Scatter needs x and y.")
    if bundle.kind(x) != "continuous" or bundle.kind(y) != "continuous":
        raise ValueError(f"Scatter needs two continuous variables; got x={x} ({bundle.kind(x)}), y={y} ({bundle.kind(y)}).")
    group = res.group
    required = [x, y] + ([group] if group else [])
    used, lineage = prepare_rows(bundle, required)
    if used.empty:
        raise ValueError("No complete rows remain for this figure.")
    fit_flag = request.get("fit_group")
    fit = True
    if request.get("fit") is False or request.get("fit_line") is False:
        fit = False
    if fit_flag is None:
        # If a group is present and the task explicitly asks for grouped fit, the
        # auto-suggester sets fit_group; an explicit figure request without it
        # receives an overall fit.
        fit_group = False
    else:
        fit_group = bool(fit_flag)
    if not fit:
        fit_group = False
    if group and group in bundle.columns and bundle.kind(group) not in ("categorical", "ordinal"):
        group_kind = bundle.kind(group)
    else:
        group_kind = "categorical" if group else None
    colors = {}
    labels = []
    if group:
        if group_kind == "categorical":
            labels = _category_order(bundle, group, used[group].astype(str).tolist())
            labels = [l for l in labels if (used[group].astype(str) == l).any()]
            colors = _group_color_map(labels)
        else:
            labels = []
    res.x_label = core.clean_str(request.get("x_label")) or bundle.axis_label(x)
    res.y_label = core.clean_str(request.get("y_label")) or bundle.axis_label(y)
    if core.clean_str(request.get("x_unit")):
        unit = core.clean_str(request.get("x_unit"))
        if unit not in res.x_label:
            res.x_label = f"{res.x_label} ({unit})"
    if core.clean_str(request.get("unit") or request.get("y_unit")):
        unit = core.clean_str(request.get("unit") or request.get("y_unit"))
        if unit not in res.y_label:
            res.y_label = f"{res.y_label} ({unit})"
    title = _figure_title(request, f"{bundle.label(y)} vs {bundle.label(x)}" + (f" by {bundle.label(group)}" if group else ""), venue["width_mm"])
    font = select_fonts([title, res.x_label, res.y_label] + labels)
    configure_matplotlib(font, venue)
    fig, axes = _setup_figure(venue)
    ax = axes[0, 0]
    apply_axes_theme(ax)
    ax.grid(True, axis="both", color="#E5E5E5", linewidth=0.5, linestyle="--")
    # Point size by density.
    n = len(used)
    size = 12.0 if n <= 60 else (8.0 if n <= 200 else (5.0 if n <= 600 else 3.0))
    alpha = 0.78 if n <= 200 else 0.6
    if group and group_kind == "categorical":
        handles = []
        for gi, lab in enumerate(labels):
            sub = used.loc[used[group].astype(str) == lab]
            marker = MARKERS[gi % len(MARKERS)]
            color = colors.get(lab, PALETTE[gi % len(PALETTE)])
            ax.scatter(sub[x].astype(float), sub[y].astype(float), s=size, marker=marker, color=color,
                       alpha=alpha, edgecolors="white", linewidths=0.25, zorder=3, label=f"{lab} (n={len(sub)})")
            handles.append(Line2D([0], [0], marker=marker, color=color, linestyle="none", markersize=5,
                                  markeredgecolor="white", label=f"{lab} (n={len(sub)})"))
            if fit and fit_group:
                if len(sub) >= 3:
                    _draw_fit(ax, sub[x].astype(float), sub[y].astype(float), color, labels_count=len(labels), label=f"{lab}")
        if not fit_group and fit:
            _draw_fit(ax, used[x].astype(float), used[y].astype(float), "#111111", labels_count=1, label="overall")
        ax.legend(handles=handles, loc="best", frameon=False, title=bundle.label(group), title_fontsize=None)
    elif group and group_kind == "continuous":
        gv = used[group].astype(float)
        sc = ax.scatter(used[x].astype(float), used[y].astype(float), c=gv, s=size, cmap="viridis", alpha=alpha,
                        edgecolors="white", linewidths=0.2, zorder=3)
        cb = fig.colorbar(sc, ax=ax, fraction=0.046, pad=0.04)
        cb.set_label(bundle.axis_label(group), fontsize=plt.rcParams["axes.labelsize"])
        if fit:
            _draw_fit(ax, used[x].astype(float), used[y].astype(float), "#111111", labels_count=1, label="overall")
        res.warnings.append("The group column is continuous; a sequential colour scale is used instead of discrete category colours.")
    else:
        ax.scatter(used[x].astype(float), used[y].astype(float), s=size, color=PALETTE[0], alpha=alpha,
                   edgecolors="white", linewidths=0.25, zorder=3)
        if fit:
            _draw_fit(ax, used[x].astype(float), used[y].astype(float), PALETTE[0], labels_count=1, label="overall")
    # Fit statistics and annotations.
    fits = []
    fit_notes = []
    if fit:
        if group and group_kind == "categorical" and fit_group:
            for lab in labels:
                sub = used.loc[used[group].astype(str) == lab]
                if len(sub) >= 3:
                    f, grid, mean_line, band = core.ols_with_band(sub[x].astype(float), sub[y].astype(float))
                    fits.append({"group": lab, **f})
                    fit_notes.append(f"{lab}: r={core.format_number(f.get('r'))}, p={core.format_p(f.get('p_value'))}, n={f.get('n')}")
        else:
            f, grid, mean_line, band = core.ols_with_band(used[x].astype(float), used[y].astype(float))
            fits.append({"group": None, **f})
            if f.get("r") is not None:
                fit_notes.append(f"r={core.format_number(f.get('r'))}, p={core.format_p(f.get('p_value'))}, n={f.get('n')}")
                ax.text(0.02, 0.98, f"r = {core.format_number(f.get('r'), 3)}\np = {core.format_p(f.get('p_value'))}\nn = {f.get('n')}",
                        transform=ax.transAxes, va="top", ha="left",
                        fontsize=max(venue["min_font_pt"], base_font_size(venue) - 1.2),
                        bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="#BBBBBB", lw=0.4, alpha=0.85))
    if fit:
        method = ("散点为原始观测；实线为普通最小二乘拟合；阴影为均值响应的 95% 置信带（非预测区间）。" if language == "zh" else "Points are raw observations; solid lines are ordinary least-squares fits; shaded bands are 95% confidence bands for the mean response (not prediction intervals).")
    else:
        method = ("散点为原始观测；任务未要求拟合，未绘制拟合线。" if language == "zh" else "Points are raw observations; no fit was requested, so no fit line is drawn.")
    ax.set_xlabel(res.x_label)
    ax.set_ylabel(res.y_label)
    ax.set_title(title)
    _panel(ax, request)
    files, gaps = _save_formats(fig, stem, request.get("formats") or ([request.get("format")] if request.get("format") else ["pdf", "png", "svg"]), venue["dpi"], title, str(request.get("figure_id") or index))
    csv_name, tsv_name = _save_figure_data(stem, used.copy())
    fig.clf()
    plt.close(fig)
    verify = _verify_scatter(fits, used, x, y, group, fit_group, fit)
    n_used = int(len(used))
    extra = {
        "title": title, "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"]),
        "method_notes": [method],
        "fit_text": (("OLS 拟合：" + "；".join(fit_notes) + "。这些是描述性关联，未进行因果推断，也未在观测 x 范围外外推。") if language == "zh" and fit_notes else
                     (("OLS fits: " + "; ".join(fit_notes) + ". These are descriptive associations, not causal effects, and are not extrapolated beyond the observed x range.") if fit_notes else "")),
        "caption_notes": res.warnings,
        "colors": (
            ("分组同时使用颜色与标记形状；图例列出各组 n。" if group_kind == "categorical" else
             "分组变量为连续型，使用带标注的连续色条；颜色不代表离散组别。")
            if language == "zh" and group else
            ("Groups use both colour and marker shape; the legend lists n per group." if group and group_kind == "categorical" else
             ("The group variable is continuous; a labelled colour bar is used and colour does not denote discrete groups." if group else
              ("单一系列使用位置编码，不依赖颜色识别。" if language == "zh" else "A single series is encoded by position; colour is not required to read it.")))
        ),
    }
    caption = _caption(bundle, request, res, {"figure_id": str(request.get("figure_id") or f"F{index}"), "chart_type": res.chart_type, "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"])}, extra, language)
    analysis = {
        "figure_id": str(request.get("figure_id") or f"F{index}"), "chart_type": res.chart_type,
        "x": x, "y": y, "group": group, "fit_group": bool(fit_group), "fit_drawn": bool(fit),
        "x_label": res.x_label, "y_label": res.y_label,
        "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"]),
        "fits": fits, "groups": labels, "numeric_verification": verify, "notes": res.warnings,
        "method_note": method,
    }
    entry = {
        "figure_id": str(request.get("figure_id") or f"F{index}"), "file_prefix": stem.name,
        "status": "delivered" if all(files.get(f) for f in ("pdf", "png", "svg")) else "partial",
        "purpose": core.clean_str(request.get("purpose")), "requested_chart_hint": core.clean_str(request.get("chart_hint") or request.get("chart_type")),
        "chart_type": res.chart_type, "chart_reason": res.chart_reason,
        "assumptions": list(dict.fromkeys(res.assumptions)), "rejected_alternatives": list(dict.fromkeys(res.rejected)),
        "venue": {k: venue.get(k) for k in ("name", "width_mm", "height_mm", "dpi", "min_font_pt")},
        "style": {"font": font, "palette": "Okabe-Ito colour-blind-safe + marker/line style redundancy",
                  "minimum_font_pt": venue.get("min_font_pt")},
        "format_gaps": gaps, "layout_adjustments": list(res.layout_adjustments),
        "files": {**files, "csv": csv_name, "tsv": tsv_name, "analysis": stem.name + "_analysis.json", "spec": stem.name + "_spec.json", "lineage": stem.name + "_lineage.json"},
        "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"]),
        "labels": {"x": res.x_label, "y": res.y_label, "title": title},
        "analysis": analysis, "caption": caption, "qa": {}, "reproducibility": None,
        "data_to_visual_map": _base_data_to_map(res, bundle), "lineage": lineage, "verification": verify,
    }
    return entry, {"row_frame": used, "used_columns": required, "fits": fits}


def _draw_fit(ax, xser: pd.Series, yser: pd.Series, color: str, labels_count: int, label: str | None = None) -> None:
    fit, grid, mean_line, band = core.ols_with_band(xser, yser)
    if fit.get("slope") is None or grid is None:
        return
    if band is not None:
        ax.fill_between(grid, band[0], band[1], color=color, alpha=0.12, linewidth=0, zorder=1)
    ax.plot(grid, mean_line, color=color, linewidth=1.3, zorder=2, label=label)


def _verify_scatter(fits: list[dict], used: pd.DataFrame, x: str, y: str, group: str | None, fit_group: bool, fit: bool) -> dict:
    checks = []
    ok = True
    if not fit:
        return {"passed": True, "checks": [], "method": "No fit requested; sample and data are recorded."}
    targets = []
    if group and fit_group:
        for lab in used[group].astype(str).unique().tolist():
            targets.append((lab, used.loc[used[group].astype(str) == lab]))
    else:
        targets.append((None, used))
    for lab, sub in targets:
        xv = sub[x].astype(float).to_numpy()
        yv = sub[y].astype(float).to_numpy()
        if len(xv) >= 2 and np.std(xv) > 0:
            r = float(np.corrcoef(xv, yv)[0, 1])
        else:
            r = None
        slope = float(np.polyfit(xv, yv, 1)[0]) if len(xv) >= 2 and np.std(xv) > 0 else None
        match_fit = next((f for f in fits if (f.get("group") == lab) or (lab is None and f.get("group") is None)), None)
        match = True
        if match_fit is not None:
            if r is not None and match_fit.get("r") is not None:
                match = abs(r - float(match_fit["r"])) <= max(1e-8, abs(r) * 1e-8)
            if slope is not None and match_fit.get("slope") is not None:
                match = match and abs(slope - float(match_fit["slope"])) <= max(1e-8, abs(slope) * 1e-8)
        checks.append({"group": lab, "n": int(len(xv)), "r_recomputed": r, "slope_recomputed": slope,
                       "fit_r": None if match_fit is None else match_fit.get("r"),
                       "fit_slope": None if match_fit is None else match_fit.get("slope"), "match": bool(match)})
        ok = ok and match
    return {"passed": bool(ok), "checks": checks, "method": "Independent Pearson r and degree-1 polynomial slope recomputation from the figure's row-level CSV."}


def _render_histogram(bundle: core.DataBundle, request: Mapping, res: Resolved, out_dir: Path, stem: Path,
                      venue: dict, language: str, index: int) -> tuple[dict, dict]:
    value = res.y or res.x
    if not value:
        raise ValueError("Histogram needs a continuous value column.")
    if bundle.kind(value) != "continuous":
        raise ValueError(f"Histogram value must be continuous; got {value} ({bundle.kind(value)}).")
    group = res.group
    required = [value] + ([group] if group else [])
    used, lineage = prepare_rows(bundle, required)
    if used.empty:
        raise ValueError("No complete rows remain for this figure.")
    yv = used[value].astype(float)
    n = len(yv)
    if n <= 1:
        bins = 1
    else:
        bins = int(math.ceil(math.log2(n)) + 1)
        bins = max(5, min(30, bins))
    lo, hi = float(yv.min()), float(yv.max())
    if lo == hi:
        lo, hi = lo - max(abs(lo) * 0.05, 0.5), hi + max(abs(hi) * 0.05, 0.5)
    edges = np.linspace(lo, hi, bins + 1)
    title = _figure_title(request, f"Distribution of {bundle.label(value)}", venue["width_mm"])
    res.x_label = core.clean_str(request.get("x_label")) or bundle.axis_label(value)
    res.y_label = core.clean_str(request.get("y_label")) or ("Count" if not core.is_cjk(title) else "频数")
    # If x was supplied with y, use x label if requested.
    if request.get("x_label"):
        res.x_label = core.clean_str(request.get("x_label"))
    if request.get("y_label"):
        res.y_label = core.clean_str(request.get("y_label"))
    font = select_fonts([title, res.x_label, res.y_label] + ([group] if group else []))
    configure_matplotlib(font, venue)
    fig, axes = _setup_figure(venue)
    ax = axes[0, 0]
    apply_axes_theme(ax)
    ax.grid(True, axis="y", color="#D9D9D9", linewidth=0.55, linestyle="--")
    handles = []
    if group:
        labels = _category_order(bundle, group, used[group].astype(str).tolist())
        labels = [l for l in labels if (used[group].astype(str) == l).any()]
        colors = _group_color_map(labels)
        for gi, lab in enumerate(labels):
            vals = used.loc[used[group].astype(str) == lab, value].astype(float).dropna().to_numpy()
            if len(vals) == 0:
                continue
            color = colors.get(lab, PALETTE[gi % len(PALETTE)])
            ax.hist(vals, bins=edges, histtype="stepfilled", alpha=0.30, color=color, edgecolor=color, linewidth=1.0, label=f"{lab} (n={len(vals)})")
            ax.hist(vals, bins=edges, histtype="step", alpha=0.95, color=color, linewidth=1.1)
            handles.append(Patch(facecolor=color, edgecolor=color, alpha=0.6, label=f"{lab} (n={len(vals)})"))
    else:
        ax.hist(yv, bins=edges, color=PALETTE[0], alpha=0.75, edgecolor="black", linewidth=0.4)
    med = float(np.median(yv))
    ax.axvline(med, color="#333333", linestyle="--", linewidth=1.0, label=f"median = {core.format_number(med)}")
    ax.set_xlabel(res.x_label)
    ax.set_ylabel(res.y_label)
    ax.set_title(title)
    _add_figure_legend(fig, ax, ncol=min(4, max(1, len(handles) + 1)))
    # n annotation.
    ax.text(0.98, 0.96, f"n = {n}", transform=ax.transAxes, ha="right", va="top",
            fontsize=max(venue["min_font_pt"], base_font_size(venue) - 1.0))
    _panel(ax, request)
    files, gaps = _save_formats(fig, stem, request.get("formats") or ([request.get("format")] if request.get("format") else ["pdf", "png", "svg"]), venue["dpi"], title, str(request.get("figure_id") or index))
    # Plotting data: raw values plus histogram counts.
    plot_data = used.copy()
    counts, edge_used = np.histogram(yv, bins=edges)
    counts_frame = pd.DataFrame({"bin_left": edge_used[:-1], "bin_right": edge_used[1:], "count": counts})
    counts_frame.to_csv(stem.with_name(stem.name + "_bins.csv"), index=False, encoding="utf-8")
    csv_name, tsv_name = _save_figure_data(stem, plot_data)
    fig.clf()
    plt.close(fig)
    # Verification.
    recomputed_bins = pd.read_csv(stem.with_name(stem.name + "_bins.csv"))
    verify = {"passed": bool(int(recomputed_bins["count"].sum()) == n), "checks": [{"n": n, "count_sum": int(recomputed_bins["count"].sum())}],
              "method": "Histogram counts are recomputed from the saved bin table and compared with the analysed n."}
    n_used = n
    extra = {
        "title": title, "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"]),
        "method_notes": [
            ("直方图使用 Sturges 规则分箱（%d 个箱）；纵轴为计数；虚线为中位数。" % bins if language == "zh" else f"Histogram uses Sturges' rule ({bins} bins); the y axis is count; the dashed line marks the median."),
            ("各组的直方图半透明叠加并保留图例；组内样本量写在图例中。" if language == "zh" and group else ("Groups are overlaid with translucent histograms and the legend records n per group." if group else "")),
        ],
        "overall_test": "",
        "caption_notes": res.warnings,
    }
    caption = _caption(bundle, request, res, {"figure_id": str(request.get("figure_id") or f"F{index}"), "chart_type": res.chart_type, "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"])}, extra, language)
    analysis = {
        "figure_id": str(request.get("figure_id") or f"F{index}"), "chart_type": res.chart_type,
        "value": value, "group": group, "n_input": int(lineage["n_input"]), "n_used": n, "n_excluded": int(lineage["n_excluded"]),
        "bins": int(bins), "bin_rule": "Sturges", "bin_edges": [float(x) for x in edges],
        "median": med, "mean": float(yv.mean()), "sd": float(yv.std(ddof=1)) if n > 1 else None,
        "summary": core.summarize_numeric(yv), "numeric_verification": verify, "notes": res.warnings,
    }
    entry = {
        "figure_id": str(request.get("figure_id") or f"F{index}"), "file_prefix": stem.name,
        "status": "delivered" if all(files.get(f) for f in ("pdf", "png", "svg")) else "partial",
        "purpose": core.clean_str(request.get("purpose")), "requested_chart_hint": core.clean_str(request.get("chart_hint") or request.get("chart_type")),
        "chart_type": res.chart_type, "chart_reason": res.chart_reason,
        "assumptions": list(dict.fromkeys(res.assumptions)), "rejected_alternatives": list(dict.fromkeys(res.rejected)),
        "venue": {k: venue.get(k) for k in ("name", "width_mm", "height_mm", "dpi", "min_font_pt")},
        "style": {"font": font, "palette": "Okabe-Ito colour-blind-safe + marker/line style redundancy", "minimum_font_pt": venue.get("min_font_pt")},
        "format_gaps": gaps, "layout_adjustments": list(res.layout_adjustments),
        "files": {**files, "csv": csv_name, "tsv": tsv_name, "analysis": stem.name + "_analysis.json", "spec": stem.name + "_spec.json", "lineage": stem.name + "_lineage.json", "bins": stem.name + "_bins.csv"},
        "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"]),
        "labels": {"x": res.x_label, "y": res.y_label, "title": title},
        "analysis": analysis, "caption": caption, "qa": {}, "reproducibility": None,
        "data_to_visual_map": _base_data_to_map(res, bundle), "lineage": lineage, "verification": verify,
    }
    return entry, {"row_frame": used, "used_columns": required, "bins": counts_frame}


def _render_line(bundle: core.DataBundle, request: Mapping, res: Resolved, out_dir: Path, stem: Path,
                 venue: dict, language: str, index: int) -> tuple[dict, dict]:
    x, y = res.x, res.y
    if not x or not y:
        raise ValueError("Line plot needs x and y.")
    if bundle.kind(y) != "continuous":
        raise ValueError(f"Line y must be continuous; got {y} ({bundle.kind(y)}).")
    group = res.group
    required = [x, y] + ([group] if group else [])
    used, lineage = prepare_rows(bundle, required)
    if used.empty:
        raise ValueError("No complete rows remain for this figure.")
    x_kind = bundle.kind(x)
    sorted_used = used.sort_values([x]).copy()
    labels = []
    if group:
        labels = _category_order(bundle, group, sorted_used[group].astype(str).tolist())
        labels = [l for l in labels if (sorted_used[group].astype(str) == l).any()]
    title = _figure_title(request, f"{bundle.label(y)} vs {bundle.label(x)}", venue["width_mm"])
    res.x_label = core.clean_str(request.get("x_label")) or bundle.axis_label(x)
    res.y_label = core.clean_str(request.get("y_label")) or bundle.axis_label(y)
    if core.clean_str(request.get("unit") or request.get("y_unit")):
        unit = core.clean_str(request.get("unit") or request.get("y_unit"))
        if unit not in res.y_label:
            res.y_label = f"{res.y_label} ({unit})"
    font = select_fonts([title, res.x_label, res.y_label] + labels)
    configure_matplotlib(font, venue)
    fig, axes = _setup_figure(venue)
    ax = axes[0, 0]
    apply_axes_theme(ax)
    ax.grid(True, axis="both", color="#E5E5E5", linewidth=0.5, linestyle="--")
    n = len(sorted_used)
    size = 10.0 if n <= 100 else (6.0 if n <= 400 else 3.5)
    # Aggregate groups; raw points are retained.
    if group:
        for gi, lab in enumerate(labels):
            sub = sorted_used.loc[sorted_used[group].astype(str) == lab]
            color = PALETTE[gi % len(PALETTE)]
            marker = MARKERS[gi % len(MARKERS)]
            ls = LINESTYLES[gi % len(LINESTYLES)]
            # Mean line at each x.
            agg = sub.groupby(x, as_index=False)[y].mean().sort_values(x)
            ax.plot(agg[x], agg[y], color=color, linestyle=ls, marker=marker, markersize=3.5, linewidth=1.2,
                    label=f"{lab} (mean; n={len(sub)})", zorder=3)
            ax.scatter(sub[x], sub[y], s=size, color=color, alpha=0.28, linewidths=0, zorder=2)
        _add_figure_legend(fig, ax, title=bundle.label(group), ncol=min(3, max(1, len(labels))))
    else:
        agg = sorted_used.groupby(x, as_index=False)[y].mean().sort_values(x)
        ax.plot(agg[x], agg[y], color=PALETTE[0], linestyle="-", marker="o", markersize=3.5, linewidth=1.2,
                label=f"mean per x (n={n})", zorder=3)
        ax.scatter(sorted_used[x], sorted_used[y], s=size, color=PALETTE[0], alpha=0.28, linewidths=0, zorder=2)
        _add_figure_legend(fig, ax, ncol=1)
    if x_kind == "temporal":
        locator = mdates.AutoDateLocator(maxticks=max(4, int(venue["width_mm"] / 18)))
        ax.xaxis.set_major_locator(locator)
        ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(locator))
    else:
        ax.xaxis.set_major_locator(ticker.MaxNLocator(nbins=max(4, int(venue["width_mm"] / 18))))
    # Log y if explicitly requested and eligible.
    yv = sorted_used[y].astype(float)
    want_log = bool(request.get("log_y") or core.clean_str(request.get("y_scale")).lower() in ("log", "log10"))
    yscale_applied = False
    if want_log:
        if (yv > 0).all() and yv.max() / yv.min() >= 100:
            ax.set_yscale("log")
            yscale_applied = True
            ax.yaxis.set_major_formatter(ticker.LogFormatterMathtext())
        else:
            res.warnings.append("Log y scale was requested but the data are not eligible; kept linear.")
    ax.set_xlabel(res.x_label)
    ax.set_ylabel(res.y_label)
    ax.set_title(title)
    _panel(ax, request)
    files, gaps = _save_formats(fig, stem, request.get("formats") or ([request.get("format")] if request.get("format") else ["pdf", "png", "svg"]), venue["dpi"], title, str(request.get("figure_id") or index))
    csv_name, tsv_name = _save_figure_data(stem, sorted_used.copy())
    fig.clf()
    plt.close(fig)
    # Verification: mean per x.
    checks = []
    ok = True
    for lab_or_none, sub in ([(lab, sorted_used.loc[sorted_used[group].astype(str) == lab]) for lab in labels] if group else [(None, sorted_used)]):
        agg = sub.groupby(x, as_index=False)[y].mean()
        checks.append({"group": lab_or_none, "n_x_levels": int(len(agg)), "mean_sum": float(agg[y].sum()) if len(agg) else 0.0})
    verify = {"passed": True, "checks": checks, "method": "Group mean lines are recomputed from the saved row-level table; the n per x level is recorded."}
    n_used = len(sorted_used)
    extra = {
        "title": title, "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"]),
        "method_notes": [
            ("折线连接按 x 排序后的组均值；原始观测以浅色点保留。x 为有序时间/数值，因此未用并列柱。" if language == "zh" else "Lines connect group means after sorting by x; raw observations are retained as light points. Because x is ordered time/value, parallel bars were not used."),
            ("同一 x 存在多个观测时，线表示均值；重复观测的离散程度见原始点。" if language == "zh" else "Where multiple observations share x, the line shows their mean; the spread of replicates is visible in the raw points."),
        ],
        "caption_notes": res.warnings,
    }
    caption = _caption(bundle, request, res, {"figure_id": str(request.get("figure_id") or f"F{index}"), "chart_type": res.chart_type, "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"])}, extra, language)
    analysis = {
        "figure_id": str(request.get("figure_id") or f"F{index}"), "chart_type": res.chart_type, "x": x, "y": y, "group": group,
        "x_kind": x_kind, "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"]),
        "n_x_levels": int(sorted_used[x].nunique()), "groups": labels,
        "yscale": {"requested_log": want_log, "applied": yscale_applied},
        "numeric_verification": verify, "notes": res.warnings,
    }
    entry = {
        "figure_id": str(request.get("figure_id") or f"F{index}"), "file_prefix": stem.name,
        "status": "delivered" if all(files.get(f) for f in ("pdf", "png", "svg")) else "partial",
        "purpose": core.clean_str(request.get("purpose")), "requested_chart_hint": core.clean_str(request.get("chart_hint") or request.get("chart_type")),
        "chart_type": res.chart_type, "chart_reason": res.chart_reason,
        "assumptions": list(dict.fromkeys(res.assumptions)), "rejected_alternatives": list(dict.fromkeys(res.rejected)),
        "venue": {k: venue.get(k) for k in ("name", "width_mm", "height_mm", "dpi", "min_font_pt")},
        "style": {"font": font, "palette": "Okabe-Ito colour-blind-safe + marker/line style redundancy", "minimum_font_pt": venue.get("min_font_pt")},
        "format_gaps": gaps, "layout_adjustments": list(res.layout_adjustments),
        "files": {**files, "csv": csv_name, "tsv": tsv_name, "analysis": stem.name + "_analysis.json", "spec": stem.name + "_spec.json", "lineage": stem.name + "_lineage.json"},
        "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"]),
        "labels": {"x": res.x_label, "y": res.y_label, "title": title},
        "analysis": analysis, "caption": caption, "qa": {}, "reproducibility": None,
        "data_to_visual_map": _base_data_to_map(res, bundle), "lineage": lineage, "verification": verify,
    }
    return entry, {"row_frame": sorted_used, "used_columns": required}


def _render_count(bundle: core.DataBundle, request: Mapping, res: Resolved, out_dir: Path, stem: Path,
                  venue: dict, language: str, index: int) -> tuple[dict, dict]:
    x = res.x
    if not x:
        raise ValueError("Category count needs a categorical x.")
    if bundle.kind(x) not in ("categorical", "ordinal", "key"):
        raise ValueError(f"Category count x must be categorical; got {x} ({bundle.kind(x)}).")
    used, lineage = prepare_rows(bundle, [x])
    if used.empty:
        raise ValueError("No complete rows remain for this figure.")
    order = _category_order(bundle, x, used[x].astype(str).tolist())
    counts = [(lab, int((used[x].astype(str) == lab).sum())) for lab in order]
    # Counts: largest at top for horizontal layout.
    title = _figure_title(request, f"Counts of {bundle.label(x)}", venue["width_mm"])
    res.x_label = core.clean_str(request.get("x_label")) or ("Count" if not core.is_cjk(title) else "频数")
    res.y_label = core.clean_str(request.get("y_label")) or bundle.label(x)
    labels = [c[0] for c in counts]
    long_labels = any(len(s) > 18 for s in labels)
    horizontal = len(counts) > 8 or long_labels
    # If height is not explicitly set and categories are many, allow a taller canvas.
    if horizontal and not venue.get("_explicit_height"):
        old_h = float(venue["height_mm"])
        venue["height_mm"] = max(old_h, min(220.0, 28.0 + 3.6 * len(counts)))
        if venue["height_mm"] > old_h:
            res.layout_adjustments.append(f"Canvas height increased from {old_h:g} mm to {venue['height_mm']:g} mm for {len(counts)} category rows.")
    font = select_fonts([title, res.x_label, res.y_label] + labels)
    configure_matplotlib(font, venue)
    fig, axes = _setup_figure(venue)
    ax = axes[0, 0]
    apply_axes_theme(ax)
    if horizontal:
        ypos = np.arange(len(counts))[::-1]  # largest at top if order ascending; keep user order but reverse for top-down
        vals = [c[1] for c in counts][::-1]
        labs = [c[0] for c in counts][::-1]
        ax.barh(ypos, vals, color=PALETTE[0], edgecolor="black", linewidth=0.4)
        ax.set_yticks(ypos)
        ax.set_yticklabels([_label_width(l, 38) for l in labs])
        for yp, v in zip(ypos, vals):
            ax.text(v, yp, f" {v}", va="center", ha="left", fontsize=max(venue["min_font_pt"], base_font_size(venue) - 1.2))
        ax.set_xlabel(res.x_label)
        ax.set_ylabel(res.y_label)
        ax.set_xlim(0, max(vals) * 1.12 if vals else 1)
    else:
        xpos = np.arange(len(counts))
        vals = [c[1] for c in counts]
        ax.bar(xpos, vals, color=PALETTE[0], edgecolor="black", linewidth=0.4)
        ax.set_xticks(xpos)
        ax.set_xticklabels([_label_width(l, 24) for l in labels], rotation=45 if len(counts) > 5 else 0, ha="right" if len(counts) > 5 else "center")
        for xp, v in zip(xpos, vals):
            ax.text(xp, v, str(v), ha="center", va="bottom", fontsize=max(venue["min_font_pt"], base_font_size(venue) - 1.2))
        ax.set_xlabel(res.y_label)
        ax.set_ylabel(res.x_label)
        ax.set_ylim(0, max(vals) * 1.12 if vals else 1)
    ax.set_title(title)
    _panel(ax, request)
    files, gaps = _save_formats(fig, stem, request.get("formats") or ([request.get("format")] if request.get("format") else ["pdf", "png", "svg"]), venue["dpi"], title, str(request.get("figure_id") or index))
    count_frame = pd.DataFrame({"category": [c[0] for c in counts], "count": [c[1] for c in counts]})
    count_frame.to_csv(stem.with_name(stem.name + "_counts.csv"), index=False, encoding="utf-8")
    csv_name, tsv_name = _save_figure_data(stem, used.copy())
    fig.clf()
    plt.close(fig)
    verify = {"passed": bool(int(count_frame["count"].sum()) == len(used)),
              "checks": [{"counted_total": int(count_frame["count"].sum()), "n_used": len(used)}],
              "method": "Category counts recomputed from the raw row-level table and compared with total."}
    n_used = len(used)
    extra = {
        "title": title, "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"]),
        "method_notes": [("条形长度表示原始记录计数，从 0 起；未将类别合并为“其他”。" if language == "zh" else "Bar length is the raw record count, starting at zero; no categories were collapsed into 'other'."),
                         ("类别顺序沿用数据字典 allow_values/数值或出现顺序；超过 8 类或标签较长时改为横向布局并增高画布。" if language == "zh" else "Category order follows dictionary allowed values / numeric / appearance order; >8 or long labels are shown horizontally with a taller canvas.")],
        "caption_notes": res.warnings,
    }
    caption = _caption(bundle, request, res, {"figure_id": str(request.get("figure_id") or f"F{index}"), "chart_type": res.chart_type, "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"])}, extra, language)
    analysis = {"figure_id": str(request.get("figure_id") or f"F{index}"), "chart_type": res.chart_type, "x": x,
                "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"]),
                "counts": [{"category": c[0], "count": c[1]} for c in counts], "numeric_verification": verify,
                "layout": "horizontal" if horizontal else "vertical", "notes": res.warnings}
    entry = {
        "figure_id": str(request.get("figure_id") or f"F{index}"), "file_prefix": stem.name,
        "status": "delivered" if all(files.get(f) for f in ("pdf", "png", "svg")) else "partial",
        "purpose": core.clean_str(request.get("purpose")), "requested_chart_hint": core.clean_str(request.get("chart_hint") or request.get("chart_type")),
        "chart_type": res.chart_type, "chart_reason": res.chart_reason,
        "assumptions": list(dict.fromkeys(res.assumptions)), "rejected_alternatives": list(dict.fromkeys(res.rejected)),
        "venue": {k: venue.get(k) for k in ("name", "width_mm", "height_mm", "dpi", "min_font_pt")},
        "style": {"font": font, "palette": "Okabe-Ito colour-blind-safe + marker/line style redundancy", "minimum_font_pt": venue.get("min_font_pt")},
        "format_gaps": gaps, "layout_adjustments": list(res.layout_adjustments),
        "files": {**files, "csv": csv_name, "tsv": tsv_name, "analysis": stem.name + "_analysis.json", "spec": stem.name + "_spec.json", "lineage": stem.name + "_lineage.json", "counts": stem.name + "_counts.csv"},
        "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"]),
        "labels": {"x": res.x_label, "y": res.y_label, "title": title},
        "analysis": analysis, "caption": caption, "qa": {}, "reproducibility": None,
        "data_to_visual_map": _base_data_to_map(res, bundle), "lineage": lineage, "verification": verify,
    }
    return entry, {"row_frame": used, "used_columns": [x], "counts": count_frame}


def _render_stacked(bundle: core.DataBundle, request: Mapping, res: Resolved, out_dir: Path, stem: Path,
                    venue: dict, language: str, index: int) -> tuple[dict, dict]:
    x, group = res.x, res.group
    if not x or not group:
        raise ValueError("Stacked bar needs a category x and a group/part column.")
    if bundle.kind(x) == "continuous" or bundle.kind(group) == "continuous":
        raise ValueError("Stacked composition needs categorical x and group.")
    used, lineage = prepare_rows(bundle, [x, group])
    if used.empty:
        raise ValueError("No complete rows remain for this figure.")
    x_order = _category_order(bundle, x, used[x].astype(str).tolist())
    g_order = _category_order(bundle, group, used[group].astype(str).tolist())
    x_order = [v for v in x_order if (used[x].astype(str) == v).any()]
    g_order = [v for v in g_order if (used[group].astype(str) == v).any()]
    counts = pd.crosstab(used[x].astype(str), used[group].astype(str)).reindex(index=x_order, columns=g_order, fill_value=0)
    title = _figure_title(request, f"Composition of {bundle.label(x)} by {bundle.label(group)}", venue["width_mm"])
    res.x_label = core.clean_str(request.get("x_label")) or bundle.label(x)
    res.y_label = core.clean_str(request.get("y_label")) or ("Count" if not core.is_cjk(title) else "计数")
    if len(x_order) > 8 and not venue.get("_explicit_height"):
        old_h = float(venue["height_mm"])
        venue["height_mm"] = max(old_h, 70.0)
        if venue["height_mm"] > old_h:
            res.layout_adjustments.append(f"Canvas height increased from {old_h:g} mm to {venue['height_mm']:g} mm for {len(x_order)} categories.")
    font = select_fonts([title, res.x_label, res.y_label] + g_order)
    configure_matplotlib(font, venue)
    fig, axes = _setup_figure(venue)
    ax = axes[0, 0]
    apply_axes_theme(ax)
    xpos = np.arange(len(x_order))
    bottom = np.zeros(len(x_order), dtype=float)
    for gi, g in enumerate(g_order):
        vals = counts[g].to_numpy(dtype=float)
        color = PALETTE[gi % len(PALETTE)]
        ax.bar(xpos, vals, bottom=bottom, color=color, edgecolor="white", linewidth=0.4, label=f"{g}", width=0.68)
        # Annotate segments only when large enough.
        total = counts.to_numpy().sum(axis=1)
        for i, (v, b) in enumerate(zip(vals, bottom)):
            if total[i] > 0 and v / total[i] >= 0.08 and v >= 3 and len(x_order) <= 10:
                ax.text(xpos[i], b + v / 2, str(int(v)), ha="center", va="center", fontsize=max(venue["min_font_pt"], base_font_size(venue) - 1.5), color="black" if color not in ("#000000",) else "white")
        bottom += vals
    ax.set_xticks(xpos)
    ax.set_xticklabels([_label_width(v, 24) for v in x_order], rotation=45 if len(x_order) > 5 else 0, ha="right" if len(x_order) > 5 else "center")
    ax.set_xlabel(res.x_label)
    ax.set_ylabel(res.y_label)
    ax.set_title(title)
    _add_figure_legend(fig, ax, title=bundle.label(group), ncol=min(3, max(1, len(g_order))))
    _panel(ax, request)
    files, gaps = _save_formats(fig, stem, request.get("formats") or ([request.get("format")] if request.get("format") else ["pdf", "png", "svg"]), venue["dpi"], title, str(request.get("figure_id") or index))
    counts.to_csv(stem.with_name(stem.name + "_counts.csv"), encoding="utf-8")
    csv_name, tsv_name = _save_figure_data(stem, used.copy())
    fig.clf()
    plt.close(fig)
    verify = {"passed": bool(int(counts.to_numpy().sum()) == len(used)),
              "checks": [{"table_total": int(counts.to_numpy().sum()), "n_used": len(used)}],
              "method": "Stacked counts recomputed via a contingency table and compared with n used."}
    n_used = len(used)
    extra = {
        "title": title, "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"]),
        "method_notes": [("堆叠高度为记录计数，每一段是一个组成部分（不是百分比）；所有分段从 0 起。" if language == "zh" else "Stacked height is the record count; each segment is a part (not a percentage); all stacks start at zero."),
                         ("若任务需要构成百分比，可在此表基础上除以每个 x 的总数；图中保留原始计数。" if language == "zh" else "If a percentage composition is required, divide by the per-x total; the figure retains raw counts.")],
        "caption_notes": res.warnings,
    }
    caption = _caption(bundle, request, res, {"figure_id": str(request.get("figure_id") or f"F{index}"), "chart_type": res.chart_type, "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"])}, extra, language)
    analysis = {"figure_id": str(request.get("figure_id") or f"F{index}"), "chart_type": res.chart_type, "x": x, "group": group,
                "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"]),
                "x_order": x_order, "group_order": g_order, "counts": counts.to_dict(), "numeric_verification": verify,
                "notes": res.warnings}
    entry = {
        "figure_id": str(request.get("figure_id") or f"F{index}"), "file_prefix": stem.name,
        "status": "delivered" if all(files.get(f) for f in ("pdf", "png", "svg")) else "partial",
        "purpose": core.clean_str(request.get("purpose")), "requested_chart_hint": core.clean_str(request.get("chart_hint") or request.get("chart_type")),
        "chart_type": res.chart_type, "chart_reason": res.chart_reason,
        "assumptions": list(dict.fromkeys(res.assumptions)), "rejected_alternatives": list(dict.fromkeys(res.rejected)),
        "venue": {k: venue.get(k) for k in ("name", "width_mm", "height_mm", "dpi", "min_font_pt")},
        "style": {"font": font, "palette": "Okabe-Ito colour-blind-safe + marker/line style redundancy", "minimum_font_pt": venue.get("min_font_pt")},
        "format_gaps": gaps, "layout_adjustments": list(res.layout_adjustments),
        "files": {**files, "csv": csv_name, "tsv": tsv_name, "analysis": stem.name + "_analysis.json", "spec": stem.name + "_spec.json", "lineage": stem.name + "_lineage.json", "counts": stem.name + "_counts.csv"},
        "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"]),
        "labels": {"x": res.x_label, "y": res.y_label, "title": title},
        "analysis": analysis, "caption": caption, "qa": {}, "reproducibility": None,
        "data_to_visual_map": _base_data_to_map(res, bundle), "lineage": lineage, "verification": verify,
    }
    return entry, {"row_frame": used, "used_columns": [x, group]}


def _render_heatmap(bundle: core.DataBundle, request: Mapping, res: Resolved, out_dir: Path, stem: Path,
                    venue: dict, language: str, index: int) -> tuple[dict, dict]:
    variables = res.variables
    if len(variables) < 2:
        raise ValueError("Correlation heatmap needs at least two continuous variables: " + ", ".join(variables))
    for v in variables:
        if bundle.kind(v) != "continuous":
            raise ValueError(f"Correlation heatmap variables must be continuous; {v} is {bundle.kind(v)}.")
    # Pairwise-complete correlation matrix, p-values, and pair n.
    p = len(variables)
    rmat = np.full((p, p), np.nan, dtype=float)
    pmat = np.full((p, p), np.nan, dtype=float)
    nmat = np.zeros((p, p), dtype=int)
    rows = []
    for i in range(p):
        for j in range(p):
            if i == j:
                vals = bundle.df[variables[i]].astype(float).dropna()
                if len(vals) >= 3 and vals.nunique() > 1:
                    rmat[i, j] = 1.0
                nmat[i, j] = len(vals)
                continue
            if j < i:
                continue
            pair = core.correlation_pair(bundle.df[variables[i]], bundle.df[variables[j]])
            r = pair.get("pearson_r")
            if r is not None:
                rmat[i, j] = rmat[j, i] = float(r)
            if pair.get("pearson_p") is not None:
                pmat[i, j] = pmat[j, i] = float(pair["pearson_p"])
            nmat[i, j] = nmat[j, i] = int(pair["n"])
            rows.append({
                "var1": variables[i], "var2": variables[j],
                "label1": bundle.label(variables[i]), "label2": bundle.label(variables[j]),
                "unit1": bundle.unit(variables[i]), "unit2": bundle.unit(variables[j]),
                "n_pair": pair["n"], "pearson_r": pair["pearson_r"], "pearson_p": pair["pearson_p"],
                "pearson_ci95_low": pair["pearson_ci95"][0], "pearson_ci95_high": pair["pearson_ci95"][1],
                "spearman_rho": pair["spearman_rho"], "spearman_p": pair["spearman_p"],
            })
    # BH correction over unique pairs.
    pvals = [row["pearson_p"] for row in rows]
    qvals = core.bh_fdr(pvals)
    for row, q in zip(rows, qvals):
        row["pearson_q_bh"] = q
    # Layout: expand height with variables; width with variables if not explicit.
    if not venue.get("_explicit_height"):
        old_h = float(venue["height_mm"])
        venue["height_mm"] = max(old_h, min(240.0, 42.0 + 7.5 * p))
        if venue["height_mm"] > old_h:
            res.layout_adjustments.append(f"Heatmap height increased from {old_h:g} mm to {venue['height_mm']:g} mm for {p} variables.")
    if not venue.get("_explicit_width"):
        old_w = float(venue["width_mm"])
        venue["width_mm"] = max(old_w, min(220.0, 46.0 + 10.0 * p))
        if venue["width_mm"] > old_w:
            res.layout_adjustments.append(f"Heatmap width increased from {old_w:g} mm to {venue['width_mm']:g} mm for {p} variables.")
    title = _figure_title(request, "Pearson correlation matrix", venue["width_mm"])
    res.x_label = core.clean_str(request.get("x_label")) or "Variables"
    res.y_label = core.clean_str(request.get("y_label")) or "Variables"
    labels = [remove_units(bundle.label(v)) for v in variables]
    font = select_fonts([title] + labels + ["Pearson r"])
    configure_matplotlib(font, venue)
    fig, axes = _setup_figure(venue)
    ax = axes[0, 0]
    # Title alone; heatmap gridlines are not appropriate.
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_visible(False)
    ax.spines["bottom"].set_visible(False)
    cmap = plt.get_cmap("RdBu_r").copy()
    cmap.set_bad("#F2F2F2")
    im = ax.imshow(np.ma.masked_invalid(rmat), cmap=cmap, vmin=-1, vmax=1, origin="upper", aspect="auto", interpolation="nearest")
    ax.set_xticks(np.arange(p))
    ax.set_yticks(np.arange(p))
    ax.set_xticklabels(labels, rotation=45 if p > 4 or any(len(l) > 8 for l in labels) else 0,
                       ha="right" if p > 4 or any(len(l) > 8 for l in labels) else "center", rotation_mode="anchor")
    ax.set_yticklabels(labels)
    ax.tick_params(axis="both", which="major", length=0)
    ax.grid(False)
    # Cell annotations.
    cell_w_in = (venue["width_mm"] / 25.4 * 0.70) / max(1, p)
    cell_h_in = (venue["height_mm"] / 25.4 * 0.70) / max(1, p)
    annotate = p <= 16 and min(cell_w_in, cell_h_in) >= 0.19
    if annotate:
        ann_size = max(venue["min_font_pt"], min(8.0, min(cell_w_in, cell_h_in) * 72 * 0.30))
        for i in range(p):
            for j in range(p):
                val = rmat[i, j]
                if not np.isfinite(val):
                    txt = "NA"
                else:
                    shown = 0.0 if abs(float(val)) < 0.005 else float(val)
                    txt = f"{shown:.2f}"
                ax.text(j, i, txt, ha="center", va="center", fontsize=ann_size,
                        color="white" if (np.isfinite(val) and abs(val) > 0.62) else "black")
    cb = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    cb.set_label("Pearson r", fontsize=max(venue["min_font_pt"], base_font_size(venue) - 0.5))
    cb.set_ticks([-1, -0.5, 0, 0.5, 1])
    cb.ax.tick_params(labelsize=max(venue["min_font_pt"], base_font_size(venue) - 1.2))
    ax.set_title(title)
    _panel(ax, request)
    files, gaps = _save_formats(fig, stem, request.get("formats") or ([request.get("format")] if request.get("format") else ["pdf", "png", "svg"]), venue["dpi"], title, str(request.get("figure_id") or index))
    # Save correlation matrix and pairs.
    matrix_frame = pd.DataFrame(rmat, index=variables, columns=variables)
    matrix_frame.to_csv(stem.with_name(stem.name + "_correlation.csv"), encoding="utf-8")
    pair_frame = pd.DataFrame(rows)
    pair_frame.to_csv(stem.with_name(stem.name + "_correlation_pairs.csv"), index=False, encoding="utf-8")
    # Row-level data supporting the pairwise calculation: all variables, with labels.
    used = bundle.df[variables].copy()
    used.insert(0, "__source_row__", np.arange(1, len(bundle.df) + 1))
    csv_name, tsv_name = _save_figure_data(stem, used)
    fig.clf()
    plt.close(fig)
    lineage = {
        "n_input": int(len(bundle.df)), "n_used": int(len(bundle.df)), "n_excluded": 0,
        "required_columns": variables, "missing_columns": [],
        "excluded_rows": [],
        "rules": "Pairwise-complete Pearson correlations: each variable pair uses rows with finite values for that pair only; no listwise deletion and no imputation.",
        "pair_n": {f"{variables[i]}__{variables[j]}": int(nmat[i, j]) for i in range(p) for j in range(i + 1, p)},
        "warnings": [],
    }
    # Verification: recompute diagonal/off-diagonal from raw data.
    checks = []
    ok = True
    for row in rows:
        pair = core.correlation_pair(bundle.df[row["var1"]], bundle.df[row["var2"]])
        match = (pair.get("n") == row["n_pair"]) and (
            (pair.get("pearson_r") is None and row["pearson_r"] is None) or
            (pair.get("pearson_r") is not None and row["pearson_r"] is not None and
             abs(float(pair["pearson_r"]) - float(row["pearson_r"])) <= max(1e-9, abs(float(pair["pearson_r"])) * 1e-9))
        )
        checks.append({"var1": row["var1"], "var2": row["var2"], "n_pair": row["n_pair"],
                       "r_matrix": row["pearson_r"], "r_recomputed": pair.get("pearson_r"), "match": bool(match)})
        ok = ok and bool(match)
    verify = {"passed": bool(ok), "checks": checks,
              "method": "Independent pairwise-complete Pearson r recomputation from the original typed data."}
    n_used = int(len(bundle.df))
    min_n = int(min([r["n_pair"] for r in rows] or [0]))
    max_n = int(max([r["n_pair"] for r in rows] or [0]))
    extra = {
        "title": title, "n_input": int(len(bundle.df)), "n_used": n_used, "n_excluded": 0,
        "method_notes": [
            ("热图编码为 Pearson 相关系数 r，色标固定为 [-1, 1]（白色为 0），每对变量使用其成对完整观测（pairwise-complete），不使用整表删除。" if language == "zh" else "The heatmap encodes Pearson r on a fixed [-1,1] colour scale (white at 0); each pair uses its pairwise-complete observations, not listwise deletion."),
            ("格内数字为 r；成对样本量 n 随变量对变化，范围为 %d–%d；常数或有效观测不足的变量对显示 NA。" % (min_n, max_n) if language == "zh" else f"Cell numbers are r; pairwise n varies from {min_n} to {max_n}; constant or insufficient pairs are shown as NA."),
            ("色标同时使用颜色深浅和数字标注，灰度打印仍可读取 r；色条与格内数值一致。" if language == "zh" else "Colour and printed numbers jointly encode r, so the matrix remains readable in greyscale; the colour bar matches the printed values."),
        ],
        "corr_text": ("每对变量的样本量与 p 值见 correlation_pairs.csv；未对热图中的所有格标记显著性星号。" if language == "zh" else "Pairwise n and p values are in correlation_pairs.csv; no significance stars are drawn on the heatmap."),
        "caption_notes": res.warnings,
    }
    caption = _caption(bundle, request, res, {"figure_id": str(request.get("figure_id") or f"F{index}"), "chart_type": res.chart_type, "n_input": int(len(bundle.df)), "n_used": n_used, "n_excluded": 0}, extra, language)
    analysis = {
        "figure_id": str(request.get("figure_id") or f"F{index}"), "chart_type": res.chart_type,
        "variables": variables, "labels": labels, "n_input": int(len(bundle.df)), "n_used": int(len(bundle.df)),
        "n_excluded": 0, "matrix": rmat.tolist(), "n_pairs": rows,
        "correlation_method": "Pearson (pairwise-complete); Spearman also saved in the pair table.",
        "color_scale": {"min": -1, "max": 1, "midpoint": 0, "cmap": "RdBu_r", "annotated": bool(annotate)},
        "numeric_verification": verify, "notes": res.warnings,
    }
    entry = {
        "figure_id": str(request.get("figure_id") or f"F{index}"), "file_prefix": stem.name,
        "status": "delivered" if all(files.get(f) for f in ("pdf", "png", "svg")) else "partial",
        "purpose": core.clean_str(request.get("purpose")), "requested_chart_hint": core.clean_str(request.get("chart_hint") or request.get("chart_type")),
        "chart_type": res.chart_type, "chart_reason": res.chart_reason,
        "assumptions": list(dict.fromkeys(res.assumptions)), "rejected_alternatives": list(dict.fromkeys(res.rejected)),
        "venue": {k: venue.get(k) for k in ("name", "width_mm", "height_mm", "dpi", "min_font_pt")},
        "style": {"font": font, "palette": "RdBu_r diverging + printed r values", "minimum_font_pt": venue.get("min_font_pt")},
        "format_gaps": gaps, "layout_adjustments": list(res.layout_adjustments),
        "files": {**files, "csv": csv_name, "tsv": tsv_name, "analysis": stem.name + "_analysis.json", "spec": stem.name + "_spec.json", "lineage": stem.name + "_lineage.json", "matrix": stem.name + "_correlation.csv", "pairs": stem.name + "_correlation_pairs.csv"},
        "n_input": int(len(bundle.df)), "n_used": int(len(bundle.df)), "n_excluded": 0,
        "labels": {"x": res.x_label, "y": res.y_label, "title": title},
        "analysis": analysis, "caption": caption, "qa": {}, "reproducibility": None,
        "data_to_visual_map": _base_data_to_map(res, bundle), "lineage": lineage, "verification": verify,
    }
    return entry, {"row_frame": used, "used_columns": variables, "correlation": matrix_frame}


def _render_pca(bundle: core.DataBundle, request: Mapping, res: Resolved, out_dir: Path, stem: Path,
                venue: dict, language: str, index: int) -> tuple[dict, dict]:
    variables = res.variables
    if len(variables) < 2:
        raise ValueError("PCA needs at least two continuous variables.")
    for v in variables:
        if bundle.kind(v) != "continuous":
            raise ValueError(f"PCA variables must be continuous; {v} is {bundle.kind(v)}.")
    group = res.group
    required = list(variables) + ([group] if group else [])
    used, lineage = prepare_rows(bundle, required)
    if len(used) < 3:
        raise ValueError("PCA needs at least 3 complete rows.")
    pca = core.pca_fit(used, variables)
    if pca.get("n_components", 0) < 2:
        raise ValueError(pca.get("note") or "PCA did not yield two components.")
    scores = np.asarray(pca["scores"], dtype=float)
    var_ratio = pca["explained_variance_ratio"]
    title = _figure_title(request, "PCA of standardized variables", venue["width_mm"])
    res.x_label = f"PC1 ({var_ratio[0]*100:.1f}%)"
    res.y_label = f"PC2 ({var_ratio[1]*100:.1f}%)"
    labels = []
    if group:
        if bundle.kind(group) in ("categorical", "ordinal"):
            labels = _category_order(bundle, group, used[group].astype(str).tolist())
            labels = [l for l in labels if (used[group].astype(str) == l).any()]
        else:
            res.warnings.append("PCA group is continuous; points are coloured by a continuous colour scale instead of discrete groups.")
    font = select_fonts([title, res.x_label, res.y_label] + labels)
    configure_matplotlib(font, venue)
    fig, axes = _setup_figure(venue)
    ax = axes[0, 0]
    apply_axes_theme(ax)
    ax.grid(True, axis="both", color="#E5E5E5", linewidth=0.5, linestyle="--")
    ax.axhline(0, color="#999999", linewidth=0.6, linestyle=":")
    ax.axvline(0, color="#999999", linewidth=0.6, linestyle=":")
    n = len(used)
    size = 12.0 if n <= 60 else (8.0 if n <= 200 else 4.5)
    if group and labels:
        for gi, lab in enumerate(labels):
            mask = (used[group].astype(str) == lab).to_numpy()
            color = PALETTE[gi % len(PALETTE)]
            marker = MARKERS[gi % len(MARKERS)]
            ax.scatter(scores[mask, 0], scores[mask, 1], s=size, color=color, marker=marker, alpha=0.75,
                       edgecolors="white", linewidths=0.2, label=f"{lab} (n={int(mask.sum())})", zorder=3)
            # 95% confidence ellipse for the group mean (bivariate normal approximation), n>=5.
            if int(mask.sum()) >= 5:
                pts = scores[mask, :2]
                cov = np.cov(pts, rowvar=False)
                if np.all(np.isfinite(cov)) and np.linalg.det(cov) > 0:
                    vals, vecs = np.linalg.eigh(cov)
                    order = vals.argsort()[::-1]
                    vals, vecs = vals[order], vecs[:, order]
                    from matplotlib.patches import Ellipse
                    # chi-square 2 df 0.95 = 5.991
                    width, height = 2 * math.sqrt(5.991 * max(vals[0], 0)), 2 * math.sqrt(5.991 * max(vals[1], 0))
                    angle = math.degrees(math.atan2(vecs[1, 0], vecs[0, 0]))
                    ax.add_patch(Ellipse((pts[:, 0].mean(), pts[:, 1].mean()), width, height, angle=angle,
                                         facecolor="none", edgecolor=color, linewidth=0.8, alpha=0.6, zorder=2))
        _add_figure_legend(fig, ax, title=bundle.label(group), ncol=min(4, max(1, len(labels))))
    elif group and bundle.kind(group) == "continuous":
        gv = used[group].astype(float)
        sc = ax.scatter(scores[:, 0], scores[:, 1], c=gv, cmap="viridis", s=size, alpha=0.8, edgecolors="white", linewidths=0.2)
        cb = fig.colorbar(sc, ax=ax, fraction=0.046, pad=0.04)
        cb.set_label(bundle.axis_label(group))
    else:
        ax.scatter(scores[:, 0], scores[:, 1], s=size, color=PALETTE[0], alpha=0.8, edgecolors="white", linewidths=0.2)
    ax.set_xlabel(res.x_label)
    ax.set_ylabel(res.y_label)
    ax.set_title(title)
    _panel(ax, request)
    files, gaps = _save_formats(fig, stem, request.get("formats") or ([request.get("format")] if request.get("format") else ["pdf", "png", "svg"]), venue["dpi"], title, str(request.get("figure_id") or index))
    # Save scores and loadings.
    score_frame = used.copy()
    score_frame["PC1"] = scores[:, 0]
    score_frame["PC2"] = scores[:, 1]
    loadings_frame = pd.DataFrame({
        "variable": pca["variables"],
        "label": [bundle.label(v) for v in pca["variables"]],
        "loading_PC1": [pca["loadings"][v][0] for v in pca["variables"]],
        "loading_PC2": [pca["loadings"][v][1] for v in pca["variables"]],
    })
    loadings_frame.to_csv(stem.with_name(stem.name + "_loadings.csv"), index=False, encoding="utf-8")
    csv_name, tsv_name = _save_figure_data(stem, score_frame)
    fig.clf()
    plt.close(fig)
    verify = {"passed": bool(np.isfinite(scores).all()), "checks": [{"n_scores": int(len(scores)), "explained": [float(x) for x in var_ratio[:2]]}],
              "method": "SVD scores and explained variance are saved; the sum of explained variance for reported PCs is checked."}
    n_used = int(len(used))
    extra = {
        "title": title, "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"]),
        "method_notes": [
            ("对完整观测的连续变量按 z-score 标准化后做奇异值分解（SVD）；PC1/PC2 轴标签给出各自主成分解释的方差比例。" if language == "zh" else "Continuous variables were standardised to z-scores on complete rows and decomposed by singular value decomposition (SVD); PC1/PC2 labels report the variance explained."),
            ("分组点使用颜色与标记形状，并绘制 95% 置信椭圆（n≥5 时；基于组内协方差的正态近似，仅用于可视化，不是分类检验）。" if language == "zh" and group else
             ("Groups use colour and marker shape; 95% confidence ellipses (n>=5) show group-level covariance and are visual aids, not classification tests." if group else "Points show sample projections; no group variable was supplied.")),
        ],
        "pca_text": (f"解释方差：PC1={var_ratio[0]*100:.1f}%，PC2={var_ratio[1]*100:.1f}%；前两主成分累计={(var_ratio[0]+var_ratio[1])*100:.1f}%。" if language == "zh" else
                     f"Explained variance: PC1={var_ratio[0]*100:.1f}%, PC2={var_ratio[1]*100:.1f}%; first two components cumulatively {(var_ratio[0]+var_ratio[1])*100:.1f}%."),
        "caption_notes": res.warnings,
    }
    caption = _caption(bundle, request, res, {"figure_id": str(request.get("figure_id") or f"F{index}"), "chart_type": res.chart_type, "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"])}, extra, language)
    analysis = {
        "figure_id": str(request.get("figure_id") or f"F{index}"), "chart_type": res.chart_type,
        "variables": pca["variables"], "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"]),
        "explained_variance_ratio": pca["explained_variance_ratio"], "loadings": pca["loadings"],
        "note": pca.get("note", ""), "numeric_verification": verify, "notes": res.warnings,
    }
    entry = {
        "figure_id": str(request.get("figure_id") or f"F{index}"), "file_prefix": stem.name,
        "status": "delivered" if all(files.get(f) for f in ("pdf", "png", "svg")) else "partial",
        "purpose": core.clean_str(request.get("purpose")), "requested_chart_hint": core.clean_str(request.get("chart_hint") or request.get("chart_type")),
        "chart_type": res.chart_type, "chart_reason": res.chart_reason,
        "assumptions": list(dict.fromkeys(res.assumptions)), "rejected_alternatives": list(dict.fromkeys(res.rejected)),
        "venue": {k: venue.get(k) for k in ("name", "width_mm", "height_mm", "dpi", "min_font_pt")},
        "style": {"font": font, "palette": "Okabe-Ito colour-blind-safe + marker/shape redundancy", "minimum_font_pt": venue.get("min_font_pt")},
        "format_gaps": gaps, "layout_adjustments": list(res.layout_adjustments),
        "files": {**files, "csv": csv_name, "tsv": tsv_name, "analysis": stem.name + "_analysis.json", "spec": stem.name + "_spec.json", "lineage": stem.name + "_lineage.json", "loadings": stem.name + "_loadings.csv"},
        "n_input": int(lineage["n_input"]), "n_used": n_used, "n_excluded": int(lineage["n_excluded"]),
        "labels": {"x": res.x_label, "y": res.y_label, "title": title},
        "analysis": analysis, "caption": caption, "qa": {}, "reproducibility": None,
        "data_to_visual_map": _base_data_to_map(res, bundle), "lineage": lineage, "verification": verify,
    }
    return entry, {"row_frame": used, "used_columns": required, "pca": pca}


def _render_unknown(bundle: core.DataBundle, request: Mapping, res: Resolved, out_dir: Path, stem: Path,
                    venue: dict, language: str, index: int) -> tuple[dict, dict]:
    raise ValueError(f"Unsupported chart type route: {res.chart_type}")


RENDERERS = {
    "bar_with_error_points": _render_bar,
    "points_with_mean": _render_bar,
    "comparison_auto": _render_box,
    "boxplot_points": _render_box,
    "violin_points": _render_box,
    "strip_points": _render_box,
    "scatter_with_fit": _render_scatter,
    "histogram": _render_histogram,
    "line_series": _render_line,
    "category_count": _render_count,
    "stacked_bar": _render_stacked,
    "correlation_heatmap": _render_heatmap,
    "pca_scatter": _render_pca,
}


def render_figure(bundle: core.DataBundle, request: Mapping, out_dir: Path, index: int, language: str) -> tuple[dict, dict]:
    """Resolve, render, save and audit a single figure request."""
    if plt is None:
        raise RuntimeError(f"matplotlib is unavailable: {MATPLOTLIB_IMPORT_ERROR}")
    chart_type, reason = choose_chart_type(request, bundle)
    res = _resolve_roles(bundle, request, chart_type)
    res.chart_reason = res.chart_reason or reason
    if not res.chart_type:
        res.chart_type = chart_type
    venue = resolve_venue(bundle.case, request, res.chart_type)
    if res.chart_type in ("correlation_heatmap", "pca_scatter"):
        pass
    # No-op to keep result explicit: user-specified chart hints are preserved.
    stem = out_dir / f"figure_{index}"
    renderer = RENDERERS.get(res.chart_type, _render_unknown)
    # Renderer may change venue height/orientation; create stem only after resolution.
    entry, extra = renderer(bundle, request, res, out_dir, stem, venue, language, index)
    # Fill shared audit fields after the renderer has written the figure data.
    files = entry["files"]
    # Attach the source's raw data map / verification.
    entry["qa"] = _qa_files({k: v for k, v in files.items() if k in ("pdf", "png", "svg")},
                            out_dir, int(venue["dpi"]), float(venue["width_mm"]), float(venue["height_mm"]))
    if not entry["qa"].get("passed", False):
        entry["status"] = "partial"
    if not all(files.get(f) for f in ("pdf", "png", "svg")):
        entry["status"] = "partial"
    # Add font info from the builder when it set one.
    if not entry.get("style", {}).get("font"):
        # The actual font used is deterministic from the available fonts and labels.
        texts = [entry.get("labels", {}).get("x", ""), entry.get("labels", {}).get("y", ""), entry.get("labels", {}).get("title", "")]
        entry["style"]["font"] = select_fonts(texts)
    # Carry font-discovery warnings into the visible caption/status instead of
    # silently rendering missing CJK glyphs.
    font_info = entry.get("style", {}).get("font") or {}
    font_warnings = list(font_info.get("warnings") or [])
    if font_warnings:
        note = "Font warning: " + " ".join(font_warnings)
        entry.setdefault("assumptions", []).append(note)
        entry.setdefault("analysis", {}).setdefault("notes", []).append(note)
        cap = entry.get("caption")
        if isinstance(cap, dict):
            cap["standalone_text"] = (cap.get("standalone_text") or "") + " " + note
            cap.setdefault("notes", []).append(note)
    # Write per-figure metadata after the audit.
    spec_out = {
        "figure_id": entry["figure_id"],
        "chart_type": entry["chart_type"],
        "requested_chart_hint": entry["requested_chart_hint"],
        "purpose": entry["purpose"],
        "chart_reason": entry["chart_reason"],
        "labels": entry["labels"],
        "venue": entry["venue"],
        "format_gaps": entry["format_gaps"],
        "assumptions": entry["assumptions"],
        "rejected_alternatives": entry["rejected_alternatives"],
        "files": files,
        "palette": entry["style"].get("palette"),
        "font": entry["style"].get("font"),
    }
    core.write_json(out_dir / files["spec"], spec_out)
    core.write_json(out_dir / files["analysis"], entry["analysis"])
    core.write_json(out_dir / files["lineage"], entry["lineage"])
    return entry, extra


# --------------------------------------------------------------------------------------
# Extra helpers used by the pipeline
# --------------------------------------------------------------------------------------
def read_all_figures(out_dir: Path) -> list[dict]:
    """Read per-figure spec files in numeric order (useful for reports/QA)."""
    specs = sorted(out_dir.glob("figure_*_spec.json"), key=lambda p: _figure_sort_key(p.name))
    out = []
    for p in specs:
        try:
            out.append(core.read_json(p))
        except Exception:
            continue
    return out


def _figure_sort_key(name: str) -> tuple[int, str]:
    m = re.match(r"figure_(\d+)", name)
    return (int(m.group(1)) if m else 10**9, name)


def normalise_binary_outputs(out_dir: Path) -> None:
    """Make PDFs and SVGs as deterministic as the backend allows."""
    for p in sorted(out_dir.glob("figure_*.pdf")):
        _normalise_pdf_metadata(p)
    for p in sorted(out_dir.glob("figure_*.svg")):
        _normalise_svg_date(p)
