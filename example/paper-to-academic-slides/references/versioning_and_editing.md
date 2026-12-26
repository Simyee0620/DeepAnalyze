# Versioned editing and per-page diff

The task is generation **and editing**. An edited deck is only reviewable if the
reader can see what changed page by page and can return to a previous iteration.
The Skill therefore treats every build as an immutable version.

## Storage

Under `/app/work/versions/`:

```
v001/
  slide_plan.json
  main.pptx
  build_audit.json
  page_diff.json
  diff.md
v002/
  ...
index.json
latest_diff.json
diff.md
```

`/app/output/versions/` retains the plan/audit/diff JSON; the deck snapshots
remain in `/app/work/versions/` so the delivery keeps exactly one pptx, and
version metadata records the work-relative snapshot path. `/app/output/version_history.json`
is the current history, `/app/output/page_diff.json` and `diff.md` are the latest
per-page diff, and `/app/output/run_log.json` records the run stages. The plan
and deck are both snapshotted so a reviewer can open a prior version's source,
not only read its text.

## Version identity

Each version records:

- `version_id` (`v001`, `v002`, ...);
- `plan_sha256`, `paper_sha256`, `base_sha256`, `template_sha256`,
  `deck_sha256`;
- saved files (plan, deck, build audit, page diff);
- `change_note` from `plan.version_note` (or a rollback/default note);
- `previous_version`, `rollback` and `diff_summary`.

An unchanged plan/paper/template/content is not duplicated; repeated
build/finalize runs are idempotent. A changed plan (or changed source/template)
creates the next version.

## Page-level diff

`page_diff.json` compares the previous and current slide plans page by page:

- `status`: `added`, `removed`, `changed` or `unchanged`;
- `changed_fields`: only the fields that differ;
- `field_diffs`: before/after truncated values;
- bullet `added`/`removed` lists;
- evidence `added`/`removed` entries;
- a summary of before/after page counts and changed fields.

The diff fields cover `type`, `title`, `claim`, `bullets`, `notes`, `evidence`,
`bullet_evidence`, `source_display`, figure/table references, captions and
`layout`. Template/layout changes that do not alter the plan are recorded in
`build_audit.json` and `change_log.json`, not misreported as plan content
changes.

## Editing workflow

```bash
# initial version
python3 -B /skills/weekly-skill/scripts/paper2slides.py build \
  --case /input/case.json --plan /app/work/slide_plan.json \
  --work /app/work --out /app/output

# edit /app/work/slide_plan.json; set "version_note": "Why this changed"
python3 -B /skills/weekly-skill/scripts/paper2slides.py validate \
  --case /input/case.json --work /app/work --plan /app/work/slide_plan.json
python3 -B /skills/weekly-skill/scripts/paper2slides.py build \
  --case /input/case.json --plan /app/work/slide_plan.json \
  --work /app/work --out /app/output

# audit the diff
python3 -B /skills/weekly-skill/scripts/paper2slides.py diff \
  --work /app/work --from v001 --to v002
python3 -B /skills/weekly-skill/scripts/paper2slides.py history --work /app/work

# undo a bad edit, then rebuild
python3 -B /skills/weekly-skill/scripts/paper2slides.py rollback \
  --work /app/work --to v001 --note "restore verified version"
python3 -B ... build ...
```

Rollback restores **the plan** (and backs up the current plan); the next build
creates a new version whose diff shows the reversal and whose rollback record
remains in the history. It never rewrites earlier snapshots.

## Honest limits

- A diff shows page-plan changes, not semantic correctness. Evidence/quote/
  number checks still run during validation; visual inspection still applies to
  the real render.
- Binary PPTX layout edits not represented in the plan are not diffed at shape
  level. The Skill tells agents to edit the plan, not the deck.
- Very large evidence/notes fields are truncated in the human diff; the full
  values remain in versioned plans.
- A rollback is a plan restore, not an undo of an external template change; the
  next build still uses the current working template/base and records it.
