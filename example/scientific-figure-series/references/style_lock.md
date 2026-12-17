# Style lock

The visual system is frozen once, in `style_config.json`, and reused unchanged
by every figure in the series. Do not loosen it just because a newly generated
figure would look better with another font, palette or card size.

## Precedence

Use the first available, in this order:

1. explicit style requirements in the case/task (palette, fonts, line weights,
   canvas, node geometry, reference style);
2. an approved existing style config supplied in the input or work area;
3. visual rules extracted from a supplied reference figure (sample the palette,
   inspect typography/line/icon language, then encode them);
4. `/skills/weekly-skill/assets/default_style.json` as a neutral fallback.

Record which source won in `style_config.source`, `reference` and
`locked: true`. If the case style conflicts with the fallback, the case wins.
If a requested font is unavailable, use the closest installed family and record
the fallback; do not use two different fonts in one series.

## Minimum schema

```json
{
  "schema_version": "figure-series-style/v1",
  "style_id": "case-style",
  "name": "Human-readable description",
  "locked": true,
  "source": "case_spec|existing|reference|default",
  "reference": "path or description of the reference",
  "canvas": {"width": 1600, "height": 1000, "background": "#FFFFFF", "preview_scale": 2},
  "palette": {
    "ink": "#1F2937", "muted": "#64748B", "primary": "#245B8A",
    "secondary": "#2A9D8F", "accent": "#E9C46A", "highlight": "#D97757",
    "surface": "#FFFFFF", "panel": "#F8FAFC", "light": "#EAF2F8",
    "border": "#CBD5E1", "connector": "#334155"
  },
  "typography": {
    "font_family": "Arial",
    "svg_font_family": "Arial, 'Noto Sans SC', 'Microsoft YaHei', 'DejaVu Sans', sans-serif",
    "font_files": ["/absolute/path/to/font.ttf", "C:/Windows/Fonts/arial.ttf"],
    "bold_font_files": ["/absolute/path/to/bold.ttf"],
    "cjk_font_files": ["/absolute/path/to/cjk.ttf"],
    "cjk_bold_font_files": [],
    "line_height": 1.28,
    "roles": {
      "title": {"size": 40, "weight": "bold"},
      "subtitle": {"size": 22, "weight": "normal"},
      "panel_label": {"size": 30, "weight": "bold"},
      "panel_title": {"size": 24, "weight": "bold"},
      "body": {"size": 22, "weight": "normal"},
      "node_label": {"size": 20, "weight": "semibold"},
      "node_subtitle": {"size": 15, "weight": "normal"},
      "edge_label": {"size": 18, "weight": "normal"},
      "caption": {"size": 16, "weight": "normal"},
      "badge": {"size": 14, "weight": "bold"}
    }
  },
  "node": {
    "width": 220, "height": 216, "radius": 18, "padding": 14,
    "icon_size": 96, "label_gap": 10,
    "fill": "surface", "stroke": "border", "stroke_width": 2.5,
    "label_color": "ink", "subtitle_color": "muted", "default_kind": "card",
    "show_count_badge": false
  },
  "panel": {
    "padding": 20, "header_height": 46, "radius": 16,
    "fill": "panel", "stroke": "border", "stroke_width": 1.5,
    "label_color": "primary", "title_color": "ink"
  },
  "connectors": {
    "stroke": "connector", "width": 3, "arrow_size": 14, "dash": [9, 6],
    "label_color": "ink", "label_background": "surface",
    "label_padding": 6, "label_radius": 6
  },
  "layout": {
    "orientation": "LR", "column_gap": 86, "row_gap": 54,
    "panel_gap": 28, "canvas_padding": 36, "title_band": 82,
    "panel_header_height": 46, "grid_cols": 3, "panel_cols": 2
  },
  "assets": {"background_removal": true, "max_edge": 512, "icon_fill": "surface", "icon_fit": "contain"},
  "prompt": {
    "style_anchor": "Fixed style description ...",
    "object_prefix": "Draw exactly one isolated scientific object:",
    "object_suffix": "... no labels ...",
    "negative": "text, letters, labels, watermark, ...",
    "aspect_ratio": "1:1",
    "seed": 20261217
  }
}
```

Color values may be palette keys (preferred) or explicit `#RRGGBB` values.
Keep a named role system rather than arbitrary one-off colors. `font_files`
must point to installed fonts; if they do not exist the renderer falls back and
records a warning. `cjk_font_files` are used for labels containing CJK
characters. The SVG uses `svg_font_family`; PNG uses the resolved font file.

## Consistency rules across a series

- The same logical object uses the same canonical `asset_id`/file in every
  figure. Different object classes may use different icons, but the icon
  framing, line width, viewpoint and palette roles are shared.
- Use one font family, one title hierarchy, one node height/icon box, one card
  border/radius, one arrowhead and one connector stroke/dash convention.
- Keep the same canvas size unless the case mandates different sizes. If the
  case supplies per-figure size, record the exceptions rather than silently
  switching.
- Node fill/stroke may use a semantic role (for example a class color) only
  when the case or legend defines it; record that mapping. Do not introduce a
  new hue for one page.
- Keep title/label wording, capitalization and punctuation exact. Style changes
  must never paraphrase scientific labels.
- Generated object prompts reuse the same style prefix/suffix, palette, aspect
  ratio and seed/settings. Object-specific sentences replace only the object
  description, never the style anchor.
- The same prompt contract is used for new assets added later. New assets are
  appended to the map; existing assets are not redrawn.

## New or replacement figures

Load the existing locked style and asset map. Reuse existing assets; add only
objects that the new content requires. Do not create a new `style_id` or a
second asset map for a new page. Set `mode` and `replaces`/`source_figure` in
the plan, update `revision`, and keep the series-wide checks true.

## Reference image handling

When the case supplies a reference image:

1. inspect it (palette, typography, line weight, icon style, background,
   spacing, title placement, panel language);
2. use `intake_case.py` palette hints only as a starting point, then choose
   named roles with exact hex values;
3. encode the rules in `style_config.json` and use the reference as an image
   input to the image-generation tool when it supports image references;
4. never copy the reference's unrelated content. Only style/geometry rules
   carry over.

The renderer provides card and bare node styles. Use `node.default_kind` and
individual `kind` values to match the reference:

- `card`: rounded box with icon and label;
- `bare`: icon + label without a card, for freer illustration-style diagrams;
- `text`: label-only card/badge for stages with no supplied object;
- `badge`: compact tinted label.
