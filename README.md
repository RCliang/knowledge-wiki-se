# knowledge-wiki-se

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-blue.svg)](https://www.python.org/)
[![OpenAI Compatible](https://img.shields.io/badge/LLM-vLLM%20%7C%20SGLang%20%7C%20Ollama-purple.svg)](#接入自己的语料与自部署模型)

> **把散落的文档、笔记、论文与会议记录整理成有出处、有联系、可持续更新的本地知识库。**

[快速开始](#快速开始) · [冲突审计与决策演进](#跨文档冲突审计与决策演进) · [接入自己的知识库](#接入自己的语料与自部署模型) · [团队部署](#裁决权限与备份) · [MCP](#7-用-mcp-接入)

新 PRD 把下单接口的 `idempotency_key` 写成了选填。技术方案第 9 行却要求必传。把草稿放进 **文档冲突体检（Diff Audit）**，就能在评审前把这两句话摆到一起，带着出处讨论是否要改接口。

![示例体检报告。左侧草稿写选填，右侧技术方案要求必传。下方另列关单时间争议和符合评审决议的缓存方案。](assets/screenshot-diff-audit.png)

同一份草稿里还有两句话。把关单时间定为 **20 分钟**，会给已有的 30 分钟与 15 分钟之争引入第三种取值。采用 **Redis Cluster（16 分片）** 则符合架构评审决议。点选任一行，就能查看对应的原文依据。

## 创建适合自己资料的知识库

当前通用化版本提供四种内置领域配置。

| 领域 | 资料和阅读入口 |
|---|---|
| 通用知识 | 主题、人物、机构、作品、事件、地点 |
| 个人阅读 | 作品、作者、评论、笔记 |
| 学术研究 | 论文、研究者、方法、数据集、研究 |
| 技术研发 | 系统、服务、接口、决策、团队等 |

使用新的 `config.example.yaml` 时默认选择通用领域。打开真实工作区的 Web 工作台后，可以检测模型、选择领域、上传或同步资料、查看 AI 推荐的类型、关系及依据、调整结构并预览构建。构建成功后可从「知识空间」浏览主要实体，再深入完整知识。创建向导内可直接浏览只读研发 Demo、检索和查看原文。实时问答需要连接模型。

CLI 用户可以在配置中指定 `profile: personal`（或 `general`、`research`、`engineering`）与 `profile_version: 1`，使用原有命令预处理、构建和问答。研发配置示例见 [examples/engineering_config.yaml](examples/engineering_config.yaml)。

已有库未选择领域时保持原有行为。调整已有库的领域或抽取规则需要先预览，再确认发布。

```bash
python -m kwiki -c config.yaml profile preview --profile research
python -m kwiki -c config.yaml profile apply --preview-id <预览ID>
```

若预览列出要移除的旧类型，需先审查影响，再以 `--archive-removed-types` 确认旧页保存在历史 Git 版本中。

领域选择和生效 Prompt 摘要随 Wiki Git 版本保存。详见[通用化方案](docs/通用化改造方案.md)和[实施进度](docs/通用化/实施进度.md)。实体首页编辑、人工保护及多空间仍属于后续阶段。

## 快速开始

内置电商示例包含 PRD、技术方案、评审纪要和预构建 Wiki。**查看示例报告、对照原文和试用裁决无需 GPU 或模型密钥。** 实时判断自己的草稿、问答和构建需要配置模型。

```bash
git clone -b feat/team-daily-kb https://github.com/RCliang/knowledge-wiki-se.git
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

服务启动后，按下面的顺序体验一次评审。

1. 打开 [文档冲突体检](http://127.0.0.1:8080/#/conflicts/preview)，点击「试用示例 PRD」。上图为固定示例回放，修改草稿会清除回放结果。
2. 打开 [冲突与风险中心](http://127.0.0.1:8080/#/conflicts)，点击关单时限，核对 PRD 第 9 行与技术方案第 15 行。
3. 点击「采用 A 方案」，写明依据，保存裁决。回到清单，展开「已裁决」即可查看记录或重新打开。Demo 裁决仅在当前浏览器会话和服务进程内保留。

## 跨文档冲突审计与决策演进

### 评审前，检查一份草稿

从冲突中心点击「检查一份新文档」，粘贴文字或选择 Markdown、TXT 文件。草稿在内存中分段，**不会进入正式语料、Wiki 或构建轨迹**。检查结束后可复制带文件名和行号的评审意见。

| 操作 | 适用场景 | 数据如何处理 |
| --- | --- | --- |
| 试用示例 PRD | 初次体验 | 仅在内置 Demo 中回放固定报告，并读取示例原文 |
| 仅检索证据 | 自己判断差异 | 在已发布知识库中检索，返回候选原文，不调用模型 |
| 实时检查 | 评审自己的草稿 | 将待审片段和候选证据发送给配置的 QA 模型，单次体检最多发起一次判断请求 |

建议每条规则单独一行。输入上限为 3 万字，检查前 12 个非标题片段，每段最多 600 字。**请核对报告中的「未判断」数量**。超长片段、证据不足或模型不可用都会影响覆盖范围。未发现冲突不能证明全文一致。

### 发布后，只看这次发生的变化

首次发布建立基线。后续可在构建报告里点击变化数字，回到对应版本的清单，也可以在冲突中心组合筛选实体类型、来源文档和处理状态。

下图用示例语料构造了前后两个 Git 版本。上一版已有支付重试争议，本次新增关单时限争议。两条争议各在实体页和风险清单中出现一次，所以 **4 处引用对应 2 个议题，点「本次新增」只剩 1 项**。默认 Demo 只有初始基线。

![发布差异示例。已选择本次新增 1，筛选后仅显示未支付订单的关单时限争议。](assets/screenshot-conflicts.png)

| 发布变化 | 如何理解 |
| --- | --- |
| 本次新增 | 上次发布时还没有出现过的议题 |
| 证据变化 | 同一议题的主张有变动，或回滚后需要重新核对 |
| 再次出现 | 先前消失的争议重新出现，或由回滚带回 |
| 已消除 | 冲突行消失，且各来源都明确给出同一配置键和一致数值 |
| 本版未检出 | 冲突行消失，但证据不足以确认原文已经统一。可在处理新议题时手动关联旧记录 |

### 并排核对原文，记录团队裁决

PRD 要求下单后 **30 分钟** 未支付才关单，技术方案的 `order.close_timeout_sec=900` 相当于 **15 分钟**。两侧可以独立搜索和滚动。页面会标出精确引文、数值匹配或关键词近似匹配，便于复核。超过两份来源时可切换对照对象。

![关单时限对照。左侧 PRD 第 9 行写明 30 分钟，右侧技术方案第 15 行配置为 900 秒。顶部显示评审结论与待同步的差异。](assets/screenshot-conflict-review.png)

**「已裁决」记录团队决定，「已消除」记录原文是否统一。** 在这个例子中，团队决定按 30 分钟执行，但技术方案还写着 900 秒。保存裁决会折叠该议题，原始文档保持原样。

- **待处理 → 已确认**，记录谁已接手以及需要核对的问题。
- **保存裁决**，采用一方或自定义结论，填写依据，可补充适用范围。可以直接裁决，也可以重新打开或更新裁决。
- **查看决策演进**，按时间追溯发布变化、裁决人、理由和当时的证据。

![决策演进时间线。关单时限在本次发布中首次出现，维护者随后决定采用 30 分钟，并记录配置需要更新。](assets/screenshot-decision-history.png)

### 下一次问答就能读取裁决

保存后无需重建。可直接提问「未支付订单现在多久关单？技术方案同步了吗？」问答会读取附有当前有效裁决的只读副本。按上面的示例，回答应先说明评审决定采用 30 分钟，再指出技术方案仍为 15 分钟，并列出依据和出处。

证据变化、冲突重新出现或版本回滚时，旧结论会留在时间线中，等待复核。旧式自由文本被改写后可能识别为新议题，系统不会仅凭相似度继承旧裁决。使用自定义 Prompt 的部署请同步 [冲突证据规则](prompts/steering.md) 和 [问答规则](prompts/qa_system.md)。

### 裁决权限与备份

- 本机直接通过回环地址访问时，可在未配置令牌的情况下提交正式裁决。团队部署请在服务进程环境变量 `KW_AUDIT_TOKENS` 中设置 JSON 对象，键为维护者姓名，值为每人独立的随机令牌。设置后在裁决表单输入自己的令牌。
- 该令牌仅保护裁决写入。通过 HTTPS 和受控反向代理保护其余 Web 管理接口。Docker Compose 会传入该环境变量，默认仍启动 Demo。使用正式库时按 [Compose 配置](docker-compose.yml) 中的注释切换启动命令。默认挂载的 `config.yaml` 为只读。
- 备份正式库时，请将 `workspace/audit/decisions.sqlite3`（处理记录）、`workspace/audit/revisions/`（版本索引）与 Wiki、语料快照一起备份。历史原文可用性取决于 `runs_retention`。

<details>
<summary>HTTP 接口与兼容性</summary>

| 接口 | 用途 |
| --- | --- |
| `GET /api/wiki/conflicts` | `issues`、`issue_count` 表示去重议题，`summary`、`conflict_delta` 表示发布变化。原始行仍在 `count`、`items` |
| `POST /api/audits/preview` | 传入 `{"text":"未支付订单 20 分钟后自动关单","retrieve_only":true}` 可仅检索证据 |
| `POST /api/wiki/conflicts/{issue_id}/events` | 提交处理状态、结论和依据。服务端校验 `revision`、`evidence_hash` 和 `seq`，并发冲突返回 409 |

详见[设计与验收方案](docs/跨文档冲突审计与决策演进方案.md)。

</details>

## 整体架构

本项目基于 Anthropic 开源的 [knowledge-wiki](https://github.com/anthropics/claude-quickstarts/tree/main/managed-agents/knowledge-wiki) 改造。Python 通过五阶段流水线把本地文件和飞书文档整理为 Markdown Wiki，用 Git 管理版本。检索按问题用词定位候选句，问答模型再读页面核实事实与出处。可接入提供 OpenAI 兼容接口的 vLLM、SGLang 或 Ollama 服务。

![knowledge-wiki-se 整体架构](assets/architecture.png)

## Web 工作台预览

| 工作台 | 常用操作 |
| --- | --- |
| 知识库与图谱 | 搜索并跳到命中行，查看前后引用和局部关系图 |
| 溯源问答 | 提问和追问，查看检索过程，点击出处打开并定位原文 |
| 冲突与风险 | 体检草稿，查看发布变化，对照原文并记录裁决，展开风险清单 |
| 飞书同步与构建 | 上传或删除本地文件，预览飞书变更，发起增量构建，取消或恢复任务 |
| 版本历史与 Diff | 查看 Git 提交和 Markdown 逐行差异，回滚到指定版本 |
| 配置与 Prompt | 编辑配置，按文件覆盖提示词 |

可分享页面地址，例如 `#/wiki/entities/order-service.md`、`#/conflicts/preview`、`#/runs/<run_id>` 和 `#/history/<提交号>`。

## 规模、耗时与成本参考

日常增量构建（`IncrementalPipeline`）按文档内容差异只对变动文档分批，**编译开销主要取决于单次变动量，而非总库文档数**。构建在独立的 `git worktree` 中异步执行，期间线上问答与浏览不中断。

> 以下为基于默认参数（`batch_tokens: 22000`、`max_concurrency: 3`、文档均长约 4,500 中文字、开启 Prefix Caching、非思考强指令模型如 Qwen3-32B / DeepSeek-V3）的**参考测算区间**；实际耗时与 Token 会随单篇长度、扫描件/图片多模态转写比例与推理吞吐浮动。

| 典型场景 | 参与编译批次数 | 预计耗时（3 并发） | Token 消耗估算 | 云端 API 参考成本（含缓存） / 自部署建议 | 线上问答影响 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **小型团队冷启动**（100 篇全量，约 45 万字） | 10 ~ 12 批 | 15 ~ 25 分钟 | 4M ~ 6M | ¥4 ~ ¥10 / 次；单卡 24G~48G（如 4090 / L40S）可顺畅运行 | 首次构建 |
| **中型团队冷启动**（1,000 篇全量，约 450 万字） | 100 ~ 110 批 | 2.5 ~ 4 小时 | 40M ~ 60M | ¥40 ~ ¥100 / 次；建议夜间一次性跑完（支持取消与断点续传） | 首次构建 |
| **千篇库日常增量**（1,000 篇总库，单次新增/修改 30 篇） | **3 ~ 4 批** | **7 ~ 10 分钟** | **1M ~ 2M** | **¥1 ~ ¥3 / 次**；内网自部署边际成本接近 0 | **零中断**（`git worktree` 隔离） |
| **千篇库高频增量**（1,000 篇总库，单次新增/修改 50 篇） | **5 ~ 6 批** | **10 ~ 15 分钟** | **2M ~ 3M** | **¥2 ~ ¥5 / 次**；建议配合 `debounce_seconds` 合并定时构建 | **零中断**（`git worktree` 隔离） |

**适用边界与持续优化**：
- **最适合**：**50 ~ 3,000 篇**高价值、强关联、存在跨文档口径冲突与决策演进的研发/业务文档库（PRD、技术方案、ADR、接口契约、评审纪要等）。
- **不适合**：十万篇级低密度归档检索（此类场景更适合全文检索或向量 RAG）。
- **千篇级增量优化**：针对千页级 `_index.md` 膨胀与大文档局部修改重读全文的问题，优先推进确定性索引生成与小改动 Diff-only 轻量增量路径，详见 [大规模文档增量编译优化方案](docs/大规模文档增量编译优化方案.md)。

## 接入自己的语料与自部署模型

### 1. 准备配置

```bash
cp config.example.yaml config.yaml
```

编辑 `config.yaml`，填入你的 OpenAI 兼容推理端点（vLLM / SGLang / Ollama 等）：
- vLLM / SGLang 启动时务必开启 `--enable-auto-tool-choice` 及匹配的 `--tool-call-parser`，强烈建议开启 **Automatic Prefix Caching（APC）**。
- Extract / Analyze / QA 建议使用非思考强指令模型；非 Qwen3 模型请注释 `extra_body.chat_template_kwargs`。
- 文档里的图片（扫描页、架构图、截图、图表）默认交给多模态模型转写：把 `models.vision` 指向多模态模型（默认沿用 `default_model`）；没有多模态模型时设 `transcribe_images: false`。
- **macOS 开了系统代理时**（Clash 等工具），Python 的 HTTP 客户端会把发往本机模型端点的请求也交给代理，返回 502。启动前执行 `export NO_PROXY=127.0.0.1,localhost`（模型在内网其他机器时把它的地址也加上）。

### 2. CLI 工作流（也可全部在 Web 控制台完成）

```bash
# 1. 将原始文档（.md/.txt/.docx/.pdf/.xlsx/.pptx/.eml/.csv）放入 workspace/raw/ 后预处理分批
python -m kwiki -c config.yaml preprocess

# 2. 执行 5 阶段确定性构建（支持 --resume <RUN_ID> 断点续传）
python -m kwiki -c config.yaml -v build

# 3. 只读问答
python -m kwiki -c config.yaml query "订单服务的核心创建接口和超时策略是什么？"

# 4. 静态校验与存根清理
python -m kwiki -c config.yaml lint --sweep-stubs

# 5. 启动完整 Web 工作台与 API（包含飞书定时同步调度器）
python -m kwiki -c config.yaml serve --port 8080
```

---

## 自定义配置

### 1. 自定义实体类型与强校验

在 `config.yaml` 中自由定义 `entity_types`（支持 `类型: 中文说明` 映射或列表），开启 `strict_entity_types: true` 后，`write_file` 落盘前会实时拦截非法 `metadata.type` 并引导模型修正：

```yaml
entity_types:
  system: 完整业务系统或子平台
  service: 独立部署的后端服务/微服务
  module: 服务内部核心模块或组件
  feature: 业务功能/需求特性
  api: 对外或跨服务核心接口
  data_model: 核心数据表、消息结构或领域模型
  decision: 重要架构或方案决策（ADR）
  team: 研发/产品/运维团队
  person: 负责人/Owner
  milestone: 关键版本或上线里程碑
strict_entity_types: true
```

### 2. 自定义 Prompt 目录（支持按文件局部覆盖）

在 `config.yaml` 中设置 `prompts_dir: my_prompts`（或环境变量 `KW_PROMPTS_DIR`），只需在目录内放入需要修改的 `.md` 文件，其余未覆盖模板会自动回退到内置 `prompts/`。追问时附加在问答提示词后的说明来自 `prompts/qa_history.md`，同样可以覆盖。

### 3. 图片转写与运行保留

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

一个构建任务如果在工具调用步数上限处被截断（`limits.max_steps`），会按失败处理：重试后仍然如此则中止发布，调高步数或调小 `batch_tokens` 后 `Resume` 只重跑受影响的批次。

### 4. 溯源问答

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

**提问前的检索**是纯词法的，不需要模型，也不需要向量库：中文按两字片段、英文和标识符按整词和拆开后的部件（`order-service` 也按 `order`、`service` 找）匹配，按 BM25 排序，一页最多先给两条。别名、错误码、接口路径、配置键这类关键词问题，以及用词和知识库接近的口语化问法，都能直接定位到行；页面「检索轨迹」的第一条 `wiki_search` 就是它。它只认字面：问题换了说法、用词和知识库对不上时会检索不到，这时 Agent 回到读索引的老路子，所以候选为空不等于知识库没有收录。页面的名字和别名写得全（`name`、`aliases`），检索才准。想比较开关前后的效果，改 `qa_retrieve` 后直接再问一次，不用重启；网页、飞书机器人和 MCP 用的是同一套；命令行加 `--json` 时输出里的 `leads` 就是这次检索到的候选。

如果用自己的 `prompts_dir` 覆盖了 `qa_system.md`：候选照样会附在问题下面（候选自带一句说明），但内置提示词里「先看候选、到原文核实、没有候选不代表没收录」的指引不会带上，需要的话照内置模板写进自己的版本。

对话记录只保存在当前浏览器（最近 20 轮），换设备或清除站点数据后会丢失。回答失败时会显示错误并提供「重试」；回答过程中可以随时「停止」。
点击出处时的段落定位是启发式的（按数字、日期、标识符和中文词片段匹配），Wiki 里的句子是模型的转述，未必每次都能定位到；定位不到时抽屉会明确提示，并按关键词高亮。

### 5. 在页面上改配置

「配置与 Prompt」页编辑的是 `config.yaml` 的原文：注释、排版、顺序都原样保留，保存时只改动改过的行，不用重启。密钥（`api_key`、`app_secret`、`verification_token`、`mcp_token`、`mcp_operate_token`）显示为 `'********'`，不改动它就沿用原来的值；要换密钥，直接在原位置填新的。保存前会校验整份配置，不通过就不写入，并指出问题在第几行；写入之前，上一版会留一份在同目录的 `config.yaml.bak`（只留最近一份，含密钥，不要提交到仓库）。
`workspace`、`raw_dir`、`prompts_dir` 不能在页面上改，它们决定服务从哪里读数据，改了要重启，请直接改文件。

### 6. 飞书问答机器人

团队成员在飞书里私聊机器人提问，回答的方式和网页里一样：未裁决时列出双方口径和出处，已裁决时先说明结论和依据，可以追问。服务用长连接主动连到飞书收消息，不需要公网地址，也不用配回调地址。

**在飞书开放平台上要做的事**（应用要已经是「企业自建应用」）：

1. 「应用能力」里添加「机器人」。
2. 「权限管理」里开通：`im:message.p2p_msg:readonly`（读取用户发给机器人的单聊消息）和 `im:message:send_as_bot`（以应用的身份发消息）。
3. 「事件与回调」里把订阅方式选成「使用长连接接收事件」，并添加事件「接收消息 v2.0」（`im.message.receive_v1`）。保存时服务要已经连上，所以先做下面第 4 步。
4. 在 `config.yaml` 里打开，然后（重新）启动服务：

   ```yaml
   feishu_bot: true
   sync:
     feishu:
       app_id: "${FEISHU_APP_ID}"
       app_secret: "${FEISHU_APP_SECRET}"
   # 可选：网页的访问地址。配上之后，机器人卡片里会带上「提到的页面」的链接。
   public_url: https://kb.example.com
   ```

5. 发一个新版本，等审核通过。

**怎么用、怎么表现的**：

- 只回答私聊。群聊里的消息这次不回。
- 收到问题先发一张卡片「正在查…」；要排队时改成「排队中」；答完后同一张卡片变成回答加出处。中途出错会写原因。
- 每个私聊各带各的上下文，追问规则和网页一样（`qa_history_turns`、`qa_history_chars`）。上下文只记在服务的内存里，服务重启后清空。
- 飞书文档的出处直接打开原文；回答里提到的 Wiki 页面，在配了 `public_url` 时可以点开。
- 「语料同步与构建」页的标题旁边显示机器人的状态：已连接、连接中，或者没连上的原因。飞书拒绝时的原因会原样显示（多半是凭据不对，或者没开机器人能力、没订阅事件）。
- 在配置页改了凭据并保存，会重新连接；飞书拒绝之后再保存一次（哪怕配置没变）也会重连。
- 同时回答几个问题沿用 `qa_concurrency`，超出的排队，和网页共用同一个队列。

**注意**：按飞书 SDK 当前的做法，长连接是服务直接连到飞书的，不经过 `HTTPS_PROXY` 这类代理设置，所以服务器要能直接访问飞书。机器人功能依赖飞书官方 SDK（`lark-oapi`，已写在 `requirements.txt` 里）。

### 7. 用 MCP 接入

自己的机器人、智能体平台或 AI 助手（Cursor、Claude 这类）可以通过 MCP 直接用这份知识库，不用再各自写一套对接。服务在 `/mcp` 上提供工具：不绑定任何一个 IM，也不向任何一方推送消息，构建好了由调用方自己来查。

**打开**：在 `config.yaml` 里配令牌（也可以用环境变量 `KW_MCP_TOKEN`、`KW_MCP_OPERATE_TOKEN`），至少配一个才会开放；在配置页里保存后马上生效，不用重启。

```yaml
mcp_token: "…"          # 只能提问、阅读、查看
mcp_operate_token: "…"  # 还能发起构建和同步，和上面不能相同
```

令牌用长随机串（`openssl rand -hex 32`），不要用口令。给 AI 助手配 `mcp_token`，免得它一次误调用就跑起重构建；只有确实要让它维护知识库的程序才配 `mcp_operate_token`。

**接入**：在客户端里添加一个 Streamable HTTP 类型的 MCP 服务，地址是 `http://<服务地址>:<端口>/mcp`，请求头带 `Authorization: Bearer <令牌>`。令牌只能放在请求头里；写在地址后面的方式不支持，它会留在访问日志里。接进来的程序要能访问到服务的地址。

| 工具 | 做什么 |
| :--- | :--- |
| `ask_question` | 向知识库提一个问题，立刻返回问询号（`question_id`） |
| `get_answer` | 用问询号取回答；没答完时最多等 50 秒，也可以稍后再取 |
| `search_wiki` | 按关键词找页面和命中的行 |
| `read_wiki_page` | 读一页的正文、出处、冲突和裁决状态 |
| `list_conflicts` | 去重议题、发布差异、裁决历史、原始冲突行和高优风险清单 |
| `get_wiki_status` | 有没有构建、当前版本、语料里还没进入知识库的变动、最近一次构建 |
| `list_runs`、`get_run` | 构建历史，一次构建的进度、失败原因和报告 |
| `start_build` | 发起构建；全量重建要同时传 `confirm_full=true`（需要操作令牌） |
| `sync_feishu` | 预览或同步飞书文档，同步后接着增量构建（需要操作令牌） |

**怎么表现的**：

- 回答和网页、飞书机器人用同一个问答核心：未裁决时列出双方口径和出处，已裁决时先说明结论和依据。排队也共用 `qa_concurrency`，提问前的检索（`qa_retrieve`）也是同一套。
- 一次问答通常要几十秒到几分钟，而 MCP 客户端等一次调用常在 60 秒左右就超时，所以提问分两步：`ask_question` 立刻返回，`get_answer` 最多等 50 秒，没好就返回当前状态（排队中第几个，或者正在查），再取一次。回答在服务的内存里保留一小时，服务重启就没了。
- 追问时把此前几轮问答放进 `ask_question` 的 `history`，规则和网页一样（`qa_history_turns`、`qa_history_chars`）。
- `get_answer` 返回里的 `unanswered` 为 `true`，表示回答以「知识库中未收录」开头：知识库里没有这部分内容。

用官方 Python SDK（2.x）写的调用示例，和官方文档里带请求头的写法一致：

```python
import asyncio

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client


async def main() -> None:
    async with httpx2.AsyncClient(
        headers={"Authorization": "Bearer <令牌>"},
        timeout=httpx2.Timeout(30.0, read=300.0),
    ) as http_client:
        transport = streamable_http_client("http://127.0.0.1:8080/mcp", http_client=http_client)
        async with Client(transport) as client:
            asked = (await client.call_tool("ask_question", {"question": "订单服务的超时策略是什么？"})).structured_content
            taken = (await client.call_tool("get_answer", {"question_id": asked["question_id"]})).structured_content
            if taken["state"] != "done":  # 还在排队或正在查：稍后再取一次
                taken = (await client.call_tool("get_answer", {"question_id": asked["question_id"]})).structured_content
            print(taken.get("answer") or taken)


asyncio.run(main())
```

`timeout` 那一行要留着：不写的话默认只等 5 秒，一次慢一点的调用就会超时。macOS 开着系统代理（Clash 这类）时，再给 `httpx2.AsyncClient` 加上 `trust_env=False`，否则发往本机服务的请求会交给代理。

**注意**：这个功能依赖 MCP 官方 Python SDK（`mcp`，已写在 `requirements.txt` 里）。

---

## 项目结构

```text
knowledge-wiki-se/
├── kwiki/                 # Python 核心引擎、增量同步与 FastAPI 服务
│   ├── __main__.py        # CLI（preprocess / build / query / lint / serve）
│   ├── server.py          # FastAPI + SSE + 静态前端托管
│   ├── pipeline.py        # 5 阶段 asyncio 状态机、并发限流、重试与断点续传
│   ├── incremental.py     # 增量更新（Added / Modified / Deleted + Scoped Organize）
│   ├── audit.py           # 冲突去重、版本差异、裁决历史与问答快照
│   ├── preview.py         # 草稿体检、原文召回与示例回放
│   ├── worktree.py        # git worktree 读写隔离与原子发布
│   ├── sync/              # 飞书文档/知识库连接器、manifest 与轮询/Debounce 调度
│   ├── tools.py           # 本地沙箱 5 工具、CoW Overlay 与写入即时校验
│   ├── runner.py          # OpenAI 兼容 Tool-Use 循环与稳定性护栏
│   ├── merge.py           # 并发 Overlay 确定性“只增不删”归并
│   ├── query.py           # 只读问答引擎（流式输出、多轮历史）
│   ├── search.py          # 提问前的词法检索：按问题的用词找到 wiki/ 里的行，作为候选
│   ├── bot.py             # 飞书问答机器人：长连接收消息，用卡片回答
│   ├── mcp.py             # 对外提供 MCP 工具（/mcp）：提问、检索、状态、构建与同步
│   ├── preprocess.py      # 多格式文档转溯源 .txt 与按 Token 分批；图片位置留给多模态模型转写
│   ├── vision.py          # 把文档里的图片交给 OpenAI 兼容多模态模型转写
│   └── lint.py            # 本地版 wiki_lint / sweep_stubs
├── web/                   # React + Vite + Astryx (Butter 主题) 前端工作台
├── prompts/               # 默认中文提示词模板（已适配技术文档 + 会议纪要）
├── examples/              # 零 GPU 内置 Demo 语料与预构建 Wiki
├── docs/                  # 改造计划与前端/飞书增量更新设计方案
├── tests/                 # 离线单元与 FakeLLM 全流程测试
├── Dockerfile             # 多阶段构建（Node + Python 单镜像部署）
├── docker-compose.yml
└── config.example.yaml
```

---

## 运行测试

```bash
# 后端离线测试（FakeLLM，无需 GPU）
python -m pytest -v

# 前端单元测试（网址、SSE 解析、出处定位、图谱与搜索、构建时间线与进度的逻辑，不需要浏览器）
pnpm --dir web test

# 前端类型检查、打包与 Astryx 合规体检
pnpm --dir web run build
pnpm --dir web exec astryx doctor --built dist
```

---

## 文档与致谢

- [跨文档冲突审计与决策演进方案](docs/跨文档冲突审计与决策演进方案.md)
- [大规模文档增量编译优化方案](docs/大规模文档增量编译优化方案.md)
- [MCP 与知识库事件通知集成方案](docs/渠道与集成架构设计方案.md)
- 改造方案设计：[knowledge-wiki自部署模型改造方案.md](knowledge-wiki自部署模型改造方案.md)
- 分阶段改造计划：[docs/改造计划.md](docs/改造计划.md)
- 前端与飞书在线文档增量更新设计：[docs/前端与飞书在线文档增量更新设计方案.md](docs/前端与飞书在线文档增量更新设计方案.md)
- 前端与编译优化清单（按部分逐项推进）：[docs/前端与编译优化清单.md](docs/前端与编译优化清单.md)
- 上游原项目：[anthropics/claude-quickstarts — managed-agents/knowledge-wiki](https://github.com/anthropics/claude-quickstarts/tree/main/managed-agents/knowledge-wiki)（MIT License）
- 开源协议：[MIT License](LICENSE)
