# Chart Choice Guide

Choose the figure by data shape and the question the task asks. The pipeline
implements this table; use it when adding figures manually.

## 1. Decision table

| Task asks | Data shape | Figure | Notes |
|-|-|-|-|
| compare groups | 1 categorical x + 1 numeric y | box plot + overlaid individual points | show spread, median, mean marker; never bars alone |
| compare groups, summary only | aggregated means with CI, k groups | bar + error bars | error bar = 95% CI or SEM, stated in caption; only when n large and distribution matters little |
| relationship of 2 numeric variables | 2 numeric | scatter | fit line only if regression requested |
| distribution of one variable | 1 numeric | histogram + density overlay | bins auto; report n |
| trend over time/order | ordered x + numeric y | line with markers | do not join across gaps |
| many numeric variables at once | k >= 3 numeric | annotated correlation heatmap | Pearson r in cells, diverging colormap |
| model diagnostics | fitted vs actual, residuals | scatter (y = x line) + residual histogram | only after a regression |

## 2. Anti-patterns to avoid

- Bar plot to compare groups when n is small: hides the distribution; use box +
  points.
- Truncated y-axis without stating it: exaggerates differences; never truncate
  unless the caption says so.
- Dual y-axes for unrelated scales: keep one scale or use two panels.
- Pie charts for more than 3 categories or continuous data: use bar or dot chart.
- Error bars without definition: always state CI or SEM, and n.
- Connecting points that are not temporally ordered.

## 3. Required elements in every figure

- Axis labels with variable name and unit (from the data dictionary when present).
- Caption (in a .caption.txt next to the PNG) containing: n, the variables, the
  aggregation, and the test result when the figure accompanies a comparison
  (e.g. "ANOVA F(2,70)=66.7, p=6.07e-17, eta^2=0.66").
- >= 150 dpi PNG; tight layout; legible font sizes.
- The figure file name must map to the source data: figNN_<type>.png, and the
  generating code (pipeline stage or gap script) is referenced in result.json.

## 4. Consistency rules

- Aggregation level in the figure must match the statistics: the plotted points are
  the same rows the test used.
- Colors are secondary: encode groups by position first, color second.
- One figure answers one question; do not overload a single panel.
- If a requested chart type is impossible with the data (e.g. time series without a
  time column), produce the closest justified alternative and record the deviation
  in anomalies/uncertainty.
