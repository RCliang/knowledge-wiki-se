# knowledge-wiki-se

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-blue.svg)](https://www.python.org/)
[![OpenAI Compatible](https://img.shields.io/badge/LLM-vLLM%20%7C%20SGLang%20%7C%20Ollama-purple.svg)](#快速开始)
[![UI: Astryx Butter](https://img.shields.io/badge/Web%20UI-Astryx%20Butter-f5c542.svg)](#web-工作台预览)

> **把杂乱的文档库、PRD、方案设计与会议纪要，一次蒸馏成带出处、留冲突、可追踪演进的本地结构化知识库。**

本项目是 Anthropic 官方开源 [`claude-quickstarts/managed-agents/knowledge-wiki`](https://github.com/anthropics/claude-quickstarts/tree/main/managed-agents/knowledge-wiki) 的**自部署全栈改造版（Self-hosted Edition）**：彻底剥离对 Anthropic Managed Agents（Beta）、云端 Memory Store 与 Dynamic Workflow 的绑定，采用 **本地目录 + Git 快照 + 确定性 `asyncio` 5 阶段流水线 + 任意 OpenAI 兼容自部署模型 + 飞书在线文档增量同步 + Astryx Butter 主题 Web 工作台**，让研发团队在内网也能开箱即用。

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

---

## Web 工作台预览

前端基于 **React + Vite + Astryx（Butter 主题）** 构建，包含 6 大工作台：
- **知识库与图谱**：按 `entity_type` 筛选、全文检索、`[[wikilink]]` 跳转、`CONFLICT:` 高亮、右侧 1/2 跳局部关系图谱与全屏图谱视图；
- **溯源只读问答**：SSE 流式展示 Agent 检索轨迹（`list_dir`/`read_file`/`grep_search`），点击 `[source:]` 滑出原文抽屉或直达飞书原文档；
- **冲突与风险中心**：全库自动聚合所有 `CONFLICT:` 口径冲突与 `escalations.md` 优先级风险清单；
- **飞书同步与构建台**：本地上传、飞书变更预览（Dry Run）、同步并增量构建、实时事件流、Token/耗时统计、`wiki_lint` 体检与失败一键 `Resume`；
- **版本历史与 Diff**：基于 Git 快照的逐行 `markdown diff` 审查与一键回滚；
- **配置与 Prompt 管理**：脱敏编辑 `config.yaml` 与按文件覆盖自定义 Prompt。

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

在 `config.yaml` 中设置 `prompts_dir: my_prompts`（或环境变量 `KW_PROMPTS_DIR`），只需在目录内放入需要修改的 `.md` 文件，其余未覆盖模板会自动回退到内置 `prompts/`。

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
│   ├── query.py           # 只读问答引擎
│   ├── preprocess.py      # 多格式文档转溯源 .txt 与按 Token 分批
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

# 前端类型检查、打包与 Astryx 合规体检
cd web && pnpm run build && pnpm exec astryx doctor --built dist
```

---

## 文档与致谢

- 改造方案设计：[knowledge-wiki自部署模型改造方案.md](knowledge-wiki自部署模型改造方案.md)
- 分阶段改造计划：[docs/改造计划.md](docs/改造计划.md)
- 前端与飞书在线文档增量更新设计：[docs/前端与飞书在线文档增量更新设计方案.md](docs/前端与飞书在线文档增量更新设计方案.md)
- 上游原项目：[anthropics/claude-quickstarts — managed-agents/knowledge-wiki](https://github.com/anthropics/claude-quickstarts/tree/main/managed-agents/knowledge-wiki)（MIT License）
- 开源协议：[MIT License](LICENSE)
