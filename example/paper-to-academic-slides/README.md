# paper-to-academic-slides

Version 1.3.0 · <https://github.com/Simyee0620/DeepAnalyze/tree/main/example/paper-to-academic-slides>

A text-only Agent Skill for **template migration, format adaptation and editing**
of academic presentations: source-deck content or a paper reflowed into a target
master/layout/theme, page-level narrative, source figure/table references,
separate speaker notes, real PDF/PNG previews, a template/format audit, a
checkable page-level evidence map and an append-only edit history with per-page
diffs and rollback.

It is a submission for the Agentic Science Playground challenge **学术 PPT 模板与
格式适配** (`ppt-710fbc72`). It contains no prepared answers, no fixed-case papers,
no binary templates and no invented benchmark scores. At runtime the evaluator
supplies the paper, template/starting deck and constraints; the Skill reads those
actual files and runs through the platform's DeepSeek Harness.

A substantive source deck + target template can be migrated without a paper;
that mode is explicitly reported as **partial** for paper-based evidence, while
source-deck content/slide provenance is retained.

## What it solves

A paper is a continuous argument. An academic deck is a sequence of **discrete
claims**, each with a visual/source anchor and a speaker note. This Skill makes
that conversion explicit and reviewable:

```
actual paper + target template + source deck + constraints
→ page-tagged paper extraction, figure/table registry, template audit
→ source content/picture import OR paper-derived plan; target layout mapping
→ editable slide plan with page claims, evidence and notes
→ validation (quote, page, figure/table, numeric and layout checks)
→ editable PPTX using the target master/layout/theme (contain-fitted images)
→ page numbers / style ladder / format audit
→ immutable edit versions + per-page diffs + rollback
→ real PDF + PNG previews
→ final QA, evidence map, result.json and manifest
```

It does **not** replace the supplied template with a Skill house style, redraw
scientific figures, invent data/methods/limitations or claim a fixed-case score.

## Quick start

```bash
# 1. Read the actual inputs and create the working plan
python3 -B /skills/weekly-skill/scripts/paper2slides.py prepare \
  --case /input/case.json --work /app/work --mode auto

# 2. Read /app/work/paper/paper_evidence.md and the actual paper;
#    edit /app/work/slide_plan.json (not the generated PPTX by hand).
python3 -B /skills/weekly-skill/scripts/paper2slides.py validate \
  --case /input/case.json --work /app/work --plan /app/work/slide_plan.json

# 3. Build
python3 -B /skills/weekly-skill/scripts/paper2slides.py build \
  --case /input/case.json --plan /app/work/slide_plan.json \
  --work /app/work --out /app/output

# 3a. Inspect versions, diff an edit, or roll back a bad iteration
python3 -B /skills/weekly-skill/scripts/paper2slides.py history --work /app/work
python3 -B /skills/weekly-skill/scripts/paper2slides.py diff \
  --work /app/work --from v001 --to v002
python3 -B /skills/weekly-skill/scripts/paper2slides.py rollback \
  --work /app/work --to v001 --note "restore verified version"

# 4. Render (local LibreOffice/soffice if present; otherwise use the Harness
#    office renderer to save main.pdf and renders/slide_NNN.png)
python3 -B /skills/weekly-skill/scripts/paper2slides.py render \
  --pptx /app/output/main.pptx --out /app/output

# 5. Inspect the real previews, then finalize with the visual-review record
python3 -B /skills/weekly-skill/scripts/paper2slides.py finalize \
  --case /input/case.json --work /app/work --out /app/output \
  --visual-review passed --visual-review-note "Checked the rendered pages."
```

One-shot:

```bash
python3 -B /skills/weekly-skill/scripts/paper2slides.py run \
  --case /input/case.json --work /app/work --out /app/output
```

`run` is a convenience path; the recommended path still inspects and verifies the
plan and rendered slides. If no local renderer exists, `run`/`finalize` produce an
honest **partial** result rather than a fabricated preview. On a Harness with the
office/PDF renderer, save the converted PDF and slide PNGs and call `finalize`
with `--pdf` and `--renders-dir`.

## Plan and evidence

`/app/work/slide_plan.json` is the main editable artifact. Every content slide
has a claim/title, short bullets, evidence entries and speaker notes. An evidence
entry has a PDF page, paper section, verbatim quote and, where relevant, a
figure/table label. The validator normalizes CJK wrapping/Unicode before checking
that the quote and numbers occur in the **actual extracted paper**.

The final `result.json` preserves the original `output_contract` fields and adds:

- `slides`, `slide_plan` — page-level structure and claims;
- `evidence_map`, `page_level_evidence`, `page_gold_standard` — per-slide page
  anchors, quote verification, numeric checks and support state;
- `speaker_notes` — notes separate from slide bullets;
- `renders`, `renders_and_version` — real previews, renderer, versions and changes;
- `version_history`, `versions`, `page_diff`, `per_page_diff`,
  `rollback_history`, `run_log`, `version_history_and_diff` — immutable edit
  snapshots, per-page before/after diffs and append-only rollbacks;
- `template_audit` — template/starting-deck layout, theme, footer and preservation;
- `format_audit`, `template_migration` — target master/layout inheritance, style
  ladder, image aspect, page numbers/footers, batch placement, export
  consistency and source→target migration metadata;
- `qa`, `status`, `uncertainties`, `limitations` — honest gaps and checks;
- `sources`, `paper`, `files`, `manifest`, `reproducibility` — provenance.

`page_gold_standard` is explicitly a **Skill-derived** page checklist, not the
hidden official gold standard.

## Template and starting-deck handling

When a **distinct target template and source deck** are supplied, the default
`--mode auto` is a **migration**:

- the target template is the master/layout/theme base; its style fingerprint is
  preserved and checked;
- source-deck titles, bullets, notes, footer citations, pictures (or a composed
  group for multiple pictures), tables and chart data are imported;
- same-named source layouts are mapped to target layouts; otherwise target
  layouts are chosen by slide type/placeholder structure;
- source pictures are matched to paper figures by SHA-256 where possible for
  page/caption evidence, while the actual source image remains the visual;
- target master/layout/theme replaces the source-deck style; the source style is
  deliberately not carried over;
- page numbers (`N / total`) are added to content slides when no matching
  slide-number shape exists; the evidence footer reserves that corner;
- image insertion is contain-fitted (aspect preserved, no crop/stretch); title
  baselines and page-number/footer rules are audited.

Modes: `auto` (migrate if target+source are distinct, else paper plan),
`migrate`, `generate` (paper plan into target), `preserve` (starting deck as
design/edit base). In `preserve`, existing slides are reused; in migration/
generate, target layouts are used and target sample slides are removed.

The Skill still supports paper-first generation into the target template and
starting-deck reuse in `preserve` mode.

If the template is missing, a default 16:9 editable template is generated and the
result is **partial** with that reason. The fixed evaluation cases provide the
actual template/starting deck.

## Figures and tables

`prepare` extracts embedded raster figures/tables plus page-level captions, and
records a registry (`id`, label, page, caption, image, `visual_kind`, source
method). It distinguishes data figures from schematics where the caption allows;
schematic figures are not used as result evidence. Page-render fallback and
external figure images are supported (`--page-renders`, `--figure-files`) for
vector figures and platform PDF rendering.

The Skill does not redraw figures. The source image is preserved in the slide and
in `source/figures/` of the output for used slides.

## Rendering and QA

`render` tries local LibreOffice/soffice, then rasterizes the PDF with
PyMuPDF/poppler/mutool. It records tools, page/image counts, PDF font embedding,
slide PNGs and a contact sheet. `finalize` checks:

- plan errors, quote/page verification, unsupported numeric claims, figure/table
  references and per-slide evidence coverage;
- notes presence, title/summary duplication and layout-specific empty
  placeholders;
- template preservation, footer text retention and output fonts;
- approximate text-fit/off-page risks, which do not replace visual inspection;
- real PDF page count vs slide count and rendered PNG coverage;
- the explicit visual-review record.
- version-history, page-diff and run-log presence.
- `format_audit.json`: target master/layout family and placeholder inheritance,
  master/default title/body sizes, image aspect/crop, page numbers/footers,
  title/body consistency, theme/used/missing fonts and export consistency.

The public status is `success`, `partial`, `failed` or `blocked`; the detailed
legacy status (`complete`, `partial`, `empty`, `input_error`) is preserved under
`status_detail`. Missing template, OCR/vector-figure gaps, missing
renderer/renders, unsupported numbers or unresolved evidence are reported, not
hidden.

## Editing, versions and rollback

Every `build` is an immutable version. A version snapshots the normalized plan,
the editable PPTX, the build audit, a page-level diff and `index.json` under
`/app/work/versions/`. The public `/app/output/versions/` retains the review JSON
and diff records; deck snapshots remain in work so the output keeps exactly one
pptx. A reviewer can open a previous deck source from the recorded work path,
not just read a description. A new version is created only when the plan,
paper, base, template or content identity changes; repeated build/finalize
runs are idempotent.

To edit, modify `/app/work/slide_plan.json`, set `version_note` (what and why),
run `validate`, then `build`. The build writes `page_diff.json` and `diff.md`
with page added/removed/changed status, changed fields, bullet/evidence
additions and removals. `diff --from v001 --to v002` compares any two versions.
A bad edit can be undone with `rollback --to vNNN`; the next build records the
rollback and its diff, keeping history append-only.

See `references/versioning_and_editing.md`.

## Canonical final output

`finalize` performs a deterministic publication pass after the normal QA:

- **one deck only**: `main.pptx` is renamed to `presentation.pptx`; any version
  snapshot `.pptx` under `/app/output` is removed from the delivery (the deck
  snapshots remain under `/app/work/versions` and version metadata points there);
- `presentation.pdf` plus root `slide-1.png`… are canonical when a real renderer
  supplied previews;
- `result.json` is the lean, result-first document; `result_full.json` keeps the
  complete audit, duplicated legacy fields and per-slide detail;
- contract fields are filled with concrete values (`presentation.pptx`, evidence
  paths, status enum mapped to the case declaration);
- canonical evidence files are written: `verification.json`,
  `template_integrity.json`, `template_catalog.json`,
  `page_evidence_mapping.json`, `consistency.json`, `deviations.json/.md`,
  `export_audit.json`, `bounds_report.json`, `coverage.json`,
  `render_record.json` and `run_manifest.json`;
- `status` follows the public `success | partial | failed | blocked` vocabulary
  and `status_label` keeps `complete | partial | failed | blocked`; the old
  detailed object remains under `status_detail`.

The root `run.py` entry is equivalent to `scripts/paper2slides.py run` and works
from any current directory. A `--case` invocation, or the public-style
`--input DIR` form, is accepted.

## Repository layout

```
SKILL.md                          Agent-facing contract and workflow
README.md                         This overview
SUBMISSION.md                     Challenge rationale and local evidence
requirements.txt                  Runtime Python dependencies
run.py                            Root one-shot entry (works from any cwd)
scripts/paper2slides.py           prepare / validate / build / history / diff / rollback / render / finalize / run
scripts/canonicalize.py           Canonical output names, public result/status/contract, evidence files and one-pptx hygiene
references/
  plan_and_evidence.md            Plan schema, evidence rules and no-fabrication policy
  template_and_layouts.md         Template/starting-deck handling and layout rules
  rendering_and_qa.md             Renderer fallback, QA, status and contract binding
  paper_extraction.md             PDF text, figures, tables, OCR and vector fallbacks
  versioning_and_editing.md       Immutable versions, page-level diff and rollback
  template_migration_and_format.md  Source-deck→target-template migration and format audit
examples/min_example/
  input/case.json                 Synthetic text-only example (not a fixed case)
  expected/example_result_excerpt.json  Illustrative output excerpt (labelled example)
  README.md                       Explanation and limitations of the example
GITHUB_URL.txt                    Public GitHub directory for this Skill
```

No binary `.pptx`, `.pdf`, `.png` file is part of this package. Runtime output
contains those files under `/app/output`.

## Dependencies

```bash
python3 -m pip install -r requirements.txt
```

Required: `python-pptx`, `pypdf`, `Pillow`. Optional: `python-docx` for DOCX
papers, `PyMuPDF` and/or poppler tools for local PDF rendering. The runtime
may provide the platform's PDF/text/OCR/office render/font tools; the Skill detects
local renderers and records missing ones instead of inventing previews.

## Minimal example

```bash
python3 -B scripts/paper2slides.py run \
  --case examples/min_example/input/case.json \
  --work /tmp/p2s-work --out /tmp/p2s-output
```

The example is synthetic and text-only: it has no PDF, no PPTX template and no
figure file. It generates its own 16:9 template and renders six pages; because it
has no actual organizer template, its honest status is **partial**. It is an
interface example, not a formal case result. The fixed cases provide actual
papers/templates.

## Local development tests

Local tests are not official fixed-case or whiteboard scores:

- Synthetic two-page PDF with one embedded plot, a 16:9 template and a six-slide
  starting deck (`--mode preserve`): 6/6 pages rendered, 14/14 quotes verbatim/on-page, 0 unsupported
  numbers, 5 slides reused + 1 picture-layout slide replaced by a content layout,
  template master/layout/theme preserved, footer text retained.
- Version/editing regression on the same case: v001 initial, v002 three edited
  titles (page diff: 3 changed, 3 unchanged), rollback to v001 → v003, re-apply
  v002 → v004. Final result `success` (`status_detail` complete), 6/6 renders,
  4 immutable versions, 2
  rollbacks, `page_diff.json`/`diff.md`/`run_log.json` present.
- Source-deck→target-template migration test: 6-slide source deck content and its
  picture migrated into a separate 16:9 target template; target master/layout
  inherited; title top positions consistent across all content pages; source
  bullets/notes retained; image aspect distortion 0.0%; page numbers `2/6`–`6/6`;
  format checks all true; 6/6 pages rendered; status `success`.
- Text-only minimal example (default template, no figure): 6/6 pages rendered,
  13/13 quotes verified, 0 unsupported numbers; status partial only because no
  actual template was supplied by the text-only example.
- The output QA/contract/evidence artifacts were validated for the local runs:
  all four original output-contract fields present, real PDF/PNG previews, source
  figure copied, page-level evidence map and speaker notes present.

This challenge download contains no public dataset (`datasets: []`); the fixed
organizer cases are supplied only to the platform's evaluation run. Local tests
are synthetic. No base-Agent/whiteboard comparison score is fabricated; the
platform runs that comparison. The Skill is public at the fork directory in
`GITHUB_URL.txt` (`Simyee0620/DeepAnalyze/example/paper-to-academic-slides`).
