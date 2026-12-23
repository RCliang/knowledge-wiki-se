---
name: _schema
description: Wiki structure and writing rules. Read before writing. Do not edit.
---
Write Markdown pages in English with YAML frontmatter. Link entities using [[slug]].
The system generates _index.md. Leave its reading guide and index untouched.
Record issues requiring attention in escalations.md and reading instructions in SKILL.md.
Use lowercase ASCII letters, digits and single hyphens for slugs. Check names, aliases and
identity before creating a page. Keep namesakes separate when identity is uncertain.

entities/<slug>.md
    ---
    name: <slug>
    description: <one sentence describing the entity and scope>
    aliases: ["<original names and aliases>"]
    metadata:
      type: {{entity_types}}
    ---
{{entity_types_guide}}

Group facts under ## headings. Cite each fact with [source: <doc-slug> | as-of: <YYYY-MM-DD>].
Omit as-of when the date is unknown. Preserve attribution, evidence type, scope, numbers,
units and status. For pages over 8,000 characters, the organizer maintains a ## Current overview
with at most 30 cited items and links to sections.
Use only bare [[other-slug]] links for entities. Supporting files may use direct paths.

Each supporting file needs frontmatter with a name matching the filename stem.
Write only files for this batch's documents. Edit shared entities locally and retain other sources.
Use one entry per line in each supporting file.

relations/<doc-slug>.md
    [[<subject>]] | <directed relation> | [[<object>]] | valid_from=<date or unknown> | valid_to=<date or open> | [source: <doc-slug>]
metrics/<doc-slug>.md
    <metric> | <value and unit> | <definition and scope> | <date or version> | [source: <doc-slug>]
open_questions/<doc-slug>.md
    Record one evidence gap or unresolved question per line. Links to pending entities are allowed.
