/** 原文抽屉与原文阅读器的文案。 */
export const source = {
  drawerLabel: '源文档：{title}',
  drawerPreview: '源文档预览',
  fallbackTitle: '源文档',
  wikiSentence: 'Wiki 原句',
  passage: '原文对应段落',
  passageByKeyword: '原文对应段落（{lines}，按关键词匹配）',
  /** 审计按取值估算出来的位置：原文是旧格式，只能推断到这里。 */
  passageEstimated: '原文对应段落（约第 {n} 行，审计按取值估算的位置）',
  /** 规则的证据：引文是原始资料自己的那一句，不是 Wiki 的转述。 */
  passageOfSource: '原文摘录',
  /** 估算出来的行号：原文是旧格式，审计只能按取值推断位置。 */
  approxLine: '约第 {n} 行',
  /** 没有任何行号可给时：文档照样打开，位置要读者自己找。 */
  noLine: '这份资料没有可定位的行号，已打开文档，请用下方搜索框查找。',
  notLocated: '未能在原文中定位这句转述。',
  notLocatedKeyword: '已按关键词“{keyword}”高亮，可用下方搜索框继续查找。',
  notLocatedHint: '可用下方搜索框查找。',
  notPrecise: '未准确定位，请手动搜索',
  matchValue: '数值匹配',
  matchQuote: '原文引文',
  matchKeyword: '关键词近似匹配',
  searchLabel: '在原文中搜索',
  searchPlaceholder: '搜索原文...',
  previous: '上一处',
  next: '下一处',
  noFind: '原文中没有找到“{keyword}”。',
  loading: '正在加载原始文档...',
  loadFailed: '无法加载原始文档',
  empty: '文档内容为空。',
} as const;
