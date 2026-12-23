# Reading-notes sample

A pre-built sample wiki in English, so the workbench can be read in English without connecting a model.
It is served at `#/demo` (English interface) and at `#/demo/reading/…` from any interface language.

## What is in it

```text
reading_workspace/
├── data_room/docs/       6 source documents (.txt with a [SOURCE: …] header, as preprocessing writes them)
└── wiki/                 14 pages in the build layout:
    ├── _index.md         table of contents
    ├── SKILL.md          how the agent reads this wiki
    ├── escalations.md    open risks
    ├── entities/         9 entity pages (work, person, topic, note)
    ├── relations/        1 relation map
    └── open_questions/   1 open question
```

Everything is fictional and written for this sample: a practice book (*The Starlit Practice*), a review
in a weekly, an interview with its author, two months of a reader's notes and one reading-group meeting.
The entity types (`topic`, `person`, `work`, `note`) are those of the built-in `personal` domain.

## How it was made

**It was written by hand in the layout a build produces; no model run produced it.** The pages follow the
same conventions the build writes — frontmatter with `name`, `description`, `aliases` and `metadata.type`,
`[source: <doc_slug> | as-of: <date>]` citations on every fact, `CONFLICT:` lines where two sources
disagree, wiki links `[[slug]]` — and the wiki passes the static checks (`wiki_lint`).
The [live model check](../../docs/BILINGUAL_ACCEPTANCE.md#english) imported the same six source
documents into an empty workspace and kept this sample intact.

For that reason the sample demonstrates the workbench — browsing, search, the graph, tracing a sentence to
its source — and not the quality of a generated wiki.

## Rebuilding it with a model

Once a model endpoint is available, the sample can be replaced by a real build:

1. Start from an empty workspace with `language: en` and `profile: personal`.
2. Import the six documents. The `.txt` files in `data_room/docs/` already carry the `[SOURCE: …]` header;
   drop the first line of each to get plain Markdown, or keep the files as they are.
3. Build, in the setup wizard or with `python -m kwiki -c config.yaml preprocess` and `build`.
4. Copy the built `workspace/wiki` over `wiki/` and the converted documents over `data_room/docs/`, then
   check the result:

   ```bash
   python -m pytest tests/test_localization.py -q
   python -m kwiki serve --demo   # open #/demo/reading
   ```

   The tests in `tests/test_localization.py` read a few fixed addresses of the sample
   (`entities/the-starlit-practice.md`, `docs/starlit-practice-book`, a search for `practice log`), so a
   rebuilt sample has to keep those documents and pages, or the tests have to be updated with it.
   The audit replay locates its quotes by exact text in `starlit-practice-book` and
   `atlas-weekly-review` (see `READING_EXAMPLES` in `kwiki/preview.py`); a rebuilt sample has to keep those
   lines, or the replay answers `audit.sample_changed` until they are updated.
5. Re-take the English screenshots under `assets/readme/*.en.png` from the rebuilt sample.

## Notes on the addresses

- `GET /api/demo/reading/wiki/tree|revision|page/{path}|graph|search`
- `GET /api/demo/reading/docs/{slug}`
- `GET /api/demo/reading/overview?lang=en`
- `GET /api/demo/reading/audits/replay` (the fixed audit replay of the sample's own draft)

Each sample is read through its own address, so nothing of the engineering sample is ever served as the
reading sample's, or the other way round.
