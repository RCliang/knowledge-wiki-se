# Anthropic `knowledge-wiki` 自部署模型改造方案

> **参考原仓库**：`https://github.com/anthropics/claude-quickstarts/tree/main/managed-agents/knowledge-wiki`  
> **改造目标**：剥离对 Anthropic Managed Agents（Beta）、云端 Memory Store 与 Dynamic Workflow 的强绑定，基于 **本地目录 / Git + 确定性 Python 编排脚本 + 自部署 OpenAI 兼容模型**，复刻其最核心的“多文档一次蒸馏成结构化 Wiki + 溯源与冲突保留 + 只读低成本问答”能力。

---

## 一、背景与改造边界

原版 `knowledge-wiki` 的核心价值在于**工作流设计与提示词工程**（分批提取 → 缺口补全 → 并发核验与冲突标注 → 单线程全局收口 → 静态 Lint 校验），但运行时强绑定 Anthropic 平台：

| 维度 | 原版实现（Anthropic 托管） | 自部署改造版（本地可控） |
| :--- | :--- | :--- |
| **模型推理** | 仅限 Claude 系列（默认 `claude-haiku-5-5` / `claude-sonnet-5-5`） | 任意 OpenAI 兼容自部署服务（vLLM / SGLang / Ollama 等） |
| **存储底座** | 云端 Managed Memory Store（`/mnt/memory/`，单文件 100 KB 上限） | 本地文件系统 + Git 仓库（无 100 KB 限制，按阶段自动 commit） |
| **流程编排** | Lead Agent（Sonnet）动态生成并调度 Dynamic Workflow | 确定性 Python `asyncio` 状态机（支持断点续传与并发限流） |
| **并发安全** | 靠 Prompt 约束“写后回读 3 轮”（高并发实体页仍有 ~5% 丢失） | 代码层强制隔离（分批次草稿目录 / 文件锁）+ 工具层实时格式校验 |
| **数据隐私** | 语料需上传至 Anthropic 会话沙箱 | 全链路本地闭环，数据不出内网 |

---

## 二、改造后整体架构

```mermaid
flowchart TD
    A["原始文档语料 (PDF/Word/Excel/PPT/MD)"] --> B["预处理 normalize_any()<br/>(复用 utilities.py，生成带溯源头 .txt)"]
    B --> C["按 Token 上限切分批次<br/>(建议单批 15K~30K Token)"]
    C --> D["阶段 1: 并发 Extractor<br/>(Semaphore 限流，输出至 batch 独立草稿)"]
    D --> E["阶段 2: Resolver<br/>(处理 Extractor 标记的 top gaps)"]
    E --> F["阶段 3: 并发 Analyzer<br/>(对照原文核验、标 CONFLICT、补 [[slug]])"]
    F --> G["阶段 4: 单线程 Organizer<br/>(跨批合并、重命名、写 MOVED TO 存根、维护 _index.md)"]
    G --> H["阶段 5: sweep_stubs() + wiki_lint()<br/>(复用 utilities.py，校验通过后 git commit)"]
    H --> I["只读问答 Agent<br/>(仅开放 list/read/grep，强制带出处回答)"]
```

---

## 三、资产盘点：直接复用 vs 需要重写

### 1. 直接复用（几乎零改动）
- **`utilities.py` 文档标准化部分**：`normalize_any()`、`normalize_pdf()`、`normalize_docx()` 等多格式转带溯源头 `.txt` 的工具函数。
- **`utilities.py` 后置静态校验部分**：`wiki_lint()`（检查 `[[wikilink]]`、slug 合法性、YAML frontmatter 完整性）和 `sweep_stubs()`（清理 `"MOVED TO [[b-slug]]"` 存根文件）。
- **`prompts/` 业务规则核心**：`analyzer_system.md`、`organizer_system.md`、`baseline_system.md` 中的事实溯源、冲突标记（`CONFLICT:`）、时间线替代（`"was X until ..."`）与双向链接规则。

### 2. 需要重写或移除
- **彻底移除**：`prompts/lead_system.md` 及所有 `anthropic` SDK 的 `managed_agents`（Memory Store / Session / Dynamic Workflow）调用代码。
- **全新实现**：
  1. OpenAI 兼容的通用 Agent Tool-Use Runner；
  2. 本地沙箱文件工具集（带路径校验、写锁与即时格式校验）；
  3. 确定性 Python 异步编排器（含断点续传、失败重试、GPU 并发限流）；
  4. 适配自部署模型的 Prompt 补丁与 Few-Shot 样例；
  5. 只读问答入口与 Token/耗时监控护栏。

---

## 四、核心模块详细改造设计

### 4.1 通用 Agent Runner（替换 Managed Agents Session）

使用 `openai.AsyncOpenAI` 统一对接自部署推理引擎（vLLM / SGLang / Ollama），实现轻量级 Tool-Use 循环（约 100 行 Python）：

- **极简工具集（仅暴露 5 个工具，降低自部署模型选错工具的概率）**：
  1. `list_dir(path)`：列出目录及文件大小。
  2. `read_file(path, start_line=1, end_line=200)`：**必须支持按行分段读取**，避免模型一次读入超大文件撑爆上下文。
  3. `write_file(path, content)`：创建或覆盖 Markdown 文件（仅写入阶段可用）。
  4. `patch_file(path, old_str, new_str)`：精确局部替换，减少整文件重写造成的截断和耗时。
  5. `grep_search(query, path=".")`：按关键词或 `[[slug]]` 快速定位已有 Wiki 页面。
- **稳定性护栏（针对自部署模型必加）**：
  - `max_steps` 上限（例如单次任务最多 25～40 轮工具调用，超限强制收尾）。
  - **重复调用检测**：连续 2～3 次调用完全相同的 `(tool_name, args)` 时，注入系统提示打断死循环。
  - **Tool JSON 容错**：解析工具参数失败时，把具体 JSON 错误返回给模型重试（最多 2 次），不要直接抛异常中断整批任务。

---

### 4.2 本地目录 + Git 存储（替换 Memory Store）

用本地目录结构替代 `/mnt/session/uploads/` 和 `/mnt/memory/`：

```text
workspace/
├── data_room/
│   └── docs/              # 只读：预处理后的带溯源头 .txt 语料
├── wiki_drafts/           # 并发阶段各批次独立草稿目录（零写冲突）
│   ├── batch_01/
│   └── batch_02/
├── wiki/                  # Git 仓库：最终结构化 Markdown Wiki
│   ├── _index.md
│   ├── escalations.md
│   └── *.md
└── runs/                  # 运行日志、断点状态 checkpoint.json、token 统计
```

**关键工程改进**：
1. **消除官方 ~5% 并发写丢失**：
   - **推荐方案（分目录草稿 + 单线程归并）**：Extractor / Analyzer 并发跑时，各自读写 `wiki_drafts/batch_XX/`（可只读参考已有 `wiki/`），彻底消除并发覆盖；最终由单线程 **Organizer** 统一合并去重写入 `wiki/`。
   - **备选方案（共享目录 + 文件锁）**：若希望 Analyzer 直接实时看到彼此写入，在 `write_file` / `patch_file` 内按目标文件路径加 `filelock`。
2. **工具层强制沙箱与即时校验**：
   - 所有路径经 `Path.resolve()` 校验，禁止 `../` 越界访问，只读阶段直接屏蔽 `write_file` / `patch_file`。
   - `write_file` 落盘前直接校验 YAML frontmatter（必须含 `name`、`description`）及基本 Markdown 语法；**不通过则拒绝写入，并把报错作为 Tool Result 返回给模型当场修正**。
3. **Git 阶段快照**：每完成一个阶段（Extractor / Resolver / Analyzer / Organizer），自动执行 `git add -A && git commit -m "stage: <name>"`，天然支持 Diff 审查与一键回滚。

---

### 4.3 确定性 Python 异步编排器（替换 `lead_system.md`）

砍掉 `Lead Agent`，用确定性 Python 状态机直接驱动 5 个阶段：

1. **分批策略**：不再按原仓库的粗粒度文件数硬切，而是按估算 Token 数切批，**单批语料控制在 15K～30K Token**（适配多数自部署模型在 32K～64K 上下文内的最佳注意力区间）。
2. **并发限流**：通过 `asyncio.Semaphore(MAX_CONCURRENCY)` 控制并发数（根据本地 GPU 显存和 KV Cache 容量设为 `2~4`），防止同时打爆显存导致请求排队超时。
3. **失败重试与中止策略（保留原版核心严谨性）**：
   - 单个批次 Extractor / Analyzer 失败自动重试 1 次；
   - 若重试后仍失败，记录状态到 `runs/checkpoint.json` 并中止进入下一阶段，避免静默产出残缺 Wiki；
   - 修复后重新运行脚本可从 `checkpoint.json` 跳过已完成批次，直接**断点续传**。

---

### 4.4 `prompts/` 提示词改造清单

对原仓库 `prompts/` 下的核心提示词做 4 项定点改造：

1. **路径与工具对齐**：将 `/mnt/memory/` 替换为相对路径（如 `wiki/` 或 `draft/`），将 `/mnt/session/uploads/corpus/` 替换为 `data_room/docs/`，并把工具调用说明与 4.1 节的 5 个工具名严格一致。
2. **移除 Anthropic 专属限制**：
   - 删掉单文件不得超过 100 KB 的硬限制（可改为软建议“单页过长时按子主题拆分”）；
   - 删掉 `organizer_system.md` 中根目录 `SKILL.md` 的 slug 不得包含 `"claude"` / `"anthropic"` 等平台限制。
3. **补充 Few-Shot 标准输出样例**：
   - 在 `analyzer_system.md` 末尾补 1 个完整的实体页 Markdown 示例（明确展示 YAML frontmatter、带出处日期的事实条目、`CONFLICT: <来源A, 日期> says ...; <来源B, 日期> says ...` 以及 `[[slug]]` 双向链接）；
   - 在 `organizer_system.md` 末尾补 1 个合并重命名与 `"MOVED TO [[target-slug]]"` 存根的标准示例。
4. **收紧中文/中英混合规范（如用于中文语料）**：
   - 明确约定文件名 slug 规则（如全小写英文/拼音连字符，避免中文文件名在不同系统下链接失效），正文与 `_index.md` 摘要使用中文。

---

### 4.5 只读问答与监控护栏

- **只读问答 Agent**：复用同一个 Agent Runner，仅注册 `list_dir`、`read_file`、`grep_search` 三个只读工具，System Prompt 要求先读 `_index.md` 定位相关页面，再按需读取细节，**每条结论必须附带原始文档出处与日期**；遇到 `CONFLICT:` 条目必须向用户同时呈现双方口径。
- **监控与熔断**：记录每个阶段的 Prompt Token、Completion Token、工具调用次数与耗时，写入 `runs/metrics.json`，便于对比不同自部署模型和分批大小的效果与速度。

---

## 五、自部署推理侧配置与模型选型建议

1. **必须启用原生 Tool Calling 解析**：
   - vLLM / SGLang 启动时务必开启 `--enable-auto-tool-choice`，并配置与模型匹配的 `--tool-call-parser`（如 `qwen`、`hermes`、`deepseek` 等）。
   - 优先选择工具调用稳定性高的指令模型（如 Qwen3 系列、DeepSeek-V3 等）。
2. **务必开启 Prefix Caching（前缀缓存）**：
   - 同一阶段的并发批次共享长 System Prompt，且单个 Agent 的多轮 Tool-Use 对话前缀高度重叠；开启 Automatic Prefix Caching（APC）后，解析速度通常可提升 **1 倍以上**。
3. **大小 / 快慢模型分层搭配（复刻官方 Haiku + Sonnet 思路）**：
   - **Extractor / Analyzer / 只读问答**：使用**非思考（或低思考）强指令模型**。这类任务高频调用工具，如果用重推理模型每次 `read_file` 前输出几千字思考链，整体耗时会成倍膨胀。
   - **Resolver / Organizer**：需要跨文档整合、判断隐蔽冲突和全局目录重构，可路由到更强参数模型或开启推理模式。

---

## 六、推荐改造后项目目录结构

```text
local-knowledge-wiki/
├── config.py                 # 模型 endpoint、分批 token 上限、并发度、路径配置
├── runner.py                 # 通用 OpenAI 兼容 Tool-Use 循环 + 步数/死循环护栏
├── tools.py                  # 本地沙箱 5 工具 + filelock + write_file 即时校验
├── pipeline.py               # 确定性 asyncio 编排器（分批/重试/断点续传/Git commit）
├── query.py                  # 只读问答 CLI / API 入口
├── preprocess.py             # 复用原仓库 utilities.py 的 normalize_any 等转换逻辑
├── lint.py                   # 复用原仓库 utilities.py 的 wiki_lint / sweep_stubs
├── prompts/
│   ├── extractor_system.md
│   ├── resolver_system.md
│   ├── analyzer_system.md    # 改造路径 + 补充 Few-Shot 示例
│   ├── organizer_system.md   # 改造路径 + 去平台限制 + 补充 Few-Shot 示例
│   └── qa_system.md          # 只读问答系统提示词
└── requirements.txt          # openai, filelock, python-docx, openpyxl, python-pptx, pypdf, pyyaml
```

---

## 七、分阶段实施路线与工期估算

| 阶段 | 核心交付物 | 预计工期 | 验收标准 |
| :--- | :--- | :--- | :--- |
| **Phase 1：最小闭环 MVP** | `preprocess.py` + `tools.py` + `runner.py` + 串行 `pipeline.py` | **1～2 天** | 用 3～5 份测试文档端到端产出 `wiki/` 并通过 `wiki_lint`，只读问答能正确带出处回答 |
| **Phase 2：并发与工程加固** | 分目录草稿并发 + `checkpoint.json` 断点续传 + Git 自动快照 + `write_file` 即时校验 | **2～3 天** | 模拟单批失败能正常重试/中止并续传；全量跑完零写冲突、零孤立死链 |
| **Phase 3：模型与 Prompt 回归** | 针对自部署模型调优分批大小、Few-Shot 示例、冲突检出率与问答准确率评测 | **2～3 天** | 人工注入的跨文档冲突（如不同口径数据）100% 检出并正确标记 `CONFLICT:` |
