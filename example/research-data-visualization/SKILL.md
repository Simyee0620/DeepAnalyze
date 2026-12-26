---
name: research-data-visualization
description: "Convert scientific tabular data (CSV/TSV/JSON/Excel/read-only SQLite/inline rows) into publication-ready, traceable figures and statistics. Use for research data visualization, figure requests, data dictionaries, output contracts, PDF/PNG/SVG export, colour-blind-safe styling, standalone captions, QA, and reproducible evidence."
---

# Research Data Visualization（科研数据可视化）

**A figure is a derived scientific claim, not a decoration.** This Skill turns a case's actual data table into (1) real figures, (2) the code/CSV/statistics behind every visual element, (3) a standalone caption, and (4) audit/provenance evidence that a second person can re-run. It deliberately does **not** guess data from dataset names, invent missing values, silently remove outliers, or fabricate benchmark scores.

## When to use

- The case supplies `dataset` (inline rows, CSV/TSV/JSON/Excel, or a read-only SQLite database), a `data_dictionary`, and a visualization task.
- **Current public interface:** the case may instead supply a `materials` mapping
  (`{"data": "...", "dictionary": "...", "workorder": "..."}`). Material roles are
  resolved without treating a dictionary/work-order as the table; a dictionary JSON
  file and a work-order task are loaded, and SQL text dumps are supported in addition
  to binary SQLite, CSV/TSV, JSON and Excel. The legacy `dataset` form remains
  supported for regression cases.
- The case supplies `figure_requests[]` (chart hint, `x`, `y`, `group`, `variables`, labels, units, error bars, fit, export specs), or only a natural-language `task_instruction`.
- You need actual PDF + ≥300-dpi PNG + editable SVG, plotting tables, statistics, captions, lineage and a contract-complete `result.json`.
- You need explicit handling of missing values, declared sentinels, duplicates, small samples, constant variables, excessive categories, unsupported formats, or missing CJK fonts.

**Not for:** experimental design, causal inference, statistical-method invention, image post-processing/beautification, interactive dashboards, or submitting prepared answers for hidden cases.

## First action: read the actual case

Read `/input/case.json` and `/input/task.md` (when present), plus the actual data file. Do not infer the case from its dataset name or from any external example. The case's `task_instruction` is case-specific; the generic `task.md` is background material. Preserve `case_id`; treat the original `output_contract` field names as required output slots, fill them with resolved values/artifact paths, and retain the original requirement text under `contract_requirements`.

Supported `dataset` forms:

| Form | Example |
|---|---|
| Inline rows | `"dataset": {"columns": [...], "rows": [{...}, ...]}` |
| CSV / TSV / TXT | `"dataset": {"path": "iris/iris.csv"}` or `"iris.sqlite.csv"` (the real suffix decides the reader) |
| JSON table | `{"rows": [...], "columns": [...]}` or a list of records |
| Excel | `.xlsx` / `.xls` (requires `openpyxl`; `.xls` may require `xlrd`) |
| Read-only SQLite | `"dataset": {"path": "concrete.sqlite", "table": "Concrete_Data"}` or `{"path": "...", "sql": "SELECT ..."}` |
| Current `materials` | `"materials": {"data": "materials/iris.csv", "dictionary": "materials/dictionary.json", "workorder": "materials/task.md"}` |

Relative `dataset` paths may be resolved against `case.json`'s directory, nearby `input/` ancestors, the working directory, and `/input`. Material-role paths are resolved only within the case/input tree, so a missing material is never replaced by an unrelated same-named file. If a path fails, the pipeline records every attempted path and reports an honest error; it never invents data.

The `data_dictionary` is authoritative for `label`, `type`, `unit`, `allowed_values`, `missing_values` and `sentinels`. A numeric sentinel (for example `-999`) is used **only** when explicitly declared for that column. A column's original name is retained in lineage; its dictionary label is used on axes. Do not guess units that are not declared.

## Run

### 1. Recommended full flow (works with or without figure_requests)

```bash
# The pipeline auto-generates a deterministic work order when figure_requests are missing.
python3 -B /skills/weekly-skill/scripts/pipeline.py \
  --case /input/case.json --task /input/task.md --out /app/output
```

If the case has no `figure_requests` and you want to review/steer the plan before rendering:

```bash
python3 -B /skills/weekly-skill/scripts/suggest_workorder.py \
  --case /input/case.json --task /input/task.md --out /app/work/case.json

# Read /app/work/case.json and its workorder_assumptions; edit figure_requests if needed,
# then run the pipeline on the reviewed work order.
python3 -B /skills/weekly-skill/scripts/pipeline.py \
  --case /app/work/case.json --task /input/task.md --out /app/output
```

The suggested work order is a **proposal**, not evidence. The pipeline records all assumptions. Do not blindly accept a variable/chart choice when the task text or dictionary clearly says otherwise.

### 2. If explicit figure_requests are missing

When the task is natural language only, the deterministic suggester routes by purpose (comparison / distribution / correlation / trend / composition / multivariate) and writes every choice to `workorder_assumptions`:

- "分布差异" with a grouping column → boxplot + raw points, not a mean bar with hidden distribution.
- Named two-variable association → scatter with OLS and a 95% mean-response confidence band; grouped fits only when requested or when the task asks to colour/group the fit.
- "相关结构" / "全部变量" / several measurements → pairwise-complete Pearson heatmap.
- Explicit error-bar wording (SD / SE / 95% CI) → mean bar + that error bar + raw points, starting at zero.
- Ordered time/numeric x → line, not parallel bars.
- Requested composition with a part column → stacked bars with explicit counts; unordered category counts → sorted length encoding, not pie charts.
- No usable request → documented default with a clear assumption.

If the case has explicit `figure_requests`, they take precedence; the Skill does not replace them with the suggester.

## `figure_requests[]` contract

```json
{
  "figure_id": "F1",
  "purpose": "comparison | distribution | correlation | trend | composition | multivariate",
  "chart_hint": "bar | box | violin | scatter | line | histogram | heatmap | count | stacked_bar | pca",
  "x": "column_name", "y": "column_name", "group": "column_name",
  "variables": ["col1", "col2"],
  "x_label": "display text", "x_unit": "unit",
  "y_label": "display text", "y_unit": "unit", "unit": "alias for y unit",
  "error_bar": "sd | se | ci95 | none",
  "fit": true, "fit_group": false,
  "significance": {"method": "...", "pairs": []},
  "log_y": false,
  "title": "figure title", "panel": "A",
  "venue": "default_single_column | default_double_column | single column | double column | journal name",
  "width_mm": 89, "height_mm": 65, "dpi": 600,
  "formats": ["pdf", "png", "svg"]
}
```

Notes:

- `x`/`y` may be column names **or** data-dictionary labels. The pipeline uses the dictionary label and unit for axes unless overridden.
- `chart_hint` is a hint, not a command to make a misleading chart. The pipeline records `chart_type`, `chart_reason` and `rejected_alternatives`. For example, a fit through unordered categorical x is rejected and routed to a distribution display.
- `fit_group: true` draws group-specific OLS lines and 95% confidence bands. Without it, an overall fit is drawn. The confidence band is for the **mean response**, not a prediction interval.
- `error_bar` must be explicit; if absent, a bar chart defaults to ±1 SD and records that assumption. SE, SD and 95% CI are never conflated. For n=1 the uncertainty is `null` (not zero).
- Unsupported formats (e.g. `emf`) produce an explicit, out-of-scope `format_gaps` entry; PDF/PNG/SVG are still delivered. Never fabricate EMF.
- `significance`: the Skill never invents asterisks. If a case supplies a real test result, reproduce its method and labels and note "not recomputed" in the caption. Use explicit methods/corrections otherwise.
- Heights/widths are in millimetres. `venue` may be a string alias or an object (`name`, `width_mm`, `height_mm`, `dpi`, `min_font_pt`). Explicit per-figure `width_mm`/`height_mm`/`dpi` win.

## What the pipeline writes

All paths are relative to the output directory (`/app/output` by default in the production command).

| Path | Contents |
|---|---|
| `result.json` | Lean, result-first document: `case_id`, current/top contract values, compact figure summaries, status, exceptions with source locators, artifacts, sources, run state and reproducibility. |
| `result_full.json` | Complete audit detail: full evidence map, per-figure lineage/QA, output manifest and every duplicate/contract field. Use this when a reviewer needs row-level proof. |
| `figure_caption.md`, `data_summary.csv`, `data_table_clean.csv`, `quality_checks.json`, `plot_script.py`, `change_records.json`, `reproduce.sh` | Current-interface artifacts generated from the same run; contract fields that name them receive real relative paths. |
| `report.md` | Human-readable narrative: task, figures, captions, quality, evidence, limitations, work-order assumptions. |
| `captions.md` / `captions.json` | Standalone captions independent of the main text. |
| `figure_N.pdf` / `.png` / `.svg` | Publication exports (PNG default 600 dpi; never below 300 dpi after the floor). Vector PDF embeds TrueType fonts; SVG keeps editable text. |
| `figure_N.csv` / `.tsv` | Actual plotted row-level data with `__source_row__`; for a correlation heatmap this is the row table supporting pairwise correlations. |
| `figure_N_spec.json` | Resolved chart, labels, venue, font, palette, assumptions, rejected alternatives, file paths. |
| `figure_N_analysis.json` | Chart-specific statistics, tests, error-bar definition, numeric verification, y-scale decisions. |
| `figure_N_lineage.json` | Input-row ids, required columns, excluded rows with reasons, pair-specific n for heatmaps. |
| `figure_N_correlation.csv` / `_correlation_pairs.csv` / `_loadings.csv` / `_bins.csv` / `_counts.csv` | For heatmaps, PCA, histograms and count/composition charts, the exact numeric tables behind the visual. |
| `cleaned_data.csv` | Typed, normalised table with `__source_row__`; no imputation. |
| `data_quality.json` | Row/column counts, duplicates, per-column missing/sentinel/invalid/non-finite counts, outliers, constant/high-cardinality flags, group sizes. |
| `source/source_data.csv` | Frozen raw snapshot (values before typing). |
| `source/case_snapshot.json`, `source/source_meta.json`, `source/queries.sql` | Original case, dataset provenance/hash and SQLite query. |
| `evidence/cleaning_rules.json`, `evidence/input_resolution.json` | Declared rules, attempted paths, resolved path, source kind. |
| `tables/descriptive_statistics.csv` | Numeric n, missing, mean, SD, SE, 95% CI, median, quartiles, min/max, IQR, outlier count. |
| `tables/category_counts.csv`, `tables/group_sizes.csv` | Complete category counts (never top-N truncated) and group sample sizes. |
| `tables/correlations_all.csv` | Pairwise-complete Pearson/Spearman, p, 95% CI and BH-adjusted p for all continuous pairs. |
| `tables/group_tests_all.csv` | Overall tests + assumption checks for categorical × continuous pairs. |
| `tables/statistics.json` | Structured statistics for downstream use. |
| `repro/scripts/`, `repro/case.json`, `repro/REPRODUCE.md` | Self-contained replay bundle from the frozen snapshot. |
| `reproducibility.json` | Second full-chain run results and deterministic-artifact hash comparison. |
| `output_manifest` (inside `result.json`) | Per-file byte size and SHA-256 for delivered artifacts. |

## Required quality behaviour

1. **Scientific fit**
   - Bar length starts at zero; bars show means only with explicit error bars and raw points overlain.
   - Boxes show median/quartiles/1.5×IQR whiskers (not SD); violins show density but are only used when each group has enough observations; raw points always remain.
   - Scatter fits use OLS and a 95% mean-response band; no line through unordered categories; no extrapolation beyond the observed x range.
   - Heatmaps use pairwise-complete Pearson r on a fixed `[-1, 1]` diverging scale centered at 0; correlation is annotated numerically.
   - Categorical counts preserve all categories; >8 categories or long labels switch to a horizontal layout with a taller canvas.
   - Values and units come only from the actual table/dictionary; never label an unknown unit.
2. **Readability**
   - Default base font is driven by the smaller of width and 1.55×height; minimum 6 pt; constrained layout prevents clipping.
   - Okabe–Ito colour-blind-safe palette plus marker shapes and line styles; labels/position also encode groups so greyscale prints remain readable.
   - Light dashed horizontal grid, no top/right spines; colour bars labelled; panel letters placed outside the plotting area.
   - CJK presence triggers a real CJK font search. If none is found, the caption/status warns instead of claiming success.
   - Log scale is used only when explicitly requested and eligible (all positive and ≥2 orders of magnitude); bars become point/mean markers on a log axis and the change is documented.
3. **No silent data changes**
   - Missing/declared sentinels/invalid numeric/date cells are per-column, counted, and excluded only for figures needing that field.
   - Complete duplicate rows are retained and reported by default.
   - Outliers are flagged by 1.5×IQR and retained; no automatic removal.
   - Every figure records `n_input`, `n_used`, `n_excluded`, and source-row lineage. A partial result must identify its limits.
4. **Verifiability**
   - Each figure's means/SD/medians/quartiles, Pearson r, OLS slope/r, histogram counts or category counts are recomputed from the saved row-level data and compared with the plotted numbers (`numeric_verification`).
   - Each figure is exported to PDF + PNG + SVG unless the backend fails; a requested in-scope format missing makes that figure partial.
   - PNG DPI, pixel dimensions, non-blank content; PDF header and TrueType embedding flags; SVG editable `<text>` presence are audited.
   - The complete chain is re-run from the frozen snapshot and deterministic artifacts are SHA-256 compared. A failed reproducibility check makes the overall status `partial`.
5. **Contract**
   - `result.json` retains `case_id` and **every original `output_contract` key** at top level.
   - Exact names and documented aliases (`figures`/图件, `data_to_visual_map`/映射, `evidence_map`/证据, `状态说明`/status, `analysis`/结果, `data_quality`/质量与复现证据, `anomalies`/异常说明) are bound; unknown fields are reported in `contract_bindings` rather than hidden.
   - Current-interface fields are populated with real values: `figure`/`figure_vector` (relative PNG/PDF paths), `plotting_code` (`plot_script.py`), `caption` (`figure_caption.md`), `data_summary`, `clean_table`, `quality_checks`, `chart_selection_rationale` (chart type/reason/rejections), `exceptions`, and `status`.
   - `status` is the current public string `success | partial | refused`; the old detailed object remains under `status_detail` (`complete`, `partial`, `empty`, `input_error` plus unmet items). Unmet items, unsupported formats, missing data and failures also go into `anomalies` and `uncertainties`.
   - `output_contract` contains the resolved field values; the unchanged requirement text is retained in `contract_requirements` and per-field mappings in `contract_bindings`.
   - `result.json` is deliberately lean (about 13–20 KB for a current-interface case, versus up to ~250 KB for full multi-figure audit output). The full evidence map, per-figure QA and manifest are retained in `result_full.json`; current-interface top-level contract values and exceptions with source locators stay in the lean file.

## Agent workflow after the run

1. **Check the honesty signal first.** Open `result.json` and read `status`, `status_detail.unmet`, `figures.*.status`, `format_gaps`, and `reproducibility`. Do not describe a `partial` or `refused` result as success.
2. **Visually inspect the actual PNGs** (and PDF/SVG if needed): look for clipped labels, overlapping legends, boxes/garbled Chinese, missing units, wrong series colours, misleading axes, blank panels, or plots that do not answer the case question. Pixel/DPI checks do not substitute for this review.
3. **Check chart semantics against the task and dictionary.** The figures must answer the actual `task_instruction`; the Skill must not substitute a canned answer based on dataset name.
4. **If a figure is semantically wrong**: edit `figure_requests` (or the generated work case's requests), not the finished image, then re-run the pipeline. Keep the same `case_id`, data, dictionary and output contract.
5. **If a figure is genuinely broken**: report the real error/limitation. A missing figure is better than a fabricated one.
6. **Final response**: state what output files were produced, how many figures were requested/delivered, key numeric findings with sources (figure/table/row), data-quality anomalies, and any assumptions/limitations. Do not claim benchmark scores the platform has not produced.

## Dependencies

Pure Python + Scientific Python stack; **no R required**.

```bash
python3 -m pip install -r /skills/weekly-skill/requirements.txt
# or minimally:
python3 -m pip install numpy pandas scipy matplotlib Pillow pypdf openpyxl
```

`numpy`, `pandas`, `scipy`, `matplotlib`, and `Pillow` are required for the full pipeline. `pypdf` is optional (PDF metadata normalisation/audit); `openpyxl` is optional for `.xlsx`; `.xls` may additionally need `xlrd`. If a package is missing, the pipeline writes an honest partial/error result and lists the missing dependency instead of claiming a figure. Install only when needed; do not assume the evaluator has network access.

## Minimum invocation example

The bundled synthetic example (24 rows, explicitly **not** a fixed case) is in `examples/min_example/`:

```bash
python3 -B scripts/pipeline.py \
  --case examples/min_example/input/case.json \
  --out /tmp/sci-viz-min-example
```

It demonstrates a treatment comparison (mean bar + SD + raw points) and a shoot-length × fruit-mass scatter coloured by treatment with an overall OLS fit. The corresponding illustrative output excerpt is `examples/min_example/expected/example_result_excerpt.json`; it is labelled as an example and is **not** a formal case answer.

## Maintainer notes

- Version: `1.2.0`. Current-interface additions: material-role resolution, SQL dump support, value-shaped contract fields, status/status_detail separation, stable numeric classification across CSV snapshots, deterministic `run.log` exclusion, a materials-interface example, lean `result.json` plus `result_full.json`, source-line exception evidence, and a current-interface `clean_table` alias.
- The Skill is intentionally data-independent: it contains no UCI Concrete/Iris/Wine observations, no precomputed answers and no hidden-case scores. All figures and statistics must be regenerated from the case at runtime.
- Additions should preserve: no-imputation / no-silent-outlier-removal, dynamic output-contract binding, the three core export formats, numeric verification, and the second full-chain reproducibility run.
- `suggest_workorder.py` is deterministic; if you change its keyword routing, update `workorder_assumptions` and the regression test documentation.
