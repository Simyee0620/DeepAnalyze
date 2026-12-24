# Versioned editing, source preservation and rollback

A deck is not reviewable if a reader cannot see what changed and cannot return
to an earlier iteration. `build` creates an immutable snapshot; the plan is the
editable source of truth.

## Versions

- `/app/work/versions/vNNN/` contains `slide_plan.json`, `main.pptx`,
  `build_audit.json`, `page_diff.json` and `diff.md`.
- `/app/work/versions/index.json` holds hashes, change notes, parent/previous
  version and rollback records.
- `/app/output/versions/` publishes the history; `version_history.json`,
  `page_diff.json`, `diff.md`, `run_log.json` and `change_log.json` are final
  deliverables.
- Identical plan/paper/base/template content does not create a noisy duplicate
  snapshot; a changed plan or inputs does.
- `version_note` in the plan says what changed and why. Use `history`, `diff
  --from vNNN --to vMMM` and `rollback --to vNNN`. A rollback restores the
  working plan (backup first) and the next build appends a new version; history
  is never rewritten.

## Page-level diff

`page_diff.json` reports added/removed/changed/unchanged pages and the changed
fields (title, claim, bullets, notes, evidence, bullet evidence, source display,
figure, table, layout). `diff.md` is the human view. Page-level evidence and
source locators remain attached to changed pages.

## Source-preserving edit

For a same-design edit, unchanged slides keep the original slide XML/content:
the builder compares the delivery plan with `/app/work/slide_plan.from_deck.json`
and skips clear/refill/layout replacement/page-number insertion for untouched
pages. Changed pages are rebuilt. The build audit reports `origin=preserved`
for untouched pages and `origin=reused/new/layout_replaced` for changed pages.

- Change only the pages the task names; do not globally replace text unless the
  task requests it.
- Keep source facts, table values, images, notes and page order. Do not
  reformat untouched pages.
- If an edit requires adding/removing/reordering pages, this goes beyond
  byte-preserving local edits; record it as a structural version and inspect
  the result. Do not claim untouched unchanged pages were byte-identical if the
  deck was rebuilt.
- The target template remains the design reference; for same-design edit the
  engine records whether it used the source as base or migrated to target.

## Change/audit records

`build_audit.json` records base/template hashes, reused/added/removed pages,
removed shapes, layout replacements, footer copying and warnings.
`change_log.json`, `run_log.json`, `format_audit.json` and
`template_audit.json` carry runtime/template/source/format provenance. These
records must be derived from actual operations; never hand-write “success” for
an operation that did not run.
