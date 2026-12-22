# Synthetic three-figure series example

This is a tiny, **synthetic** interface example for the Skill. It is not one of
the organizer's fixed cases and does not carry an official score.

## What is here

- `input/case.json` — a made-up battery-recycling series specification
  (style text, seven object assets, three figure targets, must-preserve notes
  and an output contract).
- `input/source/fig-01.svg`, `fig-02.svg`, `fig-03.svg` — minimal text-only
  source-figure stand-ins used to test source-label auditing. They are not
  images of real experiments.
- `plan/style_config.json` — a locked academic-flat style for this fictional
  series.
- `plan/asset_map.json` — seven inline vector objects. Keeping them vector means
  the example is entirely text and needs no image-generation model.
- `plan/series_plan.json` — three figures, 11 nodes and 8 edges. `fig-03` is a
  replacement (`mode: replaced`); all reused logical objects keep the same
  asset IDs.
- `expected/example_result_excerpt.json` — the result shape produced locally
  for this example (labelled as synthetic).

The figures are:

1. a pyrometallurgical route (3 nodes, 2 edges; one node has `count: 2`),
2. a closed-loop hydrometallurgical route (5 nodes, 4 edges),
3. a direct-regeneration replacement route (3 nodes, 2 edges).

## Run it

From the Skill root:

```bash
python3 -B scripts/build_series.py \
  --plan examples/min_example/plan/series_plan.json \
  --case examples/min_example/input/case.json \
  --out /tmp/series-example

python3 -B scripts/validate_series.py \
  --case examples/min_example/input/case.json \
  --plan examples/min_example/plan/series_plan.json \
  --out /tmp/series-example

python3 -B scripts/audit_content.py \
  --case examples/min_example/input/case.json \
  --plan examples/min_example/plan/series_plan.json \
  --out /tmp/series-example --work examples/min_example/plan

python3 -B scripts/build_result.py \
  --case examples/min_example/input/case.json \
  --plan examples/min_example/plan/series_plan.json \
  --out /tmp/series-example

python3 -B scripts/validate_series.py \
  --case examples/min_example/input/case.json \
  --plan examples/min_example/plan/series_plan.json \
  --out /tmp/series-example --require-result
```

The PNG previews and materialized output configs/assets are generated under the
temporary output directory; they are not part of this text-only package.

## Local result

With the package's tested renderer:

- 3/3 figures rendered real SVG + PNG;
- 11 nodes / 8 edges / 7 canonical vector assets;
- `validation_report.json` final status `pass`, no errors, no warnings;
- labels, node/edge counts, orientations and required object counts matched the
  plan's `content_check`;
- no label overflow;
- every logical object used one asset ID across all figures;
- `fig-03` is a replacement; the same style/asset map remains the source of
  truth;
- the source SVG audit found 32 labels and 32/32 coverage with no missing or
  extra labels.

The example does **not** exercise actual image generation. Use
`asset_prompt_pack.py` for missing objects and `normalize_asset.py` after an
image-generation tool produces raw object files. The Skill's tests of the
raster path (background removal → embed → preview) and prompt pack are
described in the root README/SUBMISSION.

## Reuse illustration

A separate local regression appended `fig-04` (`mode: added`) to the same plan
without changing style or assets: 4/4 figures rendered, 15 nodes/11 edges, and
content validation passed. That is the intended update pattern: load the
existing lock, reuse existing object IDs, add only the new content.
