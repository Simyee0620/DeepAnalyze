# Authoring the slide plan: claims, evidence, notes and visuals

`/app/work/slide_plan.draft.json` and `slide_plan.paper.json` are scaffolds.
`/app/work/slide_plan.json` is the delivery plan. Read the actual paper and
author/revise it; do not deliver a raw scaffold.

## Minimum shape

```json
{
  "schema_version": "paper2slides-plan/v1",
  "case_id": "...",
  "language": "zh",
  "audience": "study group",
  "duration_min": 10,
  "requested_slide_count": 8,
  "version_note": "what changed and why (for edits)",
  "slides": [
    {"slide_id": "S01", "type": "title", "title": "...", "notes": "..."},
    {"slide_id": "S02", "type": "problem", "title": "Short claim",
     "bullets": ["short evidence point"],
     "notes": "page-specific 40-600 char script",
     "evidence": [{"page": 2, "section": "Introduction",
                   "quote": "verbatim sentence from the paper"}]}
  ]
}
```

Supported roles: `title`, `problem`/`background`, `question`, `approach`/
`method`, `results`/`result`, `ablation`, `discussion`, `limitations`,
`conclusion`, `section`.

## Quality discipline

- **Claim titles.** One checkable claim per content page, not "Methods",
  "Results", "Discussion", "研究问题" etc. Prefer ≤60 chars (English ≤80).
  Preserve the comparator/condition/unit that makes the claim testable; do not
  turn a result into a generic topic.
- **Bullets.** Usually 2–4, at most 5; each should be a short evidence-bearing
  point, not a copied 150-char paragraph. Keep total body text roughly ≤420
  chars/page. If it does not fit at body ≥14pt, delete a secondary bullet,
  split the page, or use the permitted allowed layout; do not shrink to
  unreadable text.
- **Speaker notes.** 40–600 chars on every content page; page-specific:
  connect from the previous page, state what the evidence shows and how
  strongly, then anticipate one question/caveat/transition. Do not use generic
  role instructions ("first explain the background...") or merely repeat the
  bullets. The draft may be rewritten by the agent.
- **Evidence.** Every content page has ≥1 evidence entry; prefer 2–4. Every
  quote must be verbatim from the actual paper (or a clearly identified
  source/material). Include page and section/figure/table locator. Do not
  normalize a rounded number into the quote.
  For text/table/figure-only material, `source: {locator: "§3.2"/"Table 1"}`
  and/or `section`/`ref` is accepted when a page number is unavailable.
- **Numbers/units/symbols.** Every number on a slide must be traceable to the
  corpus (paper + task + case). Keep original precision, unit, ±, %, p value,
  sample size, figure/table number. If a number cannot be verified, remove it
  or mark uncertainty; do not round by impression.
- **Language.** Titles, bullets and notes follow the case language. If the
  source paper is in another language, translate them while keeping evidence
  quotes verbatim in the paper language and adding the translation if useful.
  A screenful of source-language prose is not a translation.
- **Constraints.** Exact slide count is an error if mismatched; max_slides is a
  hard cap; respect audience, duration, required sections and explicit edits.
  Do not add unsupported pages or extra languages.

## Visuals and data

- Use the real source figure/table/page render. `figure_id` must exist and have
  an image/page render; `table_ref` must have an image/page render or actual
  editable `table`/`table_data`. Missing-asset selections are errors.
- For a table, provide actual rows/cells in `table`/`table_data` derived from
  the source; preserve caption, number, unit and source locator. Do not invent
  a table to look complete.
- For real numeric chart data, use:
  `"chart": {"kind":"column","categories":[...],"series":[{"name":"F1","values":[...]}],"source_note":"Table 1"}`.
  Values must match the source; the builder inserts an editable chart (with
  data labels and source footer). Never infer a curve from a bitmap.
- If a chart is reproduced from real data, keep the source table/caption and
  record the values; do not draw a fake curve from a bitmap. If only a bitmap
  exists, use the image and note the limitation.
- Avoid placeholders. A slide should not depend on an empty picture/table hole.
- Place a figure so it does not collide with body text; the builder measures
  the template region and records geometry/aspect checks. Inspect the render.

## Validation

`validate` returns normalized plan, errors, warnings and checks. Interpret:

- `no_evidence`, `notes_missing`, `language_mismatch`,
  `figure_asset_missing`, `table_asset_missing`,
  `exact_slide_count_mismatch` — correct before delivery;
- `notes_generic`, quote/number warnings, text-fit/shape warnings — review and
  fix or record in uncertainty;
- `valid`/`passed` means no error, not that the science is correct. The agent
  still has to read the actual pages and inspect the rendered deck.

A complete result also requires a real PDF and one PNG per page plus a recorded
visual inspection. Warnings are not a license to skip those.
