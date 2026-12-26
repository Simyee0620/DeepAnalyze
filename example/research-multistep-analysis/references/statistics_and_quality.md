# Statistical definitions, data-quality rules and verification

## Input freeze and typing

- The raw table is frozen to `source/source_data.csv` **before** type coercion.
- CSV/TSV encoding is tried as UTF-8-BOM, UTF-8, GB18030, then Latin-1; the delimiter is
  detected with `csv.Sniffer` and falls back to the suffix (tab for `.tsv`).
- SQLite is opened in read-only URI mode. `dataset.sql`/`query` is honoured; otherwise the
  declared table is used. If no table is declared, the table with the largest column
  overlap with the data dictionary, then the most rows, is chosen and recorded.
- Data-dictionary labels, units, types, allowed values and declared missing/sentinel values
  are authoritative. A sentinel is applied **only** to the column that declares it.

## Missing, invalid, sentinel, duplicate and outlier rules

| Condition | Rule | Evidence |
|---|---|---|
| Missing marker (empty, NA, N/A, NaN, null, None, ., plus dictionary list) | Converted to missing; never imputed | per-column `raw_missing` and `parsed_missing` |
| Declared numeric sentinel (e.g. -999) | Converted to missing **for that column only**; raw snapshot retains it | `sentinel_removed` |
| Numeric parse failure | Converted to missing for that numeric column; counted invalid | `invalid_numeric` |
| NaN/Inf | Converted to missing; counted | `nonfinite` |
| Date parse failure | Converted to NaT; counted | `invalid_date` |
| Complete duplicate row | Retained; counted; optionally removed only if the task explicitly says so (this Skill does not remove by default) | `duplicate_rows`, quality rule text |
| Outlier by 1.5×IQR | Flagged and retained; never removed automatically | per-numeric `outliers.count`, bounds |
| n=1 group | Summary SD/SE/CI are `null`; n=1 marked; no zero substitution | figure series |
| Constant variable | Correlation undefined (NA); OLS slope undefined; annotation notes it | heatmap cells, fit checks |
| Category count | All categories retained; no top-N collapse | category_counts.csv |

Analyses use **complete cases for the fields required by that figure**. Excluded source-row
ids and reasons are written to `figure_N_lineage.json`; rows are never silently dropped.
A heatmap is different: each variable pair uses pairwise-complete observations, and
`figure_N_lineage.json` records the n for each pair. This is stated in every heatmap caption.

## Group summaries

- n, mean, sample SD (ddof=1), SE = SD/√n, 95% CI = mean ± t(0.975, n−1)·SE.
- median, Q1/Q3 (`numpy.percentile`, linear interpolation), IQR = Q3−Q1, min, max.
- Bar charts show the mean with explicit error bars; boxes show median/quartiles (not SD);
  violins show KDE shape. Raw points are overlaid in all cases.
- Group order follows `allowed_values`, else numeric order for numeric-like labels, else
  first-appearance order. Count charts may use a stated count order.

## Omnibus tests (supplementary, never stars)

For a categorical × continuous pair with 2–20 groups:

1. Shapiro–Wilk per group (n≥3; sample capped at 5000) and Levene equal-variance test.
2. Both pass at α=0.05 → one-way ANOVA, eta squared.
3. Otherwise → Kruskal–Wallis H with epsilon-squared descriptive effect size.
4. The choice, statistic, df, p, effect size and assumptions are saved. A non-significant
   assumption check is not proof of the assumption. No p-value is converted to asterisks.

Two-group/Welch or Mann–Whitney pairwise comparisons with Benjamini–Hochberg FDR are also
calculated for requested comparison figures and saved in `figure_N_analysis.json`.
Overall tests for all categorical × continuous pairs are saved in `tables/group_tests_all.csv`.

## Correlation

- Pearson r and two-sided p; 95% CI via Fisher z when n>3 and |r|<1.
- Spearman rho and p are also saved.
- Pairwise-complete n is recorded per pair. Constant columns and n<3 yield `null`/NA.
- All unordered continuous pairs are saved in `tables/correlations_all.csv` with BH-adjusted
  p; requested heatmaps use a fixed colour scale [-1,1] with centre 0 and printed r.
- Correlation is not causation.

## OLS and confidence bands

- OLS via SciPy `linregress`: slope, intercept, r, p, R², adjusted R², RMSE, MAE, slope SE/CI.
- 95% confidence band for the **mean response**:
  `ŷ ± t(0.975,n−2) · sqrt(MSE·(1/n + (x−x̄)²/Sxx))`.
- Drawn only over the observed x range. Grouped fits only when `fit_group` is true; each
  group needs n≥3 and non-zero x variance.
- n<2 or zero x variance → no fit; constant variable correlation is NA.
- OLS is descriptive and does not establish causality.

## PCA (multivariate purpose)

- Complete-case numeric matrix; each variable standardised to z-score (population SD).
- SVD; scores = U·S; explained variance ratios = eigenvalue / total; loadings saved.
- Group colours/shapes + 95% confidence ellipses for n≥5 (chi-square 2-df, covariance
  approximation). PCA is exploratory and not a formal classifier.
- Constant variables are dropped with a note; fewer than two remaining variables → no PCA.

## Verification layers

1. **Data-level verification** (pipeline): missing/invalid/sentinel counts are derived from
   the actual per-cell normalized values; duplicates are counted on the typed table.
2. **Figure-level numeric verification** (per figure):
   - bars: recompute group n/mean/SD from the saved plotting CSV;
   - boxes/violins/points: recompute n/mean/median/Q1/Q3;
   - scatter: recompute Pearson r and degree-1 slope (overall or per group);
   - histogram: recompute bin table counts and compare with n;
   - heatmap: recompute every pairwise r and pair n from the source typed table;
   - counts/stacked: recompute counts/table totals from the row-level file;
   - PCA: check finite scores and save explained variance/loadings.
   Results are stored as `numeric_verification` (pass/fail + checks + method).
3. **File-level QA** (per figure): PDF header/TrueType font flags, PNG dimensions/DPI/
   non-blank pixel range, SVG editable `<text>`/path presence. Out-of-scope formats are
   listed in `format_gaps`; missing in-scope formats make the figure partial.
4. **Full-chain reproducibility**: the pipeline writes `repro/case.json` (dataset points
   at the frozen raw CSV) plus copied scripts, then runs the whole chain into a temporary
   directory and compares SHA-256 of deterministic artifacts (raw data-dependent tables,
   figure data, captions, PDF/PNG/SVG, etc.). `result.json`, `report.md` and evidence paths
   are excluded because they legitimately contain timestamps/paths. Any mismatch marks the
   overall result `partial` and lists the files.
