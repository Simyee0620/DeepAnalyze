# Asset pipeline: one canonical drawing per object

The goal is not to generate the latest pretty illustration. The goal is to make
every occurrence of the same scientific object look like the same drawing,
while keeping the scientific graph exact and editable.

## Asset map

`asset_map.json`:

```json
{
  "schema_version": "figure-series-assets/v1",
  "style_id": "case-style",
  "assets": {
    "spent_cell": {
      "id": "spent_cell",
      "label": "Spent LIBs",
      "scientific_meaning": "end-of-life lithium-ion cells",
      "description": "battery pack with several prismatic cells",
      "file": "assets/spent_cell.png",
      "kind": "raster",
      "canonical": true,
      "source": "provided",
      "provided_variants": ["input/assets/cell_v1.png", "input/assets/cell_v2.png"],
      "used_in": ["fig-01", "fig-02"],
      "reference_images": []
    }
  }
}
```

Fields:

- `file` or `vector`: the visual used by every occurrence;
- `kind`: `raster`, `svg`, `vector` or `generated`;
- `canonical: true`: there is one selected drawing for this logical object;
- `source`: `provided`, `generated`, `vector`, `derived` or `reference`;
- `style_id`: must match the style config;
- `provided_variants`: any other supplied drawings that were not selected;
- `used_in`: figure IDs; convenient for reuse handoff;
- `prompt_id` / `raw_file` / `normalized_from`: for generated assets, record
  how the canonical was made.

Never put two canonical assets for the same logical object into different
figures. If the case explicitly asks for multiple views, model them as distinct
logical objects (for example `cell_front`, `cell_section`) with their own IDs
and record why.

## Selection priority

1. use the case-mandated asset for that object/count;
2. use an already-approved canonical asset from the input config;
3. if multiple provided variants exist, choose the one marked required,
   best matching the reference, or clearest; keep alternatives in
   `provided_variants` and record the reason;
4. if no usable asset exists, generate one exactly per prompt contract or use
   a documented vector fallback.

If the case says “use these assets, quantity N”, do not replace them with
generated look-alikes. Use the required file and set node `count` to N.

## Image-generation contract

Use the runtime's image-generation tool if one exists. Do not invent an API
endpoint or assume it accepts arbitrary parameters. Ask the tool for one
isolated object per call.

The prompt pack is produced by:

```bash
python3 -B /skills/weekly-skill/scripts/asset_prompt_pack.py \
  --asset-map /app/work/asset_map.json \
  --style-config /app/work/style_config.json \
  --out-dir /app/work
```

The prompt includes:

- the **same** style anchor for every object;
- the exact locked palette;
- the object's scientific meaning and appearance;
- one isolated object, centered and complete;
- no labels/text/arrows/panels/watermarks/extra objects;
- a negative prompt and optional reference image(s).

Use the same aspect ratio, resolution and seed/model settings for all objects.
If the tool supports image references, attach the style reference or the
closest canonical supplied asset. Do not use different style words per object.

**Never ask the image model to generate a whole final figure.** A raster model
cannot guarantee exact labels, node counts, panels or scientific fidelity. It
would also make the final SVG less editable. Generate object art only.

## Normalization

After each generation:

```bash
python3 -B /skills/weekly-skill/scripts/normalize_asset.py \
  --input /app/work/assets/<id>.raw.png \
  --out /app/work/assets/<id>.png
```

It:

- converts to RGBA;
- removes a border-connected light/uniform background when no transparency
  exists (or keeps existing transparency);
- trims to a tight alpha bounding box with a small pad;
- resizes to a consistent maximum edge (default 512);
- writes top-color hints and metadata.

For a supplied asset with white background, normalize too. If the asset is an
SVG and no rasterizer is available, convert it to PNG with an available tool;
`normalize_asset.py` can use optional `cairosvg`. The final PNG compositor
needs a raster object or a supported vector fallback.

Review each normalized asset:

- exactly one object;
- no text, labels, captions or arrows;
- complete and uncropped outline;
- similar viewpoint/line weight/color to the rest;
- palette close to the lock;
- no background rectangle or stray pixels;
- no extra pieces that were not requested.

If it fails, regenerate with the same style anchor/settings, not with a fresh
style. Do not label a bad asset as canonical silently.

## Vector fallback

For simple icons or when image generation is unavailable, a vector asset may be
defined directly:

```json
{
  "kind": "vector",
  "vector": {
    "viewBox": [0, 0, 100, 100],
    "shapes": [
      {"type": "rect", "x": 15, "y": 25, "w": 70, "h": 50, "rx": 8, "fill": "light", "stroke": "primary", "stroke_width": 2},
      {"type": "circle", "cx": 50, "cy": 50, "r": 18, "fill": "accent"}
    ]
  }
}
```

Supported shapes are `rect`, `circle`, `ellipse`, `line`, `polyline`,
`polygon` and (SVG output only) `path`. Raster fallback for arbitrary paths is
not implemented; use a raster asset for complex real artwork. Vector assets use
palette names or hex colors. A `path` asset will render in SVG but cannot be
composited into PNG by the fallback; use it only when an SVG renderer is
available.

## Counts and labels

- One node represents one logical stage/object; `count` represents repeated
  instances of the same object and draws that many icons. A ×N badge is optional
  (`show_count_badge: true`) and off by default so the output does not add
  annotations absent from the source.
- Labels are vector text from the plan, not generated pixels. Never rely on
  the image model to spell scientific labels.
- Titles/panel labels/edge labels come from the case; do not add marketing or
  explanatory text.

## Reuse on new assets

Append a new object to the existing map with a new `asset_id` and canonical
file. Reuse the existing style/prompt contract and normalization settings.
Existing object IDs/files are untouched. Update `used_in`, the style revision
if you track one, and validate.
