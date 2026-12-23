---
name: _schema
description: 本技术知识库的目录结构与写作规范；写入任何文件前必须先完整阅读；禁止修改本文件
---
本目录存放采用 Agent Knowledge 格式的研发技术知识库：每个节点是一篇带 YAML frontmatter 的 Markdown 文件，正文中的 `[[wikilink]]` 构成节点之间的边。目录布局如下（均相对 `wiki/`）：

_index.md        读者首先打开的总目录：顶部 `## 阅读指引` 为维护者手工维护的导航，其后两个 AUTO-GENERATED-INDEX 锚点之间的区块由构建自动生成（实体按类型分组、关系/指标/待澄清按文档聚合）。任何 Agent 阶段都不要写入此文件。
escalations.md   按优先级排序的技术风险、跨文档规范/接口冲突与阻塞项清单（由整合阶段汇总排序）。
SKILL.md         给后续问答 Agent 阅读的简明使用说明（由整合阶段维护）。
_schema.md       本规范文件。严禁修改。

### 1. SLUG 命名规则
适用于 `entities/`、`relations/`、`metrics/`、`open_questions/` 下的所有文件名与链接目标（上述根目录固定文件除外）：
- 仅允许小写 ASCII 字母、数字与单个连字符（`-`），禁止下划线、点号、空格或中文字符。
- **实体 slug**：使用系统/服务/模块/功能的规范英文名或拼音（如 `order-service`、`payment-callback`、`user-center`；人名用拼音 `zhang-san`；团队用 `search-team`）；同义简称（如 `OMS`、`order-svc`、`订单中台`）全部收进主实体的 `aliases`，禁止各自建页。
- **文档 slug**：取文档文件名（去掉 `.txt`），将所有非 ASCII 字母/数字字符替换为单个连字符并小写（如 `PRD_订单重构_v2.part1.txt` -> `prd-v2-part1` 或规范化的文件 stem）。
- **先查后建**：新建任何文件前，必须先检索该 slug 及其近似拼写（中英文名、缩写、连字符变体）；若同一实体已存在，则写入已有文件并将新称呼加入 `aliases`，严禁重复建页。因为并发 Agent 会同时提取不同批次，严格遵守同一套 slug 规则才能让同一实体的信息落到同一文件。

### 2. 四类节点格式

`entities/<slug>.md` — 每个核心技术实体一个节点（系统、服务、模块、功能、关键接口、数据模型、重大架构决策 ADR、团队、人员、里程碑）。Frontmatter：
    ---
    name: <slug>            (必须与文件名 stem 完全一致)
    description: <一句话说明该实体的定位、职责及何时查阅>
    aliases: ["<原文中出现过的所有中英文名、缩写、代号、旧称>", ...]
                            (每个别名用双引号包裹，避免含逗号的名称被拆散)
    metadata:
      type: {{entity_types}}
    ---
{{entity_types_guide}}
    正文规范：
    - 按主题分 `## <主题>` 小节（如 `## 职责与边界`、`## 接口与契约`、`## 数据模型与配置`、`## 关键决策`、`## 依赖与上下游`、`## 风险与技术债`），每行一条无序列表事实（1~2 句话，不要写成大段文字，便于检索且降低后续阅读成本）。
    - **每一条事实末尾必须附出处**：`[source: <doc-slug> | as-of: <YYYY-MM-DD>]`。
    - 当单页超过约 8,000 字符时，在 frontmatter 之后紧跟一个 `## 当前概览` 小节（最多 30 条短句）：优先列出读者最关心的现行方案与最新关键事实（带出处）、所有 `CONFLICT:` 与方案演进记录，最后一行列出本页其余 `##` 小节名。该小节由整合阶段维护，提取阶段只往各主题小节追加事实，不要重写它。
    - 正文提及知识库中其他实体时，使用裸 slug 双向链接 `[[other-slug]]`（禁止写成 `[[entities/other-slug.md]]`）。引用同文档的 relations/metrics/open_questions 文件时，在行文中直接写路径（如 `relations/<slug>.md`），不要用 `[[...]]` 指向它。
    - **契约与规格原样保留**：涉及 API 路径与方法、请求/响应关键字段名、错误码、状态机流转、配置键/开关名、核心表结构与索引、超时/重试/限流阈值时，必须按原文精确记录，不得模糊概括或自行意译。

`relations/<doc-slug>.md` — 记录单份源文档中的依赖与归属关系，每行一条，主客体均用 `[[wikilink]]`：
    `[[<subject-slug>]] | <关系：调用/读写/依赖/归属/负责/替代等> | [[<object-slug>]] | valid_from=<日期> | valid_to=<日期或open> | [source: <doc-slug>]`

`metrics/<doc-slug>.md` — 记录单份源文档中的技术指标、SLO、容量与配额数据：
    `<指标名> | <数值与单位> | 统计口径/测试环境/适用范围 | 时间或版本 | [source: <doc-slug>]`
    **严禁合并不同环境或不同口径的指标**（例如压测环境 QPS 与线上峰值 QPS、平均延迟与 P99 延迟、单机与集群容量）——各自保留口径并并列记录。

`open_questions/<doc-slug>.md` — 记录阅读该文档时发现的未决技术问题、待拍板方案分歧或未闭环 Action Item（TBD）：
    每行一个问题：简明指出缺口（如有提及负责人、关联模块或截止日期一并注明）即可停止，不要写长篇分析。允许使用指向尚不存在页面的 `[[redlink]]`，它为后续 Resolver 标记边界。严禁猜测缺失事实。

注：`relations/`、`metrics/`、`open_questions/` 下的文件同样必须包含合法 YAML frontmatter（`name` 等于文件名 stem，`description` 一句话说明内容）。

### 3. 单写者与共享节点规则
- **单写者规则**（`relations/`、`metrics/`、`open_questions/`）：只写入当前所读文档对应的 `<doc-slug>` 文件，不得修改其他文档的文件。整合阶段会统一汇总视图。
- **共享实体节点**：同一系统/服务/模块/功能按真实身份唯一对应一个 `entities/<slug>.md`；若已存在则使用 `patch_file` 追加/合并，不要覆盖已有内容，也不要换个 slug 另起炉灶。
