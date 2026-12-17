# Template and starting-deck adaptation

The template is a constraint, not a suggestion. `prepare` audits the supplied
PowerPoint file(s):

- slide size;
- master/layout count and names;
- each layout's placeholder types (`TITLE`, `SUBTITLE`, `BODY`, `OBJECT`,
  `PICTURE`, footer/date/slide-number placeholders);
- theme major/minor fonts and colour scheme;
- existing slides, their layouts, title/body text, images, notes and footer-like
  shapes;
- template/starting-deck SHA-256 and a master/layout/theme style fingerprint.

## Base selection

- A distinct **target template + source deck** with `--mode auto` is a
  **migration**: the target template is the master/layout/theme base, and the
  source deck supplies page content and picture assets. `mode=template_migration`.
  Existing target sample slides are removed; target layouts are re-used; the
  source-deck style is intentionally not carried over.
- `--mode generate` uses the target template as the base and the paper-derived
  plan as content; the source deck is reference only.
- `--mode preserve` (or a starting deck with no distinct target template) uses
  the starting deck as the edit base; existing slides are reused where possible.
- If only a **template** is supplied, its layouts are used as the slide source.
  Existing sample slides are removed; the master/layout/theme remain.
- If a case supplies only one PPTX, it is treated as both template and starting
  deck when it contains slides; a zero-slide file remains a template.
- If no template/starting deck resolves, a default 16:9 editable template is
  generated and the result is **partial**.

## Preservation

The builder never regenerates the master/layout/theme XML. It:

- adds new slides from the supplied layouts;
- reuses existing slides only in preserve/starting-deck mode;
- keeps simple footer/header text and other template decorations;
- copies simple footer text when replacing an empty picture-layout slide;
- records replaced/removed shapes and cannot copy picture relationships blindly.

The style fingerprint is checked after saving. `template_audit.json` records the
source template, base, layout list, theme, warnings and preservation result.

## Layout choice

When a new slide is needed, the builder scores layouts by:

- title-slide vs content-slide type;
- presence of title/body/picture placeholders;
- body count (two content columns for text+figure);
- name hints such as `Title Slide`, `Picture with Caption`, `Section Header`,
  `Two Content`, `Title and Content`.

If a plan-specified layout name exists, it wins. Otherwise the highest-scoring
layout is used. If a template's labels are localized or unusual, fall back to
the placeholder-type score, not the name. Source layout names from a migrated
deck are mapped onto target layouts when names match; otherwise the builder
chooses a target layout. Picture layouts whose title baseline is far from the
target's normal content-title baseline are penalized so title positions do not
jump between pages just because a page has a graphic.

## Empty picture-layout slides

An existing picture-layout slide with no figure would leave a large blank area.
The builder replaces it with a content layout from the same template, moves it
to the same slide position and records the replacement. Simple footer text is
copied; picture relationships are skipped and reported. This is a deliberate
page-level adaptation, not a silent template change.

## Text slots

- Title -> title/center-title placeholder; add a title textbox only if none
  exists.
- Subtitle -> subtitle placeholder on the title page; content subtitles are
  removed.
- Body -> body/object placeholder; extra content placeholders are removed after
  filling.
- Figure -> picture placeholder if present; else a two-content placeholder, else
  a split content region with bullets.
- Caption -> small textbox under the figure, with the paper caption/page.
- Source -> small evidence footer above any template footer.

Fallback textboxes use the template theme fonts where available and are named so
the QA/change log can identify them.

## Page numbers and batch consistency

When a content slide has no slide-number placeholder/shape, the builder adds
`N / total` at bottom-right in 9 pt gray, leaving the title slide clean and
reserving the bottom-right for numbers by shortening the evidence footer width.
Title/body origin and title baseline are compared per layout and across all
content slides in `format_audit.json`.

## Fonts and CJK

The Skill preserves template theme fonts; it does not replace the theme. If the
template has no East Asian typeface, a glyph-capable CJK family is selected for
CJK runs (with fallback candidates). The QA reports missing fonts and non-embedded
PDF fonts rather than claiming they are safe.

## Speaker notes and footer

Speaker notes are written to PowerPoint notes and to `speaker_notes.md`; they are
not baked into slide bullets. Footer text/branding is kept. A small
`Source: ...` line is added to each content slide so the evidence map is visible
in presentation mode.

See `template_migration_and_format.md` for source-content import, evidence
mapping, image aspect and format-audit details.
