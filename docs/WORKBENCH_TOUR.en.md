# Workbench tour

[Back to README](../README.md)

What each page of the workbench is for, shown on the two pre-built samples. The README gives the short version; this guide walks through the screens. The screenshots come from the English interface: the reading-notes sample, and the built-in engineering sample where a feature is about team decisions.

![The workbench on the pre-built reading-notes sample. The table of contents and search on the left, the entity page “the-starlit-practice” in the middle, the local graph, source documents and backlinks on the right.](../assets/readme/hero.en.png)

## A knowledge structure built from your documents

The setup wizard takes four steps: connect a model, choose a domain, import documents, confirm the structure.

![The setup wizard's “Choose domain” step: the four built-in domains with their types and example questions.](../assets/readme/setup-domain.en.png)

Select a few documents and the model recommends entity types and relations, each with a verbatim quote as evidence. Recommendations only add to the preset, and every line can be edited or removed.

![The wizard recommends types and relations from six reading documents and lists the document and quote behind each suggestion.](../assets/readme/setup-discovery.en.png)

Check the quotes, edit the suggestions and [preview the build](../assets/readme/setup-structure.en.png) before publishing.

## A knowledge base you can browse

After publication you get connected Markdown pages. The **Knowledge space** is the entry point, with recommended reading and entity and type counts; under **Wiki & graph** you can search, filter by type, and open the local graph or the full graph.

![The Knowledge space: recommended reading and counts.](../assets/readme/knowledge-space.en.png)

![The full graph: the relation network around one entity.](../assets/readme/wiki-graph.en.png)

## AI answers with sources

A question first retrieves candidate sentences by its wording; an agent then reads and checks them in local snapshots with three read-only tools. Click a source to open the drawer: the wiki sentence and the passage of the original document side by side. When a passage cannot be located, the drawer says so and highlights by keyword instead.

![A live model answer about the 15-minute practice session, with the book and interview listed as source documents.](../assets/readme/grounded-qa.en.png)

![The source drawer: a wiki sentence next to line 7 of the original, the located passage highlighted.](../assets/readme/source-trace.en.png)

## Knowledge that follows the documents

Change a document and run an incremental build: only what changed is processed. Each publication is a Git commit; under **Version history & diff** you can read the line-by-line difference and roll back.

![The real incremental build's diff shows the April reading plan change from a 40-minute Sunday session to a 50-minute Saturday session.](../assets/readme/version-diff.en.png)

## Team audit and decisions

A new PRD makes the order API's `idempotency_key` optional, while line 9 of the technical design requires it. Put the draft through the **document conflict check** and the two sentences sit side by side before the review, with their sources.

![A sample check report. The draft on the left makes the key optional; the published design on the right requires it. Below it, the order-closing timeout dispute and a caching proposal that matches the review decision. The sample material is the built-in Chinese engineering set.](../assets/readme/diff-audit.en.png)

After a publication, **Conflicts & risks** lists the issues that span documents and what changed in this release. The two originals are compared side by side, and the team's decision, its grounds and its scope are recorded. Answers read the decisions in effect.

![The order-closing timeout compared. Line 9 of the PRD says 30 minutes on the left; line 15 of the technical design configures 900 seconds on the right.](../assets/readme/conflict-review.en.png)

The full procedure is in the [audit and decision guide](AUDIT_GUIDE.en.md).

## Every page of the workbench

| Workbench page | What you do there |
| --- | --- |
| Knowledge space | Recommended entries, entity and type counts |
| Domain & structure | The four-step setup wizard; change the domain of an existing knowledge base |
| Wiki & graph | Search and jump to the matching line; see citations and the local graph |
| Ask with sources | Ask and follow up, watch the retrieval, click a source to open and locate the original |
| Sample wiki | Browse two pre-built samples without a model |
| Conflicts & risks | Check a draft, see release changes, compare sources and record decisions |
| Documents & builds | Upload or delete local files, preview Feishu changes, start an incremental build, cancel or resume a run |
| Version history & diff | Read Git commits and line-by-line Markdown differences; roll back to a revision |
| Settings & prompts | Edit the configuration, override prompts file by file, manage channels and notifications |

Page addresses can be shared, for example `#/wiki/entities/order-service.md`, `#/demo/reading/_index.md`, `#/conflicts/preview`, `#/runs/<run_id>` and `#/history/<commit>`. Each reader picks the interface language at the bottom of the navigation. The choice is kept in the browser; a first visit follows the browser's language, and English is the fallback.

## Two views of the pipeline

The four ideas behind the design are listed under [How it works](../README.md#how-it-works) in the README. This is the same flow as a diagram, followed by the architecture drawing.

```mermaid
flowchart LR
    A["Documents: files, notes, papers, Feishu"] --> B["Import and batching"]
    B --> C["Domain: four presets, or recommended from the documents"]
    C --> D["Five-stage build: extract → resolve → analyze → organize"]
    D --> E["Checks: type validation, static checks, publication preview"]
    E --> F[("Markdown wiki under Git")]
    F --> G["Browse, search, graph"]
    F --> H["Answers with sources: web, Feishu, Slack, MCP"]
    F --> I["Conflict audit, team decisions"]
    A -. a document changes .-> B
    F -. incremental build .-> D
```

![knowledge-wiki-se architecture](../assets/architecture.png)
