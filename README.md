# knowledge-wiki-se

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-blue.svg)](https://www.python.org/)
[![OpenAI Compatible](https://img.shields.io/badge/LLM-vLLM%20%7C%20SGLang%20%7C%20Ollama-purple.svg)](#快速开始)
[![UI: Astryx Butter](https://img.shields.io/badge/Web%20UI-Astryx%20Butter-f5c542.svg)](#web-工作台预览)

> **把散落的文档、笔记、论文与会议记录整理成有出处、有联系、可持续更新的本地知识库。**

本项目是 Anthropic 官方开源 [`claude-quickstarts/managed-agents/knowledge-wiki`](https://github.com/anthropics/claude-quickstarts/tree/main/managed-agents/knowledge-wiki) 的**自部署全栈改造版（Self-hosted Edition）**：彻底剥离对 Anthropic Managed Agents（Beta）、云端 Memory Store 与 Dynamic Workflow 的绑定，采用 **本地目录 + Git 快照 + 确定性 `asyncio` 5 阶段流水线 + 任意 OpenAI 兼容自部署模型 + 飞书在线文档增量同步 + Astryx Butter 主题 Web 工作台**，让研发团队在内网也能开箱即用。

---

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

---

## 为什么不用普通向量 RAG？

| 对比维度 | 传统向量分块 RAG | `knowledge-wiki-se` |
| :--- | :--- | :--- |
| **跨文档口径冲突** | 检索回两段矛盾切块，模型常随机“和稀泥”或盲选其一 | 显式标注 `CONFLICT:` 并进入**冲突与风险中心**，问答强制同时呈现双方口径与出处 |
| **方案演进与历史** | 新旧版本混杂，容易把已废弃初版当现行方案 | 自动记录 `was X until <date>, per <source>`，保留决策上下文与被否决方案 |
| **溯源与可审查性** | 切片来源碎片化，难以整体审查知识质量 | 纯 Markdown + YAML + `[[wikilink]]` + **Git 阶段快照**，支持逐行 Diff 与一键回滚 |
| **在线文档增量更新** | 全量重建索引或残留已删文档脏数据 | 支持**飞书文档/知识库增量同步** + `git worktree` 读写隔离，后台更新零中断线上问答 |
| **数据隐私与成本** | 常依赖云端 API，每次问答重读长原文 | **全链路本地闭环**，支持 vLLM/SGLang/Ollama，按角色大小模型分层路由 |

---

## 整体架构

![knowledge-wiki-se 整体架构](assets/architecture.png)

---

## 1 分钟零 GPU 体验（内置 Demo）

无需准备本地 GPU 或语料，clone 后即可用内置电商研发中台示例库（含 PRD/方案设计口径冲突、Redis 架构演进与风险清单）体验完整 Web 工作台：

### 方式 A：本地单命令启动

```bash
git clone https://github.com/RCliang/knowledge-wiki-se.git
cd knowledge-wiki-se
pip install -r requirements.txt fastapi "uvicorn[standard]" httpx pydantic python-multipart

# 首次构建前端静态产物（需 Node 22+ & pnpm）
cd web && pnpm install && pnpm run build && cd ..

# 单命令启动（同时托管前端与 API）
python -m kwiki serve --demo --port 8080
# 浏览器打开 http://127.0.0.1:8080
```

### 方式 B：Docker 一键启动

```bash
docker compose up --build
# 浏览器打开 http://127.0.0.1:8080
```

在「配置与 Prompt」页改配置时留意挂载方式：默认的 Demo 模式改的是容器里的文件，容器重建后会丢；换成自己的配置后，`docker-compose.yml` 里的配置文件是只读挂载的（`:ro`），页面上的「保存配置」会失败，要用这个功能得去掉 `:ro`。

---

## Web 工作台预览

前端基于 **React + Vite + Astryx（Butter 主题）** 构建，包含 6 大工作台：
- **知识库与图谱**：按 `entity_type` 筛选；检索框边输入边搜（多个关键词都要出现），结果按页面列出命中行，点一下打开该页、高亮并滚到那一行；`[[wikilink]]` 跳转、`CONFLICT:` 高亮；右侧 1/2 跳局部关系图谱，全屏图谱可按别名、描述、slug 搜索节点，只显示它周边至多 60 个节点（1/2/3 跳可切换）。目录只加载一次，构建发布、回滚或切回这个页面后自动核对更新；看过的页面再次打开不用重新请求；还没有构建时显示引导而不是报错；
- **溯源只读问答**：提问时先按问题的用词在知识库里检索一遍，命中的原句作为候选交给 Agent；SSE 流式展示 Agent 检索轨迹（`wiki_search`/`list_dir`/`read_file`/`grep_search`），回答边生成边显示，支持追问；对话保存在当前浏览器；点击 `[source:]` 滑出原文抽屉，自动定位并高亮与这句 Wiki 原文最接近的段落（找不到时按关键词高亮，可全文搜索），或直达飞书原文档；配置后也可以在飞书里私聊机器人提问；
- **冲突与风险中心**：全库自动聚合所有 `CONFLICT:` 口径冲突与 `escalations.md` 优先级风险清单；
- **飞书同步与构建台**：本地文档可以多选或拖拽上传，也可以删除（中文文件名的文档各归各的，清单里显示原文件名）；飞书变更预览（Dry Run）、同步并增量构建。上传或删除后不会自动构建，页面顶部提示「知识库还没有跟着语料更新」，点一下就增量构建。构建历史按时间排列，每次运行都显示五个阶段的进度、每一批的用时和结果、工具调用的明细；运行中取消、失败一键 `Resume`、丢弃残留运行与运行告警；
- **版本历史与 Diff**：基于 Git 快照的逐行 `markdown diff` 审查与一键回滚；
- **配置与 Prompt 管理**：`config.yaml` 按文件原文编辑，注释和排版都会保留（见「在页面上改配置」），以及按文件覆盖自定义 Prompt。

每个 Wiki 页面、每次构建、每个提交都有可以直接分享的网址，例如 `#/wiki/entities/order-service.md`、`#/runs/<run_id>`、`#/history/<提交号>`；浏览器的前进、后退和刷新都回到原处。团队自己的机器人、智能体或 AI 助手也可以通过 MCP 用这份知识库，见「用 MCP 接入」。

![冲突与风险中心（Astryx Butter 主题）](assets/screenshot-conflicts.png)

---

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
# 历史只存在浏览器里，随请求带上，服务端不存储；事实仍以 wiki/ 当前内容为准。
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

团队成员在飞书里私聊机器人提问，回答的方式和网页里一样：带出处，口径不一的时候两边都摆出来，可以追问。服务用长连接主动连到飞书收消息，不需要公网地址，也不用配回调地址。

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
| `read_wiki_page` | 读一页的正文、出处和冲突 |
| `list_conflicts` | 口径冲突和高优风险清单 |
| `get_wiki_status` | 有没有构建、当前版本、语料里还没进入知识库的变动、最近一次构建 |
| `list_runs`、`get_run` | 构建历史，一次构建的进度、失败原因和报告 |
| `start_build` | 发起构建；全量重建要同时传 `confirm_full=true`（需要操作令牌） |
| `sync_feishu` | 预览或同步飞书文档，同步后接着增量构建（需要操作令牌） |

**怎么表现的**：

- 回答和网页、飞书机器人用同一个问答核心：带出处，口径不一的时候两边都摆出来。排队也共用 `qa_concurrency`，提问前的检索（`qa_retrieve`）也是同一套。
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
cd web && pnpm test

# 前端类型检查、打包与 Astryx 合规体检
cd web && pnpm run build && pnpm exec astryx doctor --built dist
```

---

## 文档与致谢

- 改造方案设计：[knowledge-wiki自部署模型改造方案.md](knowledge-wiki自部署模型改造方案.md)
- 分阶段改造计划：[docs/改造计划.md](docs/改造计划.md)
- 前端与飞书在线文档增量更新设计：[docs/前端与飞书在线文档增量更新设计方案.md](docs/前端与飞书在线文档增量更新设计方案.md)
- 前端与编译优化清单（按部分逐项推进）：[docs/前端与编译优化清单.md](docs/前端与编译优化清单.md)
- 上游原项目：[anthropics/claude-quickstarts — managed-agents/knowledge-wiki](https://github.com/anthropics/claude-quickstarts/tree/main/managed-agents/knowledge-wiki)（MIT License）
- 开源协议：[MIT License](LICENSE)
