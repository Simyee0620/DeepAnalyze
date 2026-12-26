# Multistep Scientific Data Analysis — 6a submission

This package is a derivative of the public repository
[`8731030lu/multistep-data-analysis-skill`](https://github.com/8731030lu/multistep-data-analysis-skill),
whose v2 submission recorded an official **76.67**; this checkout contains the
subsequent v2.1.1 regression-hardening fixes.

The upstream analysis engine is preserved unchanged:
`pipeline.py`, `finalize.py`, `resources/` and the analysis rules in `SKILL.md`.
Additions here are the attributed `UPSTREAM.md`, a one-shot `run.py` wrapper,
`run_manifest.json` after finalization, and package documentation.

## Run

```bash
python3 /skills/weekly-skill/run.py \
  --case /input --work /app/work --out /app/output
```

The wrapper runs `pipeline.py` then `finalize.py`, prints the public status, and
writes `run_manifest.json` with input/output SHA-256 hashes, command lines,
Python/packages and elapsed time. The two-command path remains available:

```bash
python3 /skills/weekly-skill/pipeline.py --case /input --work /app/work --out /app/output
python3 /skills/weekly-skill/finalize.py --case /input --out /app/output
```

## Inputs and outputs

- Inputs: `case.json`, `task.md`, data files (CSV/TSV/Excel/JSON/SQLite) and any
  dictionary/output-contract/interface files under `/input`.
- Outputs: `result.json`, `report.md`, `run_summary.md`, `statistics.json`,
  `data/*_cleaned.csv`, `figures/`, `database/`, `evidence/` and
  `run_manifest.json`.
- The engine logs every cleaning change cell-by-cell, records test assumptions,
  keeps primary rows unless dedupe/deletion is explicitly authorized, and marks
  unresolved requirements honestly as `partial`.

## Boundaries

This is a biological/experimental tabular-data workflow, not a substitute for
causal inference, image reconstruction or model training. The public engine has
no license file; copyright remains with the upstream author. See `UPSTREAM.md`.
