# Plan and evidence rules

The acceptance object is a **page-level claim**, not a slide-shaped paragraph.
The working plan is `/app/work/slide_plan.json`; `slide_plan.draft.json` is a
scaffold that must be verified against the actual paper.

## Minimum plan shape

```json
{
  "language": "zh",
  "audience": "research group",
  "duration_min": 10,
  "version_note": "Why this edit was made (optional).",
  "slides": [
    {
      "slide_id": "S01",
      "type": "title",
      "title": "Paper title",
      "subtitle": "Authors · Venue, Year",
      "notes": "Opening and the question this talk answers."
    },
    {
      "slide_id": "S02",
      "type": "problem",
      "title": "A short page-level claim",
      "bullets": ["One concise sentence.", "One supporting sentence."],
      "evidence": [
        {
          "kind": "text",
          "page": 1,
          "section": "Introduction",
          "quote": "Verbatim sentence from the paper."
        }
      ],
      "bullet_evidence": [0, 0],
      "notes": "Explain the gap, emphasis and transition without reading the bullets.",
      "source_display": "p. 1, Introduction"
    }
  ]
}
```

For a result slide add `figure_id` (e.g. `F001`), `figure_ref` (e.g. `Figure 1`),
`figure_caption`, and evidence for both the figure caption and the result
sentence. A table slide uses `table_ref` / `table` similarly.

## Page-level claim

- The title is what the audience should remember, not the section name.
- Avoid labels (`Results`, `Methods`, `结果`, `方法`) as titles. The validator
  warns on generic section labels.
- Keep a title short enough for the template; the Skill shortens automated
  claims, but the agent should review them.
- Do not put the title sentence verbatim into the first bullet. The builder and
  validator check obvious title/body duplication.
- Number/time constraints are fixed: use the plan count, do not add slides to
  fit a longer narrative, and do not shrink text to unreadable sizes.

## Evidence anchors

Each evidence object has:

- `kind`: `text`, `figure`, or `table`;
- `page`: 1-based PDF page (captions may be on a different page from the text);
- `section`: optional paper section;
- `quote`: a verbatim paper sentence or caption;
- `ref`: figure/table label (for visual evidence);
- `visual_id`: registry ID (optional).

The validator normalizes Unicode/line-wrap/CJK spaces, then checks the quote in
the full extracted text and on the declared page. It also checks numbers in the
slide title/bullets against the extracted paper text. A paraphrase is **not** a
verbatim quote; keep the quote and paraphrase the bullet separately.

`evidence_map.json` and `result.json` retain per-slide:

- source status and quote/page/reference issues;
- unsupported numbers;
- `supported` / `partial` / `missing` / `not_applicable`.

`page_gold_standard` is explicitly a Skill-derived page checklist, not the hidden
official gold standard. It exists so a reviewer can compare claims to anchors.

## Speaker notes

Notes should explain:

- the transition from the previous page;
- what the audience should look at or remember;
- a condition/caveat tied to the paper;
- what page/figure to return to if asked.

Do not simply repeat the bullets. The validator flags an exact bullet in the
notes. Empty notes on content pages are an unmet item.

## No fabrication

- No invented numbers, units, sample sizes, methods, limitations, authors or
  citations.
- No substituting a schematic diagram for measured data. A schematic can support
  an approach/background page; it must not be a result claim.
- No claiming a fixed-case score, baseline or whiteboard result. The platform runs
  the actual comparison.
- If the paper is unreadable/needs OCR or a figure is missing, report the gap
  instead of filling it.

`version_note` is editing metadata, not slide content. It is preserved in
`version_history.json` to explain each iteration; changing it alone does not
count as a page-content change in a page diff.
