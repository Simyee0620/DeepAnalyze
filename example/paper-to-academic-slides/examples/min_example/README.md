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
python3 -B scripts/paper2slides.py run \
  --case examples/min_example/input/case.json \
  --work /tmp/p2s-example-work \
  --out /tmp/p2s-example-output
```

If the local environment has no office renderer, use the Harness office renderer:

```bash
python3 -B scripts/paper2slides.py finalize \
  --case examples/min_example/input/case.json \
  --work /tmp/p2s-example-work \
  --out /tmp/p2s-example-output \
  --pdf /path/to/rendered/presentation.pdf \
  --renders-dir /path/to/rendered/slide_pngs \
  --visual-review passed
```

## Illustrative output

`expected/example_result_excerpt.json` is an excerpt of a local run. It includes
the `example_only` marker and an explicit warning. The local run produced:

- 6 slides in one `presentation.pptx` (the excerpt above was produced without a
  local renderer, so the honest status is **partial**);
- 13 verified evidence quotes, 0 unsupported numbers;
- status **partial** because the example has no actual supplied template;
- template mode `template_layouts` with `default_template_used=true`;
- no figure file (the paper has no figures; the fixed cases may).

The expected file is not a formal case result, not a platform score and not a
template-compliance claim. The actual fixed cases replace the text-only input
with the real paper, real template and optional starting deck.
