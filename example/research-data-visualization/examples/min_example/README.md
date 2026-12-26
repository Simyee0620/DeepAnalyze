# Minimal invocation example (SYNTHETIC — NOT A FORMAL CASE)

This directory demonstrates the Skill interface with a **synthetic** 24-row greenhouse
data set. It is not a fixed challenge case and none of its figures/results are formal test
answers.

## Input

`input/case.json` contains:

- 24 synthetic rows, 3 processing groups, one deliberately missing fruit mass;
- a `data_dictionary` with labels/units;
- two explicit figure requests:
  - F1: group mean bar with ±SD, raw observations overlaid;
  - F2: shoot length vs fruit mass, coloured by group, with an **overall** OLS fit
    (`fit_group: false`);
- an `output_contract` with `figures`, `data_to_visual_map`, `evidence_map` and `状态说明`.
- the current-interface implementation also emits `plot_script.py`, `figure_caption.md`,
  `data_summary.csv`, `data_table_clean.csv`, `quality_checks.json`, `change_records.json`
  and `reproduce.sh`; a second synthetic fixture in `../materials_example/` demonstrates
  `materials` role resolution and top-style contract fields.

## Run

From the submission root:

```bash
python3 -B scripts/pipeline.py \
  --case examples/min_example/input/case.json \
  --out /tmp/sci-viz-min-example

python3 -B scripts/validate.py \
  --case examples/min_example/input/case.json \
  --result /tmp/sci-viz-min-example/result.json
```

On Windows, use the Python interpreter available in your environment. The production run
on the platform uses:

```bash
python3 -B /skills/weekly-skill/scripts/pipeline.py \
  --case /input/case.json --task /input/task.md --out /app/output
```

## What the example demonstrates

- **F1** (`bar_with_error_points`): bars start at 0; error bars explicitly ±1 SD; raw
  observations are overlaid; the x-axis label states “柱=均值；误差线=±1 SD；点=原始观测”;
  group n is shown on the ticks; the one missing mass is excluded for this figure and
  counted in the lineage.
- **F2** (`scatter_with_fit`): group colours **and** marker shapes; an overall OLS line
  with a 95% mean-response confidence band; r/p/n annotation; units on both axes.
- **Both**: 600-dpi PNG + PDF + editable SVG; CSV/TSV plotting rows with source row ids;
  spec/analysis/lineage JSON; numeric recomputation; PDF/PNG/SVG QA; second full-chain
  re-run and SHA-256 comparison; original `output_contract` fields preserved in
  `result.json`.

## Illustrative output

`expected/example_result_excerpt.json` is an excerpt of an actual local run on this
synthetic input. It is included only to show the interface and a few resulting values
(group means/SDs, overall OLS r/slope, captions, QA/reproducibility flags). It is
**explicitly marked as an example** and is not a formal case result.

The real run writes many more files than the excerpt:

```
result.json
report.md
captions.md / captions.json
figure_1.pdf / .png / .svg / .csv / .tsv / _spec.json / _analysis.json / _lineage.json
figure_2.pdf / .png / .svg / .csv / .tsv / _spec.json / _analysis.json / _lineage.json
cleaned_data.csv
data_quality.json
source/source_data.csv, source/case_snapshot.json, source/source_meta.json
source/task.md
evidence/cleaning_rules.json, evidence/input_resolution.json, evidence/data_quality_full.json
tables/descriptive_statistics.csv, category_counts.csv, group_sizes.csv,
        correlations_all.csv, group_tests_all.csv, data_dictionary.csv, statistics.json
repro/scripts/, repro/case.json, repro/REPRODUCE.md
reproducibility.json
```

The example run (used to produce the excerpt) returned current `status = "success"`, with
`status_detail.overall = "complete"`, 2 requested / 2 delivered figures and
`reproducibility.passed = true`. That is a local synthetic regression result, not a score
on the challenge's fixed cases.
