# Rendering, QA, status and contract binding

Before the finalization passthrough, working names `main.pptx` / `main.pdf` are used.
The finalized public delivery uses exactly one `presentation.pptx`, a matching
`presentation.pdf`, root `slide-1.png`…, compact `result.json` and full
`result_full.json`; `main.*` must not remain as a duplicate deck.

## Renderer strategy

`render` tries:

1. a local `soffice`/`libreoffice` executable (common Windows/Linux/macOS paths);
2. a local PDF-to-PNG renderer: PyMuPDF, `pdftoppm`, `pdftocairo`, or `mutool`.

It records tool availability in `render_status.json` and `environment.json`.
If a local renderer is missing, the Skill does not invent a PDF/PNG. The
recommended Harness fallback is:

- convert `main.pptx` to `main.pdf` with the Harness office renderer;
- save the PDF at `/app/output/main.pdf`;
- save slide images at `/app/output/renders/slide_001.png`, `slide_002.png`, ...;
- if needed, use the PDF render tool to rasterize.

Then:

```bash
python3 -B /skills/weekly-skill/scripts/paper2slides.py finalize \
  --case /input/case.json --work /app/work --out /app/output \
  --pdf /app/output/main.pdf --renders-dir /app/output/renders
```

The final PDF/PNG are real exports/previews, not a screenshot of the paper.

## QA checks

`qa.json` contains named checks:

- paper source/text availability and OCR flag;
- template resolution, base selection and master/layout/theme preservation;
- plan validation errors;
- editable PPTX presence and slide count matching the plan;
- no "Click to add" text and no unresolved content placeholders;
- notes on content slides, title/body duplication;
- verbatim evidence, page anchors, figure/table references, unsupported numbers;
- support state for every slide;
- template footer text retention;
- approximate text-fit and off-slide geometry (a warning, not a substitute for
  looking at the render);
- real PDF render, page count vs slide count, slide PNG count;
- output fonts and PDF font embedding audit;
- explicit visual-review record.
- `version_history`/`versions`, page-level `page_diff`, `run_log` and rollback
  history are present and published.
- `format_audit.json`: target master/layout inheritance, style ladder, image
  aspect/no-crop, page numbers, title/body consistency, export consistency.

## Automated vs visual

The renderer/QA can find missing pages, placeholders, unsupported numbers and
template changes. It cannot reliably know whether a title visually collides with
a specific glyph or whether a figure supports a claim. The Skill therefore
requires viewing `renders/contact_sheet.png` or the slide PNGs and finalizing
with:

```bash
--visual-review passed --visual-review-note "what you checked"
```

`issues` records an unmet item; `not_recorded` is a warning. Automated QA never
claims a human/visual review that did not happen.

## Status

- `complete`: plan validates, deck is editable, template is preserved or
  explicitly generated, evidence and notes pass, and a real PDF plus one PNG per
  slide were audited.
- `partial`: any substantive item is missing/unresolved (template, figure,
  render, evidence, notes, visual issues).
- `input_error`: no paper source or no usable output.

`status.unmet` and `status.warnings` contain the exact reasons. `qa.json` repeats
the named checks. `uncertainties`/`limitations` are written to the result and
report.

Version files live under `versions/`; the final result also carries
`version_history`, `versions`, `page_diff`, `per_page_diff`, `rollback_history`,
`run_log` and `version_history_and_diff`. Missing version/diff artifacts are
reported as QA warnings rather than silently omitted.

`format_audit` checks are warnings unless they reveal an actual missing
placeholder/title or broken export. Image distortion >1%, a missing page number,
title/body baseline inconsistency, a missing master/layout inheritance or PDF
page mismatch are recorded for the agent to inspect before claiming completion.

## Output contract

`result.json` preserves `case_id` and every original `output_contract` key.
Common aliases:

- `editable_presentation` -> `presentation`;
- `page_evidence` -> `evidence_map`;
- `renders_and_version` -> the combined render/version/change/repro object;
- `status` -> `status`;
- `format_audit` / `format` -> the template/style/image/export audit;
- `slides`, `speaker_notes`, `template_audit`, `qa`, `sources`, `files`,
  `reproducibility`, `uncertainties`, `limitations` map directly.

If the case provides no contract, a default contract is generated from the
task’s requirement (editable presentation, page evidence, renders/versions,
status) and `contract_source` says it was inferred. Unknown keys are bound to the
closest evidence/presentation/status section, with the binding recorded.
