# 脚本端点：不接模型，检查服务自身

`model.py` 是一个 OpenAI 兼容的替身端点，按模式文件应答：模型检测、按资料推荐、问答（一次工具调用后给出最终回答，支持流式），以及按固定脚本走完一次构建的各个阶段。它用来在没有模型时检查各入口是否一致、流程走得通、失败时页面怎么说。**它不衡量模型能力，也不能作为截图或质量数字的来源。**

## 怎么用

1. 起替身，写模式文件（每改一次模式文件，计数从头开始）：

   ```bash
   printf 'discovery=truncated_once\nanswer=unanswered\nlanguage=en\nbuild=scripted\n' > /tmp/kw-mode.txt
   python -m evals.standin.model --port 8097 --mode /tmp/kw-mode.txt --log /tmp/kw-requests.jsonl
   ```

   | 模式 | 取值 | 含义 |
   | --- | --- | --- |
   | `discovery` | `ok`、`truncated_once`、`truncated`、`empty`、`rejected` | 推荐请求：正常返回；第一次达到 Token 上限、重试后正常；每次都达到上限；只返回空正文；证据引文在资料里找不到 |
   | `answer` | `unanswered`、`answered` | 问答的最终回答：以「知识库中未收录」或 “Not in the wiki” 开头；带出处 |
   | `language` | `en`、`zh` | 这段回答用哪种语言（英文按阅读笔记示例的出处，中文按研发示例的出处） |
   | `build` | `scripted` | 构建各阶段按固定脚本应答：提取阶段给每份文档写一个实体页（原文各行的摘录，逐条带出处），整理阶段写一页目录；其余阶段返回空结果 |

2. 让服务指向它（`config.yaml` 里 `default_model.base_url: http://127.0.0.1:8097/v1`、`model: standin`，或环境变量 `KW_BASE_URL`、`KW_MODEL`），在创建向导里走一遍：模型检测 → 选择领域 → 导入 `examples/reading_workspace/data_room/docs` → 推荐 → 预览并构建。`discovery=truncated` 时推荐失败并带 `discovery.truncated`，页面按界面语言说明原因；`truncated_once` 时第一次被截断，重试后拿到带证据的推荐。

3. 检查问答在各入口的结论是否一致（服务需设置 `mcp_token`，并安装 `mcp` 包）：

   ```bash
   python -m evals.standin.consistency http://127.0.0.1:8098 <mcp_token> "Who reviewed the book for the weekly?"
   ```

   它经 `/api/query` 的流、MCP 的 `ask_question` / `get_answer`（集成指南里的客户端写法）各问一次，再按聊天渠道卡片的格式整理同一个回答；三处对「知识库是否收录」的判断相同则退出码为 0。

同一条流程有自动测试：`python -m pytest tests/test_standin_flow.py` 在进程内起替身，用阅读笔记示例从模型检测走到一次增量构建的版本 Diff，约 7 秒。

macOS 开着系统代理时，服务进程要带 `NO_PROXY=127.0.0.1,localhost`，否则发往本机替身的请求会交给代理。

## 2026-12-22 在本机跑过的范围

- 问答：中英两种措辞的「知识库未收录」回答与带出处回答各两组，网页流、`/api/query`、MCP 与聊天卡片格式结论一致。
- 推荐：被截断时的中英文说明（含切换界面语言之后），以及截断后重试拿到带证据的推荐。
- 建库（英文界面）：模型检测 → 推荐 → 发布预览 → 首次构建并发布 → 知识空间与知识页 → 英文问答带出处、打开原文抽屉 → 上传改过的资料 → 增量构建 → 运行详情 → 版本历史里的 Diff。

未覆盖：真实模型写出来的知识页质量、构建各阶段模型可能给出的其他输出、机器人实际收发（需要飞书或 Slack 应用）。
