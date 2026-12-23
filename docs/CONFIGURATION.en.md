# Configuration guide

[中文](CONFIGURATION.md) · [English](CONFIGURATION.en.md) · [Back to README](../README.en.md)

Configuration comes from three places; in priority order from low to high: **built-in defaults < `config.yaml` < environment variables**. For installation and your first build see [GETTING_STARTED.en.md](GETTING_STARTED.en.md); for channels, notifications and MCP see [INTEGRATIONS.en.md](INTEGRATIONS.en.md).

<a id="自定义配置"></a>

## The configuration file and environment variables

Pass a file with `-c`, or set `KW_CONFIG`:

```bash
python -m kwiki -c config.yaml serve --port 8080
```

<a id="环境变量"></a>

### Environment variables

Environment variables use the `KW_` prefix:

| Form | Effect |
| --- | --- |
| `KW_<CONFIG NAME IN UPPERCASE>`, e.g. `KW_MAX_CONCURRENCY`, `KW_QA_STREAM`, `KW_LANGUAGE` | Overrides the scalar of the same name in `config.yaml`. Booleans accept `1`, `true`, `yes`, `on`. |
| `KW_BASE_URL`, `KW_MODEL`, `KW_API_KEY` | Override the endpoint, model name and API key of `default_model`. |
| `KW_MODEL_<ROLE>`, `KW_BASE_URL_<ROLE>`, e.g. `KW_MODEL_QA` | Override the model or endpoint for one role (`extract`, `resolve`, `analyze`, `organize`, `qa`, `vision`). |
| `KW_ENTITY_TYPES` | Overrides `entity_types`. |
| `KW_MAX_STEPS` and friends | Override the matching entries in `limits`. |
| `KW_CONFIG`, `KW_PROMPTS_DIR`, `KW_PUBLIC_URL`, `KW_MCP_TOKEN`, `KW_MCP_OPERATE_TOKEN`, `KW_ADMIN_TOKEN`, `KW_AUDIT_TOKENS`, `KW_FEISHU_BOT` | File locations, the prompt directory and the various tokens; tokens provided by the environment are read-only on the page. |

If `python-dotenv` is installed, a `.env` file in the working directory is read as well; real environment variables take precedence.

## Configuration reference

Use [`config.example.yaml`](../config.example.yaml) as a template; every entry can be omitted.

### Paths

| Option | Default | Description |
| --- | --- | --- |
| `workspace` | `workspace` | The workspace. It contains `raw/` (original documents), `data_room/` (converted documents and batches), `wiki/` (the generated knowledge base, a Git repository), `runs/` (run records) and `audit/` (decision records). **Can only be set at startup.** |
| `raw_dir` | `workspace/raw` | The directory of original documents. **Can only be set at startup.** |
| `prompts_dir` | none | Custom prompt directory; once a domain is chosen the default is `workspace/prompts`. **Can only be set at startup.** |

### Batching and concurrency

| Option | Default | Description |
| --- | --- | --- |
| `batch_tokens` | `22000` | Target number of tokens per batch; 15000~30000 recommended. |
| `chars_per_token` | `2.0` | Rough conversion: Chinese is about 1.5~2.0 characters per token, English about 3.5 characters per token. |
| `max_concurrency` | `3` | How many agent tasks run at the same time; tune it to VRAM and the KV cache; 2~4 recommended. |
| `retries` | `1` | Number of retries after an extraction or analysis failure. |
| `abort_on_analyzer_failure` | `false` | Whether to abort the whole build when the analysis stage fails; by default the failure is logged and the build continues. Extraction failures still abort after retries. |
| `resolve_limit` | `10` | How many open questions the resolve stage processes per pass. |
| `concurrency_mode` | `overlay` | Only `overlay` is implemented for now; `shared_lock` is a reserved value. |

### Versioning and retention

| Option | Default | Description |
| --- | --- | --- |
| `git_snapshots` | `true` | Every publication leaves a Git commit in `workspace/wiki`. A published domain profile needs it. |
| `runs_retention` | `20` | For the most recent N runs, the staging area, the corpus snapshot and the execution trace are kept; older runs keep only small files such as reports. Corpus snapshots belonging to published versions are not cleaned up. |

### Language and content

| Option | Default | Description |
| --- | --- | --- |
| `language` | `zh` | Set `en` for English recommendations, generated prose and index headings. Built-in domain labels follow the build language. Custom labels and source quotes stay as written. The workbench language is independent. |
| `profile`, `profile_version` | none, `1` | The built-in domains, see below. With nothing chosen, the original engineering types apply. |
| `domain_context` | none | Extra description appended after the domain background, about your own documents. |
| `entity_types` | 10 engineering types | A `type: description` mapping, a list, or a string separated by `\|` or `,`. When set, it overrides the domain's type set. |
| `strict_entity_types` | `true` | Before an entity page is written, `metadata.type` is strictly checked against the list; if the check fails, the write is rejected and the model is asked to correct it. |
| `transcribe_images` | `true` | Images in documents are handed to a multimodal model for transcription; if the default model is not multimodal, configure `models.vision` or set this to `false`. |
| `max_images_per_doc` | `50` | Maximum number of images transcribed per document; images beyond that are marked as not transcribed. |
| `prompts_dir` | none | See "Custom prompt directory". |

### Ask with sources

| Option | Default | Description |
| --- | --- | --- |
| `qa_stream` | `true` | Pushes output while it is generated. Falls back automatically to a single response when the endpoint does not support streaming, and remembers that. |
| `qa_concurrency` | `4` | How many questions are answered at the same time; the rest queue in arrival order. Web, Feishu, Slack and MCP share one queue. |
| `qa_history_turns` | `5` | How many recent turns of questions and answers are included with a follow-up, only so references can be understood. |
| `qa_history_chars` | `20000` | Total character cap on the included history; when exceeded, turns are dropped starting from the earliest. |
| `qa_retrieve` | `true` | Before a question is answered, the wiki is searched using its wording, and matched original sentences are attached under the question as candidates. |

### Models

| Option | Default | Description |
| --- | --- | --- |
| `default_model.base_url` | `http://localhost:8000/v1` | An OpenAI-compatible endpoint. |
| `default_model.api_key` | `EMPTY` | |
| `default_model.model` | `qwen3-32b` | |
| `default_model.temperature` | `0.2` | |
| `default_model.max_tokens` | `4096` | Raise it when recommendations come back truncated. |
| `default_model.timeout_s` | `600` | |
| `default_model.extra_body` | none | For example `chat_template_kwargs.enable_thinking: false`. |
| `models.<role>` | empty | Overrides any of the fields above for one role; the example sets a larger `max_tokens` for `resolve`, `organize` and `vision`. |

### Limits (`limits`)

`max_steps: 40` (tool-call rounds for a single task; running out of them counts as a failure), `repeat_threshold: 3`, `max_json_errors: 2`, `tool_result_max_chars: 12000`, `context_budget_chars: 140000`, `keep_recent_tool_results: 6`.

### Sync, channels, notifications and MCP

`sync`, `channels`, `notifications`, `feishu_bot`, `public_url`, `mcp_token`, `mcp_operate_token` are explained item by item in [INTEGRATIONS.en.md](INTEGRATIONS.en.md).

<a id="1-自定义实体类型与强校验"></a>

## Domain profiles

### The four built-in domains

| Domain | Id | Entity types | Relations |
| --- | --- | --- | --- |
| General knowledge | `general` | topic, person, organization, work, event, place | related_to, created_by |
| Personal reading | `personal` | topic, person, work, note | comments_on, created_by |
| Academic research | `research` | topic, paper, person, method, dataset, study | authored_by, uses_method, uses_dataset |
| Software engineering | `engineering` | system, service, module, feature, api, data_model, decision, team, person, milestone | contains, calls, maintained_by |

Each one is a versioned `profiles/<id>/profile.yaml` containing a title, background, types, relations, rules and example questions.

### Choosing a domain

```yaml
profile: personal
profile_version: 1
```

An `entity_types` or `domain_context` written explicitly in `config.yaml` replaces the corresponding part of the domain; when you remove a type, the relations and templates that depend on it are removed with it. See [`examples/engineering_config.yaml`](../examples/engineering_config.yaml) for an example.

An existing knowledge base without a chosen domain keeps its original behavior. Changing the domain of an existing knowledge base requires a preview first and then confirming the publication:

```bash
python -m kwiki -c config.yaml profile preview --profile research
python -m kwiki -c config.yaml profile apply --preview-id <preview id>
```

When the preview lists old types to be removed, review the impact first, then confirm with `--archive-removed-types` so the old pages are preserved in historical Git versions. A command-line exit code of `0` means done, `2` means blocked or failed.

### Confirming structure in the wizard

Step four of the "Create knowledge base" wizard lets you recommend types and relations from the selected documents:

- Up to 12 documents and 12,000 characters are sampled and sent to the extraction model (temperature 0).
- At most 8 new types, 8 relations and 24 pieces of evidence are recommended; each piece of evidence carries a quote from the original document and must appear verbatim in the sample.
- It only adds, never replaces the presets; recommendations are merged into the type and relation text boxes, and any line can still be deleted or rewritten.
- After the documents or the model configuration change, recommendations are marked stale; you then need to recommend again or restore the structure from before the recommendation.

The chosen domain and a summary of the effective prompts are saved with the wiki's Git versions. Entity page editing, protection against manual edits and multiple knowledge spaces are still later phases; see [通用化方案](通用化改造方案.md) and [实施进度](通用化/实施进度.md).

### What the preview blocks

| Blocker | Meaning |
| --- | --- |
| The domain and the explicit configuration disagree | Values in the draft differ from `entity_types` etc. written explicitly in `config.yaml`: change the advanced configuration, or keep the same values in the draft. |
| The domain configuration is invalid | Fix the configuration first. |
| Recommendations are stale or still in progress | Recommend again, or restore the structure from before the recommendation. |
| No documents to build from | Import documents first. |
| Git is required | Set `git_snapshots` to `true`. |

### Translations

The built-in domains ship English translations of their titles, type descriptions and example questions in `profiles/<id>/i18n/en.yaml`, keyed by stable ids. Switching the interface to English only changes what is displayed; in the wizard only the lines you changed are written back to the draft, unchanged lines keep the text they had when saved.

<a id="2-自定义-prompt-目录支持按文件局部覆盖"></a>

## Custom prompt directory

English domain builds use the [English page schema](../prompts/common/en/wiki_schema.md) and [English extraction rules](../prompts/common/en/extract_rules.md). Your overrides of the same names take precedence. When upgrading an existing English wiki, preview and approve rule changes under **Domain & structure** before rebuilding. A change of interface language leaves published pages untouched.

Set `prompts_dir: my_prompts` in `config.yaml` (or the environment variable `KW_PROMPTS_DIR`), put the `.md` files you want to change into it, and the rest falls back to the built-in `prompts/` automatically. The notes appended after the QA prompt for follow-up questions come from `qa_history.md` and can be overridden the same way.

Built-in files: `steering.md`, `extract_rules.md`, `wiki_schema.md`, `extractor_system.md`, `analyzer_system.md`, `resolver_system.md`, `organizer_system.md`, `qa_system.md`, `qa_history.md`, `incremental_update.md`, `incremental_diff_patch.md`, `prune_deleted.md`, `image_transcription.md`, `language_zh.md`, `language_en.md`, `_workspace.md`.

Once a domain is chosen, its rules are appended after `extract_rules`, `steering` and `qa_system`. When you override `qa_system.md` with your own `prompts_dir`, retrieval candidates are still attached under the question, but the built-in prompt's guidance — look at the candidates first, verify against the original document, and no candidates does not mean it is missing from the knowledge base — is not included; if you need it, write it into your own version following the built-in template.

The effective prompt versions are saved with the publication record: reading and Q&A use the version from publication time; if the summary of an override file does not match the publication, an error is raised and you need to restore the corresponding version or publish an update.

<a id="3-图片转写与运行保留"></a>

## Image transcription and run retention

```yaml
# Image transcription: scans, diagrams, screenshots and charts are sent to models.vision and come back
# as text at the place they were in the original. Pictures that could not be transcribed are listed in the
# [extraction notes] at the top of the document and marked in the corpus list; nothing is lost silently.
transcribe_images: true
max_images_per_doc: 50

models:
  vision:
    model: qwen2.5-vl-7b-instruct   # a multimodal model; when not set, default_model is used

# Run retention: the most recent 20 runs keep their staging area, corpus snapshot and transcripts; older
# runs keep only small files such as reports. The corpus snapshot of the published version is never cleaned
# up. After a build, batch folders and drafts are deleted at once.
runs_retention: 20
```

A build task that gets truncated at the tool-call step limit (`limits.max_steps`) is treated as a failure: if it still happens after retries, the publication is aborted. After raising the step count or lowering `batch_tokens`, clicking "Resume" re-runs only the affected batches.

An incremental build needs the corpus snapshot of a published version as its baseline. After rolling back to a version whose snapshot has been cleaned up, the service tells you to start a full build manually.

<a id="4-溯源问答"></a>

## Ask with sources settings

```yaml
# The answer is pushed to the page as it is written. When the endpoint cannot stream (or cannot stream tool
# calls), the service falls back to a single response, remembers, and does not try again. The build always
# runs without streaming and is not affected.
qa_stream: true
# Questions answered at once. Further requests queue in arrival order; the page shows "Queued: N questions
# ahead of this one".
qa_concurrency: 4
# Follow-ups carry the last few turns so the model understands references such as "it" or "the second one";
# above qa_history_chars the oldest turns are dropped first. History lives only in the browser and travels
# with the request; the server stores none. A question pins the wiki and the decisions in effect at that moment.
qa_history_turns: 5
qa_history_chars: 20000
# Before a question, wiki/ is searched by the wording of the question and the most relevant lines (with path
# and line number) are attached under it as candidates; the answering agent reads from around them and
# verifies in the original. With few or no candidates it starts from wiki/_index.md as before. Off: no
# search, and the agent starts from the index.
qa_retrieve: true
```

**The retrieval before a question** is purely lexical and needs neither a model nor a vector store: Chinese is matched by two-character fragments, English and identifiers by whole words and their split parts (`order-service` is also found by `order` and `service`), ranked by BM25, with at most two candidates per page shown first. Keyword questions such as aliases, error codes, API paths and configuration keys, as well as conversational phrasings whose wording is close to the knowledge base, land directly on the right line; the first `wiki_search` entry in the page's "Retrieval trace" is this step. It matches literals only: when a question is phrased differently or its wording does not line up with the knowledge base, retrieval can come up empty, and the agent then falls back to reading the index as before — so empty candidates do not mean the knowledge base lacks the topic. Retrieval is only accurate when the page's name and aliases are written out in full (`name`, `aliases`). After changing `qa_retrieve` just ask again, no restart needed; the web, the Feishu Q&A bot and MCP all use the same mechanism; with `--json` on the command line, the `leads` in the output are the candidates retrieved for that question.

Conversation history is kept only in the current browser (the last 20 turns) and is lost when you switch devices or clear site data. When an answer fails, the error is shown and a "Retry" is offered; while an answer is being generated you can "Stop" at any time.

Locating the passage when you click a citation is heuristic (matching numbers, dates, identifiers and Chinese word fragments), and sentences in the wiki are the model's paraphrase, so it does not succeed every time; when it cannot, the source drawer says so explicitly and highlights by keyword instead.

<a id="5-在页面上改配置"></a>

## Changing configuration on the page

The "Settings & prompts" page edits the raw text of `config.yaml`: comments, layout and order are preserved as they are, saving touches only the lines you changed, and no restart is needed.

- Secrets (`api_key`, `app_secret`, `verification_token`, `mcp_token`, `mcp_operate_token`) are displayed as `'********'`; leave that value untouched and the original one keeps being used; to change a secret, type the new one in its place. The mask must be written as a quoted `'********'`.
- Before saving, the whole configuration is validated; if it fails, nothing is written and the offending line number is pointed out.
- Before writing, the previous version is kept as `config.yaml.bak` in the same directory (only the latest copy is kept; it contains secrets, do not commit it to the repository).
- After saving, the scheduler, the Feishu Q&A bot and the channels reconnect with the new configuration; if applying fails, the file is rolled back and the previous running state is kept.
- `workspace`, `raw_dir` and `prompts_dir` cannot be changed on the page: they decide where the service reads its data from, changing them requires a restart, so edit the file directly.
- Tokens and addresses provided by environment variables are read-only on the page.
- The workspace configuration of the built-in sample is read-only.

Every admin operation is recorded in `workspace/audit/admin.jsonl` (operator, action, target, result; no credentials).
