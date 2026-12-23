# knowledge-wiki-se

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-blue.svg)](https://www.python.org/)
[![OpenAI Compatible](https://img.shields.io/badge/LLM-vLLM%20%7C%20SGLang%20%7C%20Ollama-purple.svg)](docs/GETTING_STARTED.en.md#model-endpoints)

**Build a self-hosted AI knowledge wiki from your documents, notes, and papers, with source citations, connections, and version history.**

Import your documents and get connected Markdown knowledge pages. Browse them by topic, follow every claim back to the original passage, and keep track of how the knowledge changes. Works with any OpenAI-compatible model endpoint; runs on your own machine.

[Try the demo](#quick-start) · [Build a knowledge base](#build-your-own-knowledge-base) · [Docs](#documentation--roadmap) · [简体中文](README.zh-CN.md)

![The workbench on the pre-built reading-notes sample. The table of contents and search on the left, the entity page “the-starlit-practice” in the middle, the local graph, source documents and backlinks on the right.](assets/readme/hero.en.png)

## Why a knowledge wiki

| The problem | What the knowledge base does about it |
| --- | --- |
| More documents, harder to keep tidy | Entities and relations are extracted from the documents and turned into connected Markdown pages and one table of contents, not a pile of summaries. |
| Connections between notes stay invisible | Every entity has its own page and a local graph; pages link to each other, and backlinks show what points where. |
| An AI answer cannot be checked | Every conclusion in an answer carries the source document it came from. Click it to see the passage in the original. When the knowledge base holds no evidence, the answer says “Not in the wiki”. |
| Documents change, and the knowledge has to follow | Document-level incremental builds, Git history, diffs and rollback. Statements that disagree across documents are listed, decided by the team, and the trail is kept. |

Compared with handing documents to a chat tool, what you get is a **Markdown knowledge base** you can read, edit and hand over for years: pages on disk, history in Git, sources that lead back to the original. Answer quality depends on the source documents, the build and the model you connect.

## What you can build

Four built-in domains cover four kinds of material. The domain decides what structure the wiki is organized by; more types can be recommended from your documents later.

| For | The usual pain | Example questions |
| --- | --- | --- |
| Personal learning and reading (`personal`) | Bookmarks, notes and reviews are scattered; the connections are lost | Which documents discuss the same topic? How does the author's view differ from my notes? |
| Researchers (`research`) | Findings, study conditions and data sources are hard to compare | Which methods do these studies use? Can the findings of these two studies be compared directly? |
| Anyone managing general documents (`general`) | More documents, harder to organize; AI answers are hard to verify | Which documents discuss the same topic? Which conclusions still lack evidence? |
| Working teams (`engineering`) | Documents disagree; earlier decisions are hard to trace | Which services does this system depend on? Which technical statements are still to be confirmed? |

![The setup wizard's “Choose domain” step: the four built-in domains with their types and example questions.](assets/readme/setup-domain.en.png)

## Features

### A knowledge structure built from your documents

The setup wizard takes four steps: connect a model, choose a domain, import documents, confirm the structure. Select a few documents and the model recommends entity types and relations, each with a verbatim quote as evidence. Recommendations only add to the preset, and every line can be edited or removed.

![The wizard recommends types and relations from six reading documents and lists the document and quote behind each suggestion.](assets/readme/setup-discovery.en.png)

Check the quotes, edit the suggestions and [preview the build](assets/readme/setup-structure.en.png) before publishing.

### A knowledge base you can browse

After publication you get connected Markdown pages. The **Knowledge space** is the entry point, with recommended reading and entity and type counts; under **Wiki & graph** you can search, filter by type, and open the local graph or the full graph.

![The Knowledge space: recommended reading and counts.](assets/readme/knowledge-space.en.png)

![The full graph: the relation network around one entity.](assets/readme/wiki-graph.en.png)

### AI answers with sources

A question first retrieves candidate sentences by its wording; an agent then reads and checks them in local snapshots with three read-only tools. Click a source to open the drawer: the wiki sentence and the passage of the original document side by side. When a passage cannot be located, the drawer says so and highlights by keyword instead.

![A live model answer about the 15-minute practice session, with the book and interview listed as source documents.](assets/readme/grounded-qa.en.png)

![The source drawer: a wiki sentence next to line 7 of the original, the located passage highlighted.](assets/readme/source-trace.en.png)

### Knowledge that follows the documents

Change a document and run an incremental build: only what changed is processed. Each publication is a Git commit; under **Version history & diff** you can read the line-by-line difference and roll back.

![The real incremental build's diff shows the April reading plan change from a 40-minute Sunday session to a 50-minute Saturday session.](assets/readme/version-diff.en.png)

### Team audit and decisions

A new PRD makes the order API's `idempotency_key` optional, while line 9 of the technical design requires it. Put the draft through the **document conflict check** and the two sentences sit side by side before the review, with their sources.

![A sample check report. The draft on the left makes the key optional; the published design on the right requires it. Below it, the order-closing timeout dispute and a caching proposal that matches the review decision. The sample material is the built-in Chinese engineering set.](assets/readme/diff-audit.en.png)

After a publication, **Conflicts & risks** lists the issues that span documents and what changed in this release. The two originals are compared side by side, and the team's decision, its grounds and its scope are recorded. Answers read the decisions in effect.

![The order-closing timeout compared. Line 9 of the PRD says 30 minutes on the left; line 15 of the technical design configures 900 seconds on the right.](assets/readme/conflict-review.en.png)

The full procedure is in the [audit and decision guide](docs/AUDIT_GUIDE.en.md).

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

## Quick start

**Without a model you can**: browse two pre-built samples, search, open the graphs, trace sources, replay the sample conflict check and try a decision. Live Q&A, building and incremental updates need a model.

Use the [bilingual pre-release branch](https://github.com/RCliang/knowledge-wiki-se/blob/codex/general-wiki/README.md) when sharing or downloading this version. GitHub's default branch `main` does not include these features yet.

```bash
git clone -b codex/general-wiki https://github.com/RCliang/knowledge-wiki-se.git
cd knowledge-wiki-se
```

**With Docker Compose**

```bash
# A fresh clone needs a config file for Compose to mount. Skip the copy if config.yaml already exists.
cp config.example.yaml config.yaml
docker compose up --build
```

<details>
<summary>Or run it locally (Python 3.11+, Node.js 22.13+, pnpm, Git)</summary>

```bash
python -m pip install -r requirements.txt
pnpm --dir web install --frozen-lockfile
pnpm --dir web run build
python -m kwiki serve --demo --port 8080
```

After the first frontend build, the last command is all you need from day to day.

</details>

Open <http://127.0.0.1:8080> and try it in this order:

1. Open the [sample wiki](http://127.0.0.1:8080/#/demo): search for a topic, follow the graph to a neighbouring page, and click a source to read the passage in the original. An English interface opens the reading-notes sample, a Chinese one the engineering sample; each offers the other.
2. Open the [document conflict check](http://127.0.0.1:8080/#/conflicts/preview) and click **Try the sample draft**. It replays a fixed report on the reading-notes sample's own draft (the engineering sample, in Chinese, has its own button); editing the draft clears the replay.
3. Optional, using Chinese source material. Open [Conflicts & risks](http://127.0.0.1:8080/#/conflicts), click the order-closing timeout issue and compare line 9 of the PRD with line 15 of the technical design. Click **Adopt A**, state the grounds and save. In the sample, decisions last only for this browser session and this service process.

The reading-notes sample is a small set of fictional notes written by hand in the layout a build produces, so that it can be browsed without a model (see `examples/reading_workspace/README.md`). A knowledge base built from your own documents is generated by the model you connect.

Installation details, the three kinds of workspace and answers to common problems are in the [getting-started guide](docs/GETTING_STARTED.en.md).

## Build your own knowledge base

1. Copy `config.example.yaml` to `config.yaml`. Set a dedicated workspace folder and an OpenAI-compatible model endpoint. **Set `language: en` for English recommendations and wiki pages.** The example defaults to `zh`. Switching the interface language leaves the build language unchanged.
2. Start `python -m kwiki -c config.yaml serve --port 8080` and open <http://127.0.0.1:8080/#/setup>.
3. Check the model, choose a domain, upload documents.
4. Use the domain preset, or ask for a recommendation of types and relations; check the evidence and preview the build.
5. Confirm and build. Then open the Knowledge space, browse the graph, ask questions and open the sources.
6. Change one document, run an incremental build and look at the difference in the version history.

On the command line, set `profile: personal` (or `general`, `research`, `engineering`) with `profile_version: 1` and use the usual `preprocess`, `build` and `query` commands. To change the domain of an existing knowledge base, run `python -m kwiki -c config.yaml profile preview --profile research` and then `profile apply --preview-id <preview id>`.

Step by step in the [getting-started guide](docs/GETTING_STARTED.en.md); every setting in the [configuration guide](docs/CONFIGURATION.en.md).

## How it works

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

- **Storage is an open format.** The wiki is a folder of Markdown files in the workspace, versioned with Git. Every fact carries a `[source: document | as-of: date]` citation that leads back to the original.
- **Builds run apart.** A build runs asynchronously in its own `git worktree` and passes type validation and static checks before publication; live Q&A and browsing are not interrupted.
- **Q&A is read-only.** The agent uses only `list_dir`, `read_file` and `grep_search` to read and verify in local snapshots, attaches the source document to every conclusion, and where sources conflict, presents both sides.
- **Incremental means per document.** The corpus snapshot is compared to find added, modified and deleted documents; only those are built again, then the wiki is diffed.

This project builds on Anthropic's open-source [knowledge-wiki](https://github.com/anthropics/claude-quickstarts/tree/main/managed-agents/knowledge-wiki). Python turns local files and Feishu documents into a Markdown wiki through a five-stage pipeline, and connects to vLLM, SGLang, Ollama or any other OpenAI-compatible endpoint.

![knowledge-wiki-se architecture](assets/architecture.png)

## Integrations

| Entry point | What it is for |
| --- | --- |
| MCP (`/mcp`) | AI assistants, agents and workflow platforms such as Dify and n8n use the knowledge base directly: ask, search, read pages, list conflicts and status; an operate token can also start builds and syncs. |
| Feishu Q&A bot | Ask in a direct message in Feishu; answers look like the web's, with sources and links to the pages mentioned. |
| Feishu document sync | Bring documents from Feishu wiki spaces and folders into builds; changes can be previewed first. |
| Slack channel | Socket Mode; ask in a direct message or by mentioning the bot. |
| Event notifications | Tell maintainers about a new conflict, a decision to review or a failed build through a Feishu direct-message card or a signed webhook. |

Every entry point shares one Q&A core and one queue. DingTalk, WeCom, Discord, Teams and others can be added with the [channel adapter guide](docs/CHANNEL_ADAPTER_GUIDE.en.md). Setup steps are in the [integrations guide](docs/INTEGRATIONS.en.md).

## Documentation & roadmap

| Guide | What it covers |
| --- | --- |
| [Getting started](docs/GETTING_STARTED.en.md) | Install, model, first build, Docker, troubleshooting |
| [Configuration](docs/CONFIGURATION.en.md) | Settings, domains, prompts, image transcription, retention |
| [Audit and decisions](docs/AUDIT_GUIDE.en.md) | Draft check, decisions, permissions, backup |
| [Integrations](docs/INTEGRATIONS.en.md) | MCP, Feishu, Slack, event notifications |
| [Bilingual acceptance checks](docs/BILINGUAL_ACCEPTANCE.md#english) | Models, timings and tokens for a build, Q&A and an update using six reading documents |
| [Evaluation and scale](docs/BENCHMARKS.md#english-summary) | The offline evaluation, the reference estimates and their limits |
| [Feature list](docs/FEATURES.md#english) | What works today, what it needs, what is not delivered yet |

### Roadmap

| What can be shown today | What still has to be delivered or measured |
| --- | --- |
| Four domain packages, recommended types, relations and evidence, the Knowledge space | G3+: entity homepage templates, free editing, protection of hand edits, several independent knowledge spaces |
| A connected Markdown wiki, search, graph, answers with sources | Cross-domain accuracy with real models, source support, long-term use |
| Document-level incremental builds, history, diff, rollback | Gains of large-scale or partial incremental paths, to be published after measurement |
| Conflict audit, team decisions, decision trail | A full permission system and multi-tenant deployment |
| Self-hosting, OpenAI-compatible models, MCP, Feishu, optional Slack and notifications | Verified combinations of third-party services and model versions; the English interface on every page |

The long-term design is in the generalization plan (`docs/通用化改造方案.md`) and the entity-homepage design (`docs/实体首页模板与智能更新设计方案.md`), both in Chinese. The evaluation method is described in `evals/domains/README.md`.

## Contributing & license

Issues and pull requests are welcome. Run the offline tests before you send a change:

```bash
# Backend offline tests (FakeLLM, no GPU)
python -m pytest -v

# Frontend unit tests (routing, SSE parsing, source location, graph and search, build timeline and progress; no browser needed)
pnpm --dir web test

# Frontend type check, build and Astryx checks
pnpm --dir web run build
pnpm --dir web exec astryx doctor --built dist
```

```text
knowledge-wiki-se/
├── kwiki/                 # Python engine and FastAPI service
│   ├── __main__.py        # CLI (preprocess / build / query / lint / profile / serve)
│   ├── pipeline.py        # five-stage asyncio state machine, concurrency, retries, resume
│   ├── incremental.py     # incremental updates (added / modified / deleted)
│   ├── profiles.py        # versioned, read-only domain profiles and their display translations
│   ├── setup.py           # setup wizard: model check, preview, knowledge space
│   ├── discovery.py       # recommendation of types and relations from documents
│   ├── builds.py          # build runs, staging areas and retention
│   ├── publication.py     # publication and the snapshot of the configuration in effect
│   ├── audit.py           # conflict deduplication, release deltas, decision history, Q&A snapshots
│   ├── preview.py         # draft check, source recall, sample replay
│   ├── search.py          # lexical retrieval before a question
│   ├── query.py           # read-only Q&A engine (streaming, follow-ups)
│   ├── bot.py             # Feishu Q&A bot
│   ├── mcp.py             # MCP tools (/mcp)
│   ├── channels/          # channel adapters (Feishu, Slack)
│   ├── notify/            # event notifications (Feishu direct message, signed webhook)
│   ├── sync/              # Feishu document connector and scheduler
│   ├── errors.py          # stable error codes
│   └── server.py          # FastAPI + SSE + hosting the built frontend
├── web/                   # React + Vite + Astryx workbench
│   └── src/i18n/          # Chinese and English interface copy
├── profiles/              # the four built-in domains and their English translations
├── prompts/               # default prompt templates
├── examples/              # two pre-built samples (engineering, reading notes)
├── evals/domains/         # Q&A evaluation over three domains
├── docs/                  # getting-started, configuration, audit and integration guides; design notes
└── tests/                 # offline unit tests and end-to-end FakeLLM tests
```

### Thanks and license

- Upstream project: [anthropics/claude-quickstarts — managed-agents/knowledge-wiki](https://github.com/anthropics/claude-quickstarts/tree/main/managed-agents/knowledge-wiki) (MIT License)
- License: [MIT License](LICENSE)
