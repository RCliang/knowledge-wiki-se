# Getting started

[中文](GETTING_STARTED.md) · [English](GETTING_STARTED.en.md) · [Back to README](../README.en.md)

This guide answers the questions you hit on a first run: what to install, how the three workspaces differ, how to look around without connecting a model, how to build your first knowledge base from your own documents, and where to start when something goes wrong. Item-by-item configuration is covered in [CONFIGURATION.en.md](CONFIGURATION.en.md), team audit in [AUDIT_GUIDE.en.md](AUDIT_GUIDE.en.md), and MCP, Feishu, Slack, and notifications in [INTEGRATIONS.en.md](INTEGRATIONS.en.md).

<a id="接入自己的语料与自部署模型"></a>

## What you need

| Mode | Requirements |
| --- | --- |
| Local run | Python 3.11+, Node.js 22.13+, pnpm, Git |
| Docker | Docker and Docker Compose |
| Create your own knowledge base | An OpenAI-compatible model endpoint (vLLM, SGLang, Ollama, or a cloud API) |

Browsing the built-in sample needs no model, no GPU, and no keys.

## Three workspaces

Before you start, tell these three apart; the rest of this guide uses these names.

| Name | What it is | How to use it |
| --- | --- | --- |
| **Built-in sample** | The service starts with `examples/demo_workspace` as its workspace (`serve --demo`, also the Docker default command). It contains a pre-built engineering wiki; settings are read-only, and decisions are kept only in the current browser session. | It is what the home page opens on; Knowledge space and Conflicts & risks both read it. |
| **Sample browsing page** | At `#/demo`. Shows a set of pre-built samples by language: the Chinese UI shows the engineering sample, the English UI shows the reading-notes sample, and you can switch between them. It is read-only and independent of the service's own workspace. | You can search, browse the graph, and open citations without a model. |
| **Real workspace** | The directory that `workspace` in `config.yaml` points to. Your original documents, the generated wiki, run records, and decision records all live here. | Start with `python -m kwiki -c config.yaml serve` and create a knowledge base at `#/setup`. |

Readers on the English UI who open Knowledge space under the built-in sample see the reading-notes sample; clicking "Open" goes to `#/demo/reading/…`. This is the same sample corpus, not a separate knowledge base.

## Path A · Look around without a model

### Local run

```bash
git clone -b codex/general-wiki https://github.com/RCliang/knowledge-wiki-se.git
cd knowledge-wiki-se
python -m pip install -r requirements.txt
pnpm --dir web install --frozen-lockfile
pnpm --dir web run build
python -m kwiki serve --demo --port 8080
```

Open <http://127.0.0.1:8080>. After the first frontend build, day-to-day starts only need the last command.

### Docker Compose

```bash
# Compose mounts a config.yaml; in a fresh clone, copy the example first.
cp config.example.yaml config.yaml
docker compose up --build
```

The default command is the built-in sample. Here `config.yaml` is only mounted; the sample does not read the model settings in it.

### What you can do

1. Open the [reading-notes sample](http://127.0.0.1:8080/#/demo/reading/entities/the-starlit-practice.md). Search for `practice log`, follow a graph node, then open a citation to check the original. On narrow screens, **Contents** opens search and **Graph & sources** opens the local graph and the source list.
2. In Knowledge space, look at the recommendation entries and the entity and type statistics.
3. In Conflicts & risks, click **Audit a new document** → **Try the sample draft** to watch the fixed replay on the English reading-notes sample. The separate decision exercise uses Chinese engineering documents. To try it, go back to the list, open an issue and click **Adopt A**. Sample decisions last only for this browser session and this service process.
4. Switch between "简体中文 / English" in the bottom-left corner or the mobile navigation. The choice is stored in the browser and reused the next time you open the page; switching does not change the current page.

### What needs a model

Live Q&A, generation and incremental builds, recommending types and relations from documents, live assessment of drafts, and running a draft check on your own drafts. Recommendations and draft checks send the selected passages of the documents to the model endpoint you configured.

## Path B · Create your own knowledge base

<a id="1-准备配置"></a>

### 1. Prepare configuration

```bash
cp config.example.yaml config.yaml
```

Edit `config.yaml`:

- `workspace`: a dedicated directory; do not point it at the repository's own `workspace/`.
- `default_model.base_url`, `model`, `api_key`: your model endpoint.
- `profile`: defaults to `general`; you can also choose it in the setup wizard.
- For English recommendations and wiki pages, change `language: zh` to `language: en` before the first build. Choosing English in the workbench only changes the interface.
- If a build reaches the step limit, check the last tool calls in the run details. The six-document reading example used `limits.max_steps` of 80. Increasing the limit can increase token usage, especially if the model keeps rewriting the same files.

Environment variables `KW_*` override the same-named entries in the file, for example `KW_BASE_URL`, `KW_MODEL`, `KW_API_KEY`, `KW_MODEL_QA`, `KW_MAX_CONCURRENCY`. For the full precedence rules see [CONFIGURATION.en.md](CONFIGURATION.en.md#environment-variables).

### 2. Start and open the wizard

```bash
python -m kwiki -c config.yaml serve --port 8080
```

Open <http://127.0.0.1:8080/#/setup>. When opened at the bare address, a service that has no knowledge base yet enters the wizard automatically.

### 3. Connect and check the model

Fill in the model endpoint URL, the model name, and the API key, then click "Save model and check". The check sends one sample text and one tool call; it does not read your documents. When it passes, click "Continue".

### 4. Choose a domain

Four built-in domains: general knowledge, personal reading, academic research, and software engineering. Each ships with a set of entity types, relations, and sample questions. A domain only decides the structure to organize by; you can adjust it later in Domain & structure.

### 5. Import documents

Upload PDF, Word, Markdown, plain text, Excel, PPT, email, or CSV; with Feishu sync configured you can also preview the changes before syncing. After import the documents are in the workspace but not yet in the knowledge base.

### 6. Confirm structure

You can keep the domain preset, or select a few documents and click **Recommend types and relations**. The model samples up to 12 documents and 12,000 characters. It proposes additions to the preset and quotes the passages behind them. Check each quote and remove suggestions you don't need. Enter one type per line as `ID: description` and one relation per line as `ID: source type -> target type`.

### 7. Preview and build

Click "Preview build impact": you see the document count, the estimated input tokens, the affected pages, and the types that will be removed. When the preview lists blockers, resolve them as prompted, then tick the confirmation. After you click "Confirm and build", go to Documents & builds to watch the progress; the build runs in a separate `git worktree` and does not affect live Q&A.

### 8. Browse, ask, verify

After the build completes, look at the recommendation entries in Knowledge space, search and view the relation graph in Wiki & graph, and ask questions in Ask with sources. Click a citation in an answer to open the source drawer. When the knowledge base has no supporting evidence, the answer starts with "知识库中未收录" or "Not in the wiki".

### 9. Updates and versions

Upload the edited document again with the same filename, then click **Incremental build**. In **Version history & diff**, pick the new commit and check the changed lines. On a narrow screen, **Git commit timeline** opens the list of commits. Rolling back creates a new commit.

<a id="2-cli-工作流也可全部在-web-控制台完成"></a>

## CLI workflow

The steps above can also all be completed from the command line.

```bash
# 1. Put the original documents (.md/.txt/.docx/.pdf/.xlsx/.pptx/.eml/.csv) into workspace/raw/, then convert and batch
python -m kwiki -c config.yaml preprocess

# 2. Five-stage build (--resume <RUN_ID> resumes an interrupted run)
python -m kwiki -c config.yaml -v build

# 3. Read-only Q&A
python -m kwiki -c config.yaml query "What is the core order creation API, and what is its timeout policy?"

# 4. Static checks and stub cleanup
python -m kwiki -c config.yaml lint --sweep-stubs

# 5. Start the web workbench and API (including the Feishu sync scheduler)
python -m kwiki -c config.yaml serve --port 8080
```

To adjust the domain of an existing knowledge base:

```bash
python -m kwiki -c config.yaml profile preview --profile research
python -m kwiki -c config.yaml profile apply --preview-id <preview id>
```

When the preview lists old types to remove, review the impact first, then confirm with `--archive-removed-types` that the old pages are preserved in Git history.

## Docker: from the sample to a real workspace

[`docker-compose.yml`](../docker-compose.yml) starts the built-in sample by default and mounts `./workspace` to `/app/workspace`, and `./config.yaml` read-only to `/app/config.yaml`. To use your own documents:

1. Fill in the model endpoint and `workspace` in `config.yaml` (the in-container path is `/app/workspace`).
2. Uncomment the `command` line in `docker-compose.yml`.
3. Pass the model settings through `environment` as needed:

   ```yaml
   environment:
     - KW_AUDIT_TOKENS
     - KW_BASE_URL=${KW_BASE_URL:-http://host.docker.internal:8000/v1}
     - KW_MODEL=${KW_MODEL:-qwen3-32b}
     - KW_API_KEY=${KW_API_KEY:-EMPTY}
   ```

4. Run `docker compose up --build -d` and open <http://127.0.0.1:8080/#/setup>.

Notes:

- **Precedence**: environment variables > `config.yaml` > built-in defaults. `KW_BASE_URL` and `KW_MODEL` in Compose override the same-named settings in the file.
- **localhost inside the container** is the container itself. When the model runs on the host, use `host.docker.internal` (on Linux, add `extra_hosts: ["host.docker.internal:host-gateway"]` under the service).
- **Read-only settings**: the settings page in the container can be viewed, but saving fails because the mount is read-only. To edit online, switch to a writable mount, or edit the file on the host and restart.
- **`KW_AUDIT_TOKENS`**: set it in the environment for team deployments; the decision page will ask for a personal token.

## Model endpoints

- Any OpenAI-compatible endpoint works: vLLM, SGLang, Ollama, or a cloud model with an API key.
- When starting vLLM / SGLang, enable `--enable-auto-tool-choice` and a matching `--tool-call-parser`; enabling Automatic Prefix Caching is recommended. Both builds and Q&A rely on tool calls.
- For Extract / Analyze / QA, use a non-thinking, strongly instruction-following model; on Qwen3 you can turn thinking off with `extra_body.chat_template_kwargs.enable_thinking: false`; on non-Qwen3 models, comment that line out.
- **Where your data goes**: with a cloud model, document passages, candidate evidence, and questions are sent to that endpoint; if data must not leave your intranet, self-host the model.
- **With a macOS system proxy on** (tools such as Clash), the Python HTTP client also hands requests to the local model endpoint to the proxy, which returns 502. Before starting, run `export NO_PROXY=127.0.0.1,localhost` (add the model's address too when it runs on another machine in the intranet).

## Language

| Setting | What it governs | What it does not govern |
| --- | --- | --- |
| Workbench language (bottom-left "简体中文 / English") | Page copy, navigation, date and number formats, `html.lang`, and the title. Chosen from the browser language on first visit; the choice is stored in the browser. | Which language the wiki is written in at build time, or the language of the documents themselves. |
| `language: zh \| en` | Build-rule prompts, the wording of recommendations, and the default language of built-in domain translations. | The workbench language. |
| Question language | Answers follow the language of the question. | |

Titles, type descriptions, and sample questions of the built-in domains ship with translations keyed by stable identifiers; switching the UI language only changes the display, is not written back into drafts, and does not trigger a rebuild. Descriptions you edited yourself stay as they are.

## Remote administration and access control

| Token | What it protects | How to set it |
| --- | --- | --- |
| `KW_ADMIN_TOKEN` | Maintainer operations: model settings, configuration, prompts, channels, and notifications. | An environment variable of the service process; request header `Authorization: Bearer <token>`. |
| `KW_AUDIT_TOKENS` | Decision writes. A JSON object whose keys are maintainer names and whose values are each person's random token. | An environment variable of the service process. |

When no token is set, access from the local machine via `127.0.0.1` or `localhost` counts as the local maintainer. Beyond these two tokens, endpoints for browsing, Q&A, builds, sync, and so on have no authentication in the code: **any public deployment must sit behind an HTTPS reverse proxy with access control and request limits**. A local start binds to `127.0.0.1` only; Docker Compose's `8080:8080` publishes the port on all host interfaces, so do not expose it to the public internet as-is. See [AUDIT_GUIDE.en.md](AUDIT_GUIDE.en.md#decision-permissions-and-backup) for details.

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| Model check failed: credentials rejected | Check `api_key`. |
| Model check failed: model not found | Check that `model` is the name as it exists on that endpoint. |
| Model check failed: endpoint unreachable | Check `base_url`, the network, and proxies; in Docker use `host.docker.internal`. |
| Model check timed out | The endpoint responds slowly; for self-hosted models check GPU memory and concurrency, or switch to a smaller model. |
| Recommendation truncated | The model output hit the token limit before finishing: raise `models.extract.max_tokens` or disable thinking mode and retry, or just use the domain presets. |
| Preview says there are no documents available for the build | Go back to "Import documents" to upload or sync documents. |
| Preview says Git is required | Set `git_snapshots` to `true`; published domain profiles need Git snapshots. |
| Build fails saying the snapshot does not exist | The corpus snapshot of the published version has been cleaned up, so the incremental build has no baseline: trigger a Full build manually. |
| Saving settings failed: the sample workspace is read-only | Settings cannot be changed when started with `serve --demo`; start your own workspace with `config.yaml`. |
| Saving settings failed: the file is read-only | The Docker read-only mount, or file permissions; edit the file on the host and restart. |
| The local model returns 502 | macOS system proxy; `export NO_PROXY=127.0.0.1,localhost`. |
| `docker compose up --build` times out fetching the base images (`DeadlineExceeded`) | Docker Hub cannot be reached, or Docker's credential helper does not answer. Retry once it is reachable, or let Docker Desktop use your proxy; pulling `python:3.12-slim` and `node:22-alpine` first with `docker pull` lets the build use the local images. |

Every error shown on the page carries a stable error code (for example `model.unreachable`, `discovery.truncated`, `build.snapshot_missing`) with its own description in the Chinese and English UIs; older clients and tools that do not read error codes still see the original message.

## Running the tests

```bash
# Backend offline tests (FakeLLM, no GPU)
python -m pytest -v

# Frontend unit tests (no browser needed)
pnpm --dir web test

# Frontend type check, build and Astryx checks
pnpm --dir web run build
pnpm --dir web exec astryx doctor --built dist
```

## Next steps

- [CONFIGURATION.en.md](CONFIGURATION.en.md): every configuration item, domains, prompts, image transcription, and run retention.
- [AUDIT_GUIDE.en.md](AUDIT_GUIDE.en.md): document conflict checks, decisions, permissions, and backup.
- [INTEGRATIONS.en.md](INTEGRATIONS.en.md): MCP, the Feishu Q&A bot, Slack, and event notifications.
- [FEATURES.md](FEATURES.md#english): the complete list of capabilities and not-yet-delivered items.
