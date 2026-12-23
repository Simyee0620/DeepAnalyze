# `label_plan.json` reference

All coordinates are **pixels**, origin **top-left**, boxes are
`[x, y, width, height]`. Convert normalized/object descriptions to pixel boxes
before writing the plan. A plan is user-created for the current case; do not
hardcode a hidden case or invent new label text.

## Top level

| Field | Meaning |
|---|---|
| `schema_version` | `label-edit-plan/v1` |
| `case_id` | Case identifier (copied from the case) |
| `source_image` | Absolute or resolvable path to the original image |
| `source_language` | `en`, `zh`, etc.; informational, never used to translate |
| `requested_languages` | Exactly the output languages required by the case |
| `font_defaults` | Default font/size/color/min_size; merged into each target |
| `outputs` | List of requested output images |
| `targets` | List of labels to replace |
| `clean_base` | Optional fallback clean base path for every output |

### `outputs[]`

```json
{"id": "en", "language": "en", "path": "outputs/en.png",
 "base_image": "/app/output/clean_base.png",
 "base_mask": "/app/output/masks/mask_all.png"}
```

- `language`: `en`, `zh`, or `bilingual`.
- `path`: output image path relative to `--out` (or absolute).
- `base_image`: optional cleared image of the same dimensions. If present,
  the renderer skips its own erase pass and draws only new labels. Use this
  after a real inpainting run. Do not put new text in this base.
- `base_mask`: optional grayscale mask (white = take pixels from `base_image`).
  The renderer composites the clean base through this mask onto the source, so
  accidental model changes outside the mask cannot leak into the output. Use
  the combined mask from `make_masks.py` unless you have a narrower exact mask.
- Only requested versions belong here. Do not add a bonus language.

### `targets[]`

| Field | Meaning |
|---|---|
| `id` | Stable label id; match the case table |
| `old_text` | Source text for audit (use case text) |
| `old_bbox` | Pixel box covering the **entire old label**, including descenders and antialiasing |
| `erase_box` / `erase.box` | Box or mask region to clear; normally the old label |
| `text_box` | Anchor/desired new text area; usually the old label rectangle |
| `allowed_box` | Maximum free area for long/bilingual text; keep it inside the image |
| `texts` | Language-keyed exact new text |
| `font` | Optional font override (merged over `font_defaults`) |
| `erase` | Old-text removal configuration |
| `align` | `left`, `center`, `right` |
| `valign` | `top`, `center`, `bottom` |
| `line_spacing` | Line height multiplier, default 1.15 |
| `padding` | Inner padding in pixels, default 2 |
| `min_font_size` | Floor used by auto-fit; default half the base size |
| `bilingual_gap` | Gap in pixels between stacked language lines |
| `rotation` | Optional label angle in degrees, positive counter-clockwise (0, 90, 180, 270 supported; 90/270 swap fit axes) |
| `keepouts` | Optional `[x,y,w,h]` boxes the new text must avoid |

`text_box` is the anchor. When more room is needed, the renderer grows the
final box from the alignment anchor inside `allowed_box`; for a centred label it
keeps the anchor's centre. Set `allowed_box` symmetrically around the anchor
when possible, and make it large enough for the longest requested version.

### `texts`

```json
{
  "en": "10 μm",
  "zh": "10 微米",
  "bilingual": {
    "zh": "10 微米", "en": "10 μm",
    "layout": "zh_above_en"
  }
}
```

- Use the exact case text for every requested language.
- A string is rendered as a single block.
- An object may contain `zh`, `en`, `layout` (`zh_above_en`,
  `en_above_zh`, `inline`), `separator`, and optional `zh_size`/`en_size`.
- A `bilingual` string supplied verbatim by the case is used exactly as given;
  do not rewrite it.
- `parts` can be used for an explicit multi-part bilingual label:

```json
{"parts": [{"text": "正极材料", "size": 32},
           {"text": "Cathode material", "size": 28}],
 "layout": "zh_above_en"}
```

If a requested output language is missing from `texts`, rendering fails. Do
not fill it by translating.

### `font`

Fields accepted by each target or by `font_defaults`:

- `size` (pixels), `min_size`, `color` (`#RRGGBB` or list),
- `weight` (`normal` / `bold`),
- `file` / `files`, `latin_file`/`latin_files`,
  `cjk_file`/`cjk_files`, `bold_file`/`bold_files`,
- `family` (used only when no usable file is supplied).

Font files are searched next to the plan, next to the case, `/input`, the
current directory, and the host's common font folders. The requested case font
wins; if it lacks a glyph, a coherent fallback with the glyph is selected and
reported. Text is never rendered as a row of tofu boxes silently.

### `erase`

```json
{"mode": "box", "box": [x, y, w, h], "color": "#FFFFFF"}
```

Supported modes:

| Mode | Use |
|---|---|
| `box` | Fill the entire old-label box with `color` (or sampled background). Best for plain backgrounds. |
| `color` | Mask only pixels near `old_text_color` inside the box; preserves lines behind text when the text colour is distinct. |
| `mask` | Use a supplied grayscale mask (white = erase). |
| `inpaint` | Use OpenCV Telea if installed; otherwise sampled fill and a warning. |
| `clean` / `none` | Assume a clean base already removed the old text. |

If `color` is omitted, the renderer samples the median colour of a ring just
outside the old-label box. This is usually right for a white figure or a
uniform coloured label box. Record complex-background cases for the image-model
inpainting path.

### `keepouts`

Optional list of `[x,y,w,h]` rectangles containing arrows, nodes, major lines or
other labels. A text box that intersects one is reported as a warning; resolve
it by changing `allowed_box`, wrapping, or reducing size. Do not silently cover
a scientific object.

## Paths and resolution

- Output images: relative to `--out` unless absolute.
- Source images, font files, masks and base images: relative paths are searched
  in the plan directory, case directory, `/input`, current directory and
  `--out` (where applicable).
- Prefer absolute paths for generated clean-base files in `/app/output`.

## Result and audit

`render_labels.py` writes `label_audit.json` and `render_report.json`.
`validate_labels.py` additionally checks case-required languages, case/plan
label text consistency (when the case exposes explicit new texts), fit,
preservation and result contract fields. `build_result.py` merges common
contract names into `result.json`; inspect unresolved fields rather than
pretending they were resolved.
