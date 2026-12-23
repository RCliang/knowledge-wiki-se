/** 应用外壳：页面标题、侧栏导航、语言切换。 */
export const app = {
  title: 'knowledge-wiki-se · 可追溯的 AI 知识库',
  brand: 'knowledge-wiki',
  subheading: '自托管知识库',
  nav: {
    sectionKnowledge: '知识工作台',
    sectionEvolution: '同步与演进',
    sectionSystem: '系统设置',
    overview: '知识空间',
    setup: '创建知识库',
    structure: '领域与结构',
    demo: '示例知识库',
    wiki: '知识库与图谱',
    query: '溯源问答',
    conflicts: '冲突与风险',
    runs: '语料与构建',
    history: '版本历史与 Diff',
    settings: '配置与 Prompt',
  },
  language: {
    label: '界面语言',
    zh: '简体中文',
    en: 'English',
    switchTo: '切换到{language}',
  },
  missingPage: '「{path}」不在知识库里，已打开 {opened}',
} as const;
