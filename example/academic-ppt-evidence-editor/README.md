# academic-ppt-evidence-editor

An agent-facing Skill for **academic PowerPoint generation, adaptation and
source-preserving editing**. It uses the real paper/material and the real
template/starting deck, not a house-style redraw. Every content page is a claim
with page-level evidence and speaker notes; every build is versioned and can be
rendered to PDF/PNG and validated.

## What it supports

- **Generate**: paper/material → an editable deck in the supplied target
  template (master/layout/theme preserved), exact requested slide count.
- **Adapt/migrate**: a substantive starting deck → a different target template;
  target template supplies design, source-deck content/images/tables migrate.
- **Edit**: same-design starting deck → untouched slides retain their original
  slide XML/content; only changed pages are rebuilt. Local edits are recorded.
- **Evidence**: verbatim quotes by page/section/ref, with a quote/number/visual
  audit; no invented data.
- **Language**: requested Chinese/English versions; translate slide text while
  keeping evidence quotes verbatim in the paper language.
- **Visuals**: actual source figures/tables or page renders; editable native
  tables when the agent supplies real table data; there is no placeholder or
  fabricated chart policy.
- **Editable charts**: a `chart` spec with real categories/series/values becomes
  a native PowerPoint chart (column/bar/line/area/pie) with data labels and a
  source footer; charts are validated against the paper numbers like slide
  text.
- **Versioning**: immutable versions, per-page diff, rollback, run log, change
  log, template/format audit and source-deck preservation.
- **Delivery**: real PDF and per-slide PNG previews, `result.json` (compact,
  result-first), `result_full.json` (full detail), plus a local gain proxy.

## Quick start

```bash
D="python3 -B /skills/weekly-skill/scripts/paper2slides.py"

$D prepare --case /input/case.json --task /input/task.md --work /app/work
# Read the actual paper/evidence and AUTHOR /app/work/slide_plan.json.
# slide_plan.draft.json is only a scaffold.
$D validate --case /input/case.json --work /app/work --plan /app/work/slide_plan.json
$D build --case /input/case.json --plan /app/work/slide_plan.json \
  --work /app/work --out /app/output
```

Rendering:

1. If `soffice` + `pdftoppm` are available, run
   `$D render --pptx /app/output/main.pptx --out /app/output`.
2. Otherwise use the runtime office renderer to save `/app/output/main.pdf`
   and the PDF render tool to save `/app/output/renders/slide_001.png` ... (one
   PNG per page). Then finalize with the real previews:

```bash
$D finalize --case /input/case.json --work /app/work --out /app/output \
  --pdf /app/output/main.pdf --renders-dir /app/output/renders \
  --visual-review passed --visual-review-note "Inspected each rendered page."
```

`finalize` requires the real PDF, one PNG per slide, and a recorded visual
inspection for `complete`. `run` exists for a smoke/development pass only: it
uses the heuristic draft and is not the delivery path.

Editing:

```bash
$D history --work /app/work
$D diff --work /app/work --from v001 --to v002
$D rollback --work /app/work --to v001
```

Change `slide_plan.json` and `version_note`, then rebuild. For a same-design
edit, untouched source slides are preserved; only changed pages are rebuilt.

## Modes and routing

`prepare --mode auto` decides:

- target template + substantive starting deck + different design → **migrate**
  (target template is the master/layout/theme base; source-deck content moves in);
- same design + edit instruction → **edit** (source deck is the content/design
  base; untouched pages preserved);
- no substantive starting deck → **generate** from the paper into the target
  template.

A deck with only "Old title"/"Click to add" placeholders is **not** treated as a
substantive source deck. The decision, style fingerprints, slide counts and
paper/template/starting-deck hashes are recorded in `template_audit.json` and
`result.json`.

## Authoring the plan

`prepare` writes extracted paper pages, title/authors, sections, captions,
figures/tables, template/start-deck audit, and
`slide_plan.draft.json`/`slide_plan.paper.json`. These are scaffolds. The agent
must author `slide_plan.json` from the actual paper:

- one checkable claim per slide (not "Methods"/"Results" labels);
- concise bullets (typically 2–4), no paragraph walls;
- page-level verbatim evidence (prefer 2–4 entries per content slide);
- page-specific speaker notes (40–600 chars; transition, evidence, caveat);
- requested language; exact slide count; exact quotes/numbers/units;
- real figures/tables, or an honest limitation; no fake visuals.

`validate_plan` is a gate for missing titles/notes/evidence, exact slide count,
language, unsupported numbers and missing visual assets; `validate` reports
warnings separately. A draft that merely repeats extracted fragments should be
rewritten before build.

Input discovery is case-layout tolerant: paths written in `task.md` (for
example `materials/paper.txt`, `materials/figures/*.png`, `template.pptx`),
case-declared paths, a `materials/` directory, and explicit
`--paper/--template/--starting-deck/--figure-files/--materials` flags are all
considered. The engine supports PDF, DOCX, TXT, MD and TeX papers and scans
material directories for supplied figure images. Contract artifact paths
(`output_contract.artifacts`, e.g. `/app/output/deck.pptx`) are output
destinations, not input references, and are never reported as missing inputs.

Role-style outlines (`role`, `claim`, `figure`, `chart`, and
`evidence.source.locator`) are normalized into the engine plan. The builder
accepts `figure` references and creates editable native charts from real
`chart` data, so an agent-authored outline does not need to know every internal
field name.

## Extraction and template handling

- PDF text prefers reading order (helps two-column papers), with a layout
  fallback; title/authors fall back to first-page typography when metadata is
  empty; page/section/caption and figure/table registries are page-tagged.
- `--page-renders DIR` ingests externally rendered page images for vector
  figures/tables. Cite only real page/caption/visual evidence.
- Real `.pptx` templates are audited for master/layout/theme/placeholders,
  footer/page-number conventions, fonts and geometry before build.
- `.potx`/macro-enabled content types are normalized for python-pptx, or an
  honest partial/failure is reported if the file still cannot be read.

## Output

Main deliverables under `/app/output`:

- `main.pptx` — editable deck;
- `main.pdf` — real export (when the runtime renderer succeeds);
- `renders/slide_001.png...` — one real preview per page;
- `result.json` — compact result-first JSON with all contract fields, status
  string, slides, page evidence, template/version/render/QA summaries;
- `result_full.json` — complete audit detail;
- `evidence_map.json`, `page_level_evidence.json`, `page_gold_standard.json`;
- `speaker_notes.md`, `page_diff.json`, `diff.md`, `version_history.json`,
  `run_log.json`, `change_log.json`, `format_audit.json`,
  `template_audit.json`, `gain_report.json`, `manifest.json`,
  `verification.json`, `page_audit.json` (six per-page elements),
  `requirements.json`, `source_inventory.json`, `font_record.json`,
  `export_record.json`.

`result.json` is deliberately lean (roughly 50–80 KB on the synthetic 8–9 page
case): full `page_diff`, run logs, per-check details and the complete render
audit remain in `result_full.json`. The lean file retains the contract fields,
slides, page evidence, verification/page audit, render/version summary and all
limitations.

When `output_contract` names concrete artifact paths, finalize mirrors the real
files there (for example `deck.pptx`, `render/deck.pdf`, `render/slide-1.png`,
`evidence.json`, `work/diff.json`, `work/edit_report.json`) and exposes an
`artifacts` map in `result.json`. Native `main.*` names remain for the Skill's
own audit.

`status` is `complete`, `partial`, `failed` or `input_error`. `complete` needs a
real PDF + per-slide PNGs, the required slide count, a recorded visual review,
and no blocking failures. Missing template/renderer, unreadable paper or
uncertain evidence is reported honestly, not fabricated.

## Dependencies

- Python 3.9+, `python-pptx`, `pypdf`, Pillow (available in the scientific
  runtime).
- Optional: PyMuPDF for better PDF text/page rendering; LibreOffice/soffice +
  poppler for local PDF/PNG export. Otherwise use the runtime's office and PDF
render tools.

Rendered previews supplied by the runtime office/PDF tools (or PowerPoint COM)
are recorded with `provenance=external_provided`; local `soffice` runs are
recorded as `local_office_renderer`. Tool availability and gaps remain visible
in `renders.tools`/`export_record.json` rather than being guessed.
- No network access or API key is needed by the scripts.

## Example

`examples/min_example/` contains a synthetic, text-only minimal input and a
示意 result excerpt. It is **not an organizer case**. See
`examples/min_example/README.md` for the commands.

## Local verification (not an official score)

- Synthetic 6-page paper + 16:9 template + 6-slide starting deck:
  `build → real PPTX-to-PDF (DSH office renderer) → six PNG previews →
  finalize --visual-review passed` reached `complete` with six pages, a real
  figure, source footers/page numbers and a compact `result.json`.
- Same-design local edit: changing one page title preserved the other five
  slide XML parts byte-for-byte; target/master/theme was inherited, and the
  edit/generation routing tests selected the source base vs target template
  respectively.
- Public arXiv Attention and BERT PDFs were used to test reading order,
  title/author recovery, section detection and evidence validation. Attention
  and BERT prepared/validated with 0 errors (one content-depth warning each);
  they are public papers, not official cases.
- A Chinese-requested deck from an English Attention PDF raised a blocking
  language error until the slide text is translated; evidence quotes remain
  verbatim in the source language.
- A public synthetic case fixture with `materials/paper.txt`, four supplied
  figures, a separate template and no path fields in case.json was resolved from
  task.md/materials; a role-style outline was normalized, the deck carried one
  real figure and one native editable chart, 11/11 quotes verified, the top
  style's `Table 1 / §5.1` locators were accepted as citations, and the
  contract paths `deck.pptx`, `render/deck.pdf`, `render/slide-1.png…` were
  actually created. This run reached `complete` after real PDF/PNG previews.
- Organizer fixed inputs were not downloadable in this authoring environment.
  Earlier submitted versions received official total scores 61.33 and 63/100;
  v1.6 is not yet officially scored. No per-case or base-Agent comparison is
  fabricated.

## Known limits

- Automatic narrative generation is deliberately a scaffold; an agent must
  read the paper and author/review the outline. Do not deliver the draft
  unchanged.
- PDF extraction can still be challenged by scanned pages, unusual two-column
  layouts, vector tables and multi-part figures; use real page renders/OCR and
  record gaps.
- Native table/chart reconstruction requires actual source values supplied by
  the agent; no numeric data is recovered by guessing from a bitmap.
- Local renders depend on the runtime renderer; without it the result is
  honestly partial, not complete.
- The gain report is a local plan-level comparison (paper draft/source plan vs
  delivered plan), **not** the platform base-Agent comparison or an official
  score.
