# Analysis report template

Structure used by the pipeline to generate report.md. All numbers between braces
are filled from computed output; never type a number by hand into a report.

# Analysis report

- case_id: `{case_id}`
- generated: {timestamp} (pipeline v1, seed {seed})

## 1. Objective
{task title / first task line}

## 2. Data inventory
- each input file: path, rows x columns, sha256 prefix
- each database: file, tables

## 3. Cleaning summary
- per rule applied: rule id, what it did, rows affected
- outliers flagged per column (kept / dropped / capped)
- remaining missing values per column
- duplicates: exact / near groups found and what was done

## 4. Statistical results
- descriptive statistics per measure (n, mean, sd, median, Q1/Q3, min/max, 95% CI)
- group comparison: design, assumption checks (Shapiro, Levene), primary test with
  statistic/df/p/effect size, post-hoc pairs with p (and Bonferroni p)
- correlations: Pearson r (p, n) and Spearman rho (p, n)
- regression: coefficients with SE and p, R^2, RMSE, MAE, n, holdout results

## 5. Figures
- embedded figures with captions (n, variables, test result)

## 6. Database results
- per query: SQL text, rows returned, result file, or the failure reason

## 7. Quality checks
- row conservation, recompute checks, figure existence, result.json validity

## 8. Anomalies and limitations
- every anomaly, unknown, skipped requirement, assumption caveat

## 9. Reproducibility
- the exact pipeline command, input hashes, library versions, seed,
  pointers to evidence/ (change log, cleaning changes, rules, QC, final validation)

## 10. Contract checklist (appended by finalize.py)
- table of every output_contract field with filled=yes/no and its source
  (case.json / contract file / auto-fill alias); missing fields are named in
  anomalies and force status=partial

