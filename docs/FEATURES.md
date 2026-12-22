# 功能清单 · Feature list

[English](#english) · [中文](#功能清单)

这份清单盘点 `codex/general-wiki` 分支当前的代码：哪些能力可以直接使用，哪些需要先连接模型或配置凭据，哪些仍在计划中。README 与两份入门指南的措辞都以它为准。

状态图例 / Status key：

| 图例 | 含义 | Meaning |
| --- | --- | --- |
| ✅ | 开箱可用，不需要模型 | Works as installed, no model needed |
| ◐ | 需要连接 OpenAI 兼容模型 | Needs an OpenAI-compatible model |
| ◑ | 需要配置（凭据、令牌或平台应用） | Needs configuration: credentials, a token or a platform app |
| ⚠ | 有明确边界，见说明 | Has a stated limit, see the note |
| ✗ | 尚未交付 | Not delivered yet |

## 功能清单

### 创建知识库

| 能力 | 状态 | 说明 |
| --- | --- | --- |
| 四种内置领域配置：通用知识、个人阅读、学术研究、技术研发 | ✅ | `general`、`personal`、`research`、`engineering`，位于 `profiles/`，带版本号。 |
| 创建向导：模型连接 → 选择领域 → 导入资料 → 确认结构 | ✅ | 页面本身不需要模型；最后的构建需要。 |
| 模型检测 | ◐ | 发送一段样例文本和一次工具调用探测（45 秒超时），不读取你的文档；图片与流式能力不检测。 |
| 按资料推荐实体类型与关系，并给出原文证据 | ◐ | 最多抽样 12 篇、12,000 字符；最多推荐 8 个类型、8 个关系、24 条证据，每条引文必须逐字出现在样本里；只能新增，不能替换预设。 |
| 导入本地文档：PDF、Word、Markdown、纯文本、Excel、PPT、邮件、CSV | ◐ | 预处理与分批不需要模型，后续构建需要。 |
| 图片转写（扫描页、架构图、截图） | ◑ | 需要多模态模型（`models.vision`）；没有时设 `transcribe_images: false`。 |
| 飞书文档同步（知识库、文件夹、文档列表） | ◑ | 需要飞书应用凭据；可先预览变更（dry run）。 |
| 编辑类型与关系，带格式校验 | ✅ | 每行 `ID: 说明`、`ID: 来源类型 -> 目标类型`；移除类型时一并清理依赖它的关系和模板。 |
| 构建预览：资料数、预计输入 Token、影响页面、将移除的类型、阻塞项 | ✅ | 预览不调用模型。 |
| 五阶段构建：提取 → 消歧 → 分析 → 整理 → 发布 | ◐ | 在独立的 `git worktree` 中异步运行，期间线上问答不中断；支持取消和从暂存区恢复。 |
| 文档级增量构建 | ◐ | 只处理新增、修改、删除的文档；Diff-only 轻量路径默认关闭（`incremental_diff_only`）。 |
| 调整已有库的领域 | ◐ | 先预览、再确认发布；规则变化会触发全量构建。 |
| CLI：`preprocess`、`build`、`query`、`lint`、`profile preview/apply`、`serve` | ✅ | `python -m kwiki --help`。 |

### 浏览与追溯

| 能力 | 状态 | 说明 |
| --- | --- | --- |
| 关联的 Markdown 知识页：`_index.md`、`SKILL.md`、实体页、关系页、风险清单、待解问题 | ✅ | 发布在工作区的 `wiki/` 目录，可以直接阅读和编辑器打开。 |
| 知识空间：推荐入口、实体与类型统计、冲突提及 | ✅ | |
| 搜索（词法，BM25） | ✅ | 按标题、别名与正文命中定位到行；不需要向量库。 |
| 局部关系图与全屏图谱 | ✅ | 局部 1–2 跳；全屏 1–3 跳，最多 60 个节点。 |
| 页面引用、反向链接、来源文档列表 | ✅ | |
| 原文抽屉：定位 Wiki 句子在原文中的段落 | ✅ | 定位是启发式的；定位不到时明确提示并按关键词高亮。 |
| Git 版本历史、逐行 Diff、回滚 | ✅ | 每次发布留下一个提交；回滚生成新的提交。 |
| 两套预构建示例：研发（中文）与阅读笔记（英文） | ✅ | 不需要模型；阅读笔记示例为按构建格式手工编写，见 `examples/reading_workspace/README.md`。 |
| 中英双语工作台 | ✅ | 每位读者自行选择，偏好保存在浏览器；切换不写回草稿、不触发重建。 |
| 构建语言 `zh` / `en` | ◐ | 决定规则提示词、推荐用语与默认译文；工作台语言与之无关。 |

### 带出处的问答

| 能力 | 状态 | 说明 |
| --- | --- | --- |
| 只读问答：先检索候选原句，再由 Agent 在本地快照里阅读核实 | ◐ | Agent 只用 `list_dir`、`read_file`、`grep_search` 三个只读工具。 |
| 每条结论附原始文档出处，可点开原文 | ◐ | |
| 追问 | ◐ | 历史只保存在浏览器（网页）或进程内存（机器人、MCP），服务端不存储。 |
| 缺少依据时明确提示「知识库中未收录」/ "Not in the wiki" | ◐ | MCP 的 `unanswered` 字段与两种语言的前缀一致。 |
| 流式输出、并发上限与排队 | ◐ | 端点不支持流式时自动回退为一次性返回。 |
| 读取已生效的团队裁决，无需重建 | ◐ | |

### 团队审计与决策

| 能力 | 状态 | 说明 |
| --- | --- | --- |
| 跨文档冲突议题（去重）、发布变化（新增、证据变化、再次出现、已消除、本版未检出） | ✅ | 基于已发布的 Wiki 计算。 |
| 裁决、确认、重新打开，决策时间线 | ✅ | 证据变化或回滚后旧裁决标记为待复核。 |
| 草稿体检：示例回放 | ✅ | 每个示例回放自己的草稿：研发示例在两种界面下都可回放，英文阅读笔记示例从英文界面回放。 |
| 草稿体检：仅检索证据 | ✅ | 不调用模型；需要已发布的知识库。 |
| 草稿体检：实时判断 | ◐ | 草稿片段与候选证据会发送到问答模型。 |
| 裁决令牌 `KW_AUDIT_TOKENS`、维护者令牌 `KW_ADMIN_TOKEN` | ✅ | 本机回环地址访问时免令牌。 |
| 英文示例的审计回放 | ✅ | 阅读笔记示例自己的英文草稿，引文按示例原文现场定位；英文界面「检查一份新文档」里点「Try the sample draft」。 |
| 英文界面的议题列表与裁决 | ⚠ | 演示模式下列表、详情和裁决来自研发示例（中文内容），页面上有说明；阅读笔记示例的冲突提及打开它自己的 escalations 页。 |

### 集成

| 能力 | 状态 | 说明 |
| --- | --- | --- |
| MCP 服务（Streamable HTTP，`/mcp`）：提问、检索、读页、冲突、状态、构建、同步 | ◑ | 需要 `mcp_token`（只读）或 `mcp_operate_token`（可构建）。 |
| 飞书问答机器人（私聊，长连接） | ◑ | 复用 `sync.feishu` 的应用凭据；不回答群聊。 |
| Slack 渠道（Socket Mode） | ◑ | 需要 `pip install "slack-bolt>=1.20,<2"`；私聊默认回答，@ 提及需配置允许的工作区与频道。 |
| 事件通知：飞书私聊卡片、签名 Webhook | ◑ | 新增冲突、裁决待复核、构建失败；目标在部署侧登记；不经过模型。 |
| REST API | ✅ | 见 `kwiki/server.py` 的路由。 |
| 钉钉、企微、Discord、Teams | ✗ | 可按 `CHANNEL_ADAPTER_GUIDE.md` 自行编写适配器；仓库未内置。 |
| Dify、n8n 等工作流平台 | ◑ | 通过 MCP 端点或 `/api/query` 接入。 |

### 部署与运行

| 能力 | 状态 | 说明 |
| --- | --- | --- |
| 本机运行（Python 3.11+、Node.js 22.13+、pnpm、Git） | ✅ | |
| Docker Compose | ✅ | 默认启动内置示例；挂载的 `config.yaml` 为只读。2026-12-22 在干净副本上实测通过（Apple 芯片 Mac）。 |
| 任意 OpenAI 兼容端点：vLLM、SGLang、Ollama 等 | ◑ | 需要开启工具调用（`--enable-auto-tool-choice` 与对应的 `--tool-call-parser`）。 |
| 页面编辑配置（保留注释与顺序、掩码密钥、自动备份） | ✅ | 示例工作区只读。 |
| 自定义 Prompt（按文件覆盖） | ✅ | 生效版本随 Wiki 的 Git 版本保存。 |
| 运行保留策略 `runs_retention` | ✅ | 已发布版本的语料快照不清理。 |
| 离线测试（FakeLLM） | ✅ | `python -m pytest`、`pnpm --dir web test`。 |

### 尚未交付

- 结构化实体首页模板与模板编辑（G3）。
- 人工修改保护与智能合并（G4）。
- 多个独立知识空间与可分享的领域包（G6）。
- 完整的权限体系与多租户部署；当前只有维护者令牌与裁决令牌，其余接口靠反向代理保护。
- 跨领域的真实模型质量、来源支持率与成本评测；现有数字为参考估算，见 `BENCHMARKS.md`。
- 十万篇级低密度归档检索（更适合全文检索或向量 RAG）。

### 代码在哪个分支

| 分支 | 内容 |
| --- | --- |
| `codex/general-wiki` | 当前完整的通用化版本（领域配置、创建向导、双语工作台、两套示例）。预发布版的安装说明指向这里。 |
| `feat/team-daily-kb` | 已合入 PR #3（2026-12-20），比上一分支少最近 6 个提交（创建向导与领域配置等）。 |
| `main` | GitHub 默认分支，停留在通用化之前的版本。正式发布前需要把默认分支切到承载当前版本的分支或标签。 |

## English

This list is an inventory of the `codex/general-wiki` branch as the code stands today: what works as installed, what needs a model or credentials first, and what is still planned. The READMEs and the getting-started guides word their claims from it.

### Creating a knowledge base

| Capability | Status | Notes |
| --- | --- | --- |
| Four built-in domain profiles: general, personal reading, academic research, software engineering | ✅ | `general`, `personal`, `research`, `engineering` under `profiles/`, each versioned. |
| Setup wizard: model connection → choose domain → import documents → confirm structure | ✅ | The wizard itself needs no model; the build at the end does. |
| Model check | ◐ | Sends a sample text and one tool-call probe (45 s timeout) and never reads your documents; images and streaming are not checked. |
| Recommendation of entity types and relations from your documents, with verbatim evidence | ◐ | Samples at most 12 documents and 12,000 characters; proposes at most 8 types, 8 relations and 24 evidence items; adds to the preset, never replaces it. |
| Local documents: PDF, Word, Markdown, plain text, Excel, PPT, email, CSV | ◐ | Conversion and batching need no model; the build does. |
| Image transcription (scans, diagrams, screenshots) | ◑ | Needs a multimodal model (`models.vision`); otherwise set `transcribe_images: false`. |
| Feishu document sync (wiki spaces, folders, document lists) | ◑ | Needs a Feishu app; changes can be previewed first (dry run). |
| Editing types and relations with validation | ✅ | One `ID: description` or `ID: source types -> target types` per line; removing a type drops the relations and templates that depend on it. |
| Build preview: documents, estimated input tokens, affected pages, removed types, blockers | ✅ | The preview calls no model. |
| Five-stage build: extract → resolve → analyze → organize → publish | ◐ | Runs asynchronously in its own `git worktree`; live Q&A is not interrupted; supports cancel and resume from the staging area. |
| Document-level incremental build | ◐ | Only added, modified and deleted documents are processed; the lighter Diff-only path is off by default (`incremental_diff_only`). |
| Changing the domain of an existing knowledge base | ◐ | Preview, then confirm; a change of rules triggers a full build. |
| CLI: `preprocess`, `build`, `query`, `lint`, `profile preview/apply`, `serve` | ✅ | `python -m kwiki --help`. |

### Browsing and tracing

| Capability | Status | Notes |
| --- | --- | --- |
| Connected Markdown pages: `_index.md`, `SKILL.md`, entities, relations, escalations, open questions | ✅ | Published in the workspace's `wiki/` folder; readable with any editor. |
| Knowledge space: recommended entries, entity and type counts, conflict mentions | ✅ | |
| Search (lexical, BM25) | ✅ | Finds titles, aliases and text, down to the line; no vector store. |
| Local graph and full graph | ✅ | Local 1–2 hops; full graph 1–3 hops, up to 60 nodes. |
| Page links, backlinks, source document list | ✅ | |
| Source drawer: locates the wiki sentence in the original document | ✅ | Locating is heuristic; when it fails the drawer says so and highlights by keyword. |
| Git version history, line diff, rollback | ✅ | Each publication is a commit; a rollback is a new commit. |
| Two pre-built samples: engineering (Chinese) and reading notes (English) | ✅ | No model needed; the reading sample was written by hand in the build layout, see `examples/reading_workspace/README.md`. |
| Workbench in Chinese and English | ✅ | Each reader's own choice, kept in the browser; switching writes nothing back and starts no build. |
| Build language `zh` / `en` | ◐ | Sets the rule prompts, the recommendation wording and the default translations; the workbench language is independent of it. |

### Answers with sources

| Capability | Status | Notes |
| --- | --- | --- |
| Read-only Q&A: candidate sentences are retrieved first, then an agent reads and checks them in local snapshots | ◐ | The agent has three read-only tools: `list_dir`, `read_file`, `grep_search`. |
| Every conclusion carries its source document; click to open the original | ◐ | |
| Follow-up questions | ◐ | History lives in the browser (web) or process memory (bots, MCP); the service stores none. |
| "Not in the wiki" / 「知识库中未收录」 when the knowledge base holds no evidence | ◐ | The MCP `unanswered` flag agrees with both phrases. |
| Streaming, a concurrency limit and a queue | ◐ | Falls back to a single response when the endpoint cannot stream. |
| Reads the team's effective decisions with no rebuild | ◐ | |

### Team audit and decisions

| Capability | Status | Notes |
| --- | --- | --- |
| Deduplicated conflict issues and release changes (added, evidence changed, returned, resolved, not detected) | ✅ | Computed from the published wiki. |
| Decisions, acknowledgements, reopening, a decision timeline | ✅ | After evidence changes or a rollback, an old decision is marked for review. |
| Draft check: sample replay | ✅ | Each sample replays its own draft: the engineering sample from either interface, the reading-notes sample from the English one. |
| Draft check: retrieve evidence only | ✅ | Calls no model; needs a published knowledge base. |
| Draft check: live check | ◐ | Draft passages and candidate evidence are sent to the Q&A model. |
| Decision tokens `KW_AUDIT_TOKENS`, maintainer token `KW_ADMIN_TOKEN` | ✅ | No token needed from the machine itself over loopback. |
| An English sample for the audit replay | ✅ | The reading-notes sample's own English draft, its quotes located live in the sample's documents; "Try the sample draft" under Audit a new document in the English interface. |
| The conflicts list and decisions in the English interface | ⚠ | Under the demo they are the engineering sample's (Chinese content), as the page says; the reading-notes sample's conflict mentions open its own escalations page. |

### Integrations

| Capability | Status | Notes |
| --- | --- | --- |
| MCP server (Streamable HTTP, `/mcp`): ask, search, read, conflicts, status, build, sync | ◑ | Needs `mcp_token` (read) or `mcp_operate_token` (build). |
| Feishu Q&A bot (direct messages, long connection) | ◑ | Reuses the `sync.feishu` app credentials; does not answer in groups. |
| Slack channel (Socket Mode) | ◑ | Needs `pip install "slack-bolt>=1.20,<2"`; direct messages by default, mentions need allowed workspaces and channels. |
| Event notifications: Feishu direct-message card, signed webhook | ◑ | New conflict, decision to review, failed build; targets are registered on the deployment side; nothing goes through a model. |
| REST API | ✅ | See the routes in `kwiki/server.py`. |
| DingTalk, WeCom, Discord, Teams | ✗ | Write your own adapter with `CHANNEL_ADAPTER_GUIDE.en.md`; none ships in the repository. |
| Workflow platforms such as Dify and n8n | ◑ | Through the MCP endpoint or `/api/query`. |

### Deployment and operation

| Capability | Status | Notes |
| --- | --- | --- |
| Local run (Python 3.11+, Node.js 22.13+, pnpm, Git) | ✅ | |
| Docker Compose | ✅ | Starts the built-in sample by default; the mounted `config.yaml` is read-only. Confirmed on a clean copy on 2026-12-22 (Apple-silicon Mac). |
| Any OpenAI-compatible endpoint: vLLM, SGLang, Ollama and others | ◑ | Tool calls must be on (`--enable-auto-tool-choice` with the matching `--tool-call-parser`). |
| Editing the configuration on the page (comments and order kept, secrets masked, automatic backup) | ✅ | The sample workspace is read-only. |
| Custom prompts (override file by file) | ✅ | The version in effect is stored with the wiki's Git revision. |
| Run retention (`runs_retention`) | ✅ | Corpus snapshots of published versions are never pruned. |
| Offline tests (FakeLLM) | ✅ | `python -m pytest`, `pnpm --dir web test`. |

### Not delivered yet

- Structured entity homepages and a template editor (G3).
- Protection of hand edits and smart merges (G4).
- Several independent knowledge spaces and shareable domain packages (G6).
- A full permission system and multi-tenant deployment; there are only a maintainer token and decision tokens today, and the other endpoints rely on a reverse proxy.
- Real-model quality, source-support and cost evaluations across domains; the current figures are estimates, see `BENCHMARKS.md`.
- Archive search over hundreds of thousands of sparse documents (better served by full-text search or vector RAG).

### Which branch holds the code

| Branch | What it holds |
| --- | --- |
| `codex/general-wiki` | The complete general-purpose version (domain profiles, setup wizard, bilingual workbench, two samples). Pre-release install instructions point here. |
| `feat/team-daily-kb` | PR #3 was merged into it (2026-12-20); it lacks the last 6 commits of the branch above (the setup wizard and domain profiles, among others). |
| `main` | GitHub's default branch, still at the version before the generalization. Before a public release the default branch has to move to the branch or tag that holds the current version. |
