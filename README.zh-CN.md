# knowledge-wiki-se

[![CI](https://github.com/RCliang/knowledge-wiki-se/actions/workflows/ci.yml/badge.svg)](https://github.com/RCliang/knowledge-wiki-se/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-blue.svg)](https://www.python.org/)
[![OpenAI Compatible](https://img.shields.io/badge/LLM-vLLM%20%7C%20SGLang%20%7C%20Ollama-purple.svg)](#接入自己的语料与自部署模型)

**面向产研与专业团队的自部署 AI 知识治理工作台：将散落的本地与飞书文档“编译”成可逐行溯源、自动抓跨文档冲突、可持续演进的 Markdown Wiki。**

导入 PRD、技术方案、调研报告或论文后，自动抽取实体与依赖图谱、拦截跨文档口径冲突并沉淀团队裁决；每一句问答结论都能点开原文并排核实。兼容 vLLM、SGLang、Ollama 等 OpenAI 格式接口，核心数据不出内网。

[体验 Demo](#快速开始) · [创建知识库](#创建自己的知识库) · [文档](#文档与路线图) · [English](README.md)

**[下载 50 秒演示视频（MP4）](https://github.com/RCliang/knowledge-wiki-se/releases/download/v0.1.0/knowledge-wiki-se-demo-zh.mp4)** · 需求写 30 分钟，技术方案写 900 秒。用内置示例核对原文、记录裁决，跟着[快速开始](#快速开始)即可复现。

[英文演示 · 读书笔记溯源与草稿纠错（50 秒，MP4）](https://github.com/RCliang/knowledge-wiki-se/releases/download/v0.1.0/knowledge-wiki-se-demo-en.mp4)

![工作台：一份研发资料的示例知识库。左侧是目录与检索，中间是实体页「订单服务」，右侧是局部关系图、引用源文档与反向链接。](assets/readme/hero.png)

## 为什么使用

| 团队常见痛点 | 知识库怎么处理 |
| --- | --- |
| 跨文档口径打架，评审难发现 | 新草稿在评审前放进冲突体检，直接并排揪出与现行方案矛盾的句子；已发布冲突支持团队拍板裁决，无需重建，问答实时读取生效决议。 |
| AI 的回答不敢信，核实成本高 | 先词法召回候选，再由只读 Agent 在本地快照核实；每条结论带原始出处，点开并排高亮原文对应段落，无依据时明确回答「知识库中未收录」。 |
| 文档越堆越多，系统脉络看不清 | 从散落文档抽出实体与上下游关系，生成互相关联的 Markdown 页面、总目录、反向链接与关系图谱，而不是黑盒向量切片。 |
| 资料天天在变，知识库很快过期 | 支持本地文件与飞书增量同步；构建在独立 `git worktree` 隔离校验（线上问答不中断），每次发布生成 Git 提交，支持逐行 Diff 与回滚。 |

和「把文档切片塞进聊天框」相比，团队得到的是一份可以长期维护、审计和交接的 **Markdown 知识资产**：页面在磁盘上，版本在 Git 里，裁决有轨迹，出处跟回原文。回答质量取决于原文、构建结果和接入的模型。

## 适用场景与领域扩展

内置四套版本化领域配置，也支持从团队自有样本中自动推荐带原文证据的实体类型与关系——主力解决产研技术文档治理，同样能复用到课题研究、投研尽调与合规资料库。

| 适用团队 / 场景 | 典型痛点 | 示例提问 |
| --- | --- | --- |
| 产研与技术团队（`engineering`） | PRD、架构方案与接口文档口径不一致，历史技术决策难以追溯 | 这个服务依赖哪些上下游？哪些技术口径仍存在跨文档冲突？ |
| 课题组与深度调研（`research`） | 多篇论文或研究报告的实验条件、数据口径与结论难以横向核对 | 这些研究分别用了什么方法？两份报告的结论能直接比较吗？ |
| 专业业务资料治理（`general`） | 规范、尽调或交付资料越积越多，普通 RAG 回答无法逐句审计 | 哪些文档约束了同一项业务规则？哪些结论仍缺少原文依据？ |
| 高密度专题知识库（`personal`） | 长期积累的专题文献、访谈与深度笔记分散，隐藏关联容易遗漏 | 哪些资料讨论同一个核心概念？不同来源的观点有什么差异？ |

![创建向导的「选择领域」：四种内置领域、各自的类型和示例提问。](assets/readme/setup-domain.png)

## 主要功能

### 跨文档冲突体检与团队裁决

新 PRD 把下单接口的 `idempotency_key` 写成了选填，技术方案第 9 行却要求必传。把草稿放进**文档冲突体检**，就能在评审前把这两句话摆到一起，带着出处讨论是否要改接口。

![示例体检报告。左侧草稿写选填，右侧技术方案要求必传。下方另列关单时间争议和符合评审决议的缓存方案。](assets/screenshot-diff-audit.png)

发布后，「冲突与风险」列出跨文档的冲突议题和这次发布的变化；两侧原文并排核对，团队的决定、依据和适用范围被记录下来，无需重新构建，问答会直接读取生效的裁决。

![关单时限对照。左侧 PRD 第 9 行写明 30 分钟，右侧技术方案第 15 行配置为 900 秒。顶部显示评审结论与待同步的差异。](assets/screenshot-conflict-review.png)

<a id="跨文档冲突审计与决策演进"></a>
<a id="评审前检查一份草稿"></a>
<a id="发布后只看这次发生的变化"></a>
<a id="并排核对原文记录团队裁决"></a>
<a id="下一次问答就能读取裁决"></a>
<a id="裁决权限与备份"></a>

完整的操作说明见[冲突审计与决策指南](docs/AUDIT_GUIDE.md)。

### 带出处的只读 AI 问答

回答先按用词检索候选原句，再由 Agent 在本地快照里用三个只读工具阅读核实。点出处打开原文抽屉，Wiki 里的句子和原文段落并排显示；定位不到时明确提示，并按关键词高亮；无依据时明确返回「知识库中未收录」。（下图以跨语种英文语料实测为例，中文工作台可直接检索并核对原文。）

![跨语种语料实测问答：查询英文资料中的细节安排，返回结构化结论及两份原始文档出处。](assets/readme/grounded-qa.png)

![原文抽屉：Wiki 提炼句子与原文档第 7 行并排展示，命中段落自动高亮。](assets/readme/source-trace.png)

### 结构化知识库与依赖图谱

发布后得到关联的 Markdown 页面。「知识空间」是入口，列出推荐阅读、实体与类型统计；「知识库与图谱」里可以检索、按类型筛选、看上下游局部关系图和全屏图谱。

![知识空间：推荐阅读与统计。](assets/readme/knowledge-space.png)

![全屏图谱：以一个实体为中心的关系网络。](assets/readme/wiki-graph.png)

### 文档级增量演进与 Git 回滚

修改一份资料后做增量构建，只处理变动的文档。每次发布是一个 Git 提交，「版本历史与 Diff」里可以像审阅代码一样查看逐行差异并一键回滚。

![实测增量构建的 Git 版本差异：单份资料更新后，指标页逐行展示旧口径移除与新口径写入。](assets/readme/version-diff.png)

### 按业务资料定制知识结构

不同业务线可以零代码定制抽取骨架。创建向导分四步：连接模型、选择领域、导入资料、确认结构。勾选几份业务样本，模型会推荐实体类型与关系，并给出逐字引文作为证据；推荐只做新增，每一条都能删改，先看[构建预览](assets/readme/setup-structure.png)再确认发布。

![创建向导从样本资料中自动推荐实体类型与关系，每条推荐右侧均附带原始文档与逐字引文证据。](assets/readme/setup-discovery.png)

<a id="web-工作台预览"></a>

| 工作台 | 常用操作 |
| --- | --- |
| 知识空间 | 推荐入口、实体与类型统计 |
| 领域与结构 | 四步创建向导，调整已有库的领域 |
| 知识库与图谱 | 搜索并跳到命中行，查看前后引用和局部关系图 |
| 溯源问答 | 提问和追问，查看检索过程，点击出处打开并定位原文 |
| 示例知识库 | 不接模型浏览两套预构建示例 |
| 冲突与风险 | 体检草稿，查看发布变化，对照原文并记录裁决 |
| 语料与构建 | 上传或删除本地文件，预览飞书变更，发起增量构建，取消或恢复任务 |
| 版本历史与 Diff | 查看 Git 提交和 Markdown 逐行差异，回滚到指定版本 |
| 配置与 Prompt | 编辑配置，按文件覆盖提示词，管理渠道与通知 |

页面地址可以分享，例如 `#/wiki/entities/order-service.md`、`#/demo/reading/_index.md`、`#/conflicts/preview`、`#/runs/<run_id>` 和 `#/history/<提交号>`。界面语言由每位读者在左下角选择，优先沿用浏览器里保存的偏好，首次按浏览器语言匹配。

## 快速开始

**不接模型就能看**：两套预构建示例、检索、图谱、原文核对、示例体检回放和裁决演示。实时问答、生成与增量构建需要连接模型。

```bash
git clone https://github.com/RCliang/knowledge-wiki-se.git
cd knowledge-wiki-se
```

**使用 Docker Compose**

```bash
# 新克隆的仓库先为 Compose 准备配置挂载文件。已有 config.yaml 时跳过复制。
cp config.example.yaml config.yaml
docker compose up --build
```

<details>
<summary>或在本机运行（Python 3.11+、Node.js 22.13+、pnpm、Git）</summary>

```bash
python -m pip install -r requirements.txt
pnpm --dir web install --frozen-lockfile
pnpm --dir web run build
python -m kwiki serve --demo --port 8080
```

首次构建前端后，日常启动只需最后一条命令。

</details>

打开 <http://127.0.0.1:8080>，按下面的顺序体验一次：

1. 打开 [示例知识库](http://127.0.0.1:8080/#/demo)，检索一个主题，沿关系图打开相邻页面，点一条出处读到原文的那一段。中文界面默认是研发示例，英文界面默认是阅读笔记示例，两者可以互相切换。
2. 打开 [文档冲突体检](http://127.0.0.1:8080/#/conflicts/preview)，点击「试用示例 PRD」。这是固定示例回放，修改草稿会清除回放结果。
3. 打开 [冲突与风险](http://127.0.0.1:8080/#/conflicts)，点击关单时限，核对 PRD 第 9 行与技术方案第 15 行；点「采用 A 方案」，写明依据，保存裁决。示例里的裁决只在当前浏览器会话和服务进程内保留。

安装细节、三种工作区的区别与常见问题见[入门指南](docs/GETTING_STARTED.md)。

<a id="创建适合自己资料的知识库"></a>
<a id="1-准备配置"></a>
<a id="2-cli-工作流也可全部在-web-控制台完成"></a>

## 创建自己的知识库

1. 复制 `config.example.yaml` 为 `config.yaml`，填入 OpenAI 兼容的模型端点和独立的工作区目录。默认按中文生成，英文建库请先设为 `language: en`。切换界面语言不会改变构建语言。
2. 启动 `python -m kwiki -c config.yaml serve --port 8080`，打开 <http://127.0.0.1:8080/#/setup>。
3. 检测模型，选择领域，上传资料。
4. 使用领域预设，或请求推荐类型和关系；核对证据，预览构建。
5. 确认并构建。发布后打开知识空间，浏览图谱、提问，点开出处核验。
6. 修改一份资料，执行增量构建，在版本历史里查看差异。

CLI 用户可以在配置中指定 `profile: engineering`（或 `research`、`general`、`personal`）与 `profile_version: 1`，使用原有命令预处理、构建和问答；调整已有库的领域用 `python -m kwiki -c config.yaml profile preview --profile research` 与 `profile apply --preview-id <预览ID>`。

逐步说明见[入门指南](docs/GETTING_STARTED.md)，每个配置项见[配置指南](docs/CONFIGURATION.md)。

<a id="整体架构"></a>

## 工作原理

```mermaid
flowchart LR
    A["资料：文档 · 笔记 · 论文 · 飞书"] --> B["导入与分批"]
    B --> C["领域配置：四种预设，或按资料推荐"]
    C --> D["五阶段构建：提取 → 消歧 → 分析 → 整理"]
    D --> E["核验：类型校验 · 静态检查 · 发布预览"]
    E --> F[("Markdown Wiki，Git 版本")]
    F --> G["浏览 · 检索 · 图谱"]
    F --> H["带出处的问答：网页 · 飞书 · Slack · MCP"]
    F --> I["冲突审计 · 团队裁决"]
    A -. 修改资料 .-> B
    F -. 增量构建 .-> D
```

- **存储是公开格式**：生成的 Wiki 是工作区里的 Markdown 文件，用 Git 管理版本；每条事实带 `[source: 文档 | as-of: 日期]` 出处，可以回到原文。
- **构建在隔离区进行**：在独立的 `git worktree` 里异步运行，发布前经过类型校验与静态检查，期间线上问答与浏览不中断。
- **问答只读**：Agent 只用 `list_dir`、`read_file`、`grep_search` 在本地快照里阅读核实，每条结论附原始文档出处，遇冲突时并列呈现双方口径。
- **增量按文档**：比较语料快照找出新增、修改、删除的文档，只对变动的部分重新构建，再比对 Wiki 的差异。

本项目基于 Anthropic 开源的 [knowledge-wiki](https://github.com/anthropics/claude-quickstarts/tree/main/managed-agents/knowledge-wiki) 改造。Python 通过五阶段流水线把本地文件和飞书文档整理为 Markdown Wiki；可接入提供 OpenAI 兼容接口的 vLLM、SGLang 或 Ollama 服务。

![knowledge-wiki-se 整体架构](assets/architecture.png)

<a id="6-飞书问答机器人"></a>
<a id="7-用-mcp-接入"></a>

## 集成

| 入口 | 用途 |
| --- | --- |
| MCP（`/mcp`） | AI 助手、智能体和 Dify、n8n 等工作流平台直接使用这份知识库：提问、检索、读页、看冲突与状态；操作令牌还能发起构建和同步。 |
| 飞书问答机器人 | 在飞书里私聊提问，回答方式和网页一致，带出处与「提到的页面」链接。 |
| 飞书文档同步 | 把飞书知识库、文件夹里的文档纳入构建，支持先预览变更。 |
| Slack 渠道 | Socket Mode 接入，私聊或 @ 提及提问。 |
| 事件通知 | 新增冲突、裁决待复核、构建失败时，通过飞书私聊卡片或签名 Webhook 通知维护者。 |

所有入口共用同一个问答核心与并发队列。钉钉、企微、Discord、Teams 等可按[渠道开发指南](docs/CHANNEL_ADAPTER_GUIDE.md)自行接入。配置步骤见[集成指南](docs/INTEGRATIONS.md)。

<a id="接入自己的语料与自部署模型"></a>
<a id="自定义配置"></a>
<a id="1-自定义实体类型与强校验"></a>
<a id="2-自定义-prompt-目录支持按文件局部覆盖"></a>
<a id="3-图片转写与运行保留"></a>
<a id="4-溯源问答"></a>
<a id="5-在页面上改配置"></a>
<a id="规模耗时与成本参考"></a>

## 文档与路线图

| 文档 | 内容 |
| --- | --- |
| [入门指南](docs/GETTING_STARTED.md) | 安装、模型、首次构建、Docker、排障 |
| [配置指南](docs/CONFIGURATION.md) | 配置项、领域、Prompt、图片转写、运行保留 |
| [冲突审计与决策指南](docs/AUDIT_GUIDE.md) | 冲突体检、裁决、权限与备份 |
| [集成指南](docs/INTEGRATIONS.md) | MCP、飞书、Slack、事件通知 |
| [双语验收记录](docs/BILINGUAL_ACCEPTANCE.md) | 用六份英文资料实测建库、问答和增量更新，记录模型、耗时与 Token |
| [评测与规模参考](docs/BENCHMARKS.md) | 离线评测方法、参考估算与它们的边界 |
| [功能清单](docs/FEATURES.md) | 当前能力、需要的条件与尚未交付项（中英双语） |

### 路线图

| 可以介绍的现有能力 | 仍需后续交付或验证的能力 |
| --- | --- |
| 四个领域包，AI 推荐类型、关系及证据，知识空间入口 | G3+ 实体首页模板、自由编辑、人工修改保护、多个独立知识空间 |
| 关联 Markdown Wiki、搜索、图谱、带出处问答 | 跨领域真实模型准确性、来源支持率、长周期实际使用效果 |
| 文档增量构建、版本记录、Diff、回滚 | 大规模或局部增量优化需按配置启用及实测后公布收益 |
| 冲突审计、团队裁决、决策轨迹 | 完整权限体系与多租户部署能力 |
| 本地部署、OpenAI-compatible 模型、MCP、飞书、可选 Slack 与通知 | 已验证的第三方服务、模型版本组合和英文全界面体验 |

长期设计见[通用化改造方案](docs/通用化改造方案.md)与[实体首页设计](docs/实体首页模板与智能更新设计方案.md)。评测方法见[三领域评测说明](evals/domains/README.md)。

## 贡献与协议

欢迎提 Issue 和 PR。改动前先跑一遍离线测试：

<a id="运行测试"></a>

```bash
# 后端离线测试（FakeLLM，无需 GPU）
python -m pytest -v

# 前端单元测试（网址、SSE 解析、出处定位、图谱与搜索、构建时间线与进度的逻辑，不需要浏览器）
pnpm --dir web test

# 前端类型检查、打包与 Astryx 合规体检
pnpm --dir web run build
pnpm --dir web exec astryx doctor --built dist
```

<a id="项目结构"></a>

```text
knowledge-wiki-se/
├── kwiki/                 # Python 核心引擎与 FastAPI 服务
│   ├── __main__.py        # CLI（preprocess / build / query / lint / profile / serve）
│   ├── pipeline.py        # 5 阶段 asyncio 状态机、并发限流、重试与断点续传
│   ├── incremental.py     # 增量更新（Added / Modified / Deleted）
│   ├── profiles.py        # 领域配置（版本化、只读加载）与展示译文
│   ├── setup.py           # 创建向导：模型检测、预览、知识空间
│   ├── discovery.py       # 按资料推荐类型与关系
│   ├── builds.py          # 构建任务、暂存区与保留策略
│   ├── publication.py     # 发布与生效配置快照
│   ├── audit.py           # 冲突去重、版本差异、裁决历史与问答快照
│   ├── preview.py         # 草稿体检、原文召回与示例回放
│   ├── search.py          # 提问前的词法检索
│   ├── query.py           # 只读问答引擎（流式输出、多轮历史）
│   ├── bot.py             # 飞书问答机器人
│   ├── mcp.py             # 对外提供 MCP 工具（/mcp）
│   ├── channels/          # 渠道适配器（飞书、Slack）
│   ├── notify/            # 事件通知（飞书私聊、签名 Webhook）
│   ├── sync/              # 飞书文档连接器与调度
│   ├── errors.py          # 稳定错误码
│   └── server.py          # FastAPI + SSE + 静态前端托管
├── web/                   # React + Vite + Astryx 前端工作台
│   └── src/i18n/          # 中英文案（集中管理）
├── profiles/              # 四种内置领域配置与英文译文
├── prompts/               # 默认提示词模板
├── examples/              # 两套预构建示例（研发、阅读笔记）
├── evals/domains/         # 三领域问答评测
├── docs/                  # 入门、配置、审计、集成指南与设计文档
└── tests/                 # 离线单元与 FakeLLM 全流程测试
```

<a id="文档与致谢"></a>

### 更多文档

- [跨文档冲突审计与决策演进方案](docs/跨文档冲突审计与决策演进方案.md)
- [大规模文档增量编译优化方案](docs/大规模文档增量编译优化方案.md)
- [MCP 与知识库事件通知集成方案](docs/渠道与集成架构设计方案.md)
- 改造方案设计：[knowledge-wiki自部署模型改造方案.md](knowledge-wiki自部署模型改造方案.md)
- 分阶段改造计划：[docs/改造计划.md](docs/改造计划.md)
- 前端与飞书在线文档增量更新设计：[docs/前端与飞书在线文档增量更新设计方案.md](docs/前端与飞书在线文档增量更新设计方案.md)
- 前端与编译优化清单（按部分逐项推进）：[docs/前端与编译优化清单.md](docs/前端与编译优化清单.md)

### 致谢与协议

- 上游原项目：[anthropics/claude-quickstarts — managed-agents/knowledge-wiki](https://github.com/anthropics/claude-quickstarts/tree/main/managed-agents/knowledge-wiki)（MIT License）
- 开源协议：[MIT License](LICENSE)
