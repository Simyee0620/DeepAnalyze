# Template, starting deck and routing

The supplied PPTX is a binding constraint, not a starting suggestion. The Skill
audits master/layout/theme/slide size/placeholders/fonts/geometry/footers and
records the role of each supplied file.

## Roles

- **Target template**: authoritative for master, layouts, theme, slide size,
  fonts and visual style. It may have zero slides or sample slides.
- **Starting deck**: authoritative for existing slide content, notes, images,
  tables, charts and page order in an edit/adapt case. It is not merely a
  decoration.
- **Paper/material**: the scientific source for claims/evidence when the
  deck is generated or adapted.

A substantive starting deck means more than placeholder titles like
"Old title 1" / "Click to add": the profile requires multiple meaningful slide
titles and real body/notes content. A placeholder template is not treated as a
source deck.

## Automatic routing (`prepare --mode auto`)

1. Target + substantive source + **different design** → adapt/migrate.
   Target master/layout/theme are the base; source content, images and tables
   are migrated into target layouts. The source style is not copied over the
   target.
2. Target/source **same design** + an edit instruction → edit. The source deck
   is the base; target design is identical, untouched source slides keep their
   original slide XML/content, and only changed pages are rebuilt.
3. Paper/material + no substantive starting deck → generate into the target
   template (or an honest default if no template exists).
4. A target plus a placeholder-only source deck is a generation case until the
   agent supplies a real edit instruction; do not discard the paper narrative.

Explicit `--mode generate|migrate|edit|preserve` overrides routing. Record the
decision, style fingerprints, target/source slide counts, profile and file
hashes in `/app/work/template_audit.json` and `result.json`. Do not silently
change a target template into the source deck's theme.

## What is preserved

- Target master/layout/theme/style by default for generate/adapt.
- Source deck page order/content/images/tables/notes for substantive edit and
  adapt.
- Untouched edit slides: original slide XML/parts are preserved; no clear,
  refill, layout replacement or page-number rewrite for such slides.
- Known page/footer conventions: target template placeholders, parent footer
  shapes, page-number placeholders and explicit source footers are audited.
- Existing pictures/tables/charts are retained in source-deck content where
  the plan can represent them; a complex chart may be preserved as an image or
  a real table with a recorded limitation.

The builder reports `slides_reused`, `slides_added`, slide removals, shape
removals, layout replacements, footer copying, image aspect checks and
template/master fingerprints. A generator that discards a substantive deck is
not doing an edit; a migration that ignores the target theme is not doing an
adapt.

## `.potx` / `.pptm` and unusual templates

The engine accepts `.pptx`; for `.potx`/macro-enabled content types it attempts
a safe content-type normalization before python-pptx. If the file still cannot
be opened, report the exact error and return partial/input_error; never
silently substitute an unrelated template. Missing slots/fallback textboxes are
recorded as warnings and limit "template-faithful" claims.

## No fake template fidelity

A default template is explicitly marked `default_template_used=true` and
template compliance is partial. A target template that was supplied but not
used is not "preserved"; the result must show what base was actually used and
why. A clean copy is still required for any generated PDF/PNG/PPTX to be
delivered.
