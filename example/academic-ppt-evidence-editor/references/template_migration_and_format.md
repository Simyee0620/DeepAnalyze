# Template migration, adaptation and same-design edits

The target template is not a house style. This Skill distinguishes three case
shapes and records the choice.

## Generate

`paper/material → target template`. The target master/layout/theme/slide size
are inherited; the plan is authored from the paper. No substantive source
content is migrated. A missing target yields a default template with an honest
partial template-compliance record.

## Adapt / migrate

`substantive starting deck + distinct target template` (different design):
the target is the formatting/master/theme base; the source deck is the content
source. Source titles, bullets, notes, images, tables and page order are
migrated into target layouts; the source deck's master/theme is not copied.
Style fingerprints, slide counts, source/template paths and hashes are kept in
`template_audit.json`, and the page-level content/diff is recorded.

Do not discard a substantive starting deck just because a target template was
also supplied: that is an adaptation/edit, not blank generation. Conversely, a
target template with a placeholder/sample-only deck is not a substantive source.

## Edit / preserve

Same design (or no distinct target) and an explicit edit instruction:
the starting deck is the content **and design** base. Target/source style
fingerprints are compared. Untouched pages retain their original slide XML
content and formatting; only changed pages are rebuilt. A changed page is
rebuilt from the edited plan, with the target template still the design
reference where applicable. Use `version_note`, rebuild, inspect page diff and
rollback if necessary.

## Format audit

`format_audit.json` records per-slide layout/master, placeholders, title/body
geometry and sizes, image aspect/crop, font replacement, explicit colors,
page numbers, source footers and title-baseline consistency. Fallback
textboxes are allowed when a template slot is missing, but they are marked and
template fidelity is not claimed as complete.

## Limits

- Multi-picture source slides may become a composed image; native charts may
  become an editable data table. Source tables are not re-created from a bitmap
  by eye.
- Source-only footer/logo shapes on a sample slide are not promoted into the
  target master; the target master/layout and target slide decorators are the
  authority.
- A target/source that is corrupt, passworded or unsupported (`.potx`/`.pptm`)
  must be reported honestly. A migration that cannot open the target must not
  be presented as successful.
