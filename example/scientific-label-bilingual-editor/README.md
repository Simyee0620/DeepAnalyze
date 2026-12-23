# scientific-label-bilingual-editor

A text-only Skill for **G04 scientific-figure label correction and Chinese /
English / bilingual typography**. It keeps the source figure, removes only the
specified old labels, renders the exact case-provided replacement text with real
fonts, and verifies that non-target graphics remain unchanged.

## What it does

- Uses the supplied old→new table and the confirmed bilingual table verbatim;
  it never translates terminology itself.
- Supports English-only, Chinese-only and bilingual image versions, and emits
  only the versions requested by the case.
- Handles long labels by wrapping and, only if necessary, reducing size within
  a declared free area; text is not truncated.
- Preserves label anchors/target positions, with optional alignment.
- Supports vertical labels (rotation 90/270).
- Uses a glyph-coverage fallback so symbols such as `H₂O`, `μm`, `°`, `±` do
  not become tofu boxes.
- Can export masks and a prompt for an image-editing/inpainting model to remove
  old text over complex backgrounds. The model removes old text only; the
  deterministic renderer draws the new text.
- If a real image model is used, its clean base can be composited back through
  the exported mask (`base_mask`), preventing accidental changes outside the
  masked label area.
- Produces per-label audit results, a render report, preservation validation and
  a `result.json` skeleton/merge for the case output contract.

## Quick start

```bash
python scripts/intake_case.py \
  --case /input/case.json --task /input/task.md \
  --work /app/work --input-root /input

# Write /app/work/label_plan.json from the case, using exact supplied text.

python scripts/render_labels.py \
  --plan /app/work/label_plan.json --case /input/case.json \
  --out /app/output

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

For complex backgrounds:

```bash
python scripts/make_masks.py \
  --plan /app/work/label_plan.json --case /input/case.json \
  --out /app/output
# Use masks/mask_all.png with the available inpainting tool, save a clean base,
# add "base_image" and "base_mask" to the relevant outputs, then rerun render_labels.py.
```

See `SKILL.md` for the complete operating rules and
`references/label_plan.md` for every plan field.

## Files

| Path | Purpose |
|---|---|
| `SKILL.md` | Agent-facing entry point and workflow |
| `SUBMISSION.md` | Required 好任务 / 好作品 / 好效果 note |
| `GITHUB_URL.txt` | Public GitHub location |
| `references/label_plan.md` | Plan schema, paths and field reference |
| `references/layout_and_bilingual.md` | Wrapping, font, alignment and bilingual rules |
| `references/image_editing_and_preservation.md` | Mask/inpaint and non-target preservation |
| `references/case_adapter.md` | Mapping an unknown case schema |
| `scripts/label_editor.py` | Core font/erase/layout/render functions |
| `scripts/intake_case.py` | Case and label-candidate inspection |
| `scripts/make_masks.py` | Export old-text masks and an inpainting prompt |
| `scripts/render_labels.py` | Deterministic label rendering and audit |
| `scripts/validate_labels.py` | Language, text, fit and pixel-preservation checks |
| `scripts/build_result.py` | Build `result.json` |
| `examples/min_example/` | Synthetic G04 example generator and sample plan/case |

## Requirements

Python 3.9+ and Pillow. `numpy` speeds up preservation checks and
`opencv-python` enables the optional local inpaint mode; both are optional.
No network access or API key is required. Fonts are supplied by the case or the
host; common Latin/CJK fonts are auto-detected.

## Output

Requested image versions (paths from `outputs`), plus:

- `label_audit.json` — old→new and language-specific expected/rendered text;
- `render_report.json` — placements, fonts, fit status and warnings;
- `validation_report.json` — language, case/plan text, fit and preservation
  checks;
- `result.json` — case_id, images, label audit, verification and contract fields.

## Verification status

The local tests use a synthetic 1400×820 scientific-style figure and synthetic
cases. The organizer's four fixed G04 cases were not downloadable in the
authoring environment, so they are not claimed as tested. Local validation
passes the rendered synthetic example, a long-label/bilingual stress test, a
vertical-label layout test, an optional clean-base (simulated inpainting) path
and a deliberate text-mismatch negative test. No real image-generation model was
available locally; the mask/clean-base path is designed for it, but that model
path remains a platform-time check.

See `SUBMISSION.md` for the exact local test results and limitations.
