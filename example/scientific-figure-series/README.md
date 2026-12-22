# scientific-figure-series

A text-only Agent Skill for creating and extending **visually consistent series
of scientific figures**. It locks one canonical drawing per scientific object,
one palette/font/stroke system, and one graph layout rule; then it composes
editable SVG plus real PNG previews while preserving exact labels, node/edge
counts, panel structure and orientation.

The central design choice is:

> **The image model generates isolated canonical object artwork, not final
> figures.** Labels, nodes, edges, arrows, panels, counts, fonts and geometry
> are produced by the editable SVG/PNG scene renderer. Changing a figure later
> changes the scene/config, not the object art.

The package is a submission for the Agentic Science Playground challenge
**科研绘图·系列图的素材与风格统一** (`challenge-c6011c12`). It contains no prepared
case answers, no fixed-case papers, no binary images and no invented benchmark
score. Runtime figures are generated during evaluation.

## What it solves

- A series of scientific diagrams where the same object is drawn differently or
  changes color/font from page to page.
- A new or replacement figure that should reuse the already-approved object
  drawings and style rules.
- An AI agent that would otherwise ask a text-to-image model to redraw a whole
  graph and thereby change labels, counts, arrows or layout.
- A figure that must match a source figure's labels; source SVG text and optional
  raster OCR/sidecar labels can be audited against the generated output.

The Skill separates three concerns:

1. **Canonical assets** — one drawing per logical object (`asset_map.json`).
2. **Style lock** — palette, fonts, line/stroke rules, node geometry, panel
   rules and generation prompt (`style_config.json`).
3. **Exact content/scene** — labels, node/edge counts, orientation, panels and
   counts (`series_plan.json`), rendered as SVG and PNG.

## Quick start

```bash
# 0. Inspect unknown case inputs and their output contract
python3 -B /skills/weekly-skill/scripts/intake_case.py \
  --case /input/case.json --task /input/task.md --work /app/work

# 1. Write style_config.json, asset_map.json and series_plan.json
#    (use the schemas in references/, and the example in examples/min_example/)

# 2. Render SVG + PNG and copy portable configs/assets to /app/output
python3 -B /skills/weekly-skill/scripts/build_series.py \
  --plan /app/work/series_plan.json --case /input/case.json --out /app/output

# 3. Audit source labels, validate structure/content/contract, then build result
python3 -B /skills/weekly-skill/scripts/audit_content.py \
  --case /input/case.json --plan /app/work/series_plan.json \
  --out /app/output --work /app/work
python3 -B /skills/weekly-skill/scripts/validate_series.py \
  --case /input/case.json --plan /app/work/series_plan.json --out /app/output
python3 -B /skills/weekly-skill/scripts/build_result.py \
  --case /input/case.json --plan /app/work/series_plan.json --out /app/output
python3 -B /skills/weekly-skill/scripts/validate_series.py \
  --case /input/case.json --plan /app/work/series_plan.json \
  --out /app/output --require-result
```

If an object has no provided asset, create prompts and call the runtime's image
generation tool:

```bash
python3 -B /skills/weekly-skill/scripts/asset_prompt_pack.py \
  --asset-map /app/work/asset_map.json --style-config /app/work/style_config.json \
  --out-dir /app/work
```

Normalize the generated object:

```bash
python3 -B /skills/weekly-skill/scripts/normalize_asset.py \
  --input /app/work/assets/<object>.raw.png \
  --out /app/work/assets/<object>.png
```

## Files and responsibilities

```
SKILL.md                               Agent contract, workflow and decision rules
README.md                              This overview
SUBMISSION.md                          Required challenge explanation (好任务/好作品/好效果)
requirements.txt                       Python dependencies
assets/default_style.json               Editable neutral fallback style
references/style_lock.md                Style schema, precedence and reuse rules
references/asset_pipeline.md            Canonical asset selection, image prompts, normalization
references/case_adapter.md              Mapping unknown case inputs and output contracts
references/scene_and_validation.md      Scene/node/edge schema, auto layout, validation, result
scripts/intake_case.py                  Compact, non-interpreting report of unknown JSON/assets
scripts/build_series.py                 Compose editable SVG + PNG from a scene plan
scripts/normalize_asset.py              Background removal, trim, resize, palette hints
scripts/asset_prompt_pack.py            Fixed style prompts for missing object assets
scripts/audit_content.py                Source-label vs output-label comparison
scripts/validate_series.py              Content, asset reuse, style and contract checks
scripts/build_result.py                 Result.json builder (contract-aware)
scripts/figureseries.py                 Renderer/style/font/scene core library
examples/min_example/                   Text-only synthetic example (3 figures + replacement)
GITHUB_URL.txt                          Public link to this Skill directory
```

All files are UTF-8 text. The example assets are vector JSON; no PNG/PDF/PPTX is
included. At runtime, generated figures and normalized image assets may be
binary and belong under `/app/output`.

## Style and content model

`style_config.json` holds named palette roles, typography, canvas, node and
panel geometry, connector rules and the image-generation prompt contract.
`asset_map.json` holds one canonical asset per logical object with provenance,
used-in figure IDs and optional provided variants. `series_plan.json` holds the
actual content: titles, labels, nodes (with counts), edges, panels, orientation
and a `content_check` block.

The renderer:

- auto-lays out a graph by edge levels or a grid unless explicit coordinates are
  supplied, then centers the result in the panel;
- draws `count` copies of a canonical object icon (optional ×N badge off by
  default);
- supports `arrow`, `line`, `dashed`, `bidirectional` and `inhibit` connectors;
- supports multiple panels with labels/titles, standalone text, explicit
  coordinates, LR/TB orientation, optional legend boxes and 2× PNG preview
  scale;
- fits edge labels into the clear gap between cards (and auto-layout reserves
  label space); `panel_layout`/`panel_cols`/`panel_rows` control automatic panel
  grids; legend/node overlap is reported as a warning;
- embeds raster/SVG image assets in SVG and composites them into PNG;
- writes plain editable SVG (shapes, text, groups, embedded images, arrow
  markers); labels stay as real `<text>` elements.

## Example and local validation

The `examples/min_example` series is synthetic and has no image-generation
dependency: seven inline vector objects, three figures (including a replaced
figure), 11 nodes, 8 edges, exact labels/counts, and an output contract. Run it
with the quick-start commands after replacing the paths with
`examples/min_example/input/case.json` and
`examples/min_example/plan/series_plan.json`.

Local tests are **not official fixed-case or hidden scores**:

- Example: 3/3 figures produced real SVG and PNG, validation `pass` with no
  errors/warnings after `result.json`; 11 nodes, 8 edges, 7 canonical assets,
  zero label overflows, exact required labels/object counts, one asset per
  logical object; visual inspection of the three rendered figures. Source SVG
  labels audit: 32 labels, 32/32 coverage, no missing/extra labels.
- Content-audit negative test: changing one node label from `Pyrometallurgy` to
  `Pyro processing` produced `audit_status=fail`, one missing source label and
  one extra label.
- Long-label test: a 4-node flow with three long edge labels expanded its gaps,
  wrapped labels inside the gaps and rendered without label overflow.
- Reuse test: added `fig-04` using the identical style config and asset map
  (`mode: added`); 4/4 figures rendered and content validation passed with 15
  nodes and 11 edges, without redefining any canonical asset.
- Replacement: `fig-03` is `mode: replaced` and uses the same `spent_cell`,
  `cathode_powder` and existing style.
- Raster asset path: a 600×400 white-background synthetic asset was normalized
  to 357×297 RGBA (border-connected white removed), embedded in a figure and
  rendered to SVG/PNG.
- Image prompt pack: a missing asset produced one fixed-style prompt with the
  locked palette, negative prompt, aspect ratio and seed.
- `intake_case.py` produced a structured report for the synthetic case and found
  its images; it deliberately left final semantic mapping to the agent.

Limitations that remain:

- The Skill's scene model is strongest for **structured scientific diagrams**
  (nodes, panels, connectors, exact labels). A fully free-form illustration or a
  data plot with arbitrary axes would need a scene extension or a full-panel
  raster asset; the built-in vector fallback only supports simple shapes.
- Exact generated-object style depends on the runtime image tool. The package
  provides the fixed prompt, normalization and repeatable style lock, but it
  cannot guarantee the image model's visual quality.
- Object artwork in SVG is embedded as an image, while layout, labels, shapes
  and arrows remain editable vector elements.
- The organizer's fixed cases and Wenyon dataset could not be downloaded in
  this local environment: the Wenyon CLI exists, but the required Bohrium
  authentication and the local Application Control restriction prevented the
  downloader from running. Local validation is synthetic, not a score.
- The official test cases may use different key names; `references/case_adapter.md`
  and `intake_case.py` are designed for explicit mapping, but no hidden case is
  bundled or guessed here.

## Dependencies

```bash
python3 -m pip install -r requirements.txt
```

`Pillow` is required. `numpy` is optional and improves border-connected
background removal. `cairosvg` is optional and is used only to rasterize SVG
assets into PNG previews; PNG assets are preferred.

## Public GitHub link

This Skill is published in the DeepAnalyze public fork:

`https://github.com/Simyee0620/DeepAnalyze/tree/main/example/scientific-figure-series`

The exact link is also recorded in `GITHUB_URL.txt` for the challenge.
