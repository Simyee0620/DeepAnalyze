# Synthetic G04 example

This example is intentionally **not** an organizer case. It generates a
synthetic 1400×820 scientific-style figure with four labels and a flow diagram,
then uses the same plan schema a real case uses.

The PNG source is generated at runtime and is not part of the text-only
submission package.

```bash
python examples/min_example/make_example.py

python scripts/render_labels.py \
  --plan examples/min_example/label_plan.json \
  --case examples/min_example/case.json \
  --out /tmp/g04-example-output

python scripts/validate_labels.py \
  --case examples/min_example/case.json \
  --plan examples/min_example/label_plan.json \
  --out /tmp/g04-example-output

python scripts/build_result.py \
  --case examples/min_example/case.json \
  --plan examples/min_example/label_plan.json \
  --out /tmp/g04-example-output

python scripts/validate_labels.py \
  --case examples/min_example/case.json \
  --plan examples/min_example/label_plan.json \
  --out /tmp/g04-example-output --require-result --strict
```

The plan requests exactly three versions: `en`, `zh` and `bilingual`. Each
target supplies its own exact text; the old labels contain `10 um`, `H2O`,
`Enrgy` and `Cathode material`. The expected English replacements include
`10 μm` and `H₂O`, and the bilingual labels stack Chinese above English.

Generated files:

- `source.png` — synthetic source image (runtime only, not in the package);
- `case.json` — case-like input with exact texts and target languages;
- `label_plan.json` — label-edit plan consumed by the renderer.

See `SUBMISSION.md` for the actual local validation results and known limits.
