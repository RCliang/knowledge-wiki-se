<div align="center">

# knowledge-wiki-se

**A self-hosted AI knowledge wiki and governance workbench for engineering and research teams — compile scattered docs into connected Markdown pages with line-level source tracing, cross-document conflict checks, and Git history.**

[![CI](https://github.com/RCliang/knowledge-wiki-se/actions/workflows/ci.yml/badge.svg)](https://github.com/RCliang/knowledge-wiki-se/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-blue.svg)](https://www.python.org/)
[![OpenAI Compatible](https://img.shields.io/badge/LLM-vLLM%20%7C%20SGLang%20%7C%20Ollama-purple.svg)](docs/GETTING_STARTED.en.md#model-endpoints)

[Quick start](#quick-start) · [Build your own](#build-your-own-knowledge-base) · [Workbench tour](docs/WORKBENCH_TOUR.en.md) · [Docs](#documentation--roadmap) · [简体中文](README.zh-CN.md)

**[Download the English demo (50s, MP4)](https://github.com/RCliang/knowledge-wiki-se/releases/download/v0.1.0/knowledge-wiki-se-demo-en.mp4)** · My draft says 45 minutes. The review says 60. Follow the citation to line 7 and correct the draft.

[中文演示 · 研发文档冲突与裁决 (50s, MP4)](https://github.com/RCliang/knowledge-wiki-se/releases/download/v0.1.0/knowledge-wiki-se-demo-zh.mp4)

<img src="assets/banner.webp" alt="knowledge-wiki-se: build a self-hosted AI knowledge wiki from your documents, with source citations, connections and version history" width="100%">

</div>

Turn PRDs, technical designs, Feishu spaces, and research papers into an auditable Markdown knowledge base. Inspect dependencies in a graph, catch conflicting specs before review, record team decisions that live Q&A respects immediately, and verify every claim against the original passage. Works with vLLM, SGLang, Ollama, or any OpenAI-compatible model endpoint on your own infrastructure.

It builds on Anthropic's open-source [knowledge-wiki](https://github.com/anthropics/claude-quickstarts/tree/main/managed-agents/knowledge-wiki). Python turns local files and Feishu documents into a Markdown wiki through a five-stage pipeline.

## Why a knowledge wiki

| Team pain point | What the knowledge base does about it |
| --- | --- |
| Specs disagree across documents | Run a draft through the conflict check before review to surface contradictions side by side. Record team decisions on published conflicts; live Q&A reads effective decisions immediately without a rebuild. |
| An AI answer cannot be trusted blindly | Lexical retrieval plus a read-only agent verifies claims against local snapshots. Click any citation to view the original passage highlighted side by side; when evidence is missing, it explicitly answers “Not in the wiki”. |
| System context gets lost in scattered files | Entities and relations are compiled into connected Markdown pages, one index, backlinks, and an interactive graph — not an opaque pile of vector chunks. |
| Documents change every week | Incremental sync and document-level builds run asynchronously in an isolated `git worktree` with static checks so live Q&A stays uninterrupted. Every release is a Git commit with line diffs and rollback. |

Compared with dropping files into a chat box or a black-box vector store, your team gets a **Markdown knowledge asset** you can audit, review, and hand over for years: pages on disk, history in Git, a trail of team decisions, and citations that lead back to the original line. Answer quality depends on the source documents, the build, and the model you connect.

## Who it is built for

Four versioned domain profiles ship out of the box, and the setup wizard can recommend new entity types and relations from your own sample documents with verbatim quotes as evidence.

| Team / use case | The usual pain | Example questions |
| --- | --- | --- |
| Engineering & product teams (`engineering`) | PRDs, architecture docs, and API specs drift out of sync; past decisions are hard to trace | Which services does this system depend on? Where does this draft contradict current specs? |
| Research & analysis groups (`research`) | Findings, study conditions, and data definitions across papers or reports are hard to compare | Which methods do these studies use? Can the findings of these two reports be compared directly? |
| Operations & compliance docs (`general`) | Policies, due-diligence files, and deliverables pile up; standard RAG answers are hard to audit | Which documents govern the same rule? Which conclusions still lack source evidence? |
| Deep-dive topic corpora (`personal`) | Long-term topic collections, interviews, and study notes lose their cross-references | Which sources examine the same concept? How do two authors' positions differ? |

<a id="features"></a>
<a id="a-knowledge-structure-built-from-your-documents"></a>
<a id="knowledge-that-follows-the-documents"></a>

## What you get

<img src="assets/features.webp" alt="What you get: a wiki built from your documents, answers you can check, and knowledge that keeps up" width="100%">

<a id="team-audit-and-decisions"></a>

### Catch conflicting specs before review & record team decisions

Run a new draft against the published knowledge base to surface contradictions side by side with their original sources. Record the team's decision on any cross-document conflict — live Q&A respects effective decisions immediately without a rebuild.

![Pre-review draft conflict check: an optional API field in the draft compared side by side against the required field in the published technical design, alongside timeout disputes and aligned review decisions.](assets/readme/diff-audit.en.png)

<a id="ai-answers-with-sources"></a>

### Verify every AI claim against the original line

Read-only Q&A retrieves candidate passages first and checks them in local snapshots. Click any citation to open the source drawer with the wiki sentence and the original passage highlighted side by side, or get an explicit “Not in the wiki” when evidence is absent.

![The source drawer: a wiki claim placed side by side with line 7 of the original document, with the matched passage highlighted.](assets/readme/source-trace.en.png)

<a id="a-knowledge-base-you-can-browse"></a>

### Browse connected Markdown pages, backlinks & graphs

Every extracted entity and relation becomes a plain Markdown page under Git, complete with a table of contents, local and full-screen dependency graphs, backlinks, and line-level version diffs.

![The workbench: table of contents and search on the left, an entity page in the center, and its local graph, source documents, and backlinks on the right.](assets/readme/hero.en.png)

See every screen — including the four-step setup wizard with verbatim evidence, full-screen graphs, version diffs, and side-by-side conflict resolution — in the [workbench tour](docs/WORKBENCH_TOUR.en.md).

## Quick start

**Without a model you can** browse two pre-built samples, search, open the graphs, trace sources, replay the sample conflict check and try a decision. Live Q&A, building and incremental updates need a model.

You need Docker, or Python 3.11+, Node.js 22.13+, pnpm and Git to run it locally.

```bash
git clone https://github.com/RCliang/knowledge-wiki-se.git
cd knowledge-wiki-se
```

**With Docker Compose**

```bash
# A fresh clone needs a config file for Compose to mount. Skip the copy if config.yaml already exists.
cp config.example.yaml config.yaml
docker compose up --build
```

<details>
<summary>Or run it locally</summary>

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

Step by step in the [getting-started guide](docs/GETTING_STARTED.en.md), which also covers the [command line](docs/GETTING_STARTED.en.md#cli-workflow); every setting, including [choosing a domain](docs/CONFIGURATION.en.md#choosing-a-domain), is in the [configuration guide](docs/CONFIGURATION.en.md).

## How it works

- **Storage is an open format.** The wiki is a folder of Markdown files in the workspace, versioned with Git. Every fact carries a `[source: document | as-of: date]` citation that leads back to the original.
- **Builds run apart.** A build runs asynchronously in its own `git worktree` and passes type validation and static checks before publication; live Q&A and browsing are not interrupted.
- **Q&A is read-only.** The agent uses only `list_dir`, `read_file` and `grep_search` to read and verify in local snapshots, attaches the source document to every conclusion, and where sources conflict, presents both sides.
- **Incremental means per document.** The corpus snapshot is compared to find added, modified and deleted documents; only those are built again, then the wiki is diffed.

The same flow as a diagram, and the architecture drawing, are at the end of the [workbench tour](docs/WORKBENCH_TOUR.en.md#two-views-of-the-pipeline).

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
| [Workbench tour](docs/WORKBENCH_TOUR.en.md) | Every page of the workbench, with screenshots: wizard, graph, answers with sources, version diff, conflict review |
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

<details>
<summary>Project layout</summary>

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

</details>

### Thanks and license

- Upstream project: [anthropics/claude-quickstarts — managed-agents/knowledge-wiki](https://github.com/anthropics/claude-quickstarts/tree/main/managed-agents/knowledge-wiki) (MIT License)
- License: [MIT License](LICENSE)
