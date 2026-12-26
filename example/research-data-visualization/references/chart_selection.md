# Chart-selection rules and rejection reasons

The Skill treats chart choice as a scientific decision. Every delivered figure records
`chart_type`, `chart_reason`, `rejected_alternatives` and **why** the route was chosen.
The task text and data dictionary override dataset-name heuristics.

## Purpose → default encoding

| Purpose | Data shape | Preferred chart | Rejected defaults and reason |
|---|---|---|---|
| Comparison / group difference | categorical x, continuous y, n≥5 per group | Boxplot (median, Q1/Q3, 1.5×IQR) with raw points | Mean bar alone hides distribution/sample size; pie charts encode unordered groups as angles. |
| Comparison with explicit error-bar wording | categorical x, continuous y | Mean bar from 0 + ±SD/SE/95% CI + raw points | Error-bar type is never left implicit; a mean bar without raw points can hide outliers and n. |
| Small group comparison | any group n<5 | Raw points + declared summary (mean/median); no box/violin | Box quartiles and KDE are unstable with tiny n. |
| Distribution | one continuous variable | Histogram, Sturges bins, count y-axis, median line | Pie chart is invalid for continuous magnitude; box plot loses multimodal shape. |
| Distribution by group | categorical x, continuous y | Box/violin with raw points | Overlaid bars/histograms can hide group sample sizes; default mean bar rejected. |
| Association / fit | two continuous variables | Scatter + OLS + 95% mean-response band | Joined line implies false continuity/order; bar of means discards joint distribution. Group fits only when requested. Categorical x routes to distribution, not fit. |
| Correlation structure | ≥2 continuous variables, especially ≥3 | Pairwise-complete Pearson heatmap, fixed [-1,1] scale | Many separate scatter plots hide pair structure; one average r hides which pairs drive it. |
| Ordered trend | time or ordered numeric x | Line of sorted group means + raw points | Parallel bars discard slope and ordering. |
| Category count | categorical, usually ≤8 | Vertical bars, length from 0; >8 or long labels → horizontal | Pie/donut with many slices; top-N aggregation is forbidden. |
| Composition | whole x + explicit part/group | Stacked bar with counts from 0, labelled segments; legend | A single pie for many categories; percentages are only added when the task asks and are derived from the same count table. |
| Multivariate structure | ≥2 continuous variables, optional group | PCA scores on standardised complete rows; 95% confidence ellipses when n≥5 per group | A 3D scatter is hard to compare in print; PCA is exploratory, not a classifier. |
| Extreme magnitude / log scale | positive values spanning ≥2 orders of magnitude, explicitly requested | log10 axis; bars replaced by point/mean markers | Bars on log axes have no meaningful zero; log scale is not used if data fail eligibility. |

## Hard rules

1. **Zero baseline for bars and stacked bars.** Length encodes magnitude; all bars start at 0.
2. **Do not encode unordered categories by angle or area.** No pie/donut charts in the
   delivered routes. If a case explicitly requests one, reject it and deliver a sorted
   length encoding, recording the rejection.
3. **No line through unordered observations.** Lines require time, ordered numeric x or
   an explicit ordering. Category comparisons use points/boxes/bars.
4. **No fit through categorical x.** If a fit is requested with categorical x, route to a
   distribution display and record the change. A constant x or n<3 yields no fit.
5. **No extrapolation.** OLS lines and bands are drawn only inside the observed x range.
6. **Grouped fit is opt-in.** `fit_group: true` or task wording "按/分色/分组拟合" is
   required. A group colour without grouped fit gets one overall OLS line.
7. **No auto-significance.** Asterisks are never derived from p-values by default. Task-
   supplied significance definitions must include the method and correction; the caption
   must state they were not recomputed. Tests calculated by this Skill are reported as
   explicit method/p/effect size, with BH correction for pairwise tests, not stars.
8. **Error bars have a declared meaning.** `error_bar` is SD, SE, 95% CI or none. If
   omitted for a mean bar, the default ±1 SD and the assumption are recorded. n=1 yields
   `null`, not 0.
9. **Ranking/order is data-driven.** Categories use dictionary `allowed_values` order,
   otherwise numeric or appearance order (counts may use count order only when explicitly
   stated in the route). No top-N truncation.
10. **Chart hint is a hint.** A hint that conflicts with the data type is redirected with
    an explicit note, not followed blindly.

## Layout decisions recorded per figure

- Categories >8 or long labels → horizontal bars with a canvas height that grows with rows.
- Box/violin groups >8 → rotate labels and increase height; no data truncation.
- Heatmap with many variables → increase canvas (when width/height are not fixed), rotate
  labels 45°, shrink annotation font, omit in-cell numbers when cells are <~5.5 mm or
  variables >12, while retaining the colorbar and text values in CSV.
- Date/tick density → AutoDateLocator/ConstrainedLocator capped by canvas width.
- Dense scatter → point size/alpha adapted to n; raw points are never aggregated away.
- Title/labels wrap to the canvas; minimum font 6 pt; base font is not inflated by a wide
  short canvas.
- Every layout choice that changes the requested defaults is written to `layout_adjustments`
  or `assumptions` in the figure spec/analysis and summarized in the caption when relevant.
