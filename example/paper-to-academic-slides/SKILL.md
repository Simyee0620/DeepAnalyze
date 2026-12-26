---
name: paper-to-academic-slides
description: "Migrate an existing academic deck or generate a new deck into an editable target-template presentation: master/layout/placeholder inheritance, source content reflow, fonts/theme, image aspect, page numbers, batch consistency, real PDF/PNG, format audit and versioned edits. Use for 学术 PPT 模板与格式适配、模板迁移、格式适配、论文转PPT、组会/答辩汇报、版本迭代与证据复核。"
---

# Paper to academic slides（学术 PPT 模板与格式适配）

Migrate **and edit** academic material into a target-template presentation: a
source deck can be reflowed into the target master/layouts, or a paper can be
generated into the target template. The unit of work is **one page = one claim +
its source evidence**. A page must point to a real page/section/figure/table in
the paper, fit the supplied target template, be editable in PowerPoint, and have
a real rendered preview. Every edit iteration is also a first-class object: the
Skill snapshots the plan and deck, computes a **per-page diff**, and can **roll
back** a bad iteration.

The Skill is installed as a **text-only** package. The runtime inputs are the
actual paper, template, optional starting deck and constraints. Never substitute
paper text or figures from memory, a filename, a dataset label, or another case.
The fixed cases are hidden; this Skill contains no prepared answers.
The detailed edit/version contract is in `references/versioning_and_editing.md`;
the migration/format contract is in `references/template_migration_and_format.md`;
the generation/QA contract is in `references/plan_and_evidence.md`,
`references/template_and_layouts.md` and `references/rendering_and_qa.md`.

## When to use

Use this Skill when the input has:

- a paper (.pdf normally; inline text is accepted for examples) **or** a substantive
  source deck for migration, and
- an editable PowerPoint template (`.pptx`/`.potx`) and, where supplied, a
  starting deck with existing slides, and
- constraints in `case.json` or `task.md`: slide count/limit, audience, duration,
  language, required sections, output contract.

The target cases are organizer-provided papers/materials, with an actual
master/layout-based template and possibly an actual starting deck. Do not attempt
to replace them with a generic theme unless the template is truly missing; then
report the template gap.

## The essential rule

Do **not** paste the abstract or the section paragraphs into slides. The story is:

```
research problem / gap
→ approach and necessary conditions
→ key result 1 (source figure/table)
→ key result 2 (source figure/table)
→ limits / what remains
→ take-home message
```

Each slide must carry one claim as its title, concise supporting bullets, a
source anchor, and speaker notes that explain the transition/caveat without
repeating the bullets.

## Files and commands

The deployed entrypoint is:

```bash
python3 -B /skills/weekly-skill/scripts/paper2slides.py
```

Subcommands:

```bash
# 1) Read the actual paper/template and draft a plan (does not create final outputs)
python3 -B /skills/weekly-skill/scripts/paper2slides.py prepare \
  --case /input/case.json --work /app/work --mode auto

# 1a) Optional: inspect/validate a plan
python3 -B /skills/weekly-skill/scripts/paper2slides.py validate \
  --case /input/case.json --work /app/work --plan /app/work/slide_plan.json

# 2) Build the editable PPTX from the verified plan
python3 -B /skills/weekly-skill/scripts/paper2slides.py build \
  --case /input/case.json --plan /app/work/slide_plan.json \
  --work /app/work --out /app/output

# 2a) Iterate: list versions, inspect a page-level diff, or roll back
python3 -B /skills/weekly-skill/scripts/paper2slides.py history --work /app/work
python3 -B /skills/weekly-skill/scripts/paper2slides.py diff \
  --work /app/work --from v001 --to v002
python3 -B /skills/weekly-skill/scripts/paper2slides.py rollback \
  --work /app/work --to v001 --note "restore verified version"

# 3) Convert to PDF and slide PNGs (if a local renderer exists)
python3 -B /skills/weekly-skill/scripts/paper2slides.py render \
  --pptx /app/output/main.pptx --out /app/output

# 4) Final evidence/template/render QA, result.json, report and manifest
python3 -B /skills/weekly-skill/scripts/paper2slides.py finalize \
  --case /input/case.json --work /app/work --out /app/output

# Convenience one-shot (prepare + build + render + finalize)
python3 -B /skills/weekly-skill/scripts/paper2slides.py run \
  --case /input/case.json --work /app/work --out /app/output

# Equivalent root entry (works from any current directory)
python3 -B /skills/weekly-skill/run.py --case /input/case.json \
  --work /app/work --out /app/output
```

**Canonical finalization.** `finalize` publishes the current public delivery
shape: exactly one `.pptx` (`presentation.pptx`), a matching `presentation.pdf`
when rendered, `slide-1.png`…, `result.json` (lean result-first), `result_full.json`
(full audit), and the canonical evidence files (`verification.json`,
`template_integrity.json`, `template_catalog.json`, `page_evidence_mapping.json`,
`consistency.json`, `deviations.json/.md`, `export_audit.json`, `bounds_report.json`,
`coverage.json`, `render_record.json`, `run_manifest.json`). The pre-final names
`main.pptx` / `main.pdf` are working names only; do not leave them as a second
deck in `/app/output`.

Public status vocabulary is `success | partial | failed | blocked`; the old
`complete | partial | empty | input_error` object is kept as `status_detail`.
The concise console summary uses the public status, and contract `status` is
mapped to the enum declared by the case.

`prepare` writes:

- `/app/work/paper/paper.json` — page-tagged paper extraction, sections, captions,
  figures/tables and page-render information;
- `/app/work/paper/paper_evidence.md` — a compact working guide (read it);
- `/app/work/paper/paper.md` — page-tagged text;
- `/app/work/template_audit.json/.md` — layouts, placeholders, theme fonts,
  starting-deck inventory and footer candidates;
- `/app/work/slide_plan.draft.json` and `/app/work/slide_plan.json` (selected plan);
- near a distinct source deck + target template, `/app/work/slide_plan.from_deck.json`
  (source-deck migration) and `/app/work/slide_plan.paper.json` (paper fallback).

The draft plan is a **scaffold**, not judged science. The agent must inspect the
actual PDF and the evidence guide, then edit `slide_plan.json`. Do not edit the
generated PPTX by hand when the plan can express the fix.

`--mode` controls the base:

- `auto` (default): when a **distinct target template and source deck** are both
  resolved, migrate the source deck content into the target template; otherwise
  generate the paper-derived plan. In auto migration the target template is the
  master/layout base; the source deck is content/picture source. A source-deck
  plan is written to `slide_plan.from_deck.json` and selected as
  `slide_plan.json`; the paper-derived fallback remains `slide_plan.paper.json`.
- `migrate`: force source-deck → target-template migration.
- `generate`: generate the paper plan into the target template (source deck only
  as reference).
- `preserve`: keep a starting deck as the design/edit base (legacy generation
  mode) rather than migrating to a distinct target template.

In migration mode, the target template's master/layouts/theme replace the
source deck's style; source slide titles, bullets, notes, pictures, tables and
footer citations are imported. Source pictures are registered as real assets
(`D…` IDs) and mapped to paper figures where the image content or a figure
reference allows. If a source slide has several pictures, the Skill composes
their actual source images into one grouped visual to preserve all of them
inside the available target slot; the plan records this as a limitation rather
than claiming individual reflow.

A deck-only migration (target template + source deck, no paper PDF) is supported:
`prepare` keeps the source content and marks the result **partial** because
paper-based evidence/quote checks are unavailable; source-deck slide numbers and
footer citations remain in the provenance. A paper, when present, supplies
page-level evidence and number checks.

## Recommended agent workflow

1. **Run `prepare`** (it does not consume the final deliverables). Read
   `paper_evidence.md` and, where needed, the actual PDF. Confirm the paper title,
   authors, page count, section map, figure/table IDs and any extraction warnings.
   Do not assume a filename or a domain label describes the paper.
   If a distinct target template and source deck are present, confirm that
   `plan_source=source_deck` and inspect `slide_plan.from_deck.json`; source
   content preservation is the primary objective. Use `--mode generate` only if
   the deck is reference-only sample content.
2. **Author a verified `slide_plan.json`**:
   - a real narrative skeleton, not sequential section copying;
   - one claim/title per slide, at most 3–4 short bullets;
   - one main source visual per result slide where possible;
   - every content slide has page-level `evidence` with a verbatim quote;
   - speaker notes explain transitions, emphasis and caveats, not the bullets;
   - obey the fixed slide count/limit, time, language and audience;
   - use only paper-supported numbers, units, methods and limitations;
   - use actual figures/tables. If the paper figure is a schematic, never present
     it as measured experimental data.
3. **Validate**: `validate` must report no errors; inspect warnings and fix the
   plan where possible. The validator checks quote presence, figure/table IDs,
   numeric support, parent slide bullets/notes and layout names.
4. **Build** the PPTX. The builder uses the selected base (target template for
   migration/generation, starting deck for `preserve`), preserves master/layout/
   theme, reuses starting-deck slides only in `preserve` mode, maps source layout
   names onto target layouts where present, replaces empty/picture-only pages
   where needed, and records every change. It never overwrites the template.
   - Every build creates an immutable snapshot under `/app/work/versions/vNNN/`
     (plan + editable deck + build audit) and publishes the full history to
     `/app/output/versions/`, plus `version_history.json`, `page_diff.json`,
     `diff.md` and `run_log.json`.
   - To edit, set `version_note` in the plan (what changed and why), rebuild, and
     inspect the page-level diff. Do not bypass the plan by editing the deck.
   - To undo a bad iteration, run `rollback --to vNNN`; this restores the working
     plan, and the next build records the rollback as a new version.
5. **Render** `main.pptx`. Use a local LibreOffice/soffice path if available
   (`render` handles this). If the Harness's office/PDF renderer is the only
   renderer, use it to save:
   - `main.pdf` (the export), and
   - `renders/slide_001.png`, `renders/slide_002.png`, ... (one per slide).

   Then call:

   ```bash
   python3 -B /skills/weekly-skill/scripts/paper2slides.py finalize \
     --case /input/case.json --work /app/work --out /app/output \
     --pdf /app/output/main.pdf --renders-dir /app/output/renders
   ```

   Before finalizing, `finalize` also writes `format_audit.json`: target
   master/layout family, placeholder inheritance, master title/body style
   sizes, page-number presence, image aspect preservation, title/body position
   consistency, source-footer/page-number behavior and export consistency.
   Inspect any format warning and the rendered pages; do not accept a hidden
   font substitution or a distorted image.

   `finalize` will not fabricate a PDF/PNG when no renderer exists; it records
   `render_status: missing/partial` and keeps the honest partial result.
6. **Inspect the actual rendered pages**, not just machine checks. Look for
   clipped titles, overlapping text, broken equations/figures, missing units,
   source footers, slide-number/footer collisions, broken CJK, and a figure that
   does not support its title. Fix the plan (or figure asset), rebuild and
   re-render. Only after this inspection record the result:

   ```bash
   python3 -B ... finalize ... --visual-review passed \
     --visual-review-note "..." 
   ```

   Use `--visual-review issues --visual-review-note "..."` if a real problem
   remains; it is recorded as an unmet item.
7. **Finish** with `result.json` under `/app/output`. The final response to the
   user must state the actual status, slide count, source figure usage, page
   evidence, rendered files, template status, and any unmet/uncertain items.

## Versioned editing loop

The editing contract is deliberately auditable:

1. `build` the first version (v001) from the verified plan.
2. Edit `slide_plan.json` (targeted page rewrites, not a text dump). Set
   `version_note` to explain what and why. Re-run `validate` and `build`.
3. Each build with changed plan/paper/template content creates vNNN, saves the
   plan and deck, and produces:
   - `version_history.json`: all versions, hashes, change notes, previous
     version and rollbacks;
   - `page_diff.json`: per-page added/removed/changed status, changed fields,
     before/after snippets and bullet/evidence additions/removals;
   - `diff.md`: the human-readable page diff;
   - `run_log.json`: prepare/build/render/finalize stages for this run.
4. Use `diff --from v001 --to v002` to inspect any two versions. A page that is
   unchanged in the plan can still have a layout/template change; the build
   audit/change log records that separately.
5. Use `rollback --to vNNN` to restore an earlier plan and rebuild. The new
   version includes the rollback record, so the history remains append-only.
6. `finalize` includes `version_history`, `versions`, `page_diff`,
   `per_page_diff`, `rollback_history`, `run_log` and
   `version_history_and_diff` in `result.json`.

This is the Skill’s answer to the “generation and editing” task: editing is not
an invisible overwrite, but a reviewed, diffable, reversible page-level change.

If the task gives a targeted revision instruction (for example “shorten page 3”,
“change the audience to reviewers”, “switch this page to English”, or “remove
the unsupported number”), apply it as a **targeted plan edit**: keep unaffected
pages and evidence anchors intact, change only the requested fields (and any
number/claim that depends on them), set `version_note`, rebuild, and inspect the
page diff. Do not regenerate the whole deck for a one-page edit. If the starting
deck already contains substantive editable content, preserve its page order and
existing content unless the task asks for a rewrite; use the template audit to
decide the base.

## Plan schema (minimum)

```json
{
  "language": "zh",
  "audience": "research group",
  "duration_min": 10,
  "version_note": "Why this version changed (optional; shown in version history).",
  "slides": [
    {
      "slide_id": "S01",
      "type": "title",
      "title": "Paper title",
      "subtitle": "Authors · Venue, Year",
      "notes": "Opening; state the question this talk answers."
    },
    {
      "slide_id": "S02",
      "type": "problem",
      "title": "Short page-level claim",
      "bullets": ["One concise sentence.", "Another concise sentence."],
      "evidence": [
        {"kind": "text", "page": 1, "section": "Introduction",
         "quote": "Verbatim sentence from the paper."}
      ],
      "bullet_evidence": [0, 0],
      "notes": "Explain the gap, emphasis and transition; do not read the bullets.",
      "source_display": "pp. 1, Introduction"
    }
  ]
}
```

Result slides should include `figure_id` (from `paper_evidence.md`), `figure_ref`
(e.g. `Figure 1`/`图 1`), `figure_caption`, and evidence entries for the figure
caption and the result sentence. `table_ref` is supported. Figures/tables are
looked up by the extracted registry; IDs and labels must exist.

Evidence fields:

- `kind`: `text`, `figure`, `table`;
- `page`: PDF page (1-based; may be the caption page);
- `section`: paper section, if known;
- `quote`: **verbatim** text (caption or sentence) for the anchor;
- `ref`: figure/table label, optional for text;
- `visual_id`: extracted ID, optional.

`validate` normalizes Unicode, line breaks and CJK-wrapping spaces before
checking; it still requires the words/numbers to occur in the extracted paper.
It also flags numbers in slide titles/bullets that are not in the paper.

## Figure, table and equation handling

- `prepare` extracts embedded raster images and page-level captions. It labels
  each visual with an ID, page, kind, caption and `visual_kind`
  (`data`/`schematic`/`table`/`unknown`).
- A caption-only figure (e.g. a vector figure) can be associated with a page
  render. If the Harness has a `pdf-render-tool`, render pages and pass the
  directory:

  ```bash
  python3 -B ... prepare ... --page-renders /app/work/paper/page-renders
  ```

  Full-page renders are a fallback; crop/choose a clean source figure when
  possible. The Skill never redraws a scientific figure or invents missing data.
- A figure with `visual_kind=schematic` must not carry a result claim. Use it in
  an approach/background slide or omit it from results.
- If a table is only available as a caption/image, keep the caption, page and
  units; do not type numeric tables from memory. A provided table image/ID can
  be used like a figure.
- If the PDF is scanned/no-text, use the OCR tool; without OCR, return
  `partial`/`needs_ocr` and do not fabricate a narrative.
- If vector equations/figures are images, keep the source image; do not claim
  they are editable text.

## Template and starting-deck rules

- With a distinct target template + source deck (migration), the target template
  is the master/layout/theme base. The source deck supplies page content and
  picture assets; its style is intentionally not carried over. The source-deck
  audit remains in `template_audit.starting_deck`/`starting_deck_audit`.
- With only a starting deck (or `--mode preserve`), the starting deck is the
  edit base; its master, layouts, theme, footer and logos are preserved where
  possible.
- With only a template, generate the paper plan into the template.
- Never regenerate the master/layout/theme. Do not replace template fonts/colours
  with a Skill house style.
- Preserve template placeholders (title/body/picture/subtitle) and their
  inheritance. Source layout names are mapped onto target layouts when the target
  has the same name; otherwise the builder selects a target layout by content
  type and placeholder structure. Title baselines are kept consistent: a picture
  layout whose title sits far from the target's content-title baseline is not
  preferred over a content layout just because it has a picture placeholder.
- If an existing picture-layout slide has no figure, the builder may replace it
  with a content layout from the same template. It records the replacement and
  copies simple footer/header text; picture relationships are not mis-copied.
- Reuse existing starting-deck slides only in `preserve` mode; migration/generate
  modes create pages from target layouts and align count to the plan/limit.
- Slide title/body placeholders must come from the target template, not
  hard-coded colours/fonts. The builder only adds fallback textboxes when a
  layout has no usable placeholder, and records it.
- Page numbers are added at bottom-right on content slides when no slide-number
  placeholder exists (`N / total`, 9 pt gray); title slides are left clean. The
  source evidence footer reserves the right corner. If the target template
  already has a slide-number/text scheme, the audit reports that and the custom
  number is skipped only when a matching shape/placeholder is present.
- Image insertion is aspect-preserving (`contain`, no crop/stretch). Captions
  stay under the image. Source multi-picture slides are composed into a grouped
  source visual; preserving each picture as a separate editable object is a
  known limitation.
- If the template has no usable placeholders, the result is partial and the
  reason is in `qa.json`.
- Never regenerate the master/layout/theme. Do not replace template fonts/colours
  with a Skill house style.
- If an existing picture-layout slide has no figure on that page, the builder may
  replace it with a content layout from the same template. It records the
  replacement and copies simple footer/header text; picture relationships are
  not mis-copied.
- Reuse existing slides when possible; preserve slide count; do not add slides
  beyond the plan/limit.
- Slide title/body placeholders must come from the template, not hard-coded
  colours/fonts. The builder only adds fallback textboxes when a layout has no
  usable placeholder, and records it.
- If the template has no usable placeholders, the result is partial and the
  reason is in `qa.json`.

## Format and batch audit

`format_audit.json` and `result.format_audit` make the format adaptation
checkable instead of asserting it:

- target master/layout family, per-slide layout, placeholder types and title/body
  placeholder presence;
- master `titleStyle`/`bodyStyle`/`otherStyle` default sizes (for example 44/32/18
  pt) and effective title/body sizes (explicit or inherited);
- image checks per picture: source pixels, placed inches, source/placed aspect,
  distortion percent, crop and `aspect_preserved`;
- page numbers (`N / total`) and source evidence footers;
- title/body origin and geometry per layout, content-title baseline consistency;
- theme fonts/colors, used/explicit fonts, missing fonts;
- export consistency: PDF page count vs slide count, PNG count and PDF font
  embedding.

The style policy is explicit: title/body inherit target masters; fallback
textboxes only if a slot is missing (28/20 pt); captions 9 pt; source footer 8
pt gray; page number 9 pt gray; images are contained without distortion.
`format_audit.json` records both what passed and what could not be determined.

## Evidence and provenance

`evidence_map.json` and `result.json` report for every slide:

- page-level source(s), section, figure/table label and verbatim quote;
- whether the quote is on the declared page and in the extracted paper;
- numbers in the title/bullets not found in the paper;
- visual IDs/references that do not exist;
- a `supported`/`partial`/`missing`/`not_applicable` support state.

`page_level_evidence.json` is the compact page-level checklist. It also writes a
`page_gold_standard` view for checking claim/source alignment; it is explicitly a
Skill-derived checklist, **not** the hidden official gold standard.

## Rendering, fonts, version and change log

- `main.pdf` and `renders/*.png` are produced by a real converter. The result
  records the converter, page/image counts, PDF font audit and contact sheet.
- `format_audit.json` records target master/layout inheritance, style ladder,
  title/body placement, page numbers/footers, image aspect and export
  consistency. A failed format check is a warning or unmet item, not hidden.
- If a local renderer is unavailable, do not claim completion. Use the Harness
  office/PDF renderer, save the files, then re-run `finalize`.
- Font warnings (missing families, non-embedded PDF fonts, CJK substitution) are
  reported in `qa`/`status`; the Skill does not silently replace theme fonts.
- `change_log.json` records template/starting-deck reuse, added/replaced slides,
  removed old shapes, added evidence footers, renderer choices and the visual
  inspection record, plus migration target/source and format checks.
- `version_history.json`/`versions/` record immutable edit snapshots;
  `page_diff.json`/`diff.md` record per-page changes; `run_log.json` records the
  prepare/build/render/finalize stages; rollbacks stay append-only.
- `reproducibility.json` records source hashes, commands, output hashes and the
  template-preservation check.
- Migration details are in `template_audit.migration` and
  `result.template_migration`; source content/picture assets remain traceable to
  the source deck slide numbers.

## Honest statuses and failure handling

- `complete`: the deck is editable, the plan validates, the template is preserved
  (or explicitly generated), evidence is supported, notes exist, and a real PDF
  plus one PNG per slide were audited.
- `partial`: a template/figure/render/evidence/QA item is missing or unresolved.
  The exact item appears in `status.unmet`, `qa.unmet` and `uncertainties`.
- `input_error`: no paper source or no usable output could be produced.

Do not turn a missing figure, OCR gap, missing template, missing renderer or
unverified number into a success claim. The result must identify it.

## Dependencies

Required Python packages: `python-pptx`, `pypdf`, `Pillow`; optional
`python-docx` for DOCX papers, `PyMuPDF`/poppler for local PDF rendering. The
Skill uses the platform's PDF/text/render/font tools where available. See
`requirements.txt`; `office-renderer`/`pdf-render-tool` fallbacks are described
in `references/rendering_and_qa.md`.

## Minimal example

`examples/min_example/input/case.json` is a synthetic inline paper with no
figures and no binary template. Run:

```bash
python3 -B scripts/paper2slides.py run \
  --case examples/min_example/input/case.json \
  --work /tmp/p2s-work --out /tmp/p2s-output
```

It creates a default 16:9 template. The example output is labelled as an
example; it is **partial** because no actual template was supplied. The fixed
evaluation cases provide the actual template/starting deck. See
`examples/min_example/expected/example_result_excerpt.json`.

## Deliberate boundaries

The Skill does not perform a new scientific analysis, replot results, invent
methods/limitations, or claim a fixed-case score. It converts the actual paper’s
own claims, evidence, figures and text into a template-constrained presentation
and preserves the provenance needed to check the conversion.
