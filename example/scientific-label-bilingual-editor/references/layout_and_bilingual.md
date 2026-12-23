# Typography, long labels and bilingual layout

## Text is data, not a suggestion

Treat every replacement string as a literal. This includes:

- subscripts/superscripts (`H₂O`, `O₂`), Greek letters (`α`, `β`, `μm`),
  degree signs, `±`, arrows and unit spacing;
- capitalization, punctuation and parentheses;
- scientific qualifiers and counts (`2 mol`, `≥ 99.9%`, `(NMC)`).

Do not run a spellchecker, normalize units, convert Chinese punctuation, or
replace a term with an English/Chinese synonym. The case table and confirmed
bilingual table are the only source.

## Language versions

1. Read the target version(s) from the case, **not** from the language of the
   user prompt.
2. Produce exactly those versions:
   - `zh` = one Chinese image;
   - `en` = one English image;
   - `bilingual` = one image containing both languages as requested.
3. If the case asks for bilingual only, do not add separate Chinese and English
   images. If it asks for Chinese only, do not add English labels.
4. If a case asks for multiple output images, reuse the same source/base and
   the same anchor/coordinates for every version; only the label text changes.

## Long labels

Use this order of preference:

1. **Wrap** at word spaces for English and at natural CJK boundaries (the
   renderer wraps CJK per character as needed).
2. **Grow the layout area** inside `allowed_box`, anchored at the old label's
   centre/left/right according to `align`.
3. **Reduce font size** only if wrapping and the allowed area cannot hold the
   complete text. Never truncate, ellipsize or delete a scientific qualifier.
4. If even `min_font_size` cannot fit, stop and enlarge `allowed_box` or choose
   another clear region; report the limitation. Do not silently cover a key
   object.

Keep the font hierarchy consistent: a long label should not become so small
that it is unreadable next to other labels. Keep `allowed_box` inside the image
and away from arrows, borders and other labels. Use `keepouts` to express known
protected regions.

## Fonts and symbols

- Use the case's requested font family/file and weight. For Chinese, use the
  requested CJK font or the resolved CJK fallback.
- The renderer checks glyph coverage. If the selected font lacks a glyph
  (`H₂O`, `μm`, `°`, `±`, Greek), it chooses one coherent fallback font for the
  block and records it in `render_report.json`.
- Avoid known missing-glyph outcomes: inspect the result for tofu boxes. Do not
  substitute a similar-looking ASCII string (`H2O` for `H₂O`) unless the case
  itself says so.
- Preserve font size when the case fixes one; change the allowed area first.

## Alignment and anchors

- `text_box` is the intended label region; `allowed_box` is the maximum.
- For `align: center`, preserve the centre of the anchor; for `left`/`right`,
  preserve the respective edge. `valign` works the same way for top/bottom.
- Set `allowed_box` around the anchor, not only in one direction. If it is
  asymmetric, a long label may be forced to shift to stay inside it.
- Use consistent alignment across comparable labels. Do not move a label to
  the opposite side of the figure just to get more room when space near the
  object is available.

## Bilingual layouts

Prefer the exact format in the case:

- If the case supplies one bilingual display string, use it literally.
- If the case supplies separate Chinese and English strings, use the case's
  order and separator. If the case is silent, the default is Chinese above
  English (`zh_above_en`) with a small line gap.
- Common layouts:

```json
{"zh": "正极材料", "en": "Cathode material", "layout": "zh_above_en"}
{"zh": "正极材料", "en": "Cathode material", "layout": "en_above_zh"}
{"zh": "正极材料", "en": "Cathode material", "layout": "inline",
 "separator": " / "}
```

- Do not add parentheses, slashes, dashes or extra labels unless the case
  format calls for them.
- For bilingual labels, make sure the height of `allowed_box` accommodates both
  language blocks at the chosen size. The renderer stacks the two blocks as a
  single label and keeps their alignment.
- For Chinese/English line pairs, both languages must be visible. Do not let
  one language be clipped or painted over the other.

## Vertical or rotated labels

Some axes or side labels are vertical. Supply the rotation in degrees and a
tall/narrow anchor box. For 90° and 270° text, the renderer swaps the fit axes
(text flows along the box height), draws it on a transparent layer, rotates,
and composites it into the anchor. Preserve the reading direction from the
source; do not arbitrarily reverse it.

## Readability checks

On the actual rendered image, verify:

- every requested label is present and spelled exactly as supplied;
- old text is no longer visible (especially near descenders/superscripts);
- no new text overlaps a node, arrow, axis, border or another label;
- both languages are readable in bilingual output;
- font sizes stay within the case requirement and the label hierarchy.

The script validates plan/audit consistency and pixel preservation. Visual
inspection remains required for the actual pixels; OCR may be used as an extra
check when available, but is not a replacement for the provided text table.
