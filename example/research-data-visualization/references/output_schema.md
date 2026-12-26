# Output schema and contract binding

`result.json` is the lean, result-first document. Current-interface cases use a top-level
shape close to the public interface (`case_id`, `status`, `output_contract`, `artifacts`,
`analysis`, `exceptions`, `uncertainty`, `change_records`, `run_state`, `sources`) plus
`result_full.json` for the complete audit. Legacy/custom cases retain the richer legacy
sections in the full result; the lean file still carries every requested contract field.

## Top-level `result.json`

Always present:

- `case_id` — exact original identifier.
- `skill` — name/version.
- `generated_at` — ISO-8601 timestamp with offset.
- `task` — task text and character count.
- `figures` — `{n_requested, n_delivered, n_failed, figures:[...]}`.
- `data_to_visual_map` — flat array with `figure_id`, `source_column`, `visual_channel`,
  `display_label`, `unit`, `note`.
- `evidence_map` — input/case provenance, frozen raw snapshot hash, cleaned data hash,
  cleaning rules, input resolution, tables, script hashes, environment versions,
  reproduction info and a pointer to the output manifest.
- `status` — current public status string `success` / `partial` / `refused`.
- `status_detail` — `{overall, completed, unmet, notes}` (legacy detailed status).
- `analysis` — input/column overview, quality summary, descriptive/correlation/group test
  results, per-figure summaries and work-order assumptions.
- `data_quality` — per-column missing/sentinel/invalid/non-finite counts, duplicates,
  outliers, constant/high-cardinality flags, group sizes and rules.
- `captions` — caption objects.
- `tables` — table name → relative path.
- `anomalies` — structured list of missing/invalid/duplicate/constant/format/figure errors.
- `uncertainties` — figure-level notes and small-sample flags.
- `limitations` — scope boundaries.
- `reproducibility` — presence/outcome of the second full-chain run.
- `output_manifest` — every delivered file except `result.json` itself, with bytes/SHA-256.
- `baseline_comparison` — seven qualitative dimensions (chart selection, axes/encoding,
  annotation/caption, export specification, reproducibility, anomaly degradation, contract
  adherence); each records the typical baseline failure, this Skill's handling and evidence
  paths. It never fabricates baseline scores (`baseline_score_fabricated: false`).
- `output_contract` — resolved field values (artifact paths/text/lists) in the current interface.
- `contract_requirements` — original contract requirement text.
- `result_full` — relative path to the complete audit JSON (`result_full.json`).
- `contract_bindings` — per original contract field: chosen section and status.

Then, for every original `output_contract` key, a top-level value is written:

| Contract key (examples) | Bound section |
|---|---|
| `figures`, `图件`, `图表`, `图` | `figures` |
| `data_to_visual_map`, `映射`, `数据到视觉映射` | `data_to_visual_map` |
| `evidence_map`, `证据`, `证据记录`, `来源定位` | `evidence_map` |
| `状态说明`, `status`, `运行状态` | final `status` |
| `analysis`, `analysis_results`, `分析结果`, `结果` | `analysis` |
| `data_quality`, `质量与复现证据`, `质量` | `data_quality` |
| `anomalies`, `异常说明`, `异常` | `anomalies` |
| `uncertainty`, `uncertainties`, `不确定性` | `uncertainties` |
| `limitations`, `限制`, `局限` | `limitations` |
| `report`, `报告` | `"report.md"` |
| `captions`, `图注` | `captions` |
| `tables`, `表` | `tables` |
| `figure`, `figure_png`, `主图` | `figure_path` (relative PNG path) |
| `figure_vector` | `figure_vector_path` (relative PDF path) |
| `plotting_code`, `plot_script`, `code` | `plotting_code_path` (`plot_script.py`) |
| `caption`, `figure_caption` | `caption_path` (`figure_caption.md`) |
| `data_summary` | `data_summary_path` (`data_summary.csv`) |
| `clean_table` | `clean_table_path` (`data_table_clean.csv`) |
| `quality_checks`, `qa` | `quality_checks_path` (`quality_checks.json`) |
| `chart_selection_rationale` | chart type/reason/rejections object list |
| `exceptions`, `anomalies` | exception list |

Matching is exact first, then documented alias, then a narrow keyword heuristic. An
unknown field is retained and bound to the closest evidence/analysis section as
`best_effort`; it is never silently dropped. `status_detail.unmet` records genuine missing items.
The current public top-level `status` string is final (`success|partial|refused`);
`status_detail` carries the detailed object. The old `状态说明` field continues to receive
the detailed object when requested.

## `status`

- `success` — all requested figures delivered (including any out-of-scope format gaps,
  which do not downgrade completeness), file QA passed, contract fields bound, and the
  reproducibility re-run passed.
- `partial` — at least one figure failed/partial, a required in-scope format missing, a
  reproducibility mismatch, dependency failure, or other unmet item.
- `refused` — no figure was requested/created or case/data could not be read at all.
  `case_id`/contract where available, plus `error.json`, and no figure is fabricated.

`status_detail.overall` keeps the old four-level vocabulary (`complete`, `partial`,
`empty`, `input_error`). `status_detail.unmet` items are `{item, reason}`. `status_detail.notes` contains figure warnings and
assumptions. Unsupported formats (e.g. EMF) are `format_gaps` with `in_scope=false` and do
not, by themselves, make a figure partial; the core PDF/PNG/SVG set is always delivered.

## Per-figure entry

- `figure_id`, `file_prefix`, `status` (`delivered`/`partial`/`error`), `purpose`.
- `chart_type`, `requested_chart_hint`, `chart_reason`, `assumptions`,
  `rejected_alternatives`.
- `venue` (name/width/height/dpi/min_font_pt), `style` (actual font, palette, minimum font).
- `format_gaps`, `layout_adjustments`.
- `files` (pdf/png/svg/csv/tsv/spec/analysis/lineage, plus chart-specific tables).
- `n_input`, `n_used`, `n_excluded`.
- `labels` (x/y/title).
- `analysis` (chart-specific series/tests/fits/verification; see below).
- `caption` (`figure_id`, `language`, `title`, `short`, `standalone_text`, `notes`).
- `lineage` (counts, required columns, rules, path; the full exclusion list is in the
  lineage file, with a short preview here).
- `data_to_visual_map`.
- `qa` (formats, dps, dimensions, non-blank, text/path/font checks).
- `reproducibility` (currently null inside the entry; the run-level result is authoritative).

### Chart-specific `analysis`

| Chart | Key content |
|---|---|
| bar / points-with-mean | series n/mean/SD/SE/CI/median/quartiles/error; overall group test; pairwise tests; error type; y-scale decision; numeric verification |
| box / violin / strip | series summaries, summary method, overall/pairwise tests, y-scale decision, verification |
| scatter | x/y/group, fit_drawn, fit_group, per-fit OLS fields (n, slope, intercept, r, p, R², RMSE, MAE, slope CI), groups, verification |
| histogram | Sturges bin count/edges, n, mean/SD/median/summary, bin table path, verification |
| line | x kind, group list, number of x levels, y-scale decision, verification |
| count | complete counts list, layout orientation, verification |
| stacked | x order, group order, contingency table, verification |
| heatmap | variables/labels, r matrix, per-pair n/p/CI/Spearman/BH, colour scale, verification |
| PCA | variables, explained variance ratios, loadings, method note, verification |

## Error handling examples

| Failure | Behaviour |
|---|---|
| Dataset path unresolved | Write `input_error` result/report/error.json with attempted paths; no figure. |
| Column not found for one figure | That figure gets `status=error` with error message; other figures continue; overall partial. |
| Empty complete-case subset | Figure error with lineage; no fake plot. |
| Unsupported `emf` | `format_gaps` entry; PDF/PNG/SVG delivered; figure remains delivered. |
| Missing CJK font | Font warnings are recorded; text may render with missing glyphs; caption/status says so. |
| Missing SciPy/matplotlib | Honest partial/error result naming the missing package; no invented figures. |
| QA failure (blank PNG, missing format) | Figure/overall partial; no false `complete`. |
| Reproducibility hash mismatch | Overall partial; mismatches list file and reason. |
| malformed case JSON | Input error result with exception type/message/traceback in `error.json`/result. |

## Caption content

Each standalone caption carries: figure id/chart type, title, n_used/n_input/n_excluded,
analysis-level method (bar/box/OLS/heatmap/histogram/line/count/PCA), group summaries and
test results where relevant, error-bar definition, colour/encoding redundancy, data source
(dataset name when supplied), and the observational/no-extrapolation/no-imputation
limitations. Numeric values are sourced from computed results, never from prose templates
alone. Unsupported format gaps are listed after the caption in `captions.md`.
