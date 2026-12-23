# Old-label removal and non-target preservation

The task is an **edit**, not a redraw. The deterministic renderer owns all new
text; the image model, if used, owns only removal of the old label and
reconstruction of what was behind it.

## Choose a removal mode

| Situation | Suggested mode |
|---|---|
| White background or flat colour behind the label | `box` |
| Coloured label box or a line passes behind the label | `color` (mask only old text pixels) or an exact `mask` |
| Gradient, photo, complex diagram or a label over an object | image-model inpainting via `make_masks.py` |

The `box` mode fills the old rectangle with the supplied `color` or with the
median colour sampled in a thin ring around it. It is fast and deterministic,
but a tight box that overlaps a line will erase that line. Use it only where
the background is flat.

The `color` mode builds a mask from pixels near `old_text_color` within the
erase box, slightly dilates it, and fills only those pixels. Set
`old_text_color` and, if needed, `color_tolerance`. This preserves background
lines and other colours better than a box fill.

`make_masks.py` exports:

- one mask per target;
- `masks/mask_all.png` (white = remove);
- `inpaint_prompt.md` with source/mask paths and constraints.

Use the image-editing/inpainting capability that actually exists in the
environment. If it accepts a mask, pass the source and mask. If it does not,
restrict the edit to the listed boxes with crops; do not ask it to rewrite the
whole figure.

## Prompt constraints for the image model

Ask for:

- removal of all old text inside the white mask;
- reconstruction of the underlying background/graphics;
- exact preservation of everything outside the mask;
- no new text, labels, arrows or scientific objects;
- the same dimensions and alignment.

The supplied prompt in `inpaint_prompt.md` already states this. The model's
output is a **clean base**, not a final labeled figure. Never ask it to spell
the new scientific labels; that is where text errors, swapped symbols and
invented units come from.

## Using a clean base safely

```json
{"id": "en", "language": "en", "path": "outputs/en.png",
 "base_image": "/app/output/clean_base.png",
 "base_mask": "/app/output/masks/mask_all.png"}
```

When both are supplied, the renderer:

1. loads the source and the clean base;
2. takes clean-base pixels only where the white mask is set;
3. keeps source pixels everywhere else;
4. draws the deterministic new text.

This prevents model hallucination outside the mask from reaching the output.
If `base_image` is used **without** `base_mask`, the entire clean image is
trusted; the validation may then report changed pixels outside allowed label
regions. Prefer mask compositing.

The base image and mask must have exactly the source dimensions. The renderer
errors otherwise.

## Preservation checks

`validate_labels.py` computes a pixel diff between the source and every output.
It allows changes only within:

- target old-label/erase boxes;
- target final text boxes (plus a small anti-alias margin);
- explicitly declared target masks/boxes.

Any changed pixel outside those regions is an error. This catches:

- a whole-figure image-model rewrite;
- a clean base that was not mask-composited;
- accidental movement/recolouring of other graphics;
- output resizing.

The validator also checks output dimensions and language/text/audit
consistency. It cannot prove that an old label was fully removed if the plan's
bbox itself omitted part of that old label; inspect the final image visually
and fix the bbox or use a tighter/expanded mask when that happens. OCR may be
used as an additional check when available, but it is not a substitute for the
case's exact text table.

## Reporting

Record in the final report:

- which removal mode(s) were used;
- whether a real image-editing model was called or only the deterministic
  fallback was available;
- any font substitution;
- any warning from validation.

Do not label a synthetic test as an official case result, and do not claim an
image model was invoked when it was not.
