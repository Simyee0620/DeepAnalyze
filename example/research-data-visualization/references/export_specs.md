# Publication export, typography, colour and QA

## Deliverables

Every requested figure is written in the **core three formats**, regardless of which one
was requested:

- `figure_N.pdf`: vector PDF; TrueType font type 42 (not Type 3), embedded by the
  Matplotlib PDF backend; page size equals the requested millimetre canvas.
- `figure_N.png`: default 600 dpi; dpi floor is 300. If a request asks for <300 dpi, the
  value is raised to 300 and the adjustment is recorded.
- `figure_N.svg`: editable vector; `svg.fonttype=none` so text remains `<text>` rather than
  being converted to paths.

A request for an unsupported format (e.g. EMF) creates an explicit
`format_gaps` entry with `in_scope=false`; the core three formats are still delivered. A
requested core format that fails to write makes the figure partial. No unsupported format
is fabricated by renaming another format.

Timestamps/Creator metadata are fixed or normalized (Matplotlib PDF metadata; pypdf
metadata when available; fixed `dc:date` in SVG) so a full-chain re-run can be hashed.
PNG metadata carries only the software string. File content is never edited after export
except metadata normalization.

## Canvas and typography

- Dimensions are millimetres. Default single column: 89 mm; default double column: 183 mm;
  default per-chart height is 65–75 mm, with constrained layout so labels do not clip.
- `venue` may be a string alias (`default_single_column`, `default_double_column`,
  `single_column`, `double_column`, `nature_single`, `science_single`, `cell_single`, or
  Chinese `单栏`/`双栏`) or an object with `name`, `width_mm`, `height_mm`, `dpi`,
  `min_font_pt`.
- Explicit per-figure `width_mm`, `height_mm`, `dpi`, `min_font_pt` override venue values.
- Base font: 8.6 pt for a single-column-like canvas, 9.2–9.6 pt for larger effective
  canvases; a short canvas is protected from a wide one's font inflation using the
  `min(width, 1.6×height)` rule. Minimum is 6 pt. Tick labels remain at least the minimum.
- Titles are left-aligned, bold, wrapped; labels include units only when declared in the
  data dictionary or request. Never invent a unit.
- Fonts: Arial/Liberation Sans/DejaVu Sans for Latin; ordered CJK candidates include
  Noto Sans CJK SC/JP/KR, Noto Sans SC, Source Han Sans SC/CN, WenQuanYi, Microsoft YaHei,
  SimHei, SimSun, PingFang SC, Heiti SC, Songti SC, Arial Unicode MS, Droid Sans Fallback.
  Actual family/path/warnings are saved in `style.font`. If CJK is needed but no CJK font is
  found, the caption/status records the limitation; glyph fallback is not treated as success.
- Panel letters (A, B, …) are placed outside the axes at top-left, bold.

## Colour and accessibility

- Default discrete palette: Okabe–Ito
  `#0072B2 #D55E00 #009E73 #E69F00 #CC79A7 #56B4E9 #F0E442 #000000`.
- Group membership is redundantly encoded with **marker shape** (scatter) and
  **line style** (lines); the x/legend labels also identify groups. This preserves
  readability in greyscale and for colour-vision deficiency.
- Heatmaps use the diverging `RdBu_r` map fixed to [-1,1], centred at 0, with a labelled
  colour bar and printed `r` values when cells are large enough. A grey cell denotes NA.
- Counts/stacked bars use length from a zero baseline; they do not rely on colour alone.
- Continuous group variables use a labelled sequential colour bar rather than discrete
  colours and are marked as a warning.
- Grid: light dashed horizontal lines, behind data; top/right spines removed; ticks outward.
- Legends: frameless, compact, located inside the axes unless space is better used outside;
  title conveys the grouping variable.

## Layout adaptation

- Category counts/compositions with >8 levels or long labels switch to horizontal bars and
  increase canvas height when height is not pinned.
- Heatmaps increase height with variable count (and width when width is not pinned);
  labels rotate 45°, annotation fonts shrink with cell size, and in-cell numbers are omitted
  when cells are too small (variables >12 or cell <~5.5 mm).
- Dense scatters reduce point size/alpha with n but retain all points.
- Date axes use AutoDateLocator capped by canvas width and ConciseDateFormatter.
- Time/trend plots use MaxNLocator capped by canvas width.
- Long titles wrap by character count; long category labels use ellipsis only on tick labels
  (the full label remains in CSV/analysis).
- Layout adjustments are reflected in the figure configuration and, where they affect
  interpretation, in `assumptions`/analysis notes.

## Automated QA

Per figure (`qa`):

- PDF: file exists, begins with `%PDF-`, font audit (TrueType/Type3 count when pypdf is
  available).
- PNG: file exists, pixel width/height, dpi metadata, expected size, greyscale extrema to
  detect blank images.
- SVG: exists, width/height attributes, `<text>`/`<tspan>` presence (editable text),
  `<path>` presence.
- The figure is `partial` if core formats are missing, PNG dpi metadata is wrong, PNG is
  blank, or PDF written fails.

Case-level QA:

- `data_to_visual_map` maps every encoded column to its channel.
- Numeric verification recomputes plotted numbers from row-level data.
- `output_manifest` records bytes/SHA-256 for delivered files.
- `reproducibility.json` compares the second chain from the frozen snapshot.

## Manual review checklist

1. Labels/units are present and match the dictionary; title answers the case question.
2. No clipped titles/ticks/legends; CJK characters render correctly.
3. Bar baseline is zero; error-bar type and n are stated.
4. Scatter fit is not over categorical data; grouped fits are intentional.
5. Heatmap scale is fixed [-1,1] and labels/annotations are readable.
6. Counts/composition do not truncate categories or imply false area/angle encodings.
7. PNG dpi ≥300, SVG text editable, PDF fonts embedded, page dimensions match the venue.
8. `status` / `status_detail.overall` match the actual file set; partial/error items are reported honestly.
