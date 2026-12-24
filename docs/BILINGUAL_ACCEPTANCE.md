# 双语预发布验收 · Bilingual pre-release checks

[中文](#中文) · [English](#english) · [README](../README.md) · [README 中文](../README.zh-CN.md)

## 中文

2026-12-23 在 Windows 上验证 `codex/general-wiki` 工作区。样本是[六份虚构英文阅读资料](../examples/reading_workspace/data_room/docs)。`#/demo` 展示手写示例，真实模型验收另建空库，只导入原文。这里只验证这套资料的操作流程，跨领域准确率、来源支持率和成本仍待[单独评测](BENCHMARKS.md)。

### 复现方法

1. 按[入门指南](GETTING_STARTED.md)启动本地服务。用独立配置和空工作区，保留本地 `config.yaml` 的 `default_model` 和 `models`，设置 `language: en`、`profile: personal`、`profile_version: 1`。本次将 `limits.max_steps` 从 40 提至 80，未修改用户配置。抽取、补全、核验与问答使用 `Qwen3.5-122B-no-think`，整理使用 `Qwen3.8-27B-app`。名称取自 OpenAI 兼容端点的模型配置，权重修订号未核实。
2. 在 `#/setup` 检测文本和工具调用。将六份 `.txt` 去掉第一行来源头，保留文件主名，按 UTF-8 Markdown 上传。用「个人阅读」推荐结构，逐条查看[证据](../assets/readme/setup-discovery.png)，预览后确认。验收通过本地 API 和 Chrome 操作同一个工作区。
3. 在 `#/query` 用下表的问题提问，点击来源核对[原书](../examples/reading_workspace/data_room/docs/starlit-practice-book.txt)和[访谈](../examples/reading_workspace/data_room/docs/craft-notebook-interview.txt)。
4. 在 `reading-notes-april.md` 中将 `40-minute session on Sunday` 改成 `50-minute session on Saturday`，将 `The Sunday session` 改成 `The Saturday session`。同名上传，运行增量构建，在 `#/history` 检查最新提交，再问周末练习安排。

### 界面与兼容性

- 英文浏览器从 `#/demo` 搜索 `the-starlit-practice`，沿图谱打开 `mara-ellis`，在来源抽屉读到英文访谈。中文切换英文后刷新，阅读示例深链接仍定位到原页。切回中文保留向导草稿和构建预览。
- Chrome 桌面与窄屏检查覆盖 360、390、1440 像素宽度。检查向导前进、返回和确认按钮，窄屏目录、图谱、来源与历史抽屉，打开并取消回滚确认。另用不可用的本机端点检查英文连接失败提示。
- 推荐截断、重试及网页与 MCP 缺证据判断由[脚本端点](BENCHMARKS.md#脚本端点检查不需要模型)和回归测试覆盖。英文审计回放有英文示例，独立的研发裁决练习保留中文材料。切换界面语言不会翻译原文或自定义内容。
- 本机未安装 Docker。容器启动与切换正式库沿用[2026-12-22 的干净副本检查](RELEASE_NOTES.md#发布前要补齐)，未在这次 Windows 改动后重测容器。

### 全量构建与问答实测

模型检测的文本、工具调用均通过。向导推荐从 6 份资料提取 8 个新类型、8 条新关系和 16 段逐字证据，发布预览无阻塞项。一次模型检测请求耗时约 0.5 秒，一次推荐从请求到轮询结束约 1.1 秒，推荐用量 1,171 输入 / 1,080 输出 Token。模型端缓存可能影响重复请求的耗时。

| 操作 | 耗时 | 输入 Token | 输出 Token | 结果 |
| --- | ---: | ---: | ---: | --- |
| 首次全量发布（6 份资料） | 约 815 秒 | 1,364,942 | 33,872 | `f553f0be`，生成 32 份 Markdown（含规则和导航），全部英文，静态检查无发现 |
| 英文问答（首次） | 4.03 秒 | 4,762 | 296 | 3/9/3 分钟，15 分钟为下限，两个原始文档出处 |
| 英文问答（截图） | 0.63 秒 | 3,740 | 312 | 重复请求，两份原文可打开 |
| 中文问答（首次） | 5.39 秒 | 7,955 | 413 | 事实正确，原书引用误指 Wiki 实体页 |
| 中文问答（要求原始资料） | 19.96 秒 | 41,835 | 1,033 | 原书、访谈可打开，同时包含两个错误的实体页引用 |
| 中文问答（截图） | 21.17 秒 | 36,615 | 588 | 指定原始文档 slug 后，两个出处均有效 |
| 缺证据问答 | 2.00 秒 | 3,656 | 77 | 提问虚构书籍的 ISBN，以 `Not in the wiki` 开头，`unanswered` 为真 |
| 单文档增量发布（含恢复） | 约 700 秒 | 3,637,323 | 36,491 | `7ede461d`，17 个实体、39 份 Markdown，均为英文，阻塞项为空 |
| 更新后英文问答 | 3.13 秒 | 3,877 | 228 | 周六 50 分钟正确，出处写成 Wiki 路径且错误归因旧周日计划 |
| 更新后英文问答（明确原文） | 0.91 秒 | 1,447 | 27 | 周六 50 分钟，`reading-notes-april` 原始文档可核对 |

全量发布使用抽取和补全的检查点，恢复两次。记录的耗时为三个运行窗口之和，扣除暂停等待。用量取服务持久化的各阶段统计，4 个阶段均由重复操作检测结束（`stop_reason: idle`），最终报告 `organized: true`、`lint_blocking: {}`、`failures: []`。之前 5 次试跑至少另消耗了 3,385,124 输入 / 55,405 输出 Token。中断时尚未完成的任务没有写完统计，所以这些数字是已记录的下界。未核实计费和缓存量。

英文提问为 “How does the book divide a 15-minute practice session? What does Mara Ellis say about that limit in the interview?” 中文第一次问同一问题，截图中的重试要求简洁回答并明确引用 `starlit-practice-book` 和 `craft-notebook-interview`。正确答案和来源列表见 [英文实拍](../assets/readme/grounded-qa.en.png) 与 [中文实拍](../assets/readme/grounded-qa.png)。当中文转述无法自动定位，来源抽屉显示查找提示，仍可读取完整原文。

增量只导入一份同名修改资料，运行变更为 `+0 ~1 -0`。版本 Diff 在 `metrics/reading-notes-april.md` 中移除了周日 40 分钟指标，新增周六 50 分钟指标（[中文](../assets/readme/version-diff.png) / [英文](../assets/readme/version-diff.en.png)）。补全阶段触发步数上限，核验重试和整理恢复后最终发布。修复了同名实体与文档指标在生成索引中被误判为歧义的问题，保留真正的实体重名阻塞检查。本次报告仍有一项共享别名提示，旧周日安排在生成页中被错误归到三月计划。更新后先问 “According to the April 2025 reading notes, when is the weekend practice session and how long is it?” 再仅询问当前安排并要求 `[source: reading-notes-april]`，第二次答出新值且带有效出处。增量耗时包含三个运行窗口，模型调用统计不含中止阶段未落盘的请求。

### 回归结论

后端双语与原有流程回归 138 项通过，循环检测、工具和中断处理 14 项通过，索引及发布检查 33 项通过，构建取消、恢复与保留策略 4 项通过（部分测试范围重叠）。前端 101 项测试、TypeScript 类型检查、生产构建及 Astryx doctor（27 项通过、0 失败）均通过。构建仍有单个 JavaScript 包体积较大的提示。

两条体验路径已在本地走通。真实模型在这个小样本上的循环修改、耗时、Token 消耗、原文引用和历史归因问题仍需关注。当前结果可以支撑功能展示，质量与成本应继续按三领域评测方法测量。验收后该分支已通过 PR #4 合入默认分支 `main`。

## English

On 2026-12-23 we checked the `codex/general-wiki` working tree on Windows. The public [reading sample](../examples/reading_workspace/README.md) is hand-written. The live run started with an empty workspace and only its six fictional source documents. [Cross-domain quality and cost](BENCHMARKS.md#english-summary) remain unmeasured.

### Reproduce the run

1. Follow the [getting-started guide](GETTING_STARTED.en.md). Use a separate configuration and workspace. Keep the model settings from `config.yaml`, select `language: en`, `profile: personal`, `profile_version: 1` and set `limits.max_steps` to 80 instead of 40. The configured OpenAI-compatible model IDs were `Qwen3.5-122B-no-think` for extraction, resolution, analysis and Q&A, and `Qwen3.8-27B-app` for organization. The underlying weights were not independently identified.
2. Check text and tool calls in Setup. Drop the first source-header line of each [text file](../examples/reading_workspace/data_room/docs), retain its stem and upload it as UTF-8 Markdown. Choose Personal reading, review the [recommendations and quotes](../assets/readme/setup-discovery.en.png), preview and confirm. The local API and Chrome used the same workspace.
3. Ask the questions below. Open the sources and compare the answer with [the book](../examples/reading_workspace/data_room/docs/starlit-practice-book.txt) and [the interview](../examples/reading_workspace/data_room/docs/craft-notebook-interview.txt).
4. In `reading-notes-april.md`, replace `40-minute session on Sunday` with `50-minute session on Saturday` and `The Sunday session` with `The Saturday session`. Upload under the same name, run an incremental build, inspect the latest diff and ask about the weekend session.

### Interface checks

In Chrome, search for `the-starlit-practice` in the English demo, follow the graph to `mara-ellis` and open the interview. Language switching preserved the deep link on reload and kept the draft and build preview. Checks across 360, 390 and 1440 px included wizard controls, compact navigation, sources, the version timeline and cancelling a rollback confirmation. An unavailable local endpoint produced an English connection error.

[Scripted checks](BENCHMARKS.md#english-summary) cover truncated recommendations, retry and consistent missing-evidence handling on the web and in MCP. The separate engineering decision exercise uses Chinese material. Docker was unavailable on this host. The [clean container check](RELEASE_NOTES.md#to-complete-before-publishing) dates to 2026-12-22 and predates these changes.

### Live build and Q&A results

Text and tool calls passed the model check. The recommendation returned eight new types, eight relations and sixteen verbatim quotes from six documents, with no preview blockers. One repeated model check took about 0.5 seconds and a recommendation about 1.1 seconds including polling (1,171 input and 1,080 output tokens). Endpoint caching may affect repeated timings.

| Operation | Time | Input tokens | Output tokens | Result |
| --- | ---: | ---: | ---: | --- |
| Full publication, six documents | about 815 s | 1,364,942 | 33,872 | `f553f0be`, 32 Markdown files including navigation and schema, English throughout, no lint findings |
| English Q&A, first attempt | 4.03 s | 4,762 | 296 | Correct 3/9/3 split and interview update, both raw sources |
| English Q&A, screenshot | 0.63 s | 3,740 | 312 | Repeated question, both source drawers open |
| Chinese Q&A, first attempt | 5.39 s | 7,955 | 413 | Correct facts, book citation points to a wiki page |
| Chinese Q&A, request for original sources | 19.96 s | 41,835 | 1,033 | Two valid sources plus two invalid entity citations |
| Chinese Q&A, screenshot | 21.17 s | 36,615 | 588 | Explicit source slugs, both drawers open |
| Missing-evidence question | 2.00 s | 3,656 | 77 | Asked for the fictional book's ISBN, returned `Not in the wiki` and `unanswered` true |
| Single-document incremental publication, including restart | about 700 s | 3,637,323 | 36,491 | `7ede461d`, 17 entities, 39 English Markdown files, no blocking lint |
| English Q&A after the update | 3.13 s | 3,877 | 228 | Saturday, 50 minutes; citations use wiki paths and the old Sunday session is misattributed |
| English Q&A after the update, explicit raw source | 0.91 s | 1,447 | 27 | Saturday, 50 minutes, cites `reading-notes-april` |

The full run resumed twice from checkpoints. The time is the sum of three active intervals, excluding the pauses. Each of its four model stages finished via the idle-operation guard and the report recorded `organized: true`, `lint_blocking: {}`, `failures: []`. Five earlier trials recorded at least another 3,385,124 input and 55,405 output tokens. Cancelled tasks that had yet to write their statistics are excluded from the recorded totals. Billing and cache usage were unverified.

English question: “How does the book divide a 15-minute practice session? What does Mara Ellis say about that limit in the interview?” The first Chinese question asked the same thing. The Chinese screenshot used a short question that explicitly requested original document slugs `starlit-practice-book` and `craft-notebook-interview`. Both screenshots show actual answers and sources ([English](../assets/readme/grounded-qa.en.png), [Chinese](../assets/readme/grounded-qa.png)). If a translated paraphrase cannot be located automatically, the source drawer shows a search hint and the original document.

The update uploaded one edited document under its original name (`+0 ~1 -0`). The new commit removed the Sunday 40-minute metric and added Saturday 50 minutes in `metrics/reading-notes-april.md` ([English diff](../assets/readme/version-diff.en.png), [Chinese diff](../assets/readme/version-diff.png)). Resolution hit the step limit, and the build published after retrying analysis and resuming organization. The index checker now allows a document-scoped supporting file to share its slug with an entity while retaining the duplicate-entity check. One shared-alias finding remains. The generated material incorrectly attributes the former Sunday session to the March plan. The first follow-up asked “According to the April 2025 reading notes, when is the weekend practice session and how long is it?” The second restricted the question to the current schedule and requested `[source: reading-notes-april]`, which returned the new value and a valid original-source citation. Incremental timings sum three active intervals; cancelled calls without recorded usage are excluded.

### Regression results

138 backend tests covering bilingual and existing flows passed. A further 14 runner, tool and incomplete-task checks, 33 index and publication checks, and 4 cancellation, resume and retention tests passed (some coverage overlaps). All 101 front-end tests passed, along with TypeScript checking, the production build and Astryx doctor (27 passes, zero failures). The bundler still warns about a large JavaScript chunk.

Both user paths completed locally. The observed loops, substantial token use, inaccurate citations and historical attribution errors are recorded for evaluation. This check supports a functional demonstration. Quality and cost across domains still need evaluation. Following this check, the branch was merged into `main` in PR #4.
