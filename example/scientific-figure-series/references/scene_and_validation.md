# Scene plan, rendering and validation

`series_plan.json` is the content/scene source. The renderer never edits the
plan's text; it draws exactly what is there.

## Plan

```json
{
  "schema_version": "figure-series-plan/v1",
  "case_id": "…",
  "style_config": "style_config.json",
  "asset_map": "asset_map.json",
  "revision": 1,
  "figures": [
    {
      "id": "fig-01",
      "title": "…",
      "mode": "initial|added|replaced|unchanged",
      "replaces": "optional old figure id",
      "source_figure": "optional input/source path",
      "orientation": "LR|TB",
      "width": 1600,
      "height": 1000,
      "output_svg": "figures/fig-01.svg",
      "output_png": "figures/fig-01.png",
      "nodes": [],
      "edges": [],
      "panels": [],
      "texts": [],
      "content_check": {}
    }
  ]
}
```

`style_config` and `asset_map` may be relative paths (resolved from the plan)
or inline objects. `outputs.svg`/`outputs.png` are accepted as aliases for
`output_svg`/`output_png`; if omitted, `figures/<id>.svg/.png` is used. Width
and height default to the style canvas.

## Nodes

```json
{
  "id": "n1",
  "label": "Spent LIBs",
  "subtitle": "end-of-life cells",
  "asset_id": "spent_cell",
  "object_id": "spent_cell",
  "count": 2,
  "kind": "card",
  "x": 120,
  "y": 200,
  "w": 220,
  "h": 216,
  "fill": "surface",
  "stroke": "border",
  "radius": 18,
  "label_color": "ink",
  "subtitle_color": "muted"
}
```

- `id` is unique within a panel; edges use it.
- `asset_id` is required for object nodes; `object_id` is the logical-object key
  used for series consistency. If omitted, object_id defaults to asset_id.
- `count` is the number of repeated object instances (draws N copies of the
  canonical icon; an optional ×N badge is off by default); it does not replace
  a node.
- `kind`: `card` (default; rounded box + icon + labels), `bare` (icon + labels,
  no card), `text` (label card, no icon), `badge` (compact tinted label).
- `label`/`subtitle` are exact case text. Do not truncate them.
- x/y/w/h: if x/y are omitted for any node, automatic placement is used. If
  supplied, positions are relative to the panel's content area; the renderer
  preserves them exactly.
- `fill`/`stroke`/`label_color`/`subtitle_color` may be palette roles or hex.
  Use semantic roles; do not introduce accidental per-node hues.

## Edges

```json
{"from": "n1", "to": "n2", "label": "discharge", "kind": "arrow",
 "from_side": "right", "to_side": "left", "dashed": false}
```

- `from`/`to` may be aliases `source`/`target`.
- `kind`: `arrow` (default), `line`, `dashed`, `bidirectional`, `inhibit`.
- `label` is exact; it is wrapped and drawn on a background at the path
  midpoint. Leave enough column/row gap when labels are present.
- For automatically laid-out graphs the renderer reserves room for edge-label
  widths; for explicit coordinates it wraps a horizontal label to the clear gap
  between cards. If a long label still crowds the figure, enlarge the canvas or
  move labels explicitly; do not delete required text.
- `from_side`/`to_side` may be `left`, `right`, `top`, `bottom`; otherwise sides
  are chosen from node centers.
- Edges are drawn behind nodes; avoid letting a label collide with a node.
  Increase gaps or canvas/panel size rather than deleting labels.

## Panels and layout

`panels`:

```json
{
  "id": "A", "label": "(a)", "title": "Separation", "orientation": "LR",
  "x": 36, "y": 120, "w": 760, "h": 700,
  "nodes": [], "edges": [], "texts": []
}
```

- If panels omit geometry, they are arranged by `panel_cols` (default 2 when
  >1) in the figure content area.
- `panel_layout: "horizontal"|"vertical"`, `panel_cols` and `panel_rows` provide
  explicit automatic-panel control when panel x/y/w/h are omitted.
- A panel header is created when label/title exists; its height grows if the
  title wraps. Node coordinates are relative to the panel content area.
- If there are no panels, figure-level `nodes`/`edges` use one implicit content
  area.
- Automatic node placement: explicit x/y wins; else explicit `col`/`row`
  grid; else edge-level layout (LR or TB); else grid. The graph is centered in
  the available panel area.
- Layout failures are best fixed by enlarging the canvas/panel, reducing node
  width/height or using fewer columns. Do not delete scientific content.

## Standalone text

```json
{"text": "Ni/Co/Mn salts", "role": "caption", "x": 30, "y": 20,
 "width": 300, "align": "left", "color": "ink"}
```

Panel `texts` are relative to the panel content area; figure-level `texts` are
canvas coordinates. `role` selects a style typography role (default `caption`).
Avoid adding text that is not in the case/task.

## Legend (optional)

Figure or panel-level `legend` adds a reusable visual key without creating
extra content nodes:

```json
"legend": {
  "title": "Legend", "x": 30, "y": 400, "w": 360, "h": 120,
  "items": [
    {"label": "Spent LIBs", "asset_id": "spent_cell"},
    {"label": "Class A", "fill": "primary"}
  ]
}
```

It uses canonical object icons when `asset_id` is present, otherwise a color
swatch from `fill`/`color`. Panel legends are positioned relative to the panel
content area; figure legends relative to the figure content area, unless a
legend box is omitted (then it is placed bottom-right in that area). Legend
labels count as visible text for `validate_series.py` but not as graph nodes, so
node counts remain exact.

## Output

`build_series.py`:

- copies `style_config.json`, `asset_map.json` and any used image assets into
  /app/output (assets under `assets/`);
- writes `series_plan.json` with portable config references;
- renders each figure to real SVG and PNG (Pillow at `preview_scale`);
- writes `build_summary.json` with nodes/edges, assets used and warnings;
- refuses missing assets; reports label overflow and out-of-panel placement.

PNG and SVG share a scene and line breaks; the SVG uses text elements
(`<text>/<tspan>`) and embedded images, so labels/structure remain editable
while object art is a canonical raster asset.

## Validation

`validate_series.py` checks, among others:

- `style_config.json` and `asset_map.json` exist; style_id matches; palette,
  typography, canvas, node and connector sections exist; style is locked;
- every figure has SVG (well-formed XML) and PNG (valid image/dimensions);
- node/edge/panel counts, required labels, orientation and required object
  counts where `content_check` supplies them;
- one canonical asset per logical object across the series;
- referenced assets exist in the output; generated as well as provided assets
  are files/vectors that the renderer can use;
- text/ASCII/roles? actual labels appear in the plan;
- no label overflow reported by the build;
- `result.json` exists when `--require-result`, has `case_id` and every
  `output_contract` field, plus the contract fields echo.
- `content_audit_report.json` (when run) is valid; missing source labels fail
  except OCR-only misses, which remain warnings; unavailable audits remain
  warnings rather than false passes.

Validation emits `pass`/`warn`/`fail`, errors/warnings and metrics. It checks
structure and declared preservation; it is **not** a substitute for visually
inspecting the generated figures or for a scientific reviewer.

## Result

`build_result.py` writes a broad result shape and fills known contract
aliases: figures/paths, style config, asset map/mapping, series plan,
validation, content preservation, outputs/files, limitations, case_id and
status. For an unknown contract field it writes a null placeholder and lists
it in `result_contract_unresolved`; the agent must replace that with the actual
value/path before final validation. Do not invent a benchmark score.

Typical final files:

```
/app/output/
  result.json
  style_config.json
  asset_map.json
  series_plan.json
  validation_report.json
  build_summary.json
  content_audit_report.json
  figures/fig-01.svg
  figures/fig-01.png
  assets/<canonical-object>.png
```

The case's `output_contract` may name different files; honor it and put those
names in the plan or result where required.

## Source-label audit

`audit_content.py` resolves each figure's `source_figure` (or a case-level
source mapping), extracts labels from SVG `<text>`, optionally OCRs raster
sources with `pytesseract`, and accepts labels from `--labels-file` / a
`.labels.json` or `.labels.txt` sidecar. It compares those labels with the
output plan's visible text (titles, node labels/subtitles, edge labels, panel
labels/texts and legend labels). Missing labels from SVG/sidecar/case are
errors; OCR misses are warnings; no source/label source is `unavailable`, not a
pass. The result is written to `/app/output/content_audit_report.json` and is
included in validation and the final result.
