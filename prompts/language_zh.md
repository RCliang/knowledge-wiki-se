## 中文语料与命名规范

- **文件名 / slug**：仅限小写英文字母、数字和单个连字符（英文词或汉语拼音，如 `order-service`、`prd-payment-v2`、`meeting-2026-04-10`）。禁止在文件名和 `[[link]]` 中使用中文、空格、下划线或点号。所有中文名称、简称、代号、英文缩写均写入 frontmatter 的 `aliases`，例如：`aliases: ["订单服务", "OMS", "order-svc"]`。
- **正文与摘要**：正文事实、YAML `description`、`_index.md` 简介及 `## 当前概览` 均使用**简体中文**撰写。接口路径、字段名、错误码、配置项、表结构、版本号、数值与单位按原文精确保留。
- **固定协议标记（保持英文，便于程序校验与检索）**：
  - 出处格式：`[source: <doc-slug> | as-of: <YYYY-MM-DD>]`
  - 状态与冲突标记：`CONFLICT:`、`RESOLVED`、`CONFIRMED UNRESOLVABLE`、`MOVED TO [[slug]]`、`was X until <date>`
- **日期格式**：统一使用 ISO 格式 `YYYY-MM-DD`（原文精度不足时用 `YYYY-MM` 或 `YYYY`）。
