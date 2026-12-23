# 入门指南

[English](GETTING_STARTED.en.md) · [中文](GETTING_STARTED.md) · [返回 README](../README.zh-CN.md)

这份指南回答第一次运行时会遇到的问题：装什么、三种工作区的区别、怎样不接模型先看一遍、怎样用自己的资料建第一个知识库，以及出错时从哪里看起。配置项的逐项说明在 [CONFIGURATION.md](CONFIGURATION.md)，团队审计在 [AUDIT_GUIDE.md](AUDIT_GUIDE.md)，MCP、飞书、Slack 与通知在 [INTEGRATIONS.md](INTEGRATIONS.md)。

<a id="接入自己的语料与自部署模型"></a>

## 需要准备什么

| 方式 | 需要 |
| --- | --- |
| 本机运行 | Python 3.11+、Node.js 22.13+、pnpm、Git |
| Docker | Docker 与 Docker Compose |
| 创建自己的知识库 | 一个 OpenAI 兼容的模型端点（vLLM、SGLang、Ollama 或云端 API） |

只看内置示例不需要模型，也不需要 GPU 或密钥。

## 三种工作区

启动之前先分清三样东西，后面的说明都用这三个名字。

| 名称 | 是什么 | 怎么用 |
| --- | --- | --- |
| **内置示例** | 服务以 `examples/demo_workspace` 为工作区启动（`serve --demo`，也是 Docker 的默认命令）。里面是预构建的研发资料 Wiki，配置只读，裁决只保留在当前浏览器会话里。 | 打开首页即是；「知识空间」「冲突与风险」读的都是它。 |
| **示例浏览页** | 地址 `#/demo`。按语言展示一套预构建示例：中文界面看研发示例，英文界面看阅读笔记示例，也可以互相切换。它只读，与服务自己的工作区无关。 | 不需要模型即可检索、浏览图谱、点开出处。 |
| **正式工作区** | `config.yaml` 里 `workspace` 指向的目录。你的原文、生成的 Wiki、运行记录、裁决记录都在这里。 | 用 `python -m kwiki -c config.yaml serve` 启动，在 `#/setup` 创建知识库。 |

英文界面的读者在内置示例下打开「知识空间」，看到的是阅读笔记示例，点「打开」会进入 `#/demo/reading/…`；这是同一套示例资料，不是另一份知识库。

## 路径 A · 不接模型先看一遍

### 本机运行

```bash
git clone -b codex/general-wiki https://github.com/RCliang/knowledge-wiki-se.git
cd knowledge-wiki-se
python -m pip install -r requirements.txt
pnpm --dir web install --frozen-lockfile
pnpm --dir web run build
python -m kwiki serve --demo --port 8080
```

打开 <http://127.0.0.1:8080>。首次构建前端之后，日常启动只需要最后一条命令。

### Docker Compose

```bash
# Compose 需要挂载一份 config.yaml；新克隆的仓库先复制一份。
cp config.example.yaml config.yaml
docker compose up --build
```

默认命令是内置示例。此时 `config.yaml` 只是被挂载，示例不会读取其中的模型设置。

### 可以做什么

1. 在「示例知识库」里检索一个主题，沿局部关系图打开相邻页面，点一条出处，在抽屉里读到原文的那一段。
2. 在「知识空间」看推荐入口、实体与类型统计。
3. 在「冲突与风险」点「检查一份新文档」→「试用示例 PRD」，看固定示例回放；回到清单打开一个议题，点「采用 A 方案」保存一次裁决。示例里的裁决只在当前浏览器会话和服务进程内保留。
4. 在左下角或移动端导航里切换「简体中文 / English」。选择保存在浏览器里，下次打开沿用；切换不改变当前页面。

### 需要模型才能用的

实时问答、生成与增量构建、按资料推荐类型和关系、草稿的实时判断、用自己的草稿做体检。推荐与体检会把选中的资料片段发送给你配置的模型端点。

## 路径 B · 创建自己的知识库

<a id="1-准备配置"></a>

### 1. 准备配置

```bash
cp config.example.yaml config.yaml
```

编辑 `config.yaml`：

- `workspace`：一个独立的目录，建议不要指向仓库自带的 `workspace/`。
- `default_model.base_url`、`model`、`api_key`：你的模型端点。
- `profile`：默认 `general`；也可以在向导里选择。
- `language` 默认为 `zh`。需要英文推荐和英文知识页时，首次构建前改为 `en`。工作台左下角只切换界面语言。
- 如果构建达到步数上限，先在运行详情里检查最后几次工具调用。六份英文阅读资料的验收使用了 `limits.max_steps` 为 80 的配置。提高上限可能增加 Token 消耗，尤其是模型反复改写同一文件时。

环境变量 `KW_*` 会覆盖文件里的同名项，例如 `KW_BASE_URL`、`KW_MODEL`、`KW_API_KEY`、`KW_MODEL_QA`、`KW_MAX_CONCURRENCY`。完整的优先级规则见 [CONFIGURATION.md](CONFIGURATION.md#环境变量)。

### 2. 启动并打开向导

```bash
python -m kwiki -c config.yaml serve --port 8080
```

打开 <http://127.0.0.1:8080/#/setup>。以空地址打开时，还没有知识库的服务会自动进入向导。

### 3. 连接并检测模型

填写模型接口地址、模型名和 API Key，点「保存模型并检测」。检测发送一段样例文本和一次工具调用，不读取你的文档。通过后点「继续」。

### 4. 选择领域

四种内置领域：通用知识、个人阅读、学术研究、技术研发。每种带一组实体类型、关系和示例问题。领域只决定「按什么结构整理」，之后可以在「领域与结构」里调整。

### 5. 导入资料

上传 PDF、Word、Markdown、纯文本、Excel、PPT、邮件或 CSV；配置了飞书同步时也可以先预览变更再同步。导入后资料进入工作区，尚未进入知识库。

### 6. 确认结构

可以直接使用领域的预设，也可以勾选几份资料点「根据选中资料推荐类型和关系」。推荐最多抽样 12 篇、12,000 字符，返回新增的类型、关系和逐字引文作为证据；它只做新增，不会替换预设。类型每行一条 `ID: 说明`，关系每行一条 `ID: 来源类型 -> 目标类型`。

### 7. 预览并构建

点「预览构建影响」：看到资料数、预计输入 Token、影响页面和将移除的类型。预览列出阻塞项时，按提示处理后再勾选确认。点「确认并构建」后进入「语料与构建」看进度；构建在独立的 `git worktree` 里进行，不影响线上问答。

### 8. 浏览、提问、核对

构建完成后在「知识空间」看推荐入口，在「知识库与图谱」里搜索和看关系图，在「溯源问答」里提问。点回答里的出处打开原文抽屉。知识库里没有依据时，回答会以「知识库中未收录」或 "Not in the wiki" 开头。

### 9. 更新与版本

修改一份资料后，用原文件名重新上传，再点「增量构建」。在「版本历史与 Diff」里选择新提交，核对逐行差异。窄屏上点「Git 提交时间轴」打开提交列表。回滚会产生一个新提交。

窄屏浏览示例和正式知识库时，点「知识库目录」打开搜索，点「关系图谱与溯源」查看局部图谱和来源列表。

<a id="2-cli-工作流也可全部在-web-控制台完成"></a>

## CLI 工作流

上面的步骤也可以全部在命令行完成。

```bash
# 1. 把原始文档（.md/.txt/.docx/.pdf/.xlsx/.pptx/.eml/.csv）放入 workspace/raw/，预处理并分批
python -m kwiki -c config.yaml preprocess

# 2. 五阶段构建（支持 --resume <RUN_ID> 断点续传）
python -m kwiki -c config.yaml -v build

# 3. 只读问答
python -m kwiki -c config.yaml query "订单服务的核心创建接口和超时策略是什么？"

# 4. 静态校验与存根清理
python -m kwiki -c config.yaml lint --sweep-stubs

# 5. 启动 Web 工作台与 API（包含飞书定时同步调度器）
python -m kwiki -c config.yaml serve --port 8080
```

调整已有库的领域：

```bash
python -m kwiki -c config.yaml profile preview --profile research
python -m kwiki -c config.yaml profile apply --preview-id <预览ID>
```

预览列出要移除的旧类型时，先审查影响，再以 `--archive-removed-types` 确认旧页保存在历史 Git 版本中。

## Docker：从示例切到正式工作区

[`docker-compose.yml`](../docker-compose.yml) 默认启动内置示例，并把 `./workspace` 挂载到 `/app/workspace`、把 `./config.yaml` 只读挂载到 `/app/config.yaml`。用自己的资料时：

1. 在 `config.yaml` 里填好模型端点与 `workspace`（容器内路径是 `/app/workspace`）。
2. 取消 `docker-compose.yml` 里 `command` 那一行的注释。
3. 在 `environment` 里按需传入模型设置：

   ```yaml
   environment:
     - KW_AUDIT_TOKENS
     - KW_BASE_URL=${KW_BASE_URL:-http://host.docker.internal:8000/v1}
     - KW_MODEL=${KW_MODEL:-qwen3-32b}
     - KW_API_KEY=${KW_API_KEY:-EMPTY}
   ```

4. `docker compose up --build -d`，打开 <http://127.0.0.1:8080/#/setup>。

几点说明：

- **优先级**：环境变量 > `config.yaml` > 内置默认值。Compose 里的 `KW_BASE_URL` 和 `KW_MODEL` 会覆盖文件里的同名设置。
- **容器里的 localhost** 是容器自己。模型跑在宿主机上时用 `host.docker.internal`（Linux 需要在服务下加 `extra_hosts: ["host.docker.internal:host-gateway"]`）。
- **只读配置**：容器里的配置页可以查看，但保存会失败，因为挂载是只读的。要在线编辑，改成可写挂载或直接改宿主机上的文件后重启。
- **`KW_AUDIT_TOKENS`**：团队部署时在环境里设置，裁决页会要求输入个人令牌。

## 模型端点

- 任何 OpenAI 兼容接口都可以：vLLM、SGLang、Ollama，或带 API Key 的云端模型。
- vLLM / SGLang 启动时开启 `--enable-auto-tool-choice` 和匹配的 `--tool-call-parser`，建议开启 Automatic Prefix Caching。构建与问答都依赖工具调用。
- Extract / Analyze / QA 建议使用非思考的强指令模型；Qwen3 可以用 `extra_body.chat_template_kwargs.enable_thinking: false` 关闭思考，非 Qwen3 模型请注释这一段。
- **数据去向**：选了云端模型，资料片段、候选证据和问题会发送到该端点；需要数据不出内网时自部署模型。
- **macOS 开了系统代理时**（Clash 等工具），Python 的 HTTP 客户端会把发往本机模型端点的请求也交给代理，返回 502。启动前执行 `export NO_PROXY=127.0.0.1,localhost`（模型在内网其他机器上时把它的地址也加上）。

## 语言

| 设置 | 管什么 | 不管什么 |
| --- | --- | --- |
| 工作台语言（左下角「简体中文 / English」） | 页面文案、导航、日期与数字格式、`html.lang` 与标题。首次按浏览器语言选择，选择保存在浏览器。 | 构建用什么语言写 Wiki、资料本身的语言。 |
| `language: zh \| en` | 构建规则提示词、推荐时的用语、内置领域译文的默认语言。 | 工作台语言。 |
| 提问语言 | 回答跟随提问的语言。 | |

内置领域的标题、类型说明和示例问题按稳定标识提供译文；切换界面语言只改变展示，不写回草稿，也不触发重建。自己改过的说明保持原样。

## 远程管理与访问控制

| 令牌 | 保护什么 | 怎么设 |
| --- | --- | --- |
| `KW_ADMIN_TOKEN` | 维护者操作：模型设置、配置、Prompt、渠道、通知。 | 服务进程的环境变量；请求头 `Authorization: Bearer <令牌>`。 |
| `KW_AUDIT_TOKENS` | 裁决写入。JSON 对象，键为维护者姓名，值为各人的随机令牌。 | 服务进程的环境变量。 |

没有设置令牌时，从本机通过 `127.0.0.1` 或 `localhost` 访问视为本机维护者。这两种令牌之外，浏览、问答、构建、同步等接口在代码里没有鉴权：**正式公开部署必须放在带访问控制和请求限额的 HTTPS 反向代理之后**。本机启动默认只绑定 `127.0.0.1`；Docker Compose 的 `8080:8080` 会把端口发布到宿主机的所有网卡，不要原样暴露到公网。详见 [AUDIT_GUIDE.md](AUDIT_GUIDE.md#裁决权限与备份)。

## 排障

| 现象 | 原因与处理 |
| --- | --- |
| 模型检测失败：凭据被拒 | 核对 `api_key`。 |
| 模型检测失败：找不到模型 | 核对 `model` 名称是否是该端点上的名字。 |
| 模型检测失败：连不上接口 | 核对 `base_url`、网络与代理；Docker 里用 `host.docker.internal`。 |
| 模型检测超时 | 端点响应慢；自部署时看显存与并发，或换更小的模型。 |
| 推荐被截断 | 模型输出在完成前达到 Token 上限：调高 `models.extract.max_tokens` 或关闭思考模式后重试，或直接使用领域预设。 |
| 预览提示「没有可用于构建的资料」 | 回到「导入资料」上传或同步文档。 |
| 预览提示需要 Git | 把 `git_snapshots` 设为 `true`，已发布的领域配置需要 Git 快照。 |
| 构建失败提示快照不存在 | 已发布版本的语料快照已被清理，增量构建没有比对基准：手动发起一次全量构建。 |
| 配置保存失败：示例工作区只读 | 以 `serve --demo` 启动时配置不可改；用 `config.yaml` 启动自己的工作区。 |
| 配置保存失败：文件只读 | Docker 的只读挂载，或文件权限；改宿主机上的文件后重启。 |
| 本机模型返回 502 | macOS 系统代理；`export NO_PROXY=127.0.0.1,localhost`。 |
| `docker compose up --build` 拉取基础镜像超时（`DeadlineExceeded`） | 连不上 Docker Hub，或 Docker 的凭据助手没有响应。能连上时重试，或让 Docker Desktop 使用系统代理；先执行 `docker pull python:3.12-slim` 和 `docker pull node:22-alpine`，构建会直接用本地镜像。 |

页面上的每条错误都带稳定的错误码（如 `model.unreachable`、`discovery.truncated`、`build.snapshot_missing`），中英文界面各有说明；旧客户端和不读错误码的工具仍能看到原来的消息。

## 运行测试

```bash
# 后端离线测试（FakeLLM，无需 GPU）
python -m pytest -v

# 前端单元测试（不需要浏览器）
pnpm --dir web test

# 前端类型检查、打包与 Astryx 合规体检
pnpm --dir web run build
pnpm --dir web exec astryx doctor --built dist
```

## 下一步

- [CONFIGURATION.md](CONFIGURATION.md)：每个配置项、领域、Prompt、图片转写、运行保留。
- [AUDIT_GUIDE.md](AUDIT_GUIDE.md)：冲突体检、裁决、权限与备份。
- [INTEGRATIONS.md](INTEGRATIONS.md)：MCP、飞书机器人、Slack、事件通知。
- [FEATURES.md](FEATURES.md)：能力与尚未交付项的完整清单。
