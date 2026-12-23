/** 系统配置与 Prompt 管理（#/settings）的文案。 */
export const settings = {
  header: {
    title: '系统配置与 Prompt 管理',
    tabConfig: '核心配置 (config.yaml)',
    tabPrompts: '自定义 Prompt',
    tabIntegrations: '渠道与集成',
    saveConfig: '保存配置',
  },
  state: {
    saveOrLoadFailed: '保存或加载失败',
  },
  config: {
    loadExample: '载入默认示例',
    exampleLoaded: '已载入默认配置示例，检查后点击「保存配置」生效。',
    infoTitle: '按文件原文编辑，注释和顺序都会保留',
    infoBody: "api_key、app_secret、verification_token、mcp_token、mcp_operate_token 显示为 '********'，不改动它就会沿用原来的密钥。每次保存前，上一版会在同目录留一份备份（config.yaml.bak，只留最近一份）；workspace / raw_dir / prompts_dir 请在启动配置文件中修改。",
    loading: '加载配置...',
    editorLabel: 'config.yaml 内容（按原文编辑，支持自定义 entity_types、模型路由与飞书同步源）',
    savedToast: '配置已保存并热更新调度器',
  },
  prompts: {
    listLabel: 'Prompt 模板列表',
    restoreBuiltin: '恢复内置默认',
    saveOverride: '保存 Prompt 覆盖',
    overridden: '已覆盖（自定义目录）',
    builtin: '内置默认',
    hint: '修改并保存后将写入工作区的自定义 prompts 目录，不会破坏项目内置默认模板。',
    pendingTitle: '改动待发布',
    pendingBody: '当前已发布知识库仍使用对应版本的规则。请在领域与结构中预览并确认变更。',
    editorLabel: '编辑 {name}.md',
    savedToast: 'Prompt 覆盖已保存：{name}.md',
  },
} as const;
