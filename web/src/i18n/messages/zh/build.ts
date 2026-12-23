/** 构建进度：阶段名、任务名、工具调用、进度描述、时长与变更。供 build.ts 使用。 */
export const build = {
  stage: {
    extract: '文档提取',
    resolve: '缺口补全',
    analyze: '核验分析',
    organize: '全局整理',
    finalize: '体检发布',
  },
  task: {
    batch: '第 {n} 批',
  },
  /** 一个阶段按什么计数：批次或任务。单复数由前面的数量决定。 */
  unit: {
    batch: { one: '批', other: '批' },
    task: { one: '个任务', other: '个任务' },
  },
  call: {
    read: '读 {path}',
    write: '写 {path}',
    patch: '改 {path}',
    list: '列出 {path}',
    grep: '搜「{pattern}」',
    grepIn: '搜「{pattern}」（{path}）',
    invalidArgs: '{tool}（参数不是合法的 JSON）',
    notRun: '没有执行：{reason}',
  },
  unfinished: '运行结束时这一批还没有完成',
  progress: {
    stageOf: '第 {n} / {total} 阶段 · {line}',
    withEnded: '{line}（{ended}）',
    completed: '已完成',
    allDone: '{stages}都已完成，共 {tasks}',
    stageCount: '{n} 个阶段',
    taskCount: '{n} 个任务',
    preparing: '正在准备',
    endedBeforeFirstStage: '还没有进入第一个阶段就{ended}',
    current: '{stage}：',
    inProgress: '进行中，已完成 {done} {unit}',
    doneOfCount: '{done} / {count} {unit}完成',
    checkingAndPublishing: '检查知识库并发布',
    someFailed: '，{failed} {unit}没有完成',
    unitBatch: '批',
    unitTask: '个任务',
  },
  ended: {
    failed: '失败',
    cancelled: '已取消',
    interrupted: '已中断',
  },
  kind: {
    full: '全量构建',
    organize: '定时整理',
    sync: '飞书同步',
    incremental: '增量构建',
  },
  change: {
    none: '无变动',
  },
} as const;
