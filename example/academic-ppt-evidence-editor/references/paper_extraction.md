# Paper and visual extraction

The actual supplied paper/material is the only factual source. Never infer
content from a filename, domain label or an evaluation tag.

## Text reading order

- PDF: use pypdf's **plain** reading order first. Layout mode is used only for a
  page whose plain text is essentially empty. Layout mode interleaves the two
  columns of real two-column papers and destroys sentence/quote evidence.
- Keep page numbers (`p. N`) attached to every page. The evidence validator
  checks verbatim quotes against the extracted page/full text.
- Join PDF line-break hyphens and normalize typographic dashes/quotes for
  comparison; never silently rewrite scientific symbols or numbers.
- If the PDF has no usable text layer, use the runtime OCR tool and mark
  confidence/limits; do not fabricate a narrative. Without OCR return
  `partial/needs_ocr`.

## Title, authors and sections

- Prefer case metadata. If title/authors are empty or the title is a license /
  arXiv line, recover them from the first page's larger-font text runs
  (`_first_page_typography`), ignoring license/affiliation/email lines.
- Keep a two-line title together. Do not take a copyright line as title.
- Recognize standard section labels and short numbered custom sections
  ("3 BERT", "4 Pre-training of BERT"). Do not accept table rows, wrapped prose
  or sentence fragments as sections. Stop accepting headings after References.

## Captions and visuals

- Captions must be actual captions, not cross-reference sentences. A line like
  "Figure 5 presents ..." is not a caption; prefer "Figure 5: ..." / "Table 1:
  ...". CJK captions may omit punctuation; reject verb-style fragments.
- Register each visual with page, caption, label and page-render/asset state:
  - embedded raster image;
  - source page render/crop;
  - no usable asset (record this).
- Never select a caption-only visual for the heuristic draft. A selected visual
  must have an actual image/page render or real table data; `validate_plan`
  raises `figure_asset_missing`/`table_asset_missing` otherwise.
- For vector figures/tables, render the relevant PDF page with the runtime PDF
  render tool and pass `--page-renders DIR` to `prepare` (or select a clean
  crop). A page render is a fallback visual, not a claim of editable vector
  reconstruction.
- A schematic/architecture figure must not carry a result/measurement claim;
  use it on a background/approach slide or omit it.
- Do not recover numeric table values by looking at a bitmap. Supply real
  source table data to the plan, or keep the source image/page render and mark
  the limitation.

## Extraction warnings

`prepare` records warning/error objects such as:
`quote_not_found_verbatim`, `quote_not_on_declared_page`,
`number_not_in_paper`, `figure_asset_missing`, `table_asset_missing`,
`visual_ref_missing`, `template_missing`, `no_evidence`, `notes_missing`,
`language_mismatch`, `exact_slide_count_mismatch`, `no_visual_or_bullets`.

Warnings are showable; errors must be corrected in the authoring plan. Do not
silently hide a missing paper, figure, table, renderer or OCR requirement.
