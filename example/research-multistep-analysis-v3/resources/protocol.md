# Multistep Data Analysis — Full Operating Protocol (v2.1.1)

Reference used by the skill when more detail is needed than SKILL.md carries.
`pipeline.py` implements every stage below; `finalize.py` closes the output
contract. Use this document to understand outputs, extend the pipeline, or
re-implement a stage manually if a script is unavailable in the runtime.

## 1. Input inventory

At execution time the case lives in /input: case.json, task.md, and the material
files (CSV/TSV/Excel/JSON/SQLite), possibly with a data dictionary and an
output-contract or interface document. The pipeline walks /input recursively and
classifies files by extension and content (SQLite verified by header bytes, never
by file name). Every input file hash (sha256) is recorded in evidence.

## 2. Import rules

- Encodings tried in order: utf-8-sig, utf-8, gb18030, latin-1; chosen encoding recorded.
- CSV/TSV delimiter sniffed from the first 4 KB; separators , ; \t | supported.
- All columns are read as strings first so missing-value tokens are counted BEFORE
  numeric coercion; a column becomes numeric when >= 80% of non-missing cells parse.
- Excel requires pandas + openpyxl; unavailable -> failure recorded, not faked.
- JSON data files load as records; config-like JSON (name contains rule, config,
  contract, schema, meta, interface) is skipped as data.
- Multiple data files are all cleaned; statistics run on the primary table
  (rules.primary_table or the largest table).

## 3. Cleaning rules and provenance (all logged)

- Missing tokens -> NaN: "", NA, N/A, NaN, null, None, -, --, ND, #N/A and Chinese
  equivalents, plus rules.missing_tokens and dictionary missing codes when the task
  mentions missing values.
- Sentinel numeric codes (-999, 9999, -99, ...) are flagged; converted to NaN only
  when the task mentions missing values or rules authorize it.
- Exact duplicates: reported always; removed (keep first) only when the task asks
  for deduplication. Key dedupe: mode=key with keys + keep. Near duplicates after
  case/whitespace/full-width normalization are reported only.
- Outliers: IQR 1.5 union MAD 3.5 on numeric columns with > 8 observations and
  > 10 distinct values; the MAD criterion is only applied when mad >= 0.5*IQR
  (or IQR = 0), which avoids over-flagging skewed / zero-inflated real columns
  (e.g. Blast Furnace Slag) while keeping ordinary outliers flagged; default
  action keep + flag; rules may choose drop or cap (cap uses IQR bounds).

## 4. Task-to-design derivation

- Columns whose names appear in task.md (exact token or underscore->space) are
  "mentioned". Mentioned categorical columns win the group_col choice; otherwise
  categorical beats low-cardinality numeric. ID-like columns are excluded.
- Measures: rules.measure_cols > mentioned numeric columns > all numeric
  candidates. The group column is never a measure. When several measures are
  compared, each gets its own test and Benjamini-Hochberg q values (p_bh).
- Regression target: rules.regression.target > column named near predict/regress/
  预测/回归/拟合 in the task > mentioned numeric > name heuristic > last numeric.
- Any residual ambiguity is written to run_summary.md under "NEEDS YOUR DECISION"
  and to result.uncertainty, so the agent can confirm in one step.

## 5. Statistics

Descriptive: n, missing, mean, sd, median, Q1, Q3, min, max, 95% CI (t-based).
Decision table for group comparison (alpha = 0.05):
| Design | Checks | Test | Post-hoc |
|-|-|-|-|
| 2 groups normal + homoscedastic | Shapiro per group, Levene | Student t | — |
| 2 groups normal, heteroscedastic | as above | Welch t | — |
| 2 groups, any non-normal | Shapiro | Mann-Whitney U | — |
| >=3 groups normal + homoscedastic | Shapiro, Levene | one-way ANOVA | Tukey HSD |
| >=3 groups otherwise | — | Kruskal-Wallis | Dunn + Bonferroni |
Effect sizes: Cohen's d, rank-biserial r, eta-squared (ANOVA), epsilon-squared
(Kruskal-Wallis). Correlation: Pearson + Spearman with p and pairwise n.
Regression: OLS with intercept; coefficients, SE, p, R2, RMSE, MAE, n; 70/30
holdout (fixed seed) when n >= 80 and prediction is requested.
Scipy is used when available; numpy-only fallbacks implement the same formulas.

## 6. Figures and SQLite

- Figures decided from the task + data shape: compare_groups (box + points),
  scatter (fit line only if regression/drawn), histogram, line, annotated heatmap.
  Each figure: figures/figNN_<type>.png (150 dpi) + .caption.txt with variables,
  n and test result.
- SQLite: read-only connection, tables + PRAGMA table_info + row counts + 5-row
  samples; SQL from rules.sql_queries and from fenced ```sql blocks in task.md;
  results to database/<db>_qN.csv; failures recorded as anomalies.

## 7. Report, result.json, finalize

report.md sections: objective, data inventory, cleaning summary, statistical
results (Markdown tables, ~4 significant digits), figures, database results,
quality checks, anomalies/limitations, reproducibility, and (appended by finalize)
the contract checklist. Language follows the task (Chinese or English).

result.json minimum: case_id, status, summary{objective,key_findings,limitations},
results{cleaning,statistics,database,figures,report}, evidence{inputs,rules,
change_log,cleaning_changes,qc,environment,pipeline}, uncertainty, anomalies,
change_log, contract_checklist. Every field named by the case's output_contract is
placed at the top level.

finalize.py:
1. discovers contract fields from case.json keys (output_contract/contract/
   result_fields/required_fields/output_fields/expected_output) AND from separate
   contract/interface/deliverables files (*.json, *.md, *.txt, *.yaml) under /input;
2. fills missing top-level fields from computed outputs via aliases (cleaned_data,
   figures, statistics, report, ...);
3. validates: case_id matches, report exists, figure and referenced paths exist,
   contract fields non-null; writes evidence/final_validation.json and appends the
   contract checklist to report.md;
4. status stays honest: unresolved required fields -> status partial + anomaly.

## 8. Outputs layout

    /app/output/
      result.json              contract-complete structured result
      report.md                bilingual report with programmatic numbers + checklist
      run_summary.md           short summary + NEEDS YOUR DECISION items + next steps
      statistics.json          all computed statistics
      data/<name>_cleaned.csv  cleaned tables (_row_id, outlier flags preserved)
      figures/figNN_<type>.png (+ .caption.txt)
      database/<db>_qN.csv     SQL query results
      evidence/
        input_snapshot.json    files found, dictionary, task keywords
        task_analysis.json     language, mentions, column-role design, contract fields
        cleaning_rules.json    rules actually used
        change_log.jsonl       action-level log (rule, reason, counts, row ids)
        cleaning_changes.csv   cell-level provenance (row_id, original, cleaned, rule)
        field_mapping.csv      column roles, dtype, unit, dictionary description
        environment.json       python/library versions, seed, timestamps
        qc_report.json         QC checks and pass/fail
        final_validation.json  contract validation (written by finalize.py)
        run_log.txt            stage statuses and anomalies

## 9. Degenerate inputs — required behavior

| Situation | Behavior |
|-|-|
| Empty table (0 rows) | anomaly recorded; other stages continue; status partial |
| Empty /input or no data files | result.json still written, status partial, limits named |
| Missing column referenced by rules | anomaly recorded; that rule skipped; others applied |
| Mixed-type / non-numeric measure | comparison skipped with anomaly; descriptive on valid columns |
| Undecodable file | encoding fallbacks exhausted -> anomaly; file excluded with note |
| SQLite connect/query failure | error recorded per query; other queries still run |
| Missing library | capability flags degrade; failures recorded, not faked |
| Unfillable contract field | left null, listed in final_validation.json missing, status partial |

## 10. Gap-filling scripts

    cat > /app/work/gap_N.py <<'EOF'
    # read cleaned CSV from /app/output/data/; compute; write results
    EOF
    python3 /app/work/gap_N.py
Keep the script and reference it in result.json (evidence or the contract field
it produces). Use numpy/pandas/scipy/matplotlib or the standard library.

## 11. Finalization checklist

- [ ] result.json parses; case_id equals the case's id exactly
- [ ] finalize.py reports missing = [] (or status partial with the gap named)
- [ ] every output_contract field present and non-null
- [ ] every referenced artifact exists on disk
- [ ] report.md numbers match statistics.json / database query files
- [ ] change_log.jsonl and cleaning_changes.csv explain every data change
- [ ] anomalies list every failure, unknown, or skipped requirement
- [ ] no credentials, no fabricated data, no fabricated versions
