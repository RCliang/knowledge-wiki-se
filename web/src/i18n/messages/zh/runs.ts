/** 构建与更新页（#/runs）与构建进度组件的文案。 */
export const runs = {
  /** 页头：标题、计数与飞书问答机器人的状态。 */
  header: {
    title: '语料同步与构建控制台',
    docCount: '{n} 份语料',
    bot: {
      label: '飞书问答机器人',
      connected: '飞书问答机器人：已连接',
      refused: '飞书问答机器人没有连上：{detail}',
      connecting: '飞书问答机器人：连接中',
    },
  },
  /** 这一页的动作按钮。 */
  action: {
    upload: '上传本地文档',
    previewSync: '预览飞书变更',
    syncAndBuild: '同步飞书并构建',
    cancelBuild: '取消构建',
    resume: '断点续传 (Resume)',
    discard: '丢弃',
  },
  /** 语料与已发布知识库的差异提示。 */
  changes: {
    title: '知识库还没有跟着语料更新',
    description: '{summary}。增量构建只处理有变动的部分。',
    buildNow: '立即增量构建',
    building: '构建进行中',
    added: '新增或更新了 {n} 份：{list}',
    deleted: '删除了 {n} 份：{list}，它们在知识库里的内容还在',
    more: '，另有 {n} 份',
  },
  /** 拖放上传的提示。 */
  drop: {
    title: '松开鼠标，把这些文件上传到知识库',
    description: '每个文件成为一份文档，可以一次拖多份；同名文件会覆盖旧版本。',
  },
  /** 飞书变更预览（Dry Run）。 */
  dryRun: {
    title: '飞书变更预览（Dry Run）',
    summary: '新增 {added} 篇 · 修改 {modified} 篇 · 删除 {deleted} 篇',
  },
  /** 语料清单。 */
  docs: {
    title: '已接入语料清单',
    hint: '可以一次选多份，或把文件拖到这个页面的任意位置；同名文件再传一次会覆盖旧版本。上传后要构建一次，文档才会进入知识库。',
    empty: {
      title: '尚无预处理语料',
      description: '点击右上角「{action}」，或把文件拖到这个页面；也可以配置并同步飞书文档。',
    },
    picturesSkipped: '{n} 张图片未转写',
    picturesDone: '{n} 张图片已转写',
  },
  /** 构建历史列表。 */
  list: {
    title: '构建历史',
    empty: {
      title: '暂无构建记录',
      description: '点击右上角“{full}”或“{sync}”开始首次蒸馏。',
    },
    showEarlier: '显示更早的运行',
    errorWord: '出错',
    errorLine: '{word}：{error}',
  },
  /** 列表与详情共用的运行状态词。 */
  status: {
    pruned: '暂存区已清理',
  },
  /** 运行详情。 */
  detail: {
    title: '运行详情 · {id}',
    errorTitle: '运行报错',
    prunedDescription: '按保留策略（runs_retention）清理了这次运行的暂存区，不能再断点续传；需要时请发起新的构建。',
    warningsTitle: '已完成，但留有告警',
    metricsTitle: '各阶段耗时与 Token 统计',
    conflictTitle: '冲突审计',
    conflictFirst: '首次发布，已建立基线',
    lintTitle: '静态体检报告 (wiki_lint)',
    transcriptsTitle: 'Agent 执行轨迹 ({n})',
  },
  /** 构建报告里的告警行。 */
  warnings: {
    failure: '{stage}/{task}：{reason}',
    stoppedEarly: '被空转护栏提前结束的任务（结果通常完整，建议抽查）：{tasks}',
  },
  /** 确认对话框。 */
  confirm: {
    discard: {
      title: '丢弃这次运行（{id}）？',
      description: '将删除它的暂存区、断点和执行轨迹，之后不能再断点续传。已发布的 Wiki 不受影响。',
      action: '确认丢弃',
    },
    delete: {
      title: '删除「{name}」？',
      description: '原始文件和转换后的文本会从工作区删除。知识库里出自它的内容还在，要到下一次增量构建才清除；已发布版本里的快照不受影响。',
      action: '确认删除',
    },
  },
  /** 操作结果的提示。 */
  toast: {
    buildStarted: '已启动{kind}：{id}',
    syncStarted: '飞书同步已触发增量构建',
    syncStartedWithId: '飞书同步已触发增量构建：{id}',
    dryRunDone: '已完成飞书变更预览（未写入）',
    resumed: '已恢复断点续传：{id}',
    cancelRequested: '已请求取消，当前步骤结束后停止；暂存区会保留，可断点续传',
    discarded: '已丢弃该运行',
    uploaded: '已上传 {n} 份文档，还没有进入知识库',
    deleted: '已删除「{name}」',
  },
  /** 上传本地文档。 */
  upload: {
    fileFailed: '{name}：{error}',
    failed: '这些文件没有上传成功：{list}',
  },
  /** 构建进度组件（BuildProgress）。 */
  progress: {
    label: '构建进度',
    clauseSeparator: '，',
    doneCount: '{n} 完成',
    failedCount: '{n} 没有完成',
    goingCount: '{n} 进行中',
    expectedBatches: '共 {n} 批',
    doneOfTotal: '{done} / {count} {unit}',
    elapsedSoFar: '已用',
    elapsedTotal: '用时',
    nothingToDo: '已完成：没有需要处理的变动，没有调用模型。',
    noEventsKept: '已完成。这次运行的事件记录已经不在了。',
    worktreeNote: '在独立的 git worktree 里执行，不影响线上问答。',
    executionTitle: '执行过程',
    trimmedNote: '这次运行的事件很多：较早任务的工具调用明细没有保留；到了哪个阶段、每一批的结果不受影响。',
    notStarted: '还没有开始任何任务。',
    noEventsRecorded: '这次运行没有留下事件记录。',
    finalizeNote: '检查知识库并发布，不调用模型',
    stageIdle: '还没有开始任务',
    stageNoBatches: '这一阶段没有要处理的批次',
    rawEvents: '原始事件',
    taskFailedTitle: '没有完成，这一批的结果不计入',
    taskRetryingTitle: '上一次尝试没有计入，正在重试',
    refusedSuffix: '，其中 {n} 次被拒绝',
  },
} as const;
