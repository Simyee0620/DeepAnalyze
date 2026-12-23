# Mapping an unknown label-editing case

The organizer's case schema is not fixed in the public task text. Read the
actual `/input/case.json` and `task.md` before writing a plan. Start with:

```bash
python scripts/intake_case.py \
  --case /input/case.json --task /input/task.md \
  --work /app/work --input-root /input
```

`intake_report.json` lists all top-level keys, image paths/sizes, label/target
candidates, language fields, font hints and the output contract. It is a
structural report, not a plan.

## Step-by-step mapping

1. **Source image**
   - Look for `source_image`, `image`, `original_image`, `figure`,
     `input_image` or an image path under `images`/`inputs`.
   - If the case gives only one image file in `/input`, use it.
   - Record its pixel size. All boxes must be in those pixels.
2. **Target labels**
   - Look for `labels`, `targets`, `annotations`, `replacements` or
     `text_items`. Records may be a list or an id→record map.
   - For each record collect:
     - id (`id`, `label_id`, `target_id`, `name`);
     - source text (`old_text`, `source_text`, `original_text`, `original`);
     - exact new text per language (`texts`, `translations`, `new_text`,
       `corrected_text`, `replacement`, `target_text`, `zh`, `en`, `bilingual`);
     - bbox/position (`bbox`, `box`, `rect`, `position`, `region`, or object
       description);
     - font (`font`, `font_family`, `font_size`, `font_requirement`);
     - output language override if the record has one.
3. **Requested output versions**
   - Check `target_language`, `target_languages`, `output_language`,
     `output_languages`, `required_languages`, `language_versions`, top-level
     `language`/`lang`, and the output contract.
   - Normalize `zh`/`en`/`bilingual`; do not add languages that were not asked
     for. The language of the chat prompt is irrelevant.
   - If the case gives a single bilingual display string, use it. If it gives
     separate zh and en strings, use the case's order; default Chinese above
     English only when the case is silent.
4. **Coordinates**
   - Convert normalized coordinates to pixels using the source image size.
     Origin is top-left.
   - If a case says "label above the red node" and gives no bbox, inspect a
     zoomed crop and place a box around the old glyphs. Check it covers
     ascenders/descenders and antialiasing.
   - Use the old label box as `text_box`; add a larger, preferably symmetric
     `allowed_box` in clear space. Add `keepouts` for nodes, arrows, axes and
     other labels.
5. **Exact text**
   - Copy strings; do not run an automatic translator.
   - Preserve Unicode subscripts/superscripts, Greek letters, units, sign
     conventions, case and punctuation.
   - If a label is only in one language and the case asks for bilingual, use
     the confirmed table; if no confirmed translation exists, stop and report
     the missing input rather than inventing one.
6. **Fonts**
   - Use the case's font name/file/weight/size. If the file is not available,
     use the closest available family and record the substitution.
   - The renderer checks glyph coverage and records a fallback for symbols such
     as `₂`, `μ`, `°` and `±`.
7. **Output contract**
   - Read every key in `output_contract` (and `required_fields` variants).
   - Set `outputs[].path` to the exact required image file names/paths.
   - Ensure `label_audit.json` is produced; `build_result.py` maps common
     contract names, but inspect `result_contract_unresolved` and fill any
     remaining fields explicitly.
8. **One image or several**
   - The current plan edits one source image into one or more language
     versions.
   - If a case contains multiple independent source figures, run a separate
     plan per source and combine the outputs in `result.json`; do not apply one
     plan's targets to a different image.
   - A vector/SVG source is not handled by the raster renderer. Rasterize it
     first with an available tool to a lossless PNG at its intended size, then
     use the annotated pixel coordinates; record the conversion.

## Common pitfalls

- A bbox that is too tight leaves parts of the old label visible. Check the
  actual rendered image; the pixel validator cannot know what the old pixels
  should look like if the box itself omitted them.
- A `text_box` that is not the old anchor moves the replacement label. Use the
  original label rectangle as the anchor and a symmetric `allowed_box`.
- A `bilingual` string is one text block, whereas separate zh/en values become
  a stacked label. Do not add parentheses, slashes or extra labels unless the
  case gives them.
- A case can provide a correct English string for a Chinese-only output; do not
  treat that as a reason to produce an extra English image.
- A whole-image image-model rewrite can damage arrows, nodes and labels. Use
  masks/base-mask compositing and pixel validation.
- Do not fabricate a label audit or claim visual/OCR checks that were not run.
