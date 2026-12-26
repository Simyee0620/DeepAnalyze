# research-data-visualization

A pure-Python (no R) Agent Skill for turning a research case's actual tabular data into
publication-ready, traceable figures with statistics, captions, lineage, QA and a
dynamic `output_contract` result.

- **Public repository:** <https://github.com/Simyee0620/DeepAnalyze/tree/main/example/research-data-visualization>
- **Version:** 1.2.0

This directory is a submission for the Agentic Science Playground challenge
**科研数据可视化** (`challenge-9562cc8d`). It contains no prepared answers, no fixed-case
observations and no invented benchmark scores. Every figure must be regenerated from the
case's runtime input.

## What it solves

Research figures fail in ways that are invisible in a "pretty" screenshot: a mean bar hides
the distribution, an error bar's meaning is unstated, an OLS line is fitted through
unordered categories, a heatmap uses the wrong colour range, Chinese labels render as boxes,
or the figure cannot be reproduced from its own data. This Skill makes the chain explicit:

```
case + data dictionary + task/figure work order
→ frozen raw snapshot
→ typed data + missing/sentinel/duplicate/outlier rules
→ chart selection (with rejected alternatives)
→ statistics + actual figure (PDF / 600-dpi PNG / editable SVG)
→ standalone caption + data-to-visual map + numeric verification
→ second full-chain re-run and SHA-256 comparison
→ result.json bound to every original output_contract field
```

## Quick start

```bash
# Full run; an honest result can be complete, partial, empty or input_error.
python3 -B /skills/weekly-skill/scripts/pipeline.py \
  --case /input/case.json --task /input/task.md --out /app/output
```

Optional review step when the case has natural-language task text but no `figure_requests`:

```bash
python3 -B /skills/weekly-skill/scripts/suggest_workorder.py \
  --case /input/case.json --task /input/task.md \
  --out /app/work/case.json
# review figure_requests + workorder_assumptions, edit if necessary, then:
python3 -B /skills/weekly-skill/scripts/pipeline.py \
  --case /app/work/case.json --task /input/task.md --out /app/output
```

Production dependencies:

```bash
python3 -m pip install -r requirements.txt
```

## Repository layout

```
SKILL.md                          Agent contract: inputs, commands, outputs, rules, failure handling
README.md                         This overview
SUBMISSION.md                     Challenge-specific "good task / good work / good effect"
requirements.txt                  Python dependencies
scripts/
  pipeline.py                     End-to-end orchestrator, contract binding, evidence, reproducibility
  sci_viz_core.py                 Dataset I/O, typing, quality, statistics, contract binding
  plotting.py                     Nine chart families, typography, colour, export, QA
  suggest_workorder.py            Deterministic NL → figure_requests proposal
  validate.py                     Independent result/contract/file validator
references/
  chart_selection.md              Chart rules and rejected alternatives
  statistics_and_quality.md       Statistical definitions, missing/sentinel rules, verification
  export_specs.md                 Canvas, fonts, colour accessibility, formats, QA
  output_schema.md                result.json / per-figure / error schema
examples/min_example/
  README.md                       Minimal call and explanation (synthetic; not a fixed case)
  input/case.json                 Synthetic 24-row example with a bar and a scatter request
  expected/example_result_excerpt.json  Illustrative output excerpt, explicitly not a formal result
examples/materials_example/        Synthetic example for the current `materials` interface
```

## Core guarantees

- **Actual data only**: reads inline rows, CSV/TSV, JSON, Excel, read-only SQLite and SQL text
  dumps; the current `materials` mapping is resolved by role (data/dictionary/work-order) and
  never mistakes a dictionary for the table. Every attempted path is recorded when resolution
  fails.
- **No silent data changes**: per-column missing/sentinels, invalid unparsable values, duplicate
  rows retained and counted, 1.5×IQR outliers flagged and retained, n=1 uncertainty `null`.
- **Chart integrity**: bar length from zero; with/without explicit error bars; box/violin/points;
  OLS + 95% mean-response band; pairwise-complete heatmap on a fixed [-1,1] scale; counts and
  stacked composition from zero; PCA on standardised data. Rejected alternatives are recorded.
- **Readability**: Okabe–Ito colour-blind-safe palette plus marker/line redundancy; mm canvas;
  minimum 6 pt; CJK font discovery; constrained layout; log-scale eligibility checks.
- **Reproducibility**: raw snapshot, code, rules, versions, commands, per-file hashes, and a
  second full-chain run from the snapshot. A mismatch marks the result partial.
- **Lean result**: `result.json` is a result-first, compact document (current-interface cases ~13–20 KB); the full evidence map, per-figure QA, output manifest and complete audit live in `result_full.json`.
- **Contract**: `case_id` and every original `output_contract` key are present at top level;
  current-interface fields receive real artifact paths/values (`figure`, `figure_vector`,
  `plotting_code`, `caption`, `data_summary`, `clean_table`, `quality_checks`,
  `chart_selection_rationale`, `exceptions`, `status`). `status` is
  `success|partial|refused`; the detailed object is `status_detail`. Requirements remain in
  `contract_requirements`, and unknown keys stay visible in `contract_bindings`.
- Exceptions carry source locators (`file:line` for tabular text inputs; table/row for SQLite)
  and the current-interface clean table uses a `source_line` column.
- **Honesty**: errors/limitations produce partial/input_error results; no EMF is faked, no
  significance stars are auto-generated, no baseline score is invented.

## Minimal example (synthetic)

```bash
python3 -B scripts/pipeline.py \
  --case examples/min_example/input/case.json \
  --out /tmp/sci-viz-min-example
```

The example uses 24 synthetic observations with a processing-group bar (mean ± SD + raw
points) and a continuous relationship coloured by group with an overall OLS fit. It is for
interface/regression testing only; it is not any fixed evaluation case.

The current `materials` interface is also demonstrated:

```bash
python3 -B scripts/pipeline.py \
  --case examples/materials_example/input/case.json \
  --task examples/materials_example/input/materials/task.md \
  --out /tmp/sciviz-materials-example
```

It uses a materials mapping (`data`, `dictionary`, `task`) and top-style contract fields
(`figure`, `figure_vector`, `plotting_code`, `caption`, `data_summary`, `clean_table`,
`quality_checks`, `chart_selection_rationale`, `exceptions`, `status`). The fixture is
synthetic and is not an official case.

## Validation

```bash
python3 -B scripts/validate.py \
  --case examples/min_example/input/case.json \
  --result /tmp/sci-viz-min-example/result.json
```

Expected on the synthetic example: contract fields present, figures delivered, numeric
verification passed, core formats present, and reproducibility passed. See
`examples/min_example/expected/example_result_excerpt.json` for an illustrative excerpt.

## License / attribution

The Skill implementation is original, written for this challenge. It uses the SciPy,
pandas, NumPy, matplotlib and Pillow Scientific Python stack. Method choices (zero-baseline
bars, box definitions, pairwise-complete correlations, Fisher-z CIs, BH correction, Sturges
bins, Okabe–Ito palette, mean-response OLS bands) are documented in `references/`. No
third-party code is vendored.
