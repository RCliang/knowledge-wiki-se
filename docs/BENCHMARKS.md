# 评测与规模参考

[返回 README](../README.md) · [English summary](#english-summary)

这份文档把三类数字分开，避免把估算当成实测：

| 类别 | 是什么 | 现状 |
| --- | --- | --- |
| **实测结果** | 在写明的模型版本、样本与命令下跑出来的数字，可复现。 | 尚无跨领域的真实模型评测记录；补齐后会在这里给出模型版本、样本、命令、耗时、Token 与差错案例。 |
| **参考估算** | 按默认参数和假设的文档长度推算的区间，用于判断量级。 | 下文的规模、耗时与成本表。 |
| **计划指标** | 准备在真实模型评测里衡量的量。 | 来源支持率、跨领域准确率、长周期使用效果。 |

<a id="规模耗时与成本参考"></a>

## 规模、耗时与成本参考

日常增量构建（`IncrementalPipeline`）按文档内容差异只对变动文档分批，**编译开销主要取决于单次变动量，而非总库文档数**。构建在独立的 `git worktree` 中异步执行，期间线上问答与浏览不中断。

> 以下为**参考测算区间**，不是实测结果。基于默认参数（`batch_tokens: 22000`、`max_concurrency: 3`、文档均长约 4,500 中文字、开启 Prefix Caching、非思考强指令模型如 Qwen3-32B / DeepSeek-V3）；实际耗时与 Token 会随单篇长度、扫描件/图片多模态转写比例与推理吞吐浮动。

| 典型场景 | 参与编译批次数 | 预计耗时（3 并发） | Token 消耗估算 | 云端 API 参考成本（含缓存） / 自部署建议 | 线上问答影响 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **小型团队冷启动**（100 篇全量，约 45 万字） | 10 ~ 12 批 | 15 ~ 25 分钟 | 4M ~ 6M | ¥4 ~ ¥10 / 次；单卡 24G~48G（如 4090 / L40S）可顺畅运行 | 首次构建 |
| **中型团队冷启动**（1,000 篇全量，约 450 万字） | 100 ~ 110 批 | 2.5 ~ 4 小时 | 40M ~ 60M | ¥40 ~ ¥100 / 次；建议夜间一次性跑完（支持取消与断点续传） | 首次构建 |
| **千篇库日常增量**（1,000 篇总库，单次新增/修改 30 篇） | **3 ~ 4 批** | **7 ~ 10 分钟** | **1M ~ 2M** | **¥1 ~ ¥3 / 次**；内网自部署边际成本接近 0 | **零中断**（`git worktree` 隔离） |
| **千篇库高频增量**（1,000 篇总库，单次新增/修改 50 篇） | **5 ~ 6 批** | **10 ~ 15 分钟** | **2M ~ 3M** | **¥2 ~ ¥5 / 次**；建议配合 `debounce_seconds` 合并定时构建 | **零中断**（`git worktree` 隔离） |

**适用边界与持续优化**：

- **最适合**：**50 ~ 3,000 篇**高价值、强关联、存在跨文档口径冲突与决策演进的研发/业务文档库（PRD、技术方案、ADR、接口契约、评审纪要等）。
- **不适合**：十万篇级低密度归档检索（此类场景更适合全文检索或向量 RAG）。
- **千篇级增量优化**：针对千页级 `_index.md` 膨胀与大文档局部修改重读全文的问题，优先推进确定性索引生成与小改动 Diff-only 轻量增量路径，详见 [大规模文档增量编译优化方案](大规模文档增量编译优化方案.md)。Diff-only 路径目前默认关闭（`incremental_diff_only`），收益需实测后公布。

创建向导在预览时给出的 Token 数是**按资料字符数折算的输入估算**（不含工具往返），实际用量在运行详情里按阶段记录。

## 离线评测

样本和题目位于 [`tests/fixtures/domains`](../tests/fixtures/domains)：个人、研究样本为合成资料，工程样本复用内置示例。每组 20 个初始问题和 5 个增量问题。

```bash
python -m evals.domains.run --suite personal --mode offline
python -m evals.domains.run --suite research --mode offline
python -m evals.domains.run --suite engineering --mode offline
python -m evals.domains.run --suite personal --mode offline --variant changed
```

离线模式以固定回答验证评分器和数据格式：检查必要词项是否出现、禁止词项是否缺席、引用的来源 ID 是否属于期望集合。**它不衡量真实模型能力**，也不代表回答质量。

## 脚本端点检查（不需要模型）

[`evals/standin`](../evals/standin/README.md) 用一个按脚本应答的 OpenAI 兼容端点，检查服务各入口是否一致、失败时页面怎么说。2026-12-22 的记录：中英两种措辞的「知识库未收录」回答与带出处回答各两组，网页流、`/api/query`、MCP `get_answer` 与聊天卡片格式结论一致；推荐被截断时中英文界面各显示对应说明（切换界面语言后跟随），截断后重试可拿到带证据的推荐；向导的模型检测通过。英文界面下的建库流程也在替身下走通并固化为测试（`tests/test_standin_flow.py`）：模型检测 → 推荐 → 发布预览 → 首次构建并发布 → 英文问答带出处 → 改一份资料 → 增量构建 → 版本 Diff。它不衡量模型能力，不计入下面的真实模型评测。

## 真实模型评测（尚未记录）

live 模式在已构建的对应领域库上运行，输出每题答案、检索候选、Token、必要词项及引用差异：

```bash
python -m evals.domains.run --suite personal --mode live --config config.yaml
```

词项匹配和来源 ID 检查是初步自动检查；实际正确率、语义引用支持度与范围判断应在这些结果之上人工核验。录入原文前只复制 `raw`，不能把题目、期望答案或评分数据放进知识库。更新测试把 `changes` 中同名资料覆盖到原始语料，新增资料正常导入，增量构建后以 `--variant changed` 运行。

一次可引用的评测记录应包含：模型名称与版本、端点类型（自部署或云端）、三个领域的样本与命令、构建与问答耗时、Token 用量、来源支持率，以及差错案例。在这些记录补齐之前，README 不宣传质量或成本数字。

## English summary

Three kinds of figures are kept apart here.

| Kind | What it is | Status |
| --- | --- | --- |
| **Measured** | Numbers produced under a stated model version, sample and command, and reproducible. | No cross-domain real-model evaluation has been recorded yet. When there is one, this page will list the model version, samples, commands, duration, tokens and failure cases. |
| **Estimate** | A range derived from default settings and assumed document lengths, to judge the order of magnitude. | The table below. |
| **Planned metric** | What the real-model evaluation is meant to measure. | Source support, cross-domain accuracy, long-term use. |

A scripted endpoint ([`evals/standin`](../evals/standin/README.md)) checks the service itself without a model. Recorded on 2026-12-22: answers that say the knowledge base holds nothing, and answers with sources, in both languages, got the same verdict from the page stream, `/api/query`, the MCP `get_answer` and the chat-card format; a recommendation cut off at the token limit is explained in each interface language (and follows a language switch), and the retry after a cut-off returns a recommendation with evidence; the wizard's model check passes. The build path in the English interface was walked the same way and is kept as a test (`tests/test_standin_flow.py`): model check, recommendation, publication preview, first build and publication, an English answer with sources, one changed document, an incremental build and its version diff. It measures nothing about a model and is not part of the real-model evaluation.

The table below is an **estimate, not a measurement**. It assumes the defaults (`batch_tokens: 22000`, `max_concurrency: 3`), documents of about 4,500 Chinese characters, Prefix Caching on, and a non-thinking instruction model such as Qwen3-32B or DeepSeek-V3. Times and tokens vary with document length, the share of scanned pages and images, and throughput.

| Scenario | Batches | Time (3 concurrent) | Tokens | Cloud API cost (with caching) / self-hosted | Live Q&A |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Small team, first build (100 documents) | 10–12 | 15–25 min | 4M–6M | about ¥4–¥10 per run; one 24–48 GB GPU | first build |
| Medium team, first build (1,000 documents) | 100–110 | 2.5–4 h | 40M–60M | about ¥40–¥100 per run | first build |
| 1,000-document library, 30 documents changed | 3–4 | 7–10 min | 1M–2M | about ¥1–¥3 per run | uninterrupted |
| 1,000-document library, 50 documents changed | 5–6 | 10–15 min | 2M–3M | about ¥2–¥5 per run | uninterrupted |

An incremental build processes only the documents that changed, so its cost follows the size of a change rather than the size of the library. The best fit is a library of 50–3,000 closely related documents whose statements need checking against each other; an archive of hundreds of thousands of sparse documents is better served by full-text search or vector retrieval. The token figure shown in the setup preview is an input estimate derived from document characters, without tool round-trips; actual use is recorded per stage in the run details.

The offline evaluation (`python -m evals.domains.run --suite personal --mode offline`, likewise `research` and `engineering`) scores fixed answers to check the scorer and the data format. It does not measure what a real model does. A live run needs a built workspace of the same domain and `--mode live --config config.yaml`; its keyword and source-ID checks are a first pass, to be reviewed by hand. Until such records exist, the README makes no quality or cost claims.
