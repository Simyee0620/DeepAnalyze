---
name: scientific-label-bilingual-editor
description: Correct scientific-figure labels supplied as an exact old→new table, typeset long labels, and produce Chinese / English / bilingual versions while preserving non-target graphics and relationships. Use for G04 scientific label correction and bilingual typography tasks.
---

# Scientific label correction and bilingual typography

Use this Skill when a case provides a source scientific figure, target label
positions (or an object description), exact replacement text, a confirmed
bilingual table, and a required output language version. The job is to change
only the specified labels and return actually rendered images plus label audit
results and `result.json`.

## Non-negotiable rules

1. **Use the case text verbatim.** Never translate, shorten, add, remove, or
   "improve" scientific qualifiers, numbers, units, symbols, punctuation or
   terminology. The case's old/new table and bilingual table are the only
   source of truth.
2. **Obey the requested output language(s).** Do not create an extra language
   version. A Chinese-only request does not permit an English sidecar; an
   English-only request must not become Chinese just because the chat prompt is
   in Chinese.
3. **Do not redraw the figure.** Keep the source image as the base. Only old
   label pixels and the replacement text box are editable. Other graphics,
   colours, arrows, borders and relationships must remain unchanged.
4. **Let the image model remove old text, not write new text.** Use an
   image-editing/inpainting model only for removing old labels and rebuilding
   the background. Draw all new text deterministically with real fonts.
5. **Do not truncate text to fit.** Wrap first, use a larger allowed box
   second, and shrink only as a last resort; never silently drop scientific
   content.
6. **Report honestly.** Do not claim OCR, visual inspection, inpainting or
   model requests that did not happen. Record unsupported tools and limits.

## Inputs and paths

- Case: `/input/case.json` and `/input/task.md` (or the downloaded equivalents).
- Work: `/app/work`.
- Output: `/app/output`.
- Skill: `/skills/weekly-skill`.
- Do not change the current working directory semantics beyond passing paths.

Run the intake report first:

```bash
python scripts/intake_case.py \
  --case /input/case.json --task /input/task.md \
  --work /app/work --input-root /input
```

It lists images, label candidates, requested languages, fonts and the output
contract. Use it to map fields; it does not make any translation.

## Workflow

### 1. Identify targets and exact text

1. Read the case's label table. Record for every target:
   - `id`, `old_text`;
   - exact new text for **each requested language**;
   - the language version(s) required;
   - position/bbox or object description;
   - font requirement, if given.
2. Locate each old label. Prefer case-provided coordinates. If only an object
   description is given, inspect a zoomed crop and use vision to locate it.
   Record pixel coordinates explicitly; check them against the source image.
3. Decide the requested output versions. For example, `target_language:
   "bilingual"` means **one bilingual image**, not separate zh and en images.
   If two versions are requested, produce exactly those two.
4. If the case supplies a bilingual display string, use it verbatim. If only
   separate zh/en strings are supplied, use the case's specified order/format;
   only when the case is silent, default to Chinese above English.

### 2. Write `/app/work/label_plan.json`

Use [references/label_plan.md](references/label_plan.md). The essential shape:

```json
{
  "schema_version": "label-edit-plan/v1",
  "case_id": "...",
  "source_image": "/input/source.png",
  "source_language": "en",
  "requested_languages": ["en", "zh", "bilingual"],
  "font_defaults": {
    "size": 32, "color": "#111111", "weight": "normal", "min_size": 16,
    "latin_file": "...", "cjk_file": "..."
  },
  "outputs": [
    {"id": "en", "language": "en", "path": "outputs/en.png"},
    {"id": "zh", "language": "zh", "path": "outputs/zh.png"},
    {"id": "bilingual", "language": "bilingual", "path": "outputs/bilingual.png"}
  ],
  "targets": [
    {
      "id": "L1",
      "old_text": "10 um",
      "old_bbox": [110, 156, 90, 23],
      "text_box": [110, 156, 90, 23],
      "allowed_box": [20, 112, 270, 110],
      "texts": {
        "en": "10 μm",
        "zh": "10 微米",
        "bilingual": {"zh": "10 微米", "en": "10 μm", "layout": "zh_above_en"}
      },
      "font": {"family": "Arial", "size": 32},
      "erase": {"mode": "box", "box": [110, 156, 90, 23], "color": "#FFFFFF"}
    }
  ]
}
```

Practical layout rules:

- `old_bbox` and `erase.box` must cover the full old glyphs, including
  anti-aliasing. Do not use a tight box that clips a descender or a subscript.
- `text_box` is the **anchor** (normally the old label box). `allowed_box` is
  the maximum free region. Centre `allowed_box` on the anchor where possible so
  long/bilingual text expands symmetrically instead of drifting.
- Keep `allowed_box` inside the image. Exclude arrows, nodes, borders and other
  labels with `keepouts` where possible.
- Use pixel coordinates. Do not mix normalized and pixel coordinates.
- Set `requested_languages` to the languages actually required by the case.

### 3. Remove old text

For plain white / uniform-colour labels, the renderer can fill the old box or
colour-mask only the old glyph pixels:

```json
{"mode": "color", "box": [...], "old_text_color": "#111111",
 "color_tolerance": 60}
```

For labels over graphics, gradients or other objects, use the image model:

```bash
python scripts/make_masks.py \
  --plan /app/work/label_plan.json --case /input/case.json \
  --out /app/output
```

Pass the source image and `masks/mask_all.png` (or the per-target masks) to the
available image-editing/inpainting tool. Ask it to remove all text inside the
white mask, rebuild the underlying background, preserve everything outside the
mask, and add **no text**. Save the result as a same-size clean base image.

Then reference the cleaned image:

```json
"outputs": [{"id": "en", "language": "en", "path": "outputs/en.png",
             "base_image": "/app/output/clean_base.png",
             "base_mask": "/app/output/masks/mask_all.png"}]
```

When a clean base is supplied, the renderer draws only the new labels. The image
model must not draw the new labels. If `base_mask` is supplied, only the masked
region is taken from the clean base and the rest stays pixel-identical to the
source. If no inpainting tool is available, use the local box/colour-mask
fallback and record that limitation; never pretend it was inpainted.

### 4. Render and inspect

```bash
python scripts/render_labels.py \
  --plan /app/work/label_plan.json --case /input/case.json \
  --out /app/output
```

This writes the requested image version(s), `label_audit.json` and
`render_report.json`. Check the actual images visually: old text must be gone,
new text must be complete and readable, and the label should remain in the
intended place.

### 5. Validate, then build `result.json`

```bash
python scripts/validate_labels.py \
  --case /input/case.json --plan /app/work/label_plan.json \
  --out /app/output

python scripts/build_result.py \
  --case /input/case.json --plan /app/work/label_plan.json \
  --out /app/output

python scripts/validate_labels.py \
  --case /input/case.json --plan /app/work/label_plan.json \
  --out /app/output --require-result --strict
```

The validator checks:

- case-required languages versus produced languages and label texts;
- label audit consistency and fit status;
- output image size;
- pixel-level preservation outside allowed label regions;
- `result.json` contract fields.

If a check fails, fix the plan/image and rerun. If a warning remains, say why
in `result.json` / the final report.

## Readability and bilingual rules

- Wrap at spaces / CJK boundaries; preserve explicit line breaks.
- Prefer the case's font. If a glyph is missing, a coherent fallback font is
  used and recorded; do not leave a tofu box (e.g. for `H₂O`).
- Keep a consistent scale across labels. Do not shrink one label to an
  unreadable size while others stay large.
- For bilingual text, keep the given order and separator. Use a line gap that
  makes the two languages distinguishable but still reads as one label.
- Use `align` and `valign` and keep the anchor; do not let the automatic layout
  silently move a label far from its original object.

## Files and references

- [README.md](README.md) — package overview and quick start.
- [SUBMISSION.md](SUBMISSION.md) — required submission note (好任务 / 好作品 / 好效果).
- [references/label_plan.md](references/label_plan.md) — complete plan schema.
- [references/layout_and_bilingual.md](references/layout_and_bilingual.md) — typography and bilingual rules.
- [references/image_editing_and_preservation.md](references/image_editing_and_preservation.md) — masks, inpainting and preservation.
- [references/case_adapter.md](references/case_adapter.md) — mapping unknown case fields.
- `scripts/` — intake, mask export, deterministic rendering, validation, result.

## Known limits

- No fixed organizer cases were available in this authoring environment; the
  local tests are synthetic. Do not cite them as official benchmark results.
- Actual image-model inpainting is optional in the local test harness. The
  renderer/text/audit/preservation path is deterministic and tested; complex
  backgrounds need a real inpainting tool.
- The label audit compares the case/plan strings with the render plan. Visual
  inspection (or OCR if available) is still required to confirm the old text
  was fully removed from the final pixels.
