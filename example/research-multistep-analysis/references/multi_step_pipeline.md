# Multistep pipeline, trace and failure contract

This reference describes the layer added by `scripts/run_multistep.py` on top of the
figure/statistics engine. The engine is still the source of the figures, statistics,
captions, line-level data, QA and the second full-chain reproducibility pass. The
orchestrator adds an auditable ledger and trace around that engine; it does not
regenerate or overwrite source data.

## 1. Stage ledger (`steps.json`)

Every execution has eight ordered stages:

| Stage | Name | Required evidence |
|---|---|---|
| S1 | case_load | case path/hash, task chars, `case_id`, original `output_contract` |
| S2 | data_import | resolved source/table/query, raw snapshot, row/column counts, source kind |
| S3 | field_alignment | source columns vs dictionary label/type/unit, unmatched/unused fields, unit gaps |
| S4 | cleaning | missing/sentinel/invalid counts, duplicate rule, outlier rule, rows in/out, sensitivity row effect |
| S5 | statistics | descriptive/correlation/group-test counts, assumptions, multiple-comparison correction |
| S6 | visualization | requested/delivered figures, per-figure status, errors, row-level lineage |
| S7 | report_generation | report and number-trace counts, artifacts |
| S8 | reproducibility | engine rerun performed/passed and compared file count |

Each item has:

```json
{
  "step_id": "S4",
  "name": "cleaning",
  "status": "complete | partial | failed | empty | not_requested | not_run",
  "inputs": [],
  "rules": [],
  "result": {},
  "row_effect": {},
  "artifacts": [],
  "failures": []
}
```

`completed_steps`, `failed_steps`, `not_run_steps`, `errors` and `recovery` summarize the
ledger. A failed figure does not abort independent figures; the engine records per-figure
errors and the report keeps the failure visible. Rerun the same command to regenerate all
artifacts deterministically. If no record key exists, exact duplicate rows are retained in
the primary and a dedupe sensitivity is provided; the orchestrator never silently removes
them.

## 2. Field alignment (`field_mapping.json` / `.csv`)

Rows describe each source column:

- `source_column`, `dictionary_key`, `label`, `unit`, `unit_declared`, `declared_type`;
- `in_dictionary`, missing/sentinel/invalid/outlier counts from `data_quality`;
- top-level `unmatched_source_columns`, `unused_dictionary_fields`, `unit_gaps`.

The dictionary is authoritative. A source column is never silently renamed. Unmatched
columns and unused dictionary fields are exposed as gaps; undeclared units are not guessed.
Only columns declared continuous/numeric/etc. are eligible for `unit_gaps`, so categorical
group names are not falsely flagged.

## 3. Cleaning and duplicate sensitivity (`cleaning_sensitivity.json`)

The engine primary retains raw rows when no record key is declared. The orchestrator
re-reads the raw snapshot, detects exact duplicates on raw source values, and records a
separate sensitivity:

- `rows`: raw/typed duplicate counts, primary rows, deduplicated rows, removed rows;
- `distribution`: raw vs deduplicated n/mean/SD/median for continuous columns;
- `figures`: group tests, correlation pairs and OLS fits recomputed on the deduplicated
  data and compared with the figure's raw-row result;
- a policy note that the sensitivity is not a silent replacement for the primary.

This makes the duplicate rule reviewable without forcing an arbitrary deletion rule when
the case supplies no record identifier.

## 4. Report-number trace (`report_numbers.json`)

The trace contains every numeric leaf from the data-quality, statistics and figure-analysis
objects, plus row-count summary numbers. Each entry has:

```json
{
  "claim": "figure_2_analysis.json#/overall_test/p_value",
  "value": 1.2e-10,
  "source": "figure_2_analysis.json#/overall_test/p_value",
  "source_file": "figure_2_analysis.json",
  "source_pointer": "/overall_test/p_value",
  "row_lineage_id": "F2",
  "figure_id": "F2",
  "group": null
}
```

`row_lineage` objects list the plotting CSV, the `__source_row__` column, all used row ids,
and group-specific row ids. The engine's `figure_N.csv` and `figure_N_lineage.json` remain
the authoritative row-level records. A number in `report.md` must be traceable to an entry;
if a figure or calculation is missing, the report must not substitute a retyped value.

## 5. Data flow (`data_flow.json`)

Nodes and edges connect `source/source_data.csv` → `field_mapping.json` →
`cleaned_data.csv` → `tables/statistics.json` → figures → `report.md`, with row counts and
artifact paths. This is the quickest way to locate which stage changed the analysis set.

## 6. Self-check (`multistep_validation.json`)

The orchestrator checks:

- `case_id` and every original contract field are present; bindings are not unmet;
- the eight-step ledger is complete and each step records inputs/rules/result/artifacts;
- field mapping covers every source column;
- report-number sources exist;
- report and figure states are consistent; empty tables are allowed to have no figure and
  are normalized to `empty`;
- the engine's second-pass reproducibility succeeded; data-flow and cleaning-sensitivity
  objects are present; there is no unresolved input error.

`passed` means chain consistency, not official scoring or scientific peer review.

## 7. Normalized status and failures

- `complete`: the engine and all requested deliverables succeeded.
- `partial`: some requested deliverable/figure failed or is unsupported; the exact failure is
  in the step ledger, caption and `status.unmet`.
- `empty`: the input table has zero data rows; the wrapper normalizes the engine's partial
  figure failure to `empty` while preserving the failure record.
- `input_error`: explicit source, field or dependency problem; no analysis is fabricated.
  An unresolved explicit dataset path lists every attempted path; it is not replaced by a
  nearby control JSON file.

The wrapper exit code is 0 for `complete`/`partial`/`empty` and 1 for `input_error`; the
authoritative state is always `result.json.status.overall`.

## 8. Output-contract binding

The engine binds the original contract once. The wrapper removes stale contract-generated
keys, adds the multistep sections, and re-binds the original contract without self-binding
old placeholders. New exact aliases include:

`steps`, `report_numbers`, `field_mapping`, `data_flow`, `cleaning_sensitivity`,
`self_check`/`validation`, `descriptive_statistics`, `inference`, `interpretation`,
`report_content`, `cleaned_data`, `source`, and existing figure/data-to-visual/evidence
names. Unknown keys are still recorded in `contract_bindings`; no fabricated section is
invented.

## 9. Reproducibility boundary

The engine performs the full second-pass rerun and compares deterministic artifacts. The
wrapper runs after that pass and adds derived ledger/trace files. These are deterministic
functions of the engine output and are included in the per-file manifest. The wrapper does
not claim an independent second execution of itself; `repro/scripts/run_multistep.py` and
the full commands are included so a reviewer can rerun the complete chain.
