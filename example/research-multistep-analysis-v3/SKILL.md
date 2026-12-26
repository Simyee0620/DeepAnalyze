---
name: multistep-science-data-analysis
description: >-
  Auditable end-to-end workflow for scientific tabular and SQLite data analysis:
  import, rule-logged cleaning with cell-level provenance, assumption-checked
  statistics, chart selection, SQLite queries, and a contract-checked report plus
  result.json. Use for any task that cleans, compares, models, visualizes, or
  queries research data and must return reproducible numbers and evidence.
---

# Multistep Scientific Data Analysis (v2.1.1)

One deterministic pipeline does the analysis; you read the case, run two commands,
confirm decisions, close gaps, and finalize. Do not hand-write the whole chain
unless the pipeline file is genuinely absent (then follow resources/protocol.md).

## Commands (in the runtime the skill directory is /skills/weekly-skill)
- one-shot (wrapper): `python3 /skills/weekly-skill/run.py --case /input --work /app/work --out /app/output [--rules /app/work/case_rules.json]` — runs pipeline + finalize and writes `run_manifest.json`
- pipeline: `python3 /skills/weekly-skill/pipeline.py --case /input --work /app/work --out /app/output [--rules /app/work/case_rules.json]`
- finalize: `python3 /skills/weekly-skill/finalize.py --case /input --out /app/output`

If `/skills/weekly-skill/pipeline.py` is missing, locate it (`ls -R /skills`) and use its absolute path.

## Non-negotiable loop (budget <= 12 requests per case)
1. READ: `/input/case.json`, `/input/task.md`, and any data dictionary / output-contract / interface file under `/input` (`ls -R /input`). Note the exact `case_id` and every required output field.
2. RULES (only if the task explicitly demands non-default handling): write `/app/work/case_rules.json` (schema in resources/result_schema.json). Keys: missing_tokens, dedupe {mode, keys, keep}, outlier_action (keep|drop|cap), impute {method, group}, unit_conversions, group_col, measure_cols, primary_table, regression {target}, figures, sql_queries. Omit anything the task does not demand — conservative defaults apply and are logged.
3. RUN pipeline (command 1). Outputs: result.json, report.md, run_summary.md, statistics.json, data/*_cleaned.csv, figures/, database/, evidence/.
4. CHECK: read `/app/output/run_summary.md`. Resolve every "NEEDS YOUR DECISION" item (edit case_rules.json, re-run pipeline once). Confirm each cleaning action is authorized: duplicates removed only when the task asks; outliers kept unless authorized; missing values stay NaN unless imputation is ordered.
5. GAP-FILL: for each task requirement not covered (specific SQL, join, figure, metric), write ONE small script `/app/work/gap_N.py`, run it, merge its output into report.md and result.json. Keep the script as evidence. Numbers must come from computed output.
6. FINALIZE (command 2): discovers output-contract fields from case.json and separate contract/interface files (including fenced JSON/YAML blocks and required/optional groups), fills aliases from computed outputs, validates, writes `evidence/final_validation.json`. If it lists missing fields, fill them in `/app/output/result.json` with computed values (or a gap script) and re-run finalize until `missing` is empty. Never invent a value to silence a missing field — record the limitation and keep status `partial`.
7. FINAL CHECK: `python3 -c "import json; json.load(open('/app/output/result.json'))"`; confirm report.md numbers match statistics.json; state the final status in your reply.

## What the pipeline computes (details in resources/)
- Cleaning: encoding fallback (utf-8 / gb18030 / latin-1), delimiter sniff, missing tokens and sentinel codes (-999, 9999, ...) to NaN only when authorized, exact/key dedupe only when authorized, near-duplicates reported, headerless CSV detection (column names parsed from task prose or col_1..col_n), outlier flags by IQR(1.5) union MAD(3.5) with MAD gated by mad >= 0.5*IQR (or IQR=0) kept by default, imputation only when authorized, unit conversion into a new column. Every change is logged in `evidence/change_log.jsonl` and cell-by-cell in `evidence/cleaning_changes.csv`; cleaned tables keep `_row_id` and `_flag_outlier_<col>` columns; `evidence/field_mapping.csv` lists column roles and units.
- Statistics: descriptive stats with 95% CI; group comparison gated by Shapiro-Wilk + Levene (Student t / Welch t / Mann-Whitney U; ANOVA+Tukey or Kruskal-Wallis+Dunn-Bonferroni), every task-named measure compared with Benjamini-Hochberg correction; Pearson + Spearman; OLS with coefficients, SE, p, R2, RMSE, MAE and a 70/30 holdout when n >= 80 and prediction is requested.
- Figures: box+points for group comparison, scatter for relationships/regression, histogram for distributions, line for trends, annotated heatmap for many-variable correlation; every caption carries units, n and the test result. 150 dpi PNG.
- SQLite: read-only introspection of tables/schema/row counts/sample rows; executes SQL from case_rules.json or fenced ```sql blocks in task.md; writes query CSVs; failures recorded. When /input has no tabular file, the largest SQLite table is loaded as the primary analysis table.
- Report: `report.md` follows the task language (Chinese/English), rounds numbers to ~4 significant digits, uses Markdown tables, and draws every number from the same computed dicts as result.json.

## Honesty rules
- Never fabricate data, numbers, package versions, or scores.
- A stage failure is recorded in `anomalies` and the run continues; status becomes `partial`, not hidden.
- If a required contract field cannot be computed, leave it null, list it in `anomalies`, and keep status `partial`.
- `resources/example` is synthetic demonstration data: never copy its numbers into a real case.
