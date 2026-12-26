# research-multistep-analysis

Version 1.2.0 · <https://github.com/Simyee0620/DeepAnalyze/tree/main/example/research-multistep-analysis>

A pure-Python Agent Skill for turning a research case's actual tabular data into an
auditable **multistep** analysis: import → field alignment → cleaning → statistics →
figures → report → reproducibility. It is a submission for the Agentic Science Playground
challenge **科研多步骤数据分析** (`agent-6aefb2fd`).

It contains no prepared answers, no fixed-case observations and no invented benchmark
scores. Every figure, table and report number is regenerated from the case's runtime input.

## Why this Skill exists

A scientific analysis fails long before the final PNG looks wrong: a source column is
silently renamed, a declared sentinel is treated as a number, duplicate rows are dropped
without a rule, a group comparison is reported without its sample size, a chart is chosen
for the dataset name rather than the question, or a report number cannot be traced back to
the calculation that produced it. This Skill makes the whole chain explicit:

```
case + task + data dictionary
→ S1 case_load
→ S2 data_import (raw snapshot, source hash, read-only SQLite)
→ S3 field_alignment (source column ↔ dictionary label/type/unit; gaps exposed)
→ S4 cleaning (missing/sentinel/invalid/duplicate/outlier rules, row effects)
→ S5 statistics (descriptive, correlations, group tests, assumptions, multiplicity)
→ S6 visualization (figure + caption + source-row lineage + numeric verification)
→ S7 report (numbers generated from the same calculation objects; report_numbers trace)
→ S8 reproducibility (full engine re-run + hash comparison)
→ result.json bound to every original output_contract field
```

Each stage writes a step record with inputs, rules, results/row counts, artifacts and
failures. A second reader can locate the failure or reproduce the result without guessing.

## Quick start

```bash
# Full flow; figure_requests are auto-suggested when absent.
python3 -B /skills/weekly-skill/scripts/run_multistep.py \
  --case /input/case.json --task /input/task.md --out /app/output

# equivalent root convenience entry (works from any current directory)
python3 -B /skills/weekly-skill/run.py \
  --case /input/case.json --task /input/task.md --out /app/output
```

Review a natural-language work order first if needed:

```bash
python3 -B /skills/weekly-skill/scripts/suggest_workorder.py \
  --case /input/case.json --task /input/task.md --out /app/work/case.json
# review figure_requests + workorder_assumptions, then:
python3 -B /skills/weekly-skill/scripts/run_multistep.py \
  --case /app/work/case.json --task /input/task.md --out /app/output
```

`run_multistep.py` is the deployed entrypoint. `pipeline.py` remains the internal
figure/statistics engine and is copied into `repro/scripts/`; it is not the only interface
and should not be used to bypass the multistep ledger.

Dependencies:

```bash
python3 -m pip install -r requirements.txt
```

## Repository layout

```
SKILL.md                          Agent contract: inputs, commands, output rules, failure handling
README.md                         This overview
SUBMISSION.md                     Challenge-specific rationale and local development evidence
requirements.txt                  Python dependencies
scripts/
  run_multistep.py                Deployed orchestrator: engine + step ledger + field mapping
                                  + duplicate sensitivity + number trace + validation
  pipeline.py                     End-to-end figure/statistics engine, contract binding, evidence, repro
  sci_viz_core.py                 Dataset I/O, typing, quality, statistics, contract binding
  plotting.py                     Nine chart families, typography, colour, export, QA
  suggest_workorder.py            Deterministic NL → figure_requests proposal
  validate.py                     Independent result/contract/file validator
references/
  chart_selection.md              Chart rules and rejected alternatives
  statistics_and_quality.md       Statistical definitions, missing/sentinel rules, verification
  export_specs.md                 Canvas, fonts, colour accessibility, formats, QA
  output_schema.md                result.json / per-figure / error schema
  multi_step_pipeline.md          Step ledger, field alignment, cleaning sensitivity and number trace
examples/min_example/
  README.md                       Minimal call and explanation (synthetic; not a fixed case)
  input/case.json                 Synthetic 24-row example with a bar and a scatter request
  expected/example_result_excerpt.json  Illustrative output excerpt, explicitly not a formal result
examples/materials_example/       Current-interface materials mapping demo (data/dictionary/workorder)
```

## Core guarantees

- **Actual data only**: reads inline rows, CSV/TSV, JSON, Excel, SQL text dumps and read-only SQLite; accepts both legacy `dataset` and current `materials` mappings;
  records every attempted path. An unresolved explicit dataset path becomes a clear
  `input_error`; it is not silently replaced by a nearby JSON file.
- **Multistep ledger**: eight stages, each with inputs, rules, result, row effect, artifacts
  and failure state; `data_flow.json` links source → cleaned → statistics → figures → report.
- **Field alignment**: every source column is matched to the dictionary label/type/unit;
  unmatched source columns, unused dictionary fields and undeclared continuous units are
  exposed in `field_mapping.json`.
- **Explicit cleaning**: per-column missing/sentinels, invalid values; duplicates counted
  and retained in the primary when no key exists; 1.5×IQR outliers flagged and retained.
  A raw-source dedupe sensitivity (`cleaning_sensitivity.json`) reports row/statistic
  changes; it does not silently replace the primary.
- **Statistics**: descriptive statistics, pairwise-complete Pearson/Spearman with Fisher-z
  CIs and BH correction, group overall tests with assumption checks/effect sizes and
  pairwise comparisons, regression fits; all source tables are saved.
- **Chart integrity**: bar length from zero; explicit error bars and raw points; box/violin/
  points; OLS + 95% mean-response band; pairwise-complete heatmap on a fixed [-1,1] scale;
  counts and stacked composition from zero; PCA on standardised data. Rejected alternatives
  are recorded.
- **Readability**: Okabe–Ito colour-blind-safe palette plus marker/line redundancy; mm canvas;
  minimum 6 pt; CJK font discovery; constrained layout; log-scale eligibility checks.
- **Traceable reporting**: `report_numbers.json` maps numeric leaves to source JSON pointers
  and source-row lineage; `report.md` is generated from the same objects and never retypes
  a number from an image.
- **Reproducibility**: raw snapshot, code, rules, versions, commands, per-file hashes and a
  second full-chain engine run. Wrapper artifacts are deterministic functions of that output.
- **Contract**: `case_id` and every original `output_contract` key are present at top level;
  new multistep keys are documented aliases; unknown keys are reported in `contract_bindings`.
- **Interface compatibility**: `result.json` keeps the full legacy shape read by the 6a
  scorer (status object, full report-number index, `output_manifest`, `report_content`)
  and adds current aliases; `result_lean.json` is the compact current-interface sidecar,
  and `result_full.json` keeps the complete number/lineage/hash audit. The public
  `success | partial | refused` value is in `public_status` / `status_text`.
- **Honesty**: errors/limitations produce `partial` or `refused` (legacy detail under `status_detail`); no EMF is faked,
  no significance stars are auto-generated, no baseline score is invented.

## Minimal example (synthetic)

```bash
python3 -B scripts/run_multistep.py \
  --case examples/min_example/input/case.json \
  --out /tmp/multistep-min-example
```

The example uses 24 synthetic observations with a processing-group bar (mean ± SD + raw
points) and a continuous relationship coloured by group with an overall OLS fit. It also
exercises the multistep ledger, field mapping, duplicate sensitivity and report-number trace.
It is for interface/regression testing only; it is not any fixed evaluation case.

## Validation

```bash
python3 -B scripts/validate.py \
  --case examples/min_example/input/case.json \
  --result /tmp/multistep-min-example/result.json
```

The orchestrator also writes `multistep_validation.json` (contract, ledger, field coverage,
number-trace sources, figure consistency and engine reproducibility). Expected on the
synthetic example: all checks pass, figures delivered, numeric verification passed, core
formats present, and reproducibility passed. See
`examples/min_example/expected/example_result_excerpt.json` for an illustrative excerpt.

## License / attribution

The Skill implementation is original, written for this challenge. It uses the SciPy,
pandas, NumPy, matplotlib and Pillow Scientific Python stack. Method choices (zero-baseline
bars, box definitions, pairwise-complete correlations, Fisher-z CIs, BH correction, Sturges
bins, Okabe–Ito palette, mean-response OLS bands) are documented in `references/`. No
third-party code is vendored.
