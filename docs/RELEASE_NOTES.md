# 发布说明草案与仓库首页建议

[English](#english) · [中文](#中文)

这是 R5 的草案：发布说明、GitHub About/Topics 与分享预览图。正式发布前，先完成下面「发布前要补齐」一节里的事项。

## 中文

### 发布说明（草案）· 通用化知识库版本

将散落的文档、笔记和论文整理成可追溯、可探索、持续更新的 AI 知识库。这一版把 knowledge-wiki-se 从研发技术文档库扩展为通用知识库，并交付中英双语工作台。

**新功能**

- **四种内置领域**：通用知识、个人阅读、学术研究、技术研发，各带实体类型、关系、规则与示例问题，按版本管理。
- **创建向导**：连接并检测模型 → 选择领域 → 导入资料 → 确认结构。可以按选中的资料推荐类型和关系，每条证据带逐字引文；发布前有构建预览与阻塞项说明。
- **中英双语工作台**：每位读者自行选择界面语言，首次按浏览器语言，偏好保存在浏览器；切换时保留当前页面与未提交的输入。日期、数字、单复数和时长按语言格式化。
- **两套预构建示例**：中文的研发资料示例，英文的阅读笔记示例。不接模型即可检索、浏览图谱、点开出处。
- **稳定的错误码**：模型检测、推荐失败、预览阻塞、权限与构建失败都带 `code` 与 `params`，界面按语言解释原因；原有消息保留给旧客户端和 MCP。
- **英文问答缺证据提示**："Not in the wiki"，与中文「知识库中未收录」在网页、机器人和 MCP 的 `unanswered` 上保持一致。
- **知识空间按语言展示示例**：内置示例下，中文界面看研发示例，英文界面看阅读笔记示例。
- **英文审计回放**：英文界面里回放阅读笔记示例自己的草稿，结论、理由和引文都是英文，引文按示例原文现场定位；中文研发回放保留独立入口。

**文档**

- 重写中文 README 并新增完整英文版，默认 `README.md` 为英文，中文为 `README.zh-CN.md`；长配置与操作说明拆到 `docs/` 下的入门、配置、审计、集成四份指南（中英各一份）与评测说明。
- 新增双语功能清单 `docs/FEATURES.md`，区分可用、需模型、需配置与尚未交付。

**升级说明**

- 代码已合入默认分支 `main`（PR #4）；直接 `git clone https://github.com/RCliang/knowledge-wiki-se.git` 即可。
- 已有知识库未选择领域时保持原有行为；调整领域需要先预览再确认。
- 前端依赖的安装固定用 pnpm 10.34.7，并声明了依赖构建脚本的处理方式（`web/package.json`）；Docker 镜像构建原先在更新的 pnpm 下会失败。本机 pnpm 版本不同时只有提示，不影响安装。
- 覆盖了 `qa_system.md` 的自定义 Prompt 部署，请同步内置模板里关于候选与缺证据的措辞。

**已知边界**

- 已用六份英文阅读资料进行真实模型验收，记录模型、耗时、Token 和引用差错。跨领域评测仍待完成，README 中的规模与成本为参考估算。见[双语验收记录](BILINGUAL_ACCEPTANCE.md)。
- 实体首页模板、人工修改保护、多知识空间属于后续阶段。

### 发布前要补齐

- [x] 2026-12-23 用真实模型完成英文阅读资料的全量发布、问答及单文档增量发布，耗时、Token、重试及生成质量差错见[双语验收记录](BILINGUAL_ACCEPTANCE.md)。
- [x] 中英文各实拍三张图，包含真实回答的来源列表（`grounded-qa`）、带证据的推荐结果（`setup-discovery`）和增量版本 Diff（`version-diff`），两份 README 已引用。
- [x] `docker compose up --build` 的默认示例与切换正式库：2026-12-22 已在干净副本上确认（Apple 芯片 Mac，Docker Desktop 4.88.1，arm64 镜像）。实测修掉了镜像构建在 pnpm 12 下失败的问题（`web/package.json` 固定了 pnpm 版本）。x86_64、Linux 主机和连不上 Docker Hub 的网络没有测。
- [x] 正式发布默认分支及克隆命令：已合入 `main`（PR #4），README 与入门指南统一指向 `main`。

### 仓库首页

**About（描述，中英各一）**

- 中文：`面向产研与专业团队的自部署 AI 知识治理工作台：将本地与飞书文档编译成可逐行溯源、自动抓跨文档冲突、带团队裁决与 Git 版本的 Markdown Wiki。兼容 OpenAI 接口。`
- English: `Self-hosted AI knowledge wiki & governance workbench for engineering and research teams: connected Markdown pages, line-level source tracing, cross-doc conflict checks, and Git history.`

**Topics**

`knowledge-base` `wiki` `knowledge-graph` `ai-agents` `llm` `rag` `self-hosted` `openai-compatible` `mcp` `markdown` `git` `feishu` `lark` `slack` `document-processing` `python` `fastapi` `react` `typescript`

**分享预览图**

`assets/readme/social-preview.png`（1280×640）：项目名、一句英文定位与英文示例的工作台缩略图。在仓库 Settings → General → Social preview 上传。

## English

### Release notes (draft) · general-purpose knowledge wiki

Build a self-hosted AI knowledge wiki from your documents, notes, and papers, with source citations, connections, and version history. This release turns knowledge-wiki-se from an engineering-documentation tool into a general knowledge base, with a workbench in Chinese and English.

**New**

- **Four built-in domains**: general knowledge, personal reading, academic research, software engineering — each with entity types, relations, rules and example questions, under version control.
- **Setup wizard**: connect and check a model → choose a domain → import documents → confirm the structure. Types and relations can be recommended from the selected documents, each with a verbatim quote as evidence; a build preview and its blockers come before publication.
- **A bilingual workbench**: each reader picks the interface language; a first visit follows the browser, and the choice is kept in the browser. Switching keeps the page, unsaved input and running tasks. Dates, numbers, plurals and durations follow the language.
- **Two pre-built samples**: the engineering sample in Chinese, a reading-notes sample in English. Search, browse the graph and trace sources without a model.
- **Stable error codes**: model checks, failed recommendations, preview blockers, permissions and build failures carry a `code` and `params`, and the page explains them in the reader's language; the original message stays for older clients and MCP.
- **"Not in the wiki"**: the English no-evidence phrase, consistent with 「知识库中未收录」 on the web, the bots and the MCP `unanswered` flag.
- **The knowledge space follows the language**: under the built-in sample, a Chinese interface shows the engineering sample and an English one the reading-notes sample.
- **An audit replay in English**: the English interface replays the reading-notes sample's own draft, with its verdicts, reasons and quotes in English, the quotes located live in the sample's documents; the Chinese engineering replay stays beside it.

**Documentation**

- A rewritten Chinese `README.zh-CN.md` and a new English `README.md` as the repository entry; the long configuration and operation notes moved into four guides under `docs/` (getting started, configuration, audit, integrations), each in Chinese and English, plus an evaluation note.
- A bilingual feature list, `docs/FEATURES.md`, separating what works, what needs a model, what needs configuration and what is not delivered.

**Upgrading**

- The code is on the default `main` branch (PR #4); clone directly with `git clone https://github.com/RCliang/knowledge-wiki-se.git`.
- An existing knowledge base without a domain keeps its behaviour; changing the domain takes a preview and a confirmation.
- The front-end install is pinned to pnpm 10.34.7 and says which dependency build scripts run (`web/package.json`); the Docker image build failed under a newer pnpm. A different local pnpm only prints a notice.
- Deployments that override `qa_system.md` should carry over the wording about retrieval candidates and missing evidence from the built-in template.

**Known limits**

- Six reading documents were used in the live model check, with models, timings, token use and citation errors recorded. Cross-domain accuracy and cost remain to be measured; the scale and cost figures in the README are estimates. See the [bilingual acceptance record](BILINGUAL_ACCEPTANCE.md#english).
- Entity homepage templates, protection of hand edits and several knowledge spaces are later phases.

### To complete before publishing

- [x] On 2026-12-23 completed full publication, Q&A and single-document incremental publication on the English reading sample using the configured models. Timings, tokens, retries and quality issues are recorded in the [bilingual acceptance record](BILINGUAL_ACCEPTANCE.md#english).
- [x] Captured three live interface images in each language (`grounded-qa`, `setup-discovery`, `version-diff`) and linked them from both READMEs.
- [x] `docker compose up --build`, the default sample and the switch to a real workspace: confirmed on a clean copy on 2026-12-22 (Apple-silicon Mac, Docker Desktop 4.88.1, arm64 images). The run fixed an image build that failed under pnpm 12 (`web/package.json` now pins pnpm). Not tested: x86_64, Linux hosts, and networks that cannot reach Docker Hub.
- [x] Default branch and clone commands for the formal release: merged into `main` (PR #4), with READMEs and getting-started guides pointing to `main`.

### Repository front page

**About**

- `Self-hosted AI knowledge wiki & governance workbench for engineering and research teams: connected Markdown pages, line-level source tracing, cross-doc conflict checks, and Git history.`

**Topics**

`knowledge-base` `wiki` `knowledge-graph` `ai-agents` `llm` `rag` `self-hosted` `openai-compatible` `mcp` `markdown` `git` `feishu` `lark` `slack` `document-processing` `python` `fastapi` `react` `typescript`

**Social preview**

`assets/readme/social-preview.png` (1280×640): the project name, a one-line English positioning and a thumbnail of the workbench on the English sample. Upload it under Settings → General → Social preview.
