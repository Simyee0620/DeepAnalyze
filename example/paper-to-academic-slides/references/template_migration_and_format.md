# Template migration and format adaptation

This Skill targets the actual target template, not a house style. When a case
contains both a distinct target template and an existing source deck, `prepare`
defaults to source-deck → target-template migration.

## Mode selection

```bash
prepare ... --mode auto       # migrate if target template + source deck are distinct
prepare ... --mode migrate    # force source content into target template
prepare ... --mode generate   # paper plan into target template; source deck reference only
prepare ... --mode preserve   # starting deck as design/edit base
```

`template_audit.json` records `mode=template_migration`, source and target paths,
source/target slide counts, and `content_plan=source_deck`. The target
`base_path/base_audit/layouts/theme/style_fingerprint` are used by the builder;
the source-deck audit is retained for provenance.

## What is imported from the source deck

- title/subtitle text;
- body/bullet paragraphs (flattened from source paragraphs);
- speaker notes;
- source layout name (mapped to a same-named target layout when available);
- footer citations such as `Source: pp. 1` (template design footers are not
  mistaken for evidence);
- picture assets (or a composed group for a multi-picture slide);
- table data;
- chart data as an editable table when a native chart cannot be safely
  recreated (recorded in `chart_conversion`; this is a known limitation);
- source-image-to-paper-figure matching by image SHA-256; a match supplies the
  paper page/caption/reference evidence while the source image remains the
  visual.

The source deck's master/layout/theme is **not** copied; that is the point of
migrating into a target template. The source-deck audit remains in
`template_audit.starting_deck`/`starting_deck_audit`.

If no paper PDF/text is supplied but a source deck + target template are, the
migration still runs. The result is marked partial because paper-page evidence
and numeric checks cannot be performed; source-deck slide numbers/footer
citations remain in provenance.

## Target layout mapping

- same-named source/target layouts are preferred;
- otherwise target layouts are selected by slide type and placeholder structure;
- picture layouts whose title is far from the target's normal content-title
  baseline are penalized to keep page titles aligned;
- an image+text slide on a content layout is reflowed into a text region and a
  contain-fitted image region rather than stretched.

## Format audit

`format_audit.json` records:

- target master/layout family; per-slide layout, placeholder types, title/body
  placeholder presence;
- master `titleStyle`/`bodyStyle`/`otherStyle` default sizes and effective
  title/body sizes (explicit or inherited);
- image checks: source pixel size, placed inches, aspect ratio, distortion %,
  crop flags;
- page numbers and source footers;
- title/body origin and geometry per layout, plus content-title baseline
  consistency across layouts;
- theme/used/missing fonts and explicit text colors;
- PDF page/PNG count and font embedding.

The fallback style policy is explicit: title/body inherit the target master;
fallback title/body textboxes (only when a slot is missing) use 28/20 pt;
captions 9 pt; source footer 8 pt gray; page number 9 pt gray; images are
contained without distortion.

## Limits

- A multi-picture source slide is composed into a grouped image; it is not split
  into individually editable pictures in the target. The plan records the
  composite and the agent can manually split it if required.
- Native charts become editable data tables unless a target-native chart is
  supported; the source chart data, type and warning are recorded.
- Source-deck-only footer/logo shapes that live only on a sample slide are not
  copied to migrated pages; target master/layout and target slide/masters are
  the authority. The audit reports what is inherited.
- If a source layout has no same-named target layout, reflow is structural and
  should be visually reviewed.
