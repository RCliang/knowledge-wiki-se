/** 版本历史与 Diff（#/history）的文案。 */
export const history = {
  title: '版本历史与 Diff 审查',
  timeline: 'Git 提交时间轴',
  loadingCommits: '加载提交记录...',
  loadingDiff: '正在计算 Git Diff...',
  emptyTitle: '暂无 Git 快照',
  emptyDescription: '完成一次构建或飞书同步后，每次变更都会在此留存可审查的快照。',
  pickTitle: '选择一个历史快照',
  pickDescription: '从左侧点击任意提交查看逐行变更 Diff。',
  rollbackHere: '回滚到此版本',
  /** 回滚确认与结果。 */
  rollback: {
    title: '回滚知识库到 {sha}？',
    description: '将把线上 workspace/wiki/ 回滚至“{message}”（{date}）。该操作会创建一条新的回滚提交，可随时恢复。',
    confirm: '确认回滚',
    done: '已回滚，新提交：{sha}',
  },
} as const;
