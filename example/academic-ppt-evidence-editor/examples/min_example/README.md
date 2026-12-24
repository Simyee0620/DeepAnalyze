# Text-only minimal example

This is a **synthetic interface example**, not one of the hidden fixed cases.
It deliberately contains no `.pdf`, `.pptx` or image files, so the package stays
text-only.

## Input

`input/case.json` provides:

- a one-page synthetic paper as inline text (`paper.text`);
- a title/authors/venue and output contract;
- `constraints`: 6 slides, 8 minutes, Chinese, plant-science group meeting;
- a `template_spec` for a 16:9 deck, but **no actual PPTX template**.

Because there is no actual template, the Skill generates a default 16:9 editable
template. That is a real fallback, but template compliance is honestly marked
**partial**. The evaluation cases supply actual papers/templates/starting decks;
this example shows the interface and failure accounting.

## Run

From the package root:

```bash
D="python3 -B scripts/paper2slides.py"
$D prepare --case examples/min_example/input/case.json \
  --work /tmp/p2s-example-work
# Read the actual paper and author slide_plan.json; do not use the draft as-is.
$D validate --case examples/min_example/input/case.json \
  --work /tmp/p2s-example-work --plan /tmp/p2s-example-work/slide_plan.json
$D build --case examples/min_example/input/case.json \
  --plan /tmp/p2s-example-work/slide_plan.json \
  --work /tmp/p2s-example-work --out /tmp/p2s-example-output
$D finalize --case examples/min_example/input/case.json \
  --work /tmp/p2s-example-work --out /tmp/p2s-example-output
```

The example has no real renderer input; with no local/office renderer the final
result is honestly `partial` (no PDF/PNG). With a runtime office renderer, use
it to save `main.pdf` and one PNG per slide, then finalize with
`--pdf /path/to/main.pdf --renders-dir /path/to/slide_pngs --visual-review passed`.

## Illustrative output

`expected/example_result_excerpt.json` is an excerpt of a local text-only run
with the current engine. It is marked `_is_example` and explicitly warns that
it is not an official case result. This run produced:

- 6 editable slides, 13 verified verbatim evidence quotes, 0 unsupported
  numbers (from the local evidence audit);
- `status: "partial"` because no actual supplied template was resolved, no
  real PDF/PNG was rendered, and no visual review was recorded;
- template mode `template_layouts` with `default_template_used=true`;
- the title slide retained the English synthetic paper title, so the language
  audit raised a title-slide-only warning (content slides are Chinese);
- no figure file (the synthetic paper has no figures; fixed cases may).

The example file is not a formal case result, not a platform score and not a
template-compliance claim. The actual fixed cases replace the text-only input
with the real paper, real template and optional starting deck; once real
renders are supplied and inspected, `complete` is possible.
