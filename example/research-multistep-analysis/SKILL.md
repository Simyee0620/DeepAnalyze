---
name: research-multistep-analysis
description: "Run a traceable multistep scientific data analysis: load the actual table (CSV/TSV/JSON/Excel/read-only SQLite/inline), align fields to the data dictionary, clean with explicit missing/duplicate/outlier rules, compute statistics, render figures, and write a report whose numbers trace to calculations and data rows. Use for multistep research data analysis, field alignment, cleaning, statistical analysis, figures/captions, report generation, output contracts, failure handling, and reproducible evidence."
---

# Multistep Research Data Analysis（科研多步骤数据分析）

**A report is the end of a chain of evidence, not a decoration.** This Skill turns a case's actual data table into (1) a frozen import and field mapping, (2) an explicit cleaning ledger, (3) statistics with assumption checks and effect sizes, (4) real figures, (5) a report whose numbers are generated from the same calculation objects, and (6) audit/provenance evidence that a second person can re-run. Every stage emits a `steps.json` record with inputs, rules, results, row effects, artifacts and failures. It deliberately does **not** guess data from dataset names, invent missing values, silently remove outliers, or fabricate benchmark scores.

## The chain this Skill must preserve

```
case + task + data dictionary
→ S1 case_load
→ S2 data_import (raw snapshot, SQLite read-only, source hash)
→ S3 field_alignment (source column ↔ dictionary label/type/unit; gaps exposed)
→ S4 cleaning (missing/sentinel/invalid/duplicate/outlier rules, row effects)
→ S5 statistics (descriptive, correlations, group tests, assumptions, multiple comparisons)
→ S6 visualization (figure + caption + row lineage + numeric verification)
→ S7 report (numbers generated from the artifacts; report_numbers trace)
→ S8 reproducibility (full engine re-run + hash comparison)
→ output_contract bound at top level
```

The deployed entrypoint is `scripts/run_multistep.py` (the root `run.py` is an equivalent convenience wrapper). It runs the existing figure/statistics engine (`scripts/pipeline.py`) and then adds the multistep ledger. `pipeline.py` remains the internal engine and is included in `repro/scripts/`.

## When to use

- The case supplies `dataset` (inline rows, CSV/TSV/JSON/Excel, or a read-only SQLite/SQL-dump database), **or** the current public `materials` mapping (`data`, `dictionary`, `workorder`), plus a data dictionary and an analysis/visualization task.
- The case supplies `figure_requests[]` (chart hint, `x`, `y`, `group`, `variables`, labels, units, error bars, fit, export specs), or only a natural-language `task_instruction`.
- You need actual PDF + ≥300-dpi PNG + editable SVG, plotting tables, statistics, captions, lineage and a contract-complete `result.json`.
- You need explicit handling of missing values, declared sentinels, duplicates, small samples, constant variables, excessive categories, unsupported formats, or missing CJK fonts.

**Not for:** experimental design, causal inference, statistical-method invention, image post-processing/beautification, interactive dashboards, or submitting prepared answers for hidden cases.

## First action: read the actual case

Read `/input/case.json` and `/input/task.md` (when present), plus the actual data file. Do not infer the case from its dataset name or from any external example. The case's `task_instruction` is case-specific; the generic `task.md` is background material. Preserve the case's `case_id` and `output_contract` verbatim.

Supported `dataset` forms:

| Form | Example |
|---|---|
| Inline rows | `"dataset": {"columns": [...], "rows": [{...}, ...]}` |
| CSV / TSV / TXT | `"dataset": {"path": "iris/iris.csv"}` or `"iris.sqlite.csv"` (the real suffix decides the reader) |
| JSON table | `{"rows": [...], "columns": [...]}` or a list of records |
| Excel | `.xlsx` / `.xls` (requires `openpyxl`; `.xls` may require `xlrd`) |
| Read-only SQLite | `"dataset": {"path": "concrete.sqlite", "table": "Concrete_Data"}` or `{"path": "...", "sql": "SELECT ..."}` |
| Current `materials` | `"materials": {"data": "materials/iris.csv", "dictionary": "materials/dictionary.json", "workorder": "materials/task.md"}`; SQL text dumps are resolved as SQL material inputs |

Relative paths are resolved against `case.json`'s directory, nearby `input/` ancestors, the working directory, and `/input`. If a path fails, the pipeline records every attempted path and reports an honest error; it never invents data.

The `data_dictionary` is authoritative for `label`, `type`, `unit`, `allowed_values`, `missing_values` and `sentinels`. A numeric sentinel (for example `-999`) is used **only** when explicitly declared for that column. A column's original name is retained in lineage; its dictionary label is used on axes. Do not guess units that are not declared.

## Run

### 1. Recommended full flow (works with or without figure_requests)

```bash
# The orchestrator runs the engine and then adds the step ledger, field mapping,
# duplicate sensitivity and report-number trace. It auto-generates a deterministic
# work order when figure_requests are missing.
python3 -B /skills/weekly-skill/scripts/run_multistep.py \
  --case /input/case.json --task /input/task.md --out /app/output

# root convenience entry, equivalent to the command above
python3 -B /skills/weekly-skill/run.py \
  --case /input/case.json --task /input/task.md --out /app/output
```

If the case has no `figure_requests` and you want to review/steer the plan before rendering:

```bash
python3 -B /skills/weekly-skill/scripts/suggest_workorder.py \
  --case /input/case.json --task /input/task.md --out /app/work/case.json

# Read /app/work/case.json and its workorder_assumptions; edit figure_requests if needed,
# then run the orchestrator on the reviewed work order.
python3 -B /skills/weekly-skill/scripts/run_multistep.py \
  --case /app/work/case.json --task /input/task.md --out /app/output
```

The suggested work order is a **proposal**, not evidence. The orchestrator records all assumptions. Do not blindly accept a variable/chart choice when the task text or dictionary clearly says otherwise.

The public status vocabulary is `success`, `partial`, or `refused`, available as
`result.json.public_status`, `result.json.status_text` and `result_full.json.status`.
The exit code is `0` for `success`/`partial` and `1` for `refused`. For compatibility
with the 6a scorer and the original interface, `result.json.status` is the detailed
legacy object (`overall`, completed/unmet, multistep/self-check counts), duplicated in
`status_detail`; `result_lean.json` is the compact current-interface sidecar.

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

## What the orchestrator writes

All paths are relative to the output directory (`/app/output` by default in the production command).

| Path | Contents |
|---|---|
| `result.json` | Legacy-compatible full result: every v1.0 field (status object, full report-number index, `output_manifest`, `report_content`) plus current aliases, `public_status`, contract value mapping and step evidence. |
| `result_lean.json` | Compact current-interface sidecar: result-first contract values, step ledger and pointers; full number/lineage audit remains in `result_full.json`. |
| `result_full.json` | Complete audit: full figure statistics, report-number index with row lineage, full hashes/manifest, raw step evidence, all native engine sections and public status. |
| `report.md` | Human-readable narrative: task, figures, captions, quality, evidence, limitations, work-order assumptions. |
| `steps.json` | Eight-stage ledger: inputs, rules, result/row counts, artifacts, failures, recovery note, case_id, engine status. |
| `field_mapping.json` / `field_mapping.csv` | Source-column ↔ dictionary label/type/unit mapping; unmatched source columns, unused dictionary fields, continuous-field unit gaps. |
| `cleaning_sensitivity.json` | Raw-source duplicate-removed sensitivity compared with the retained-row primary (row effects, variable summaries, group tests, correlations, regressions). |
| `report_numbers.json` | Numeric-claim trace: every numeric leaf in the figure analyses, statistics and data-quality objects with its source file/JSON pointer; row-level lineage via `__source_row__`. |
| `data_flow.json` | Source → field mapping → cleaned → statistics → figures → report nodes/edges with row counts. |
| `multistep_validation.json` | Chain-consistency self-check (contract fields, ledger completeness, field coverage, number-trace sources, reproducibility, empty/input failure). |
| `manifest.json` | External per-file byte/SHA-256 manifest including `result.json`. |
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
| `output_manifest` (inside `result.json` and `result_full.json`) | Per-file byte size and SHA-256 for delivered artifacts; the external `manifest.json` also records the final result files. |

## Multistep contract

The orchestrator adds these top-level sections to `result.json` (and to the original
contract keys when the case asks for the same concept):

| Field | Meaning |
|---|---|
| `steps` | `{"steps": [{"step_id", "name", "status", "inputs", "rules", "result", "row_effect", "artifacts", "failures"}], "completed_steps", "failed_steps", "errors", "recovery", "engine_status"}`. Steps are S1 case_load, S2 data_import, S3 field_alignment, S4 cleaning, S5 statistics, S6 visualization, S7 report_generation, S8 reproducibility. |
| `field_mapping` | Dictionary alignment with per-column source/dictionary presence, declared type/unit, missing/sentinel/invalid counts, outlier counts, unmatched/unused fields and unit gaps. |
| `cleaning_sensitivity` | Primary rows kept + raw exact duplicate-removal sensitivity. Reports raw/typed duplicate counts, row effects, variable distributions and repeated group tests/correlations/regressions. It never silently replaces the primary. |
| `report_numbers` | Entries with `value`, `source` (`file#/JSON/pointer`), `source_file`, `source_pointer`, optional `group`, and `row_lineage_id`; `row_lineage` maps figure/Source rows to `__source_row__` and group members. |
| `data_flow` | Nodes and edges from source to cleaned, statistics, figures and report, with row figures. |
| `descriptive_statistics` / `inference` / `interpretation` | Convenience views over the engine statistics, figure overall tests and report/captions; the source artifacts remain authoritative. |
| `report_content` / `cleaned_data` | Full report text and cleaned-data path/row count/hash. |
| `multistep_validation` | Self-check record; `passed` is consistency-oriented, not a substitute for official scoring. |

Use the report-number trace instead of retyping a number from a PNG: every entry points
to the JSON field that produced the plotted value, and `row_lineage` points to the actual
source rows. A missing source file or a figure error is a real failure and is recorded as
such; the Skill does not fill the gap with invented content.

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
   - Exact names and documented aliases (`figures`/图件, `data_to_visual_map`/映射, `evidence_map`/证据, `状态说明`/status, `analysis`/结果, `data_quality`/质量与复现证据, `anomalies`/异常说明, `steps`/步骤, `report_numbers`/数字回填, `field_mapping`/字段映射, `data_flow`/数据流, `cleaning_sensitivity`/清洗敏感性, `self_check`/自检) are bound; unknown fields are reported in `contract_bindings` rather than hidden.
   - `status.overall` is one of `complete`, `partial`, `empty`, `input_error`. Unmet items, unsupported formats, missing data and failures go into `status.unmet`, `anomalies`, and `uncertainties`.
6. **Multistep honesty**
   - Every stage has an explicit input, rule, result/row effect, artifact and failure entry. A missing stage is visible; it is not replaced by a prose claim.
   - Field mapping issues (unmatched source columns, unused dictionary fields, undeclared continuous units) are surfaced before analysis; the Skill never guesses a unit or silently renames a column.
   - The primary report is explicit about its duplicate policy. If no record key is supplied, raw rows are retained and a raw-source dedupe sensitivity is reported; if a key/definition is supplied, the rule is followed and documented. No silent dedupe.
   - Every figure/stat/report number is traceable through `report_numbers.json` to its calculation object and source rows. Report text is generated from the same objects; the agent must not retype numbers from a screenshot.
   - A failed figure/input is recorded in the step ledger and report; the Skill emits an honest `partial`, `empty`, or `input_error` result instead of fabricating missing values or a success claim. Empty input is normalized to `empty`; unresolved explicit dataset paths raise a clear `input_error`.

## Agent workflow after the run

1. **Check the honesty signal first.** Open `result.json`: read `status` (`success|partial|refused`) and `status_detail.overall`/`status_detail.unmet`, then `figures.*.status`, `format_gaps`, `reproducibility`, and `multistep_validation`. Do not describe a `partial`/`refused` result as complete.
2. **Review the multistep ledger.** Read `steps.json`: are all eight stages present, which failed, what were the row effects, and do the artifacts exist? Read `field_mapping.json` for unmatched fields and undeclared units; read `cleaning_sensitivity.json` for the duplicate policy. A complete figure chain with an unreported field-mapping gap is not complete.
3. **Visually inspect the actual PNGs** (and PDF/SVG if needed): look for clipped labels, overlapping legends, boxes/garbled Chinese, missing units, wrong series colours, misleading axes, blank panels, or plots that do not answer the case question. Pixel/DPI checks do not substitute for this review.
4. **Check chart semantics against the task and dictionary.** The figures must answer the actual `task_instruction`; the Skill must not substitute a canned answer based on dataset name.
5. **Check report numbers against the trace.** Cross-check representative values through `report_numbers.json` (source file/JSON pointer) and `row_lineage` (source rows). Do not retype a value from a PNG; if a number is not traceable, treat it as unsupported.
6. **If a figure is semantically wrong**: edit `figure_requests` (or the generated work case's requests), not the finished image, then re-run the orchestrator. Keep the same `case_id`, data, dictionary and output contract.
7. **If a figure is genuinely broken**: report the real error/limitation. A missing figure is better than a fabricated one.
8. **Final response**: state the status, what output files were produced, how many figures were requested/delivered, the key numeric findings with sources (figure/table/row), data-quality anomalies/field gaps, step failures/recovery, and any assumptions/limitations. Do not claim benchmark scores the platform has not produced.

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
python3 -B scripts/run_multistep.py \
  --case examples/min_example/input/case.json \
  --out /tmp/multistep-min-example
```

It demonstrates the full chain: a treatment comparison (mean bar + SD + raw points), a shoot-length × fruit-mass scatter coloured by treatment with an overall OLS fit, the eight-stage ledger, field mapping, duplicate sensitivity, report-number trace and validation. The corresponding illustrative output excerpt is `examples/min_example/expected/example_result_excerpt.json`; it is labelled as an example and is **not** a formal case answer.

## Maintainer notes

- Version: `1.2.0`.
- The Skill is intentionally data-independent: it contains no UCI Concrete/Iris/Wine observations, no precomputed answers and no hidden-case scores. All figures and statistics must be regenerated from the case at runtime.
- Additions should preserve: no-imputation / no-silent-outlier-removal, dynamic output-contract binding, the three core export formats, numeric verification, the second full-chain reproducibility run, the step ledger, field mapping, duplicate sensitivity and report-number trace.
- `suggest_workorder.py` is deterministic; if you change its keyword routing, update `workorder_assumptions` and the regression test documentation.
- `run_multistep.py` is the deployed entrypoint. It never modifies the source; it adds only derived artifacts after the engine's own reproducibility pass. Its wrapper artifacts are deterministic functions of the engine output and are recorded with hashes in the manifest.
