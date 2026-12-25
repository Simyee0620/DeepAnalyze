# Rendering, QA, status and result

## Renderer chain

1. Local `soffice`/`libreoffice` (Windows/Linux/macOS candidate paths) → PDF.
2. Local PDF→PNG: PyMuPDF, `pdftoppm`, `pdftocairo`, `mutool`.
3. If local tools are absent, use the runtime-provided **office renderer**
   (e.g., the harness office/`document_convert` capability) to export the saved
   `/app/output/main.pptx` to `/app/output/main.pdf`.
4. Use the runtime **PDF render tool** to create
   `/app/output/renders/slide_001.png`, ... — exactly one real PNG per deck
   page.
5. Pass the real paths to `finalize` and record the actual visual inspection:

```bash
python3 -B .../paper2slides.py finalize --case /input/case.json \
  --work /app/work --out /app/output \
  --pdf /app/output/main.pdf --renders-dir /app/output/renders \
  --visual-review passed --visual-review-note "Inspected every page."
```

Do not claim a PDF/PNG that the renderer did not produce. If no renderer is
available, `render_status` stays missing/partial and the result is honestly
partial (the PPTX is still saved). A `complete` requires a real PDF and PNG for
every slide and a recorded visual review.

## QA checks

- page count: plan, PPTX, PDF and per-slide PNGs agree;
- plan validation: exact count, titles, bullets, notes, evidence, language,
  numbers, visual assets;
- template: master/layout/theme, slide size, placeholders, fonts/colors,
  footer/page-number conventions;
- geometry: title/body boxes, title-baseline consistency, text-fit risks,
  overflow, overlap, image aspect/crop;
- output: editable PPTX; no placeholder leftovers; notes on content slides;
- evidence: verbatim quote presence/page/reference, numeric support,
  page-level mapping and coverage;
- versions: immutable snapshot, page diff, rollback history, run log.

Automated checks do **not** replace reading the paper or looking at the
rendered pages. Record the visual review honestly (`passed`/`issues`); an
unrecorded review prevents `complete`.

## Result files

- `result.json`: compact result-first view. It keeps `case_id`, all top-level
  `output_contract` fields, `slides[]` (title/claim/bullets/notes/evidence/
  visual locators), page evidence, template/render/version/QA summaries,
  uncertainties/limitations and `status` (string: complete/partial/failed/
  input_error). `status_detail` gives unmet/warning reasons.
- `result_full.json`: complete audit detail; do not use it as the primary
  scoring surface if `result.json` already carries the required content.
- `gain_report.json`: within-run plan comparison against the heuristic paper
  draft/source plan. It is a diagnostic proxy, **not** the platform base-Agent
  comparison and never an official score.
- Detail files: `evidence_map.json`, `page_level_evidence.json`,
  `page_gold_standard.json`, `page_diff.json`, `diff.md`, `version_history.json`,
  `run_log.json`, `change_log.json`, `format_audit.json`,
  `template_audit.json`, `speaker_notes.md`, `manifest.json`.

A failed or partial run still writes a valid JSON result and states what is
missing. Do not omit `result.json` or substitute an artifact description for an
actual file.

When the case output contract names concrete artifact paths, `finalize` mirrors
the real files into those locations (for example `deck.pptx`,
`render/deck.pdf`, `render/slide-1.png` plus sibling page images,
`evidence.json`, `work/diff.json`, `work/edit_report.json`) and keeps an
`artifacts` map. A path-only JSON pointer without the actual file is not
sufficient.
