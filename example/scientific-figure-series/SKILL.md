---
name: scientific-figure-series
description: "Create or extend a visually consistent series of scientific figures: lock one canonical asset, palette, font and drawing rule per object; preserve scientific labels, node/edge counts, panel layout and orientation; generate editable SVG plus PNG previews, a reusable asset map and style configuration. Use for 科研绘图、系列图、素材复用、风格统一、科研插图/流程图、替换或新增图稿 and multi-figure visual consistency."
---

# Scientific Figure Series — style lock and asset reuse

This Skill turns a group of related scientific figures into **one visual
system**. It is deliberately not a "generate a pretty picture" prompt. Its core
rule is:

> **Generate canonical object artwork, not final figures.**
> The image model may draw one isolated object; the final series is composed
> from those canonical assets plus editable vector panels, graph nodes, exact
> labels, arrows and counts. This is how node counts, labels, orientation and
> scientific content survive while appearance becomes consistent.

Use it when an input supplies related figures (existing or to be added), an
object/asset inventory, a reference figure or explicit style rules, and asks
for unified figures, a reusable asset mapping and a reusable style config.

Do not use it to invent scientific findings, choose new experimental facts,
redraw a precise data chart from invented numbers, or replace a supplied
required asset with a generated look-alike. When a case supplies a specific
required asset/count, follow the case over any aesthetic preference.

## Inputs, outputs and runtime

At test time read `/input/case.json`, `/input/task.md` and every input file they
refer to. Work in `/app/work`; write final deliverables to `/app/output`.

Produce at minimum:

- `figures/<figure>.svg` — editable vector layout (object art may be embedded as
  canonical image assets);
- `figures/<figure>.png` — real raster preview generated from the same scene;
- `style_config.json` — the locked reusable style;
- `asset_map.json` — canonical logical-object → asset mapping;
- `series_plan.json` — content/scene plan (labels, nodes, edges, counts and
  orientation);
- `validation_report.json`;
- `result.json` — `case_id` plus every field required by the case's
  `output_contract`, with actual paths/values.

The package has no pre-made answers and no case-specific results. Never submit
`result.json` or figures as part of the Skill package.

## Core rules (read before doing anything)

1. **One logical object = one canonical drawing.** Map every occurrence of the
   same scientific object to one `asset_id` / file. Do not let one figure use a
   different drawing/perspective for that object merely because the figure is
   new. If the case explicitly requires variants, map each variant separately
   and record why; do not make variants accidentally.
2. **Freeze the style before producing figures.** Pick explicit case style >
   existing approved config > reference image > default fallback. Record the
   source and mark the config locked. Do not re-derive colors/fonts per figure.
3. **Image generation is for object assets only.** Use one image-generation
   call per distinct missing object, with the same style prefix, palette,
   reference and seed/settings. Never ask the image model to render the final
   diagram, labels, panel letters, arrows or exact node counts; those are
   composed by `build_series.py`.
4. **Preserve content exactly.** Inventory every required node label, object
   count, edge, panel, orientation and title. Do not add new scientific claims,
   delete labels, merge nodes or change left→right/top→bottom flow.
5. **Missing assets are a decision, not a silent substitution.** Prefer the
   required/provided asset; if none exists, generate one canonical asset or use
   a small vector fallback. Record the choice and limitation.
6. **Reuse the lock on additions/replacements.** If a style/asset map already
   exists, load it. Add only new objects; keep all existing object→asset IDs,
   palette, fonts, node geometry and connector rules. Mark the new figure
   `mode: "added"` or `"replaced"` and update `revision`.
7. **Be honest.** If the image tool, a font, a label source or a case dataset is
   unavailable, record the gap. Never draw a placeholder and claim it is the
   requested scientific object; never fabricate checks or scores.

## Step 1 — Inspect the case and write a mapping

Run:

```bash
python3 -B /skills/weekly-skill/scripts/intake_case.py \
  --case /input/case.json --task /input/task.md --work /app/work
```

Read `/app/work/intake_report.md` and the actual JSON/task. Also inspect the
images with the available image viewer; click/crop/zoom as needed. The report
lists discovered files, image sizes/palette hints, style blocks and the raw
`output_contract`. It deliberately does **not** guess the final mapping.

Create `/app/work/case_mapping.json` (or notes in `series_plan.json`) with:

- case → figure IDs/titles/source files and whether each is existing, added or
  replaced;
- case → object/asset IDs and required counts;
- case → style fields (palette, font, line weights, panel geometry, reference);
- case → required labels, orientation, panels and “must preserve” items;
- exact required output filenames from `output_contract`.

If names are ambiguous, record the assumption in `case_mapping.json`; do not
silently invent. `references/case_adapter.md` has a fill-in mapping template.

For every figure that has an existing source figure, record its exact path in
`figures[].source_figure` (or provide `source_labels` / a labels sidecar). These
paths power the source-label audit in Step 6; they are not used to copy the old
style.

## Step 2 — Establish and lock the visual system

Use `/skills/weekly-skill/assets/default_style.json` only as a fallback and as
an editable schema. If the case supplies a style object, reference figure or an
existing approved style config, follow that instead.

Write `/app/work/style_config.json`. Required sections:

- `canvas`: width, height, background, `preview_scale`;
- `palette`: named color tokens + exact hex values;
- `typography`: a single family, SVG family list, installed font-file
  candidates, sizes/weights for title/panel label/panel title/body/node
  label/node subtitle/edge label/caption/badge, line height;
- `node`: width/height/radius/padding/icon size, fill/stroke roles, default
  kind;
- `panel`: padding, header height, radius, fill/stroke;
- `connectors`: stroke, width, arrow size, dash, label background/padding;
- `layout`: orientation, gaps, canvas padding, title band, grid/panel columns;
- `assets`: background removal, max edge, icon fit;
- `prompt`: the **identical** style prefix/suffix/negative, aspect ratio, seed.

Set `"locked": true` and record the source/reference. Choose one font family;
if the named case font is not installed, use the closest available family and
record the fallback. Do not use different fonts in two figures. Keep the same
palette roles, stroke widths, node height, icon box, label sizes and background
in the whole series.

If the case provides a visual reference that differs from the fallback, change
the style config (for example `node.default_kind: "bare"`, serif family, line
style) and make the generated assets match it. A house style is never allowed
to override an explicit case style. See `references/style_lock.md`.

Do not assume the fallback's rounded cards are acceptable. If the reference
figures place objects directly on the canvas, use `node.default_kind: "bare"`,
adjust node width/height/icon box, and use a matching frame only if the
reference shows one. The default is a neutral fallback, not a required look.

## Step 3 — Build the content inventory first

Before generating artwork, write for every figure:

```json
"content_check": {
  "required_node_count": 5,
  "required_edge_count": 4,
  "required_panels": 1,
  "required_orientation": "LR",
  "required_labels": ["Spent LIBs", "Disassembly", "..."] ,
  "required_object_counts": {"spent_cell": 1, "disassembly": 1},
  "must_preserve": ["exact scientific labels", "object counts"]
}
```

Count from the case/source, not from what would be convenient to draw. Preserve
labels exactly (case, language and punctuation). Preserve counts in node
  `count`; a node with `count: 2` renders two canonical object icons. An optional
  `show_count_badge` style/node flag can add a ×N badge, but it is off by
  default because extra annotations are not part of the source figure. Preserve
  panel count, order and orientation. The full requirement list
from `must_preserve` must be copied into the plan; generic instructions such as
“node labels” are not literal labels—put the literal labels in
`required_labels`.

## Step 4 — Lock the asset mapping

Create `/app/work/asset_map.json`:

```json
{
  "schema_version": "figure-series-assets/v1",
  "style_id": "case-style-id",
  "assets": {
    "spent_cell": {
      "id": "spent_cell",
      "label": "Spent LIBs",
      "scientific_meaning": "end-of-life lithium-ion cells",
      "description": "short visual description for generation",
      "file": "assets/spent_cell.png",
      "kind": "raster",
      "canonical": true,
      "source": "provided|generated|vector",
      "provided_variants": [],
      "used_in": ["fig-01", "fig-02"],
      "reference_images": []
    }
  }
}
```

Rules:

- If the case requires a particular asset, use it; record its original path and
  why it is canonical.
- If several supplied variants depict the same object, select one canonical
  drawing (the required/approved/reference-matching one) and keep the others
  only in `provided_variants`. Do not use variants across pages unless the
  case explicitly asks for them.
- If an object has no usable asset, generate exactly one with an image tool.
  Use `asset_prompt_pack.py` to create the fixed prompt pack, call the
  environment's image-generation tool, save the raw file, and normalize it with
  `normalize_asset.py`. Then point the map at the normalized file.
- If no image-generation tool exists, use a vector fallback (schema in
  `references/asset_pipeline.md`) and record `"source": "vector"` plus the
  limitation. Do not silently reuse an unrelated asset.
- Keep object asset IDs stable across the series. This is the main mechanism
  behind object-drawing consistency and mapping reuse.

Generate prompts:

```bash
python3 -B /skills/weekly-skill/scripts/asset_prompt_pack.py \
  --asset-map /app/work/asset_map.json \
  --style-config /app/work/style_config.json \
  --out-dir /app/work
```

For each object needing generation, follow `asset_prompts.md` / `.json`. Use
the same style prefix, palette, reference image (attach if the tool supports
it), aspect ratio and seed if supported. Save raw files coherently (for
example `/app/work/assets/<id>.raw.png`), then run:

```bash
python3 -B /skills/weekly-skill/scripts/normalize_asset.py \
  --input /app/work/assets/<id>.raw.png \
  --out /app/work/assets/<id>.png
```

Inspect each normalized asset: one centered object, no text/labels, complete
outline, consistent viewpoint/line weight, palette close to the lock and no
extra objects. Regenerate with the same style settings if it has labels or a
different drawing language. The generator may draw **object artwork only**;
the final labels/nodes are vector.

## Step 5 — Write the scene plan

Create `/app/work/series_plan.json`. The complete schema is in
`references/scene_and_validation.md`; the minimum is:

```json
{
  "schema_version": "figure-series-plan/v1",
  "case_id": "...",
  "style_config": "style_config.json",
  "asset_map": "asset_map.json",
  "revision": 1,
  "figures": [
    {
      "id": "fig-01",
      "title": "…",
      "mode": "initial|added|replaced|unchanged",
      "orientation": "LR|TB",
      "nodes": [
        {"id": "n1", "label": "…", "asset_id": "…", "object_id": "…",
         "count": 1, "kind": "card", "subtitle": "…"}
      ],
      "edges": [{"from": "n1", "to": "n2", "label": "…"}],
      "content_check": { "… as above …" }
    }
  ]
}
```

Semantics that matter:

- `nodes` contain **logical content nodes**. Use one node per logical node, and
  `count` for repeated objects. They do not contain label text from the model.
- `edges` carry `from`, `to` and optional exact label; use `kind`:
  `arrow` (default), `line`, `dashed`, `bidirectional`, `inhibit`.
- `panels` is optional. If present, each has an `id`, optional `label`/`title`,
  `nodes`, `edges` and optional `x/y/w/h` (canvas coordinates); nodes inside a
  panel use coordinates relative to its content area. If panels lack geometry,
  the renderer arranges them in a grid. If all nodes lack `x/y`, the renderer
  auto-lays them out by graph levels/order and centers the graph.
- Use explicit `x/y/w/h` when the source arrangement must be preserved. Keep
  the source orientation (`LR` left→right or `TB` top→bottom).
- Add no extra nodes, labels or scientific claims. Keep original titles and
  panel letters.
- If the source has a visual key, use `legend` (figure/panel level) with
  canonical `asset_id`s or color swatches; legends are not extra content nodes.
- `content_check` is the machine-checkable preservation record. `validate_series.py`
  compares it with the actual plan.

For a **new/replaced figure**, keep the existing style config and asset map;
only add new figures/nodes or adjust the requested panel. Use existing asset
IDs for existing objects. Record `mode`, `replaces`/`source_figure` and
increment `revision`. Never create a second style config for a replacement.

## Step 6 — Render, inspect and validate

Build:

```bash
python3 -B /skills/weekly-skill/scripts/build_series.py \
  --plan /app/work/series_plan.json \
  --case /input/case.json \
  --out /app/output
```

This copies style, asset map, assets and plan into `/app/output`, renders real
SVG and PNG from the same scene, and writes `build_summary.json`. It refuses
missing assets and reports label overflows.

Inspect the **actual** outputs with the image viewer. Check:

- every node/edge/label required by the case is visible; no accidental merge,
  omission or duplicate;
- objects use the same canonical drawing everywhere; counts are visible;
- orientation and panel order are unchanged;
- no label collides with a node/edge label, no clipping, no unreadable text;
- generated object art matches the locked viewpoint, outline, palette and
  icon framing;
- SVG is well formed and PNG is a real preview.

Then validate:

```bash
python3 -B /skills/weekly-skill/scripts/audit_content.py \
  --case /input/case.json --plan /app/work/series_plan.json \
  --out /app/output --work /app/work

python3 -B /skills/weekly-skill/scripts/validate_series.py \
  --case /input/case.json --plan /app/work/series_plan.json \
  --out /app/output

python3 -B /skills/weekly-skill/scripts/build_result.py \
  --case /input/case.json --plan /app/work/series_plan.json \
  --out /app/output

python3 -B /skills/weekly-skill/scripts/validate_series.py \
  --case /input/case.json --plan /app/work/series_plan.json \
  --out /app/output --require-result
```

Fix every error and every avoidable warning, then rebuild. The final
`/app/output/result.json` must satisfy the case's `output_contract` fields. If a
required name is unknown, read the case contract and add the real path/value;
do not leave a guessed/null field. The scripts provide a broad result shape, but
the agent remains responsible for the exact contract.

The content audit compares source labels with output labels. SVG sources are
read automatically; raster sources use optional `pytesseract` OCR, an explicit
`labels` sidecar, or `--labels-file` from a runtime vision/OCR tool. Missing
labels from SVG/sidecar sources fail; OCR misses are warnings because OCR can be
noisy. With no source/labels the audit is `unavailable`, not a pass. Use it to
catch a label that a self-authored `content_check` accidentally omitted.

## Step 7 — Reuse for add/replace and finish

For a later add/replace request:

1. load the approved `style_config.json` and `asset_map.json`; set
   `locked: true` and preserve IDs/tokens;
2. reuse existing canonical assets; infer only the new/changed nodes;
3. if a new object is required, generate one canonical asset using the same
   prompt contract, add it to the map, and record its `used_in`;
4. write the new scene with `mode: "added"` or `"replaced"` (and
   `replaces`/`source_figure` when known), update `revision`, validate, and
   deliver the complete series required by the output contract.

Do not regenerate a new style/config for a new page. The style and asset maps
are the reusable state.

## Failure handling

- Missing required asset: use the case-provided file if present; otherwise
  generate one canonical asset or use a documented vector fallback. Never
  substitute an unrelated image silently.
- No image-generation tool: use provided assets/vector fallbacks and record
  `no_image_generation_tool` in `limitations`.
- Asset is SVG: convert to PNG using an available renderer before using it as a
  canonical raster; the built-in Pillow compositor needs a raster preview.
- Label overflow or node overlap: shorten subtitle? No — do **not** delete
  required labels. Enlarge canvas/panel/node, reduce spacing or wrap only at
  natural word boundaries, preserving the exact text. Re-run validation.
- Missing case schema/name: produce `case_mapping.json` with your assumptions,
  preserve all explicit content, and mark uncertainty. Do not invent counts.
- Missing/unsupported scientific input: record it and only make figures from
  the supplied scientific content.

## References and example

- `references/style_lock.md` — style schema, precedence and cross-page rules.
- `references/asset_pipeline.md` — asset selection, image prompts,
  normalization, raster/vector fallback.
- `references/case_adapter.md` — mapping arbitrary case inputs and the output
  contract.
- `references/scene_and_validation.md` — scene schema, edge/panel semantics,
  validation checks and result fields.
- `examples/min_example/` — a tiny synthetic 3-figure series with 7 vector
  assets, a replacement figure, and no input PNGs. It is an interface example,
  not a fixed organizer case.

Runtime limits: 64 model requests, 900 s, 16,384-token responses. Prefer
scripts for measurements/layout/validation, not repeated model calls. This Skill
does not need external network access for its own Python scripts.
