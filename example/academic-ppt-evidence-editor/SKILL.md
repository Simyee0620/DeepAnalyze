---
name: academic-ppt-evidence-editor
description: Generate, adapt, and locally edit academic PowerPoint decks from real papers/materials and real templates or starting decks, with page-level claims, verbatim source evidence, speaker notes, native figures/tables, real PDF/PNG previews, immutable versions/diffs/rollback, a compact result.json, and honest failure statuses. Use for 学术 PPT 生成与编辑、论文转 PPT、模板迁移、定点修改、图表插入和多轮版本管理。
---

# Academic PPT: generate, adapt and edit with evidence

This Skill turns the **actual supplied paper/material** into an editable academic
deck using the **actual supplied template/starting deck**. It is not a paper
summarizer or a slide-image generator. Every page must have a claim, a bounded
amount of visual text, page-level source evidence, and usable speaker notes.
The mechanical pipeline is deterministic; the **agent authors the slide plan**.

## 0. Non-negotiable protocol

1. **Read the contract first.** Read `/input/case.json` and `/input/task.md`.
   Copy `case_id` and every `output_contract` field. Do not infer the paper from
   its filename or a domain label. List `/input` recursively and identify the
   actual paper/material, template, starting deck and figure files; task.md
   may name them while case.json contains no path fields.
2. **Write early.** Run `prepare` before deep editing. It writes extracted paper
   pages, the template/start-deck audit, and a **draft** plan. A failure leaves
   an explicit error to fix. The final `result.json` is written by `finalize`;
   if the budget is nearly exhausted, run `finalize` immediately so the partial
   or failed state is recorded rather than leaving no result.
3. **Breadth first, then depth.** Get `prepare → plan → build → render →
   finalize` working, then improve claims, evidence, notes and figures.
4. **Author the plan.** `slide_plan.draft.json` / `slide_plan.paper.json` are
   scaffolds. The delivered plan is `/app/work/slide_plan.json`. A mechanical
   draft copied unmodified is not a finished submission.
5. **Never fabricate.** No invented results, numbers, quotes, figures, tables,
   placeholders, exports, fonts, OCR, or official scores.
6. **Budget.** 64 model requests / 900 s. Stop expanding at roughly 48 requests
   or 700 s and finish with the best honest result.
7. **Check the JSON on disk.** `python3 -c "import json; json.load(open('/app/output/result.json'))"`.

Status is four-level: `complete`, `partial`, `failed`, `input_error`.
`complete` requires: openable editable deck, exact requested slide count,
required real render (PDF + one PNG per slide), contract fields, no blocking
failures, and a recorded visual review. Advisory warnings do not silently turn
a real deck into a failure; genuine missing artifacts or uncompensated failures
do.

## 1. What to read

- `/input/case.json` — case_id, material paths, constraints, output contract.
- `/input/task.md` — generation vs edit/adapt, audience, language, duration,
  exact/max slide count, template and start-deck role, required changes.
- Actual paper files: PDF/DOCX/TXT (and figures/tables/supplements).
- Actual PPTX files: target template, starting deck, existing notes, images,
  tables, charts, footers and layouts.
- `environment/resources.yaml` / declared tools for renderers and PDF tools.

If the paper text, template or required asset is missing, record the exact path
and continue honestly (partial/failed as appropriate); do not substitute
invented content.

## 2. Commands

```bash
D="python3 -B /skills/weekly-skill/scripts/paper2slides.py"

# 1) Extract inputs, audit template/start deck, write a scaffold plan
$D prepare --case /input/case.json --task /input/task.md --work /app/work
# After `ls -R /input` and reading task.md, pass any actual paths you found:
#   --paper /input/materials/paper.pdf  --template /input/template.pptx
#   --starting-deck /input/starting_deck.pptx
#   --figure-files /input/materials/figures/*.png
#   --materials /input/materials
# The engine also resolves paths quoted in task.md and scans materials/, but
# explicit paths are the least ambiguous when several files exist.

# 2) Author /app/work/slide_plan.json (do not deliver the draft unedited)
$D validate --case /input/case.json --work /app/work --plan /app/work/slide_plan.json

# 3) Build the editable deck (also creates an immutable version + diff)
$D build --case /input/case.json --plan /app/work/slide_plan.json \
  --work /app/work --out /app/output

# 4) Render: local soffice/pdftoppm if available; otherwise use the runtime
#    office-renderer to save /app/output/main.pdf and pdf-render-tool to save
#    /app/output/renders/slide_001.png ... (one PNG per deck page).
#    Do NOT fabricate previews.

# 5) Final QA/result with the real previews and recorded visual inspection
$D finalize --case /input/case.json --work /app/work --out /app/output \
  --pdf /app/output/main.pdf --renders-dir /app/output/renders \
  --visual-review passed --visual-review-note "Inspected each rendered page."

# Editing after a first build: change plan + version_note, rebuild.
$D history --work /app/work
$D diff --work /app/work --from v001 --to v002
$D rollback --work /app/work --to v001
```

`run` exists for a smoke/development pass only. It builds and finalizes from
the **draft**; do not use it as the final delivery path. A normal delivery has
about 8–12 tool calls: read contract, prepare, inspect material, author outline,
validate, build, render, inspect pages, finalize.

Pass `--mode generate|migrate|edit|auto` and the overrides
`--template`, `--starting-deck`, `--paper` when the case needs an explicit
route. Default `auto`:

- target template + substantive starting deck + different design → **adapt**:
  target template supplies master/layout/theme; starting-deck content migrates
  into it;
- same design and an edit instruction → **edit**: starting deck is the content
  and design base; untouched pages are preserved;
- no substantive starting deck → **generate** from the paper into the target
  template;
- paper/no startup ambiguity is recorded in `template_audit.json`.

The target template is authoritative for master/layout/theme whenever it is
distinct and the route is generate/adapt. A substantive starting deck is
content, not wallpaper: do not discard it. A template containing only sample
"Old title"/"Click to add" slides is not a substantive source deck.

## 3. Authoring `slide_plan.json`

The authoritative schema is `references/plan_and_evidence.md` (plus
`references/paper_extraction.md`). Minimum:

```json
{
  "schema_version": "paper2slides-plan/v1",
  "case_id": "...",
  "language": "zh",
  "audience": "答辩委员会",
  "duration_min": 12,
  "requested_slide_count": 8,
  "slides": [
    {"slide_id": "S01", "type": "title", "title": "...", "notes": "..."},
    {"slide_id": "S02", "type": "problem", "title": "Short claim",
     "bullets": ["..."], "notes": "40-600 chars",
     "evidence": [{"page": 2, "section": "Introduction",
                   "quote": "verbatim sentence from the paper"}]}
  ]
}
```

Quality rules that the validator enforces or flags:

- **One claim per page.** Prefer a short, checkable claim as the title, not
  "Methods"/"Results"/"Discussion" labels. Keep titles ≤ 60 characters where
  possible (≤ 80 for English).
- **3–5 bullets max**, usually 2–4 short items; no copied paragraph walls.
  Keep body text under roughly 420 characters/page and body font ≥ 14 pt.
- **Page evidence:** every content page has ≥ 1 evidence entry; prefer 2–4
  verbatim quotes with page/section/ref. The validator checks that the quote
  occurs in the extracted paper; a number on the slide must be supported by
  the paper/evidence, never rounded or invented. Use `page` when available;
  for text/table/figure locators also accept `source: {locator: "§3"/"Table 1"}`
  (or `section`/`ref`). Figure/table/page locator numbers are citations, not
  numeric claims.
- **Speaker notes:** 40–600 characters per content page, page-specific and in
  three parts: connect from previous, emphasize evidence/claim, anticipate a
  question or caveat. Do not repeat bullets or use generic role instructions.
- **Language:** use the case's requested presentation language. If the paper
  is in another language, translate titles/bullets/notes; **keep evidence
  quotes verbatim in the paper language** and add the translation where useful.
- **Fixed constraints:** exact slide count must be exact; max count is a hard
  cap; follow audience/time/language and any explicit edit instruction.
- **Narrative:** select the question/gap, approach, 1–3 result claims,
  limitations and take-home from the paper. Do not blindly copy section order.
  For review/theory papers choose a claim sequence appropriate to their
  evidence; for small papers do not pad with empty pages.
- **Figures/tables:** use actual paper images or an actual source page crop.
  Never use a placeholder or a fabricated chart. `table_ref` needs either an
  image/page render or real editable `table`/`table_data`. Selected visuals
  without an asset are a validation error.
- **Native charts:** when the source provides real data, use
  `"chart": {"kind":"column","categories":[...],"series":[{"name":"F1","values":[...]}],
  "source_note":"Table 1"}`. Categories, series names and values must match the
  source table/paper; the builder creates an editable chart with data labels.
  Do not invent a curve or infer values from a bitmap; if data are unavailable,
  use the real source image/page crop or omit the chart and record the limit.
- **Do not add unsupported numbers.** A number must come from the paper,
  task, or case; the evidence checker reports unsupported/approximate numbers.

Do not use the draft slide claims verbatim if they are fragments. Read the
actual paper, especially abstract/results/limitations, and write the outline.

## 4. Extraction, templates and versioning

`prepare` extracts page text (preferring reading order, including two-column
PDFs), title/authors, sections, captions, embedded figures, and metadata; it
also audits master/layout/theme/placeholders of the real template and starting
deck. It will report limits rather than invent a title or a section.

- For real papers with vector figures/tables, ask the runtime `pdf-render-tool`
  to render the needed pages; pass `--page-renders DIR` to prepare so page
  renders are available as fallback visual evidence. Crop/choose a clean
  figure/tables image when possible. Never present a schematic as measured data.
- Template roles are recorded in `/app/work/template_audit.json` and in
  `result.json` (base, template, starting deck, profile, decisions). Preserve
  the target master/layout/theme; preserve source-deck content in edit/adapt.
- `build` creates an immutable version under `/app/work/versions/vNNN/` and
  publishes history, page diff, and an edit snapshot under `/app/output/`.
  For a same-design edit, untouched slides are kept as the original slide
  XML/content; only modified pages are rebuilt. Use `version_note` to say what
  changed and why; use `rollback` to return to an earlier plan.
- Each build records template/theme, slides reused/added/deleted, removed
  shapes, placeholder conflicts, figure/table placement and warnings in
  `build_audit.json`, `format_audit.json`, `change_log.json`, `run_log.json`.

## 5. Render and delivery

- Run `build` to create `/app/output/main.pptx`.
- If `soffice`/LibreOffice and `pdftoppm` are available, `render` creates
  `main.pdf` and `renders/slide_001.png...`. The Skill probes and records the
  actual tool.
- If they are not available, use the runtime's **office-renderer** tool on the
  saved `main.pptx` to produce the true PDF, and the **pdf-render-tool** to
  produce one PNG per page. Save them as `/app/output/main.pdf` and
  `/app/output/renders/slide_001.png` etc. Then call `finalize --pdf
  /app/output/main.pdf --renders-dir /app/output/renders`.
- Do not finalize as complete without the real PDF and one PNG per slide. Do
  not claim a render that was not produced.
- Inspect the rendered pages/contact sheet for clipped titles, overlaps,
  missing figures/tables, broken CJK, overflow, footer/page-number collisions
  and wrong language. Record the actual inspection in `--visual-review`.
- `finalize` writes:
  - `result.json` — compact result-first view (case_id, status string, all
    contract fields, slides, page evidence, template/version/render/QA summary,
    uncertainty/limitations);
  - `result_full.json` — complete audit detail;
  - `gain_report.json` — honest within-run plan comparison (not the platform
    base-Agent score);
  - `main.pdf`, `main.pptx`, `renders/`, `speaker_notes.md`,
    `evidence_map.json`, `page_level_evidence.json`, `page_gold_standard.json`,
    `page_diff.json`, `diff.md`, `history/versions`, `run_log.json`,
    `format_audit.json`, `template_audit.json`, `manifest.json`.
- **Contract-named artifacts are mirrored.** If `output_contract` names concrete
  paths (e.g. `/app/output/deck.pptx`, `/app/output/render/deck.pdf`,
  `/app/output/render/slide-1.png`, `/app/output/evidence.json`,
  `/app/work/diff.json`, `/app/work/edit_report.json`), finalize copies the real
  deck/PDF/PNGs/evidence/diff/version report there and returns an `artifacts`
  map. Do not leave only `main.pptx`/`main.pdf` when the contract asks for other
  names.
- `status` is a string: complete/partial/failed/input_error. `status_detail`
  carries reasons and unmet items. A warning does not silently become complete.

## 6. Honest failure handling

| Situation | Action |
|---|---|
| Paper missing/unreadable | State the path; do not invent content; partial/failed. |
| PDF has no text | Use runtime OCR; otherwise partial/needs_ocr. |
| No template | Use an editable default template and mark template compliance partial. |
| Template has no usable placeholders | Fallback textboxes with recorded warnings; do not claim template fidelity. |
| Figure/table not extractable | Use a real page render/crop, or record missing; never placeholder/fake data. |
| Image is bitmap-only | Preserve the original; do not “recover” numbers by eye. |
| Font missing | Use a fallback; record substitution; never fake font availability. |
| Renderer unavailable | Keep honest partial; do not fabricate PDF/PNG. |
| Exact count conflict | Fix the plan; do not silently submit the wrong count. |
| Source deck corrupt/not substantive | Report it; do not pretend it was edited. |
| Failed edit iteration | Use `rollback` and rebuild; history is append-only. |

## 7. Files and limits

- Entry: `SKILL.md`; `scripts/paper2slides.py` is the runnable engine.
- Helpers/reference: `references/plan_and_evidence.md`,
  `paper_extraction.md`, `template_and_layouts.md`,
  `template_migration_and_format.md`, `rendering_and_qa.md`,
  `versioning_and_editing.md`.
- Example: `examples/min_example/` is **synthetic**, not an organizer case.
- Text-only package: no binaries, no credentials, no API keys.
- Do not claim organizer-case results, official scores, whiteboards, OCR, or
  image-model calls that did not happen.

Known scope: this Skill does not perform new statistics, literature review,
scientific writing polish, or PPT software development; it does not reconstruct
SmartArt/OLE/audio or silently redraw data plots. Its gain report is a local
plan comparison, not the platform's base-Agent comparison.
