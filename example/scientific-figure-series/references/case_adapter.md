# Case adapter: unknown inputs to a scene plan

The case schema may use different key names in different organizer tests. Do
not hardcode one guess. Read the full case, then map semantically and record
the assumptions.

## 1. Inventory the input

```bash
python3 -B /skills/weekly-skill/scripts/intake_case.py \
  --case /input/case.json --task /input/task.md --work /app/work
```

Read `intake_report.md`, `intake_report.json`, `style_hints.json`, `case.json`
and `task.md`. Also view every image with the available viewer and inspect its
text/structure. `intake_report` lists:

- key tree and top-level keys;
- figures/targets/requests lists and their IDs/keys;
- assets/materials/object lists;
- style blocks, palette/style reference;
- discovered file paths and image summaries (dimensions, colors, SVG text);
- the raw output contract.

It does not decide the final mapping; that is the agent's job.

## 2. Write a mapping

Create `/app/work/case_mapping.json`:

```json
{
  "case_id": "…",
  "inputs": {
    "figures": {
      "fig-01": {"source": "…", "operation": "initial|added|replaced", "title": "…"}
    },
    "assets": {"spent_cell": {"files": ["…"], "required_count": 2}},
    "style": {"source": "case|reference|existing|default", "details": "…"},
    "output_contract": {"field": "description"}
  },
  "assumptions": [],
  "unresolved": []
}
```

Map:

- each required figure/output to `figures[].id` and output paths;
- each existing/input figure to `figures[].source_figure` (and, for a
  replacement, `replaces`); the label audit uses this path;
- each logical object to an `asset_id` and required count;
- each exact label/name/panel/edge to the plan;
- style fields to the style config;
- output contract fields to result.json.

If the input only has prose descriptions (no explicit node list), transcribe
the required nodes/labels/arrows before generating. Use source images/reference
figures to check counts and orientation; do not infer labels that are not
present.

## 3. Operations and orientation

- A figure present only in the input as an existing figure and required to stay
  should be reproduced in the unified style with its content inventory.
- An added figure has `mode: "added"`, uses existing style/assets and adds only
  genuinely new objects.
- A replacement has `mode: "replaced"`, records the replaced figure and reuses
  existing assets; it must not introduce a new visual system.
- Preserve orientation (left→right, top→bottom, grid) explicitly in
  `figure.orientation`/`panel.orientation`. Do not flip a flow because the
  auto-layout would fit better.
- Preserve panel count/order. Use `panels` when the input has an A/B/C or
  subfigure structure; otherwise one implicit panel is fine.

## 4. Output contract

Read the contract from the case/task verbatim and record it. It may be:

- a mapping field → requirement/description;
- a list of required field names or files;
- a contract object with `required_fields`/`required_outputs`.

`build_result.py` starts with a broad result shape and fills known aliases, but
it cannot know every case's semantics. After running it, inspect the
`result_contract_unresolved` list and the raw contract. Add every missing real
value/path, not a placeholder. Re-run validation with `--require-result`.

The result should at minimum include `case_id`, figure outputs (SVG and PNG),
`style_config`, `asset_map`/`asset_mapping`, the plan, validation and any
contract-specific fields. Relative paths are relative to `/app/output`.

## 5. Unknown/contradictory inputs

- If two keys describe the same content, prefer the more specific figure-level
  data and note the choice.
- If a required asset is missing, do not substitute an unrelated one; generate
  a canonical asset or use a documented vector fallback.
- If style specs conflict, explicit per-case style overrides reference/default
  versus a generic house style.
- If labels are only visible in a raster reference, use the available
  vision/OCR capabilities; never invent missing labels. Record uncertainty.
- If a required label cannot be determined, stop and report it in the result
  limitations rather than writing a wrong label.

## 6. Minimal content mapping

Plan nodes:

```json
{"id": "n2", "label": "Disassembly", "subtitle": "mechanical separation",
 "asset_id": "disassembly", "object_id": "disassembly", "count": 1}
```

Plan edges:

```json
{"from": "n1", "to": "n2", "label": "discharge", "kind": "arrow"}
```

Content check:

```json
"content_check": {
  "required_node_count": 5,
  "required_edge_count": 4,
  "required_panels": 1,
  "required_orientation": "LR",
  "required_labels": ["Spent LIBs", "Disassembly", "Leaching",
                      "Precipitation", "Cathode precursor"],
  "required_object_counts": {"spent_cell": 1, "disassembly": 1}
}
```

The example in `examples/min_example` is a complete synthetic mapping; adapt
its shape, not its scientific content.

## 7. Source labels and audit

For content preservation, run the label audit after building:

```bash
python3 -B /skills/weekly-skill/scripts/audit_content.py \
  --case /input/case.json --plan /app/work/series_plan.json \
  --out /app/output --work /app/work
```

It can read:

- SVG source `<text>` labels;
- optional `pytesseract` OCR for raster sources;
- `<source>.labels.json` / `.labels.txt` sidecars;
- `--labels-file mapping.json`, where the agent can place labels transcribed by
  a runtime vision/OCR tool. The mapping may be keyed by figure ID, source path,
  or contain a `figures` object.

Missing labels from a reliable SVG/sidecar/case source must be fixed. OCR misses
are warnings. If the audit is `unavailable`, the plan's `content_check` still
applies, but don't claim source-label coverage.
