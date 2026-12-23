---
name: _schema
description: 知识库结构与写作规范，写入前完整阅读，禁止修改
---
每个实体节点采用 Markdown + YAML frontmatter，使用 [[slug]] 关联。
_index.md 是总目录，顶部 ## 阅读指引由维护者维护，其余索引由程序生成。Agent 不写入该文件。escalations.md 记录需关注事项；
SKILL.md 是问答使用说明；_schema.md 是本规范。
所有 slug 由小写 ASCII 字母、数字、单连字符组成。先搜索 slug、别名、身份再新建。同名对象若缺少同一身份的依据则分别记录。
entities/<slug>.md:
    ---
    name: <slug>
    description: <一句话简介及适用范围>
    aliases: ["<原文中的名称与别名>"]
    metadata:
      type: {{entity_types}}
    ---
{{entity_types_guide}}
按主题使用 ## 小节与逐条事实列表。每条事实附 [source: <doc-slug> | as-of: <YYYY-MM-DD>]；未知日期省略 as-of，不猜测。保留说话人、证据类型、范围、数字、单位、状态。超过 8,000 字时由整理阶段维护 ## 当前概览（最多 30 条），附出处与小节导航。
普通链接仅使用裸 slug [[other-slug]]；关系、量值及未决问题可直接引用文件路径。
relations/<doc-slug>.md 每行：
    [[<subject>]] | <方向明确的关系> | [[<object>]] | valid_from=<日期或unknown> | valid_to=<日期或open> | [source: <doc-slug>]
metrics/<doc-slug>.md 每行：
    <指标> | <数值及单位> | <口径与范围> | <日期或版本> | [source: <doc-slug>]
open_questions/<doc-slug>.md 每行记录一项证据缺口或待核实事项。允许指向待创建实体的 redlink。
这些文档专属文件都必须带合法 frontmatter，name 与文件名一致。单批次只写本批文档对应的专属文件。共享实体优先局部修改，保留其他来源。
