# Minimal invocation example (SYNTHETIC — NOT A FORMAL CASE)

This directory demonstrates the multistep Skill interface with a **synthetic** 24-row
greenhouse data set. It is not a fixed challenge case and none of its figures/results are
formal test answers.

## Input

`input/case.json` contains:

- 24 synthetic rows, 3 processing groups, one deliberately missing fruit mass;
- a `data_dictionary` with labels/units;
- two explicit figure requests:
  - F1: group mean bar with ±SD, raw observations overlaid;
  - F2: shoot length vs fruit mass, coloured by group, with an **overall** OLS fit
    (`fit_group: false`);
- an `output_contract` covering both the legacy outputs (`figures`,
  `data_to_visual_map`, `evidence_map`, `状态说明`) and the multistep outputs (`steps`,
  `field_mapping`, `data_flow`, `cleaning_sensitivity`, `report_numbers`, `self_check`).

## Run

From the submission root:

```bash
python3 -B scripts/run_multistep.py \
  --case examples/min_example/input/case.json \
  --out /tmp/multistep-min-example

# equivalent root entrypoint
python3 -B run.py --case examples/min_example/input/case.json --out /tmp/multistep-min-example

python3 -B scripts/validate.py \
  --case examples/min_example/input/case.json \
  --result /tmp/multistep-min-example/result.json
```

On the platform the production command is:

```bash
python3 -B /skills/weekly-skill/scripts/run_multistep.py \
  --case /input/case.json --task /input/task.md --out /app/output
```

## What the example demonstrates

- **F1** (`bar_with_error_points`): bars start at 0; error bars explicitly ±1 SD; raw
  observations are overlaid; the one missing mass is excluded for this figure and counted
  in the lineage.
- **F2** (`scatter_with_fit`): group colours **and** marker shapes; an overall OLS line
  with a 95% mean-response confidence band; r/p/n annotation; units on both axes.
- **Multistep layer**: eight-step ledger (`steps.json`), field mapping with unit-gap
  check, raw-row duplicate sensitivity, `data_flow.json`, report-number trace with row
  lineage, independent `multistep_validation.json`, and a per-file manifest.
- **Traceability**: every figure's numbers, caption and report values come from
  `figure_N_analysis.json` / `data_quality.json` / `tables/statistics.json`; the report
  index points to those objects and to `__source_row__` ids. No number is retyped from a
  screenshot.
- **Both**: 600-dpi PNG + PDF + editable SVG; CSV/TSV plotting rows with source row ids;
  spec/analysis/lineage JSON; numeric recomputation; PDF/PNG/SVG QA; second full-chain
  engine run and SHA-256 comparison; original `output_contract` fields preserved in
  `result.json`.

## Illustrative output

`expected/example_result_excerpt.json` is an excerpt of an actual local wrapper run on this
synthetic input. It is included only to show the interface and a few resulting values
(step statuses, group means/SDs, overall OLS r/slope, field-mapping/duplicate-sensitivity
counts, report-number counts, captions, validation). It is **explicitly marked as an
example** and is not a formal case result.

The real run writes many more files than the excerpt:

```
result.json
result_full.json
report.md
steps.json
field_mapping.json / .csv
cleaning_sensitivity.json
report_numbers.json
data_flow.json
multistep_validation.json
manifest.json
captions.md / captions.json
figure_1.pdf / .png / .svg / .csv / .tsv / _spec.json / _analysis.json / _lineage.json
figure_2.pdf / .png / .svg / .csv / .tsv / _spec.json / _analysis.json / _lineage.json
cleaned_data.csv
data_quality.json
source/source_data.csv, source/source_meta.json, source/task.md
evidence/cleaning_rules.json, evidence/input_resolution.json, evidence/data_quality_full.json
tables/descriptive_statistics.csv, category_counts.csv, group_sizes.csv,
        correlations_all.csv, group_tests_all.csv, data_dictionary.csv, statistics.json
repro/scripts/, repro/case.json, repro/REPRODUCE.md
reproducibility.json
```

The example run used to produce the excerpt returned public `status = "success"`
(`status_detail.overall = "complete"`) with two delivered figures and passed the
multistep validation; the full number/lineage audit is in `result_full.json`.
Treat it as an interface example, not a formal score.
