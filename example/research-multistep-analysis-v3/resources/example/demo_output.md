# Minimal invocation example (synthetic, illustrative)

All content below is a synthetic demonstration of the skill's interface and is
explicitly marked as an example. It is not the output of any formal evaluation case.

## Input (synthetic)

demo_data.csv: 13 rows x 4 columns, injected faults:
- missing sentinel `-999` (row S03) and `NA` (row S10)
- exact duplicate (row S07 appears twice)
- outlier `41.7` (row S12)

case.json: asks to clean, compare groups, draw one figure.

## Invocation

    python3 pipeline.py --case /skills/weekly-skill/resources/example \
        --work /tmp/work --out /tmp/out \
        --rules /skills/weekly-skill/resources/example/demo_rules.json

(runtime paths: --case /input --work /app/work --out /app/output)

## Illustrative output (structure; numbers are example values)

    /tmp/out/
      result.json          status: complete, case_id: demo-001-synthetic
      report.md            9 sections, all numbers computed
      run_summary.md       what happened and what to decide next
      statistics.json      compare: Mann-Whitney U (small n) with assumptions recorded
      data/demo_data_cleaned.csv   12 rows after dedupe (missing cells kept as NaN)
      figures/fig01_compare_groups.png + .caption.txt
      evidence/            input snapshot, rules, change_log.jsonl, qc_report.json

Example change-log entries (synthetic):

    {"ts": "...", "kind": "missing", "message": "sentinel numeric codes converted to NaN: {'measure': 1}"}
    {"ts": "...", "kind": "dedupe",  "message": "exact duplicates dropped: 1 rows (demo_data.csv)"}

Example QC lines (synthetic):

    [pass] row conservation demo_data.csv: raw=13, dropped=1, cleaned=12
    [pass] figure file figures/fig01_compare_groups.png: > 512 bytes

These are examples of the format only. Do not reuse these numbers for real cases.
