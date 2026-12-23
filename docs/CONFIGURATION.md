# 配置指南

[English](CONFIGURATION.en.md) · [中文](CONFIGURATION.md) · [返回 README](../README.zh-CN.md)

配置来自三处，优先级从低到高：**内置默认值 < `config.yaml` < 环境变量**。安装与首次构建见 [GETTING_STARTED.md](GETTING_STARTED.md)；渠道、通知与 MCP 的配置见 [INTEGRATIONS.md](INTEGRATIONS.md)。

<a id="自定义配置"></a>

## 配置文件与环境变量

用 `-c` 指定文件，或设置 `KW_CONFIG`：

```bash
python -m kwiki -c config.yaml serve --port 8080
```

<a id="环境变量"></a>

环境变量用 `KW_` 前缀：

| 写法 | 作用 |
| --- | --- |
| `KW_<配置名大写>`，如 `KW_MAX_CONCURRENCY`、`KW_QA_STREAM`、`KW_LANGUAGE` | 覆盖 `config.yaml` 里的同名标量。布尔值接受 `1`、`true`、`yes`、`on`。 |
| `KW_BASE_URL`、`KW_MODEL`、`KW_API_KEY` | 覆盖 `default_model` 的端点、模型名与密钥。 |
| `KW_MODEL_<角色>`、`KW_BASE_URL_<角色>`，如 `KW_MODEL_QA` | 覆盖某个角色（`extract`、`resolve`、`analyze`、`organize`、`qa`、`vision`）的模型或端点。 |
| `KW_ENTITY_TYPES` | 覆盖 `entity_types`。 |
| `KW_MAX_STEPS` 等 | 覆盖 `limits` 里的同名项。 |
| `KW_CONFIG`、`KW_PROMPTS_DIR`、`KW_PUBLIC_URL`、`KW_MCP_TOKEN`、`KW_MCP_OPERATE_TOKEN`、`KW_ADMIN_TOKEN`、`KW_AUDIT_TOKENS`、`KW_FEISHU_BOT` | 文件位置、Prompt 目录与各令牌；由环境提供的令牌在页面上只读。 |

安装了 `python-dotenv` 时，工作目录下的 `.env` 也会被读取，真实环境变量优先。

## 配置项一览

以 [`config.example.yaml`](../config.example.yaml) 为模板，所有项都可以省略。

### 路径

| 配置 | 默认 | 说明 |
| --- | --- | --- |
| `workspace` | `workspace` | 工作区。其下有 `raw/`（原文）、`data_room/`（转换后的文档与分批）、`wiki/`（生成的知识库，Git 仓库）、`runs/`（运行记录）、`audit/`（裁决记录）。**只能在启动时设定。** |
| `raw_dir` | `workspace/raw` | 原文目录。**只能在启动时设定。** |
| `prompts_dir` | 无 | 自定义 Prompt 目录；选择领域后默认用 `workspace/prompts`。**只能在启动时设定。** |

### 分批与并发

| 配置 | 默认 | 说明 |
| --- | --- | --- |
| `batch_tokens` | `22000` | 单批目标 Token 数，建议 15000~30000。 |
| `chars_per_token` | `2.0` | 粗略换算：中文约 1.5~2.0 字/Token，英文约 3.5 字符/Token。 |
| `max_concurrency` | `3` | 同时运行的 Agent 任务数，按显存与 KV Cache 调整，建议 2~4。 |
| `retries` | `1` | 提取或分析失败后的重试次数。 |
| `abort_on_analyzer_failure` | `false` | 分析阶段失败时是否中止整个构建；默认记录后继续。提取阶段失败在重试后仍会中止。 |
| `resolve_limit` | `10` | 消歧阶段每次处理多少个待解问题。 |
| `concurrency_mode` | `overlay` | 目前只实现 `overlay`；`shared_lock` 为预留值。 |

### 版本与保留

| 配置 | 默认 | 说明 |
| --- | --- | --- |
| `git_snapshots` | `true` | 每次发布在 `workspace/wiki` 留下 Git 提交。已发布的领域配置需要它。 |
| `runs_retention` | `20` | 最近 N 次运行保留暂存区、语料快照与执行轨迹；更早的只留报告等小文件。已发布版本对应的语料快照不清理。 |

### 语言与内容

| 配置 | 默认 | 说明 |
| --- | --- | --- |
| `language` | `zh` | 设为 `en` 后，使用英文推荐、生成正文和目录标题。内置领域的类型说明跟随构建语言，自定义说明与原文引文保留原样。切换工作台语言不影响此设置。 |
| `profile`、`profile_version` | 无、`1` | 内置领域，见下文。未选择时沿用原有的技术研发类型。 |
| `domain_context` | 无 | 追加到领域背景后的说明，面向自己的资料。 |
| `entity_types` | 研发 10 类 | `类型: 说明` 映射、列表，或用 `\|`、`,` 分隔的字符串。设置后覆盖领域的类型集合。 |
| `strict_entity_types` | `true` | 写入实体页前强校验 `metadata.type` 必须在列表中，不通过则拒绝并让模型修正。 |
| `transcribe_images` | `true` | 把文档里的图片交给多模态模型转写；默认模型不是多模态时请配置 `models.vision` 或设为 `false`。 |
| `max_images_per_doc` | `50` | 单份文档最多转写的图片数，超出部分标记为未转写。 |
| `prompts_dir` | 无 | 见「自定义 Prompt」。 |

### 溯源问答

| 配置 | 默认 | 说明 |
| --- | --- | --- |
| `qa_stream` | `true` | 边生成边推送。端点不支持流式时自动回退为一次性返回并记住。 |
| `qa_concurrency` | `4` | 同时回答的问题数，超出的按到达顺序排队。网页、飞书、Slack 与 MCP 共用同一个队列。 |
| `qa_history_turns` | `5` | 追问时带上最近几轮问答，只用于理解指代。 |
| `qa_history_chars` | `20000` | 带上的历史总字符上限，超出时从最早的一轮丢弃。 |
| `qa_retrieve` | `true` | 提问前按用词在 Wiki 里检索，命中的原句作为候选附在问题下。 |

### 模型

| 配置 | 默认 | 说明 |
| --- | --- | --- |
| `default_model.base_url` | `http://localhost:8000/v1` | OpenAI 兼容端点。 |
| `default_model.api_key` | `EMPTY` | |
| `default_model.model` | `qwen3-32b` | |
| `default_model.temperature` | `0.2` | |
| `default_model.max_tokens` | `4096` | 推荐被截断时调高它。 |
| `default_model.timeout_s` | `600` | |
| `default_model.extra_body` | 无 | 例如 `chat_template_kwargs.enable_thinking: false`。 |
| `models.<角色>` | 空 | 按角色覆盖上面的任意字段，示例里给 `resolve`、`organize`、`vision` 配了更大的 `max_tokens`。 |

### 限额 `limits`

`max_steps: 40`（单个任务的工具调用轮数，跑满按失败处理）、`repeat_threshold: 3`、`max_json_errors: 2`、`tool_result_max_chars: 12000`、`context_budget_chars: 140000`、`keep_recent_tool_results: 6`。

### 同步、渠道、通知与 MCP

`sync`、`channels`、`notifications`、`feishu_bot`、`public_url`、`mcp_token`、`mcp_operate_token` 在 [INTEGRATIONS.md](INTEGRATIONS.md) 里逐项说明。

<a id="1-自定义实体类型与强校验"></a>

## 领域配置

### 四种内置领域

| 领域 | 标识 | 实体类型 | 关系 |
| --- | --- | --- | --- |
| 通用知识 | `general` | 主题、人物、机构、作品、事件、地点 | 相关、创建者 |
| 个人阅读 | `personal` | 主题、人物、作品、笔记 | 评论、创建者 |
| 学术研究 | `research` | 主题、论文、人物、方法、数据集、研究 | 作者、使用方法、使用数据集 |
| 技术研发 | `engineering` | 系统、服务、模块、功能、接口、数据模型、决策、团队、人员、里程碑 | 包含、调用、维护者 |

每种是一个带版本号的 `profiles/<标识>/profile.yaml`，含标题、背景、类型、关系、规则与示例问题。

### 选择领域

```yaml
profile: personal
profile_version: 1
```

在 `config.yaml` 里显式写的 `entity_types` 或 `domain_context` 会替换领域的对应部分；移除一个类型时，依赖它的关系和模板一并移除。示例见 [`examples/engineering_config.yaml`](../examples/engineering_config.yaml)。

已有库未选择领域时保持原有行为。调整已有库的领域需要先预览、再确认发布：

```bash
python -m kwiki -c config.yaml profile preview --profile research
python -m kwiki -c config.yaml profile apply --preview-id <预览ID>
```

预览列出要移除的旧类型时，先审查影响，再以 `--archive-removed-types` 确认旧页保存在历史 Git 版本中。命令行退出码 `0` 表示完成，`2` 表示被阻塞或失败。

### 在向导里确认结构

「创建知识库」向导的第四步让你按资料推荐类型和关系：

- 抽样最多 12 篇、12,000 字符，发给提取模型（温度 0）。
- 最多推荐 8 个新类型、8 个关系、24 条证据；每条证据带原文引文，必须逐字出现在样本里。
- 只做新增，不替换预设；推荐结果合并进类型与关系的文本框，任何一行都可以再删掉或改写。
- 资料或模型配置变化后，推荐会标记为过期，需要重新推荐或恢复推荐前的结构。

领域的选择和生效 Prompt 的摘要随 Wiki 的 Git 版本保存。实体首页编辑、人工修改保护与多空间仍属于后续阶段，见[通用化方案](通用化改造方案.md)与[实施进度](通用化/实施进度.md)。

### 预览会拦下什么

| 阻塞项 | 含义 |
| --- | --- |
| 领域与显式配置不一致 | 草稿里的值和 `config.yaml` 里显式写的 `entity_types` 等不同：改高级配置，或在草稿里保留相同的值。 |
| 领域配置无效 | 先修正配置。 |
| 推荐已过期或仍在进行 | 重新推荐，或恢复推荐前的结构。 |
| 没有可用于构建的资料 | 先导入资料。 |
| 需要 Git | 把 `git_snapshots` 设为 `true`。 |

### 译文

内置领域的标题、类型说明和示例问题在 `profiles/<标识>/i18n/en.yaml` 里按稳定标识给出英文译文。界面切到英文时只改变展示；在向导里只有你改过的行会写回草稿，没有改动的行保留保存时的原文。

<a id="2-自定义-prompt-目录支持按文件局部覆盖"></a>

## 自定义 Prompt 目录

英文领域库使用 [英文结构规范](../prompts/common/en/wiki_schema.md) 和 [英文提取规则](../prompts/common/en/extract_rules.md)。自定义同名文件优先。升级已有英文库时，在「领域与结构」预览并确认规则变更后再构建。只切换界面语言不会迁移已发布内容。

在 `config.yaml` 里设置 `prompts_dir: my_prompts`（或环境变量 `KW_PROMPTS_DIR`），把需要修改的 `.md` 文件放进去，其余的自动回退到内置 `prompts/`。追问时附加在问答提示词后的说明来自 `qa_history.md`，同样可以覆盖。

内置文件：`steering.md`、`extract_rules.md`、`wiki_schema.md`、`extractor_system.md`、`analyzer_system.md`、`resolver_system.md`、`organizer_system.md`、`qa_system.md`、`qa_history.md`、`incremental_update.md`、`incremental_diff_patch.md`、`prune_deleted.md`、`image_transcription.md`、`language_zh.md`、`language_en.md`、`_workspace.md`。

选择领域后，领域的规则会追加到 `extract_rules`、`steering` 和 `qa_system` 后面。用自己的 `prompts_dir` 覆盖了 `qa_system.md` 时，检索候选照样会附在问题下面，但内置提示词里「先看候选、到原文核实、没有候选不代表没收录」的指引不会带上，需要的话照内置模板写进自己的版本。

生效的 Prompt 版本随发布记录保存：阅读和问答用发布时的版本；覆盖文件的摘要与发布时不一致会报错，需要恢复对应版本或发布一次更新。

<a id="3-图片转写与运行保留"></a>

## 图片转写与运行保留

```yaml
# 图片转写：扫描页、架构图、截图、图表交给 models.vision 转写成文字，放回原文对应位置。
# 未能转写的图片会写进文档开头的 [提取说明]，并在语料清单里标记，不会静默丢失。
transcribe_images: true
max_images_per_doc: 50

models:
  vision:
    model: qwen2.5-vl-7b-instruct   # 多模态模型；不配置则沿用 default_model

# 运行保留：最近 20 次运行保留暂存区、语料快照与执行轨迹，更早的只保留报告等小文件。
# 已发布版本对应的语料快照永不清理。构建完成后，分批目录与草稿会立即删除。
runs_retention: 20
```

一个构建任务如果在工具调用步数上限处被截断（`limits.max_steps`），会按失败处理：重试后仍然如此则中止发布。调高步数或调小 `batch_tokens` 后点「恢复」只重跑受影响的批次。

增量构建需要已发布版本的语料快照作基准。回滚到快照已被清理的版本后，服务会提示手动发起一次全量构建。

<a id="4-溯源问答"></a>

## 溯源问答设置

```yaml
# 回答边生成边推送到页面。端点不支持流式（或流式工具调用）时自动回退为一次性返回并记住，后续不再尝试。
# 构建链路始终是非流式的，不受影响。
qa_stream: true
# 同时回答的问题数。超出的请求按到达顺序排队，页面显示「排队中，前面还有 N 个问题」。
qa_concurrency: 4
# 追问时带上最近几轮问答，让模型理解「它」「第二个」这类指代；总量超过 qa_history_chars 时从最早的一轮开始丢弃。
# 历史只存在浏览器里，随请求带上，服务端不存储；提问时固定 Wiki 和当时有效的人工裁决。
qa_history_turns: 5
qa_history_chars: 20000
# 提问前先按问题的用词在 wiki/ 里检索，把最相关的几行原句（路径和行号）作为候选附在问题下面，问答 Agent 从候选附近读起、
# 到原文里核实；候选不够或没有候选时，照旧从 wiki/_index.md 读起。关掉后不检索，Agent 一开始就读索引。
qa_retrieve: true
```

**提问前的检索**是纯词法的，不需要模型，也不需要向量库：中文按两字片段、英文和标识符按整词和拆开后的部件（`order-service` 也按 `order`、`service` 找）匹配，按 BM25 排序，一页最多先给两条。别名、错误码、接口路径、配置键这类关键词问题，以及用词和知识库接近的口语化问法，都能直接定位到行；页面「检索轨迹」的第一条 `wiki_search` 就是它。它只认字面：问题换了说法、用词和知识库对不上时会检索不到，这时 Agent 回到读索引的老路子，所以候选为空不等于知识库没有收录。页面的名字和别名写得全（`name`、`aliases`），检索才准。改 `qa_retrieve` 后直接再问一次即可，不用重启；网页、飞书机器人和 MCP 用的是同一套；命令行加 `--json` 时输出里的 `leads` 就是这次检索到的候选。

对话记录只保存在当前浏览器（最近 20 轮），换设备或清除站点数据后会丢失。回答失败时会显示错误并提供「重试」；回答过程中可以随时「停止」。

点击出处时的段落定位是启发式的（按数字、日期、标识符和中文词片段匹配），Wiki 里的句子是模型的转述，未必每次都能定位到；定位不到时抽屉会明确提示，并按关键词高亮。

<a id="5-在页面上改配置"></a>

## 在页面上改配置

「配置与 Prompt」页编辑的是 `config.yaml` 的原文：注释、排版、顺序都原样保留，保存时只改动改过的行，不用重启。

- 密钥（`api_key`、`app_secret`、`verification_token`、`mcp_token`、`mcp_operate_token`）显示为 `'********'`，不改动它就沿用原来的值；要换密钥，直接在原位置填新的。掩码要写成带引号的 `'********'`。
- 保存前会校验整份配置，不通过就不写入，并指出问题在第几行。
- 写入之前，上一版会留一份在同目录的 `config.yaml.bak`（只留最近一份，含密钥，不要提交到仓库）。
- 保存后调度器、飞书机器人与渠道会按新配置重连；应用失败时回滚文件并保持原来的运行状态。
- `workspace`、`raw_dir`、`prompts_dir` 不能在页面上改，它们决定服务从哪里读数据，改了要重启，请直接改文件。
- 由环境变量提供的令牌和地址在页面上只读。
- 内置示例的工作区配置只读。

每次管理操作记在 `workspace/audit/admin.jsonl`（操作者、动作、对象、结果，不含凭据）。
