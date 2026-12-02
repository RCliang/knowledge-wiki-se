# knowledge-wiki-se

基于 Anthropic 官方开源项目 [`anthropics/claude-quickstarts/managed-agents/knowledge-wiki`](https://github.com/anthropics/claude-quickstarts/tree/main/managed-agents/knowledge-wiki) 的**自部署模型改造版（Self-hosted Edition）**。

本项目彻底剥离对 Anthropic Managed Agents（Beta）、云端 Memory Store 与 Dynamic Workflow 的绑定，采用 **本地目录 + Git 快照 + 确定性 Python `asyncio` 编排 + 任意 OpenAI 兼容自部署推理服务（vLLM / SGLang / Ollama 等）**，完整复刻“多文档一次蒸馏成结构化 Wiki + 全事实溯源与冲突保留 + 低成本只读问答”的核心能力，并针对**中文技术文档（PRD / 方案设计 / 架构与接口文档）+ 会议纪要**进行了深度适配。

---

## 核心特性

- **全链路本地闭环，数据不出内网**：对接任意 OpenAI 兼容端点，支持按阶段独立路由模型（如 Extract/Analyze/QA 用快速非思考模型，Resolve/Organize 用更强模型）。
- **零并发写冲突（Copy-on-Write Overlay + 确定性归并）**：并发阶段每个批次写入独立 Overlay，结束后由 `kwiki/merge.py` 按“只增不删”规则自动归并（frontmatter `aliases` 并集 + 按 `## 小节` 插回），消除上游高并发实体页 ~5% 写丢失。
- **确定性 5 阶段流水线 + 断点续传 + Git 阶段快照**：每个阶段完成后自动 `git commit`，支持失败重试、提取失败中止保护与 `--resume <RUN_ID>` 断点续传。
- **工具层沙箱与实时校验**：仅暴露 5 个极简文件工具（`list_dir` / `read_file` 分页 / `write_file` / `patch_file` / `grep_search`），防路径越界；`write_file` 落盘前实时校验 YAML frontmatter、slug 合法性与自定义 `metadata.type`，不通过当场返回报错给模型修正。
- **自部署模型稳定性护栏**：内置 `max_steps` 强制收尾、连续重复调用打断、Tool JSON 容错重试、`<think>` 思考段剥离、内联 `<tool_call>` 兜底、超长结果截断与上下文预算折叠。
- **高度可定制**：支持在 `config.yaml` 中自定义实体类型及说明（可选强校验），以及通过 `prompts_dir` 按文件局部覆盖提示词（未覆盖文件自动回退内置默认模板）。

---

## 整体架构

```mermaid
flowchart TD
    A["原始文档语料<br/>(MD/TXT/DOCX/PDF/XLSX/PPTX/EML/CSV)"] --> B["预处理 preprocess<br/>(转带 [SOURCE:] 溯源头 .txt + 按 Token 切批)"]
    B --> C["阶段 1: 并发 Extract<br/>(Semaphore 限流 + 独立 CoW Overlay → 确定性归并)"]
    C --> D["阶段 2: 单线程 Resolve<br/>(处理 open_questions/ 高优待澄清项)"]
    D --> E["阶段 3: 并发 Analyze<br/>(对照原文核验、标 CONFLICT / 演进历史、补 [[slug]])"]
    E --> F["阶段 4: 单线程 Organize<br/>(跨页合并去重、写 MOVED TO 存根、维护 _index.md & SKILL.md)"]
    F --> G["阶段 5: Finalize<br/>(sweep_stubs + wiki_lint + Git 阶段快照)"]
    G --> H["只读问答 query<br/>(仅开放 list/read/grep，强制带出处与双口径冲突呈现)"]
```

---

## 快速开始

### 1. 环境准备

需要 Python 3.11+ 与 Git：

```bash
pip install -r requirements.txt
```

### 2. 配置自部署模型

复制示例配置并修改模型地址与名称：

```bash
cp config.example.yaml config.yaml
```

> **推理服务建议**：
> - vLLM / SGLang 启动时务必开启 `--enable-auto-tool-choice` 及与模型匹配的 `--tool-call-parser`（如 `qwen`、`hermes`、`deepseek`）。
> - 强烈建议开启 **Automatic Prefix Caching（APC）**，可显著加速同阶段并发与多轮 Tool-Use。
> - Extract / Analyze / QA 属于高频工具调用，建议使用非思考（或关闭思考链）的强指令模型；非 Qwen3 模型请注释 `config.yaml` 中的 `extra_body.chat_template_kwargs`。

### 3. 预处理与分批

将待整理的原始文档放入 `workspace/raw/`（支持 `.txt` / `.md` / `.docx` / `.pdf`(文本层) / `.xlsx` / `.pptx` / `.eml` / `.csv`）：

```bash
python -m kwiki -c config.yaml preprocess
```

### 4. 构建知识库（5 阶段流水线）

```bash
python -m kwiki -c config.yaml -v build
```

若某批次因显存或网络中断，修复后可直接从断点继续（跳过已完成批次与阶段）：

```bash
python -m kwiki -c config.yaml -v build --resume <RUN_ID>
```

构建产物位于：
- `workspace/wiki/`：最终结构化 Markdown Wiki（带 Git 阶段提交历史）
- `workspace/runs/<RUN_ID>/report.json`、`metrics.json`：构建报告与各阶段 Token/耗时/工具调用统计
- `workspace/runs/<RUN_ID>/transcripts/*.jsonl`：每个 Agent 的完整工具调用轨迹

### 5. 只读问答与静态校验

```bash
# 只读问答（强制带 [source: <doc-slug> | as-of: <date>] 出处，遇 CONFLICT 同时呈现双方口径）
python -m kwiki -c config.yaml query "订单服务的核心创建接口和超时策略是什么？"

# 输出包含 token 统计与步数的 JSON
python -m kwiki -c config.yaml query "订单服务的核心创建接口和超时策略是什么？" --json

# 单独执行存根清理与静态校验
python -m kwiki -c config.yaml lint --sweep-stubs
```

---

## 自定义配置

### 1. 自定义实体类型与强校验

在 `config.yaml` 中配置 `entity_types`（支持 `类型: 说明` 映射，也兼容列表 `[service, api, rfc]` 或环境变量 `KW_ENTITY_TYPES`）：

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

strict_entity_types: true  # 开启后，write_file 写入 entities/ 时强校验 metadata.type
```

### 2. 自定义 Prompt 目录（支持单文件局部覆盖）

在 `config.yaml` 中指定 `prompts_dir`（或环境变量 `KW_PROMPTS_DIR`）：

```yaml
prompts_dir: my_prompts
```

只需在 `my_prompts/` 中放入你想修改的文件（例如 `steering.md` 或 `qa_system.md`），其余未提供的提示词会自动回退到内置 `prompts/` 目录。

---

## 项目结构

```text
knowledge-wiki-se/
├── kwiki/
│   ├── __main__.py        # CLI 入口（preprocess / build / query / lint）
│   ├── config.py          # 配置加载、分角色模型路由、自定义实体类型解析
│   ├── tools.py           # 本地沙箱 5 工具、CoW Overlay、写入即时校验
│   ├── runner.py          # 通用 OpenAI 兼容 Tool-Use 循环与稳定性护栏
│   ├── merge.py           # 并发 Overlay 确定性“只增不删”归并
│   ├── pipeline.py        # 5 阶段 asyncio 状态机、并发限流、重试与断点续传
│   ├── query.py           # 只读问答模块
│   ├── preprocess.py      # 多格式文档转带溯源头 .txt 与按 Token 分批
│   ├── lint.py            # 本地版 wiki_lint / find_stubs / sweep_stubs
│   ├── gitops.py          # Git 阶段自动快照
│   ├── metrics.py         # Token / 工具调用 / 耗时统计落盘
│   └── prompts.py         # 模板加载（支持 prompts_dir 回退）与占位符校验
├── prompts/               # 默认中文提示词模板（已适配技术文档 + 会议纪要）
├── docs/改造计划.md        # 改造设计决策与分阶段实施清单
├── reference/upstream/    # 上游原始提示词与样例存档（用于对照 diff）
├── tests/                 # 离线单元与 FakeLLM 全流程测试
├── config.example.yaml    # 完整配置示例
└── requirements.txt
```

---

## 运行测试

测试套件使用 FakeLLM，完全离线运行（无需 GPU 或外部网络）：

```bash
python -m pytest -v
```

---

## 文档与参考

- 改造方案设计：[knowledge-wiki自部署模型改造方案.md](knowledge-wiki自部署模型改造方案.md)
- 分阶段改造计划：[docs/改造计划.md](docs/改造计划.md)
- 上游原项目：[anthropics/claude-quickstarts — managed-agents/knowledge-wiki](https://github.com/anthropics/claude-quickstarts/tree/main/managed-agents/knowledge-wiki)（MIT License）
