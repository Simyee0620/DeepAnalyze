# Paper extraction: text, sections, figures, tables and OCR

The paper is the factual source. `prepare` reads the actual runtime file; it does
not use a dataset name, domain label or filename as scientific evidence.

## Text

- PDF: `pypdf` page text (layout/plain modes), with section detection using
  numbered/known headings and Chinese headings. Page numbers are retained.
- Inline `paper.text`: used for the text-only minimal example; not a substitute
  for hidden fixed-case papers.
- DOCX/plain text: supported as convenience inputs.
- CJK line-wrap spaces are collapsed horizontally for slide text and matching,
  but line breaks are preserved during section detection so headings remain
  separate.
- A PDF with no usable text layer is flagged `needs_ocr`; the pipeline does not
  fabricate narrative from labels. Use the OCR tool, then re-run `prepare`.

## Sections and abstract

Recognized headings include Abstract/Introduction/Methods/Results/Discussion/
Conclusion/Limitations and Chinese 摘要/引言/方法/结果/讨论/结论/局限, including
numbered headings. Detection prefers exact short section labels and rejects
wrapped body lines that merely contain a section keyword.

## Figures and tables

- Captions are found by `Figure N`/`Fig. N`/`Table N`/`图 N`/`表 N` at line starts,
  keeping the caption and page.
- Embedded raster images are extracted (PyMuPDF if available, else pypdf) and
  filtered for tiny images; images are associated with same-page captions.
- Duplicate image resources are de-duplicated by content hash; a labeled figure
  wins over an unlabeled copy.
- If no embedded image exists (vector figure), the caption is retained and the
  page-render fallback may be used. Pass page images with:

  ```bash
  prepare ... --page-renders /path/to/page_pngs
  ```

  or explicit real figure/table images with `--figure-files`.
- `visual_kind` is inferred from caption words (`schematic`/data/table/unknown).
  A schematic must not be used as measured result evidence.
- Tables can be represented by a source image/caption; the Skill does not invent
  cell values.

## OCR and complex layouts

The platform's OCR/PDF render/font tools can be used when available. The Skill
records missing renderer/OCR requirements and marks the result partial rather
than inventing a text layer or figure. A cropped, real figure should be preferred
over a full-page render for final slide layout.
