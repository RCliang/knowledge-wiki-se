import type { RunSummary, StreamEvent } from './api';

/** The stages a build goes through, in order: as the service names them, and as a reader knows them. */
export const STAGES = [
  { key: 'extract', name: '文档提取' },
  { key: 'resolve', name: '缺口补全' },
  { key: 'analyze', name: '核验分析' },
  { key: 'organize', name: '全局整理' },
  { key: 'finalize', name: '体检发布' },
] as const;

const stageNames: Record<string, string> = Object.fromEntries(STAGES.map((stage) => [stage.key, stage.name]));

export function stageName(stage: string): string {
  return stageNames[stage] ?? stage;
}

/** A batch goes by its number, and the resolver and the organizer, each the one task of its stage, by
 * the stage's name. Anything else goes by what the service calls it. */
export function taskName(stage: string, task: string): string {
  const batch = /^(?:batch|b)[-_]?(\d+)$/i.exec(task);
  if (batch) return `第 ${Number(batch[1])} 批`;
  return task === 'resolver' || task === 'organizer' ? stageName(stage) : task;
}

/** One line for a tool call: what it did, and where. */
export function callText(tool: string, args: unknown): string {
  const named = (args ?? {}) as Record<string, unknown>;
  const path = typeof named.path === 'string' ? named.path : '';
  if (args === null || args === undefined) return `${tool}（参数不是合法的 JSON）`;
  switch (tool) {
    case 'read_file':
      return `读 ${path}`;
    case 'write_file':
      return `写 ${path}`;
    case 'patch_file':
      return `改 ${path}`;
    case 'list_dir':
      return `列出 ${path || '.'}`;
    case 'grep_search':
      return `搜「${String(named.pattern ?? '')}」${path ? `（${path}）` : ''}`;
    default:
      return `${tool} ${path || JSON.stringify(named)}`;
  }
}

export interface ToolCall {
  step: number;
  tool: string;
  /** One line saying what the call did. */
  text: string;
  args: unknown;
  /** Whether the tool did it; left out until it answered. */
  ok?: boolean;
  /** What the tool said when it would not. */
  refused?: string;
}

export interface TaskView {
  /** `stage/task` */
  key: string;
  stage: string;
  name: string;
  status: 'running' | 'done' | 'failed';
  attempts: number;
  /** From the start of the first attempt to the end of the last one. */
  seconds?: number;
  /** Why the last attempt does not count. */
  error?: string;
  calls: ToolCall[];
}

export interface StageView {
  key: string;
  name: string;
  /** Whether the run has got to this stage. */
  reached: boolean;
  tasks: TaskView[];
  done: number;
  failed: number;
}

export interface Timeline {
  /** The stages the run has got to, in order. */
  stages: StageView[];
  /** The stage the run is in: the last one started. */
  current?: string;
}

const pad = (value: number) => String(value).padStart(2, '0');

/** A length of time as a reader would say it. */
export function span(seconds: number): string {
  const whole = Math.max(0, Math.round(seconds));
  if (whole === 0) return '不到 1 秒';
  if (whole < 60) return `${whole} 秒`;
  const minutes = Math.floor(whole / 60);
  const rest = whole % 60;
  if (minutes < 60) return rest ? `${minutes} 分 ${pad(rest)} 秒` : `${minutes} 分`;
  const hours = Math.floor(minutes / 60);
  return minutes % 60 ? `${hours} 小时 ${minutes % 60} 分` : `${hours} 小时`;
}

export const LEFT_UNFINISHED = '运行结束时这一批还没有完成';

/** What a task did step by step. A long run writes more events than there is room for, and this is
 * what gives way first: which stage was reached and how each task ended stay, so the progress and
 * the timeline of tasks do not change. */
const TOOL_DETAIL = ['step_start', 'tool_call', 'tool_result'];

/** The events kept for a run once `incoming` has arrived, at most `room` of them. */
export function kept(
  events: StreamEvent[],
  incoming: StreamEvent,
  room: number,
): { events: StreamEvent[]; leftOut: boolean } {
  if (events.length < room) return { events: [...events, incoming], leftOut: false };
  const first = events.findIndex((event) => TOOL_DETAIL.includes(event.type));
  const rest = first < 0 ? events.slice(1) : [...events.slice(0, first), ...events.slice(first + 1)];
  return { events: [...rest, incoming], leftOut: true };
}

/** The events of a run, put in order of stage and task: what each task did, how long it took, and
 * whether it counts. A task that is between attempts, or whose last attempt did not count, is `failed`
 * until an attempt of it ends well. A run that stops leaves the task it was on without an end: with
 * `ended`, that task is marked as not finished. */
export function timeline(events: StreamEvent[], ended = false): Timeline {
  const stages: StageView[] = [];
  const byStage = new Map<string, StageView>();
  const tasks = new Map<string, TaskView>();
  const opened = new Map<string, number>(); // task -> when the attempt going on started
  const taken = new Map<string, number>(); // task -> seconds of the attempts that ended
  let current: string | undefined;

  const stageOf = (event: StreamEvent): StageView | undefined => {
    const key = typeof event.stage === 'string' ? event.stage : '';
    if (!key) return undefined;
    let stage = byStage.get(key);
    if (!stage) {
      stage = { key, name: stageName(key), reached: false, tasks: [], done: 0, failed: 0 };
      byStage.set(key, stage);
      stages.push(stage);
    }
    return stage;
  };
  const taskOf = (event: StreamEvent): TaskView | undefined => {
    const stage = stageOf(event);
    if (!stage) return undefined;
    const key = `${stage.key}/${String(event.task ?? '')}`;
    let task = tasks.get(key);
    if (!task) {
      task = { key, stage: stage.key, name: taskName(stage.key, String(event.task ?? '')), status: 'running', attempts: 0, calls: [] };
      tasks.set(key, task);
      stage.tasks.push(task);
    }
    return task;
  };

  for (const event of events) {
    const now = typeof event.t === 'number' ? event.t : undefined;
    if (event.type === 'stage_start') {
      const stage = stageOf(event);
      if (stage) stage.reached = true;
      current = typeof event.stage === 'string' ? event.stage : current;
    } else if (event.type === 'task_start') {
      const task = taskOf(event);
      if (!task) continue;
      task.attempts = typeof event.attempt === 'number' ? event.attempt : task.attempts + 1;
      task.status = 'running';
      task.error = undefined;
      if (now !== undefined) opened.set(task.key, now);
    } else if (event.type === 'task_end') {
      const task = taskOf(event);
      if (!task) continue;
      const started = opened.get(task.key);
      if (now !== undefined && started !== undefined) {
        taken.set(task.key, (taken.get(task.key) ?? 0) + now - started);
        task.seconds = taken.get(task.key);
        opened.delete(task.key);
      }
      const failed = Boolean(event.reason) || (typeof event.status === 'string' && event.status !== 'ok');
      task.status = failed ? 'failed' : 'done';
      task.error = failed ? String(event.reason || event.error || event.status || '没有完成') : undefined;
    } else if (event.type === 'tool_call') {
      const task = taskOf(event);
      if (!task) continue;
      const tool = String(event.tool ?? '');
      task.calls.push({ step: Number(event.step), tool, text: callText(tool, event.args), args: event.args });
    } else if (event.type === 'tool_result') {
      const task = taskOf(event);
      if (!task) continue;
      // The call this answers is the latest of its step and tool that has not been answered yet.
      const call = [...task.calls].reverse().find((c) => c.step === Number(event.step) && c.tool === event.tool && c.ok === undefined);
      if (!call) continue;
      call.ok = event.ok !== false;
      if (event.ok === false) call.refused = String(event.preview ?? '');
    }
  }
  if (ended) {
    for (const task of tasks.values()) {
      if (task.status === 'running') {
        task.status = 'failed';
        task.error = LEFT_UNFINISHED;
      }
    }
  }
  for (const stage of stages) {
    stage.done = stage.tasks.filter((task) => task.status === 'done').length;
    stage.failed = stage.tasks.filter((task) => task.status === 'failed').length;
  }
  return { stages, current };
}

/** How many tasks a stage is made of: one a batch in the two stages that read the documents, one of
 * its own in the two after them, none in the last, which only checks and publishes. The batches are
 * not known until the run has cut them. */
export function expectedTasks(stage: string, batches: string[] | undefined): number | null {
  if (stage === 'extract' || stage === 'analyze') return batches ? batches.length : null;
  return stage === 'finalize' ? 0 : 1;
}

export interface Progress {
  /** Where the run is among the stages; -1 before the first one starts. */
  stage: number;
  /** Tasks that ended well. */
  finished: number;
  /** Tasks there are in all, once the batches are known. */
  expected: number | null;
  /** What has happened so far, in one line. */
  line: string;
}

const ENDED: Record<string, string> = { failed: '失败', cancelled: '已取消', interrupted: '已中断' };

export function progress(view: Timeline, batches: string[] | undefined, status: string): Progress {
  const finished = view.stages.reduce((sum, stage) => sum + stage.done, 0);
  const stage = view.current ? STAGES.findIndex((s) => s.key === view.current) : -1;
  const expected = batches ? batches.length * 2 + 2 : null;
  const ended = ENDED[status];
  if (status === 'completed') {
    return {
      stage, finished, expected,
      line: view.stages.length ? `${view.stages.length} 个阶段都已完成，共 ${finished} 个任务` : '已完成',
    };
  }
  if (stage < 0) {
    return { stage, finished, expected, line: ended ? `还没有进入第一个阶段就${ended}` : '正在准备' };
  }
  const here = view.stages.find((s) => s.key === view.current);
  const count = expectedTasks(view.current ?? '', batches);
  // The two stages that read the documents count batches, even when there is one of them.
  const unit = count !== null && (view.current === 'extract' || view.current === 'analyze') ? '批' : '个任务';
  let line = `${stageName(view.current ?? '')}：`;
  if (count === null) line += `进行中，已完成 ${here?.done ?? 0} ${unit}`;
  else if (count === 0) line += '检查知识库并发布';
  else line += `${here?.done ?? 0} / ${count} ${unit}完成`;
  if (here?.failed) line += `，${here.failed} ${unit}没有完成`;
  return { stage, finished, expected, line: `第 ${stage + 1} / ${STAGES.length} 阶段 · ${line}${ended ? `（${ended}）` : ''}` };
}

/** How a run was started, as a reader would say it. */
export function kindOf(run: Pick<RunSummary, 'mode' | 'label'>): string {
  if (run.mode === 'full') return '全量构建';
  if (run.mode === 'organize') return '定时整理';
  if (run.label?.startsWith('sync')) return '飞书同步';
  return '增量构建';
}

/** When something happened: the time of day if it was today, else the day. */
export function moment(iso: string, now = new Date()): string {
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return iso;
  return at.toDateString() === now.toDateString()
    ? `${pad(at.getHours())}:${pad(at.getMinutes())}`
    : `${at.getFullYear()}-${pad(at.getMonth() + 1)}-${pad(at.getDate())}`;
}

/** How long a run took, or has been going if it has not ended. */
export function howLong(started?: string, finished?: string | null, now = Date.now()): string {
  if (!started) return '';
  const from = new Date(started).getTime();
  const to = finished ? new Date(finished).getTime() : now;
  if (Number.isNaN(from) || Number.isNaN(to)) return '';
  return span((to - from) / 1000);
}

/** What a run took in, changed and cleared, the way its commit message says it. */
export function changeText(run: Pick<RunSummary, 'changes'>): string {
  const { added = [], modified = [], deleted = [] } = run.changes ?? {};
  if (!added.length && !modified.length && !deleted.length) return '无变动';
  return `+${added.length} ~${modified.length} -${deleted.length}`;
}

/** The first line of an error, as far as a list row has room for. */
export function brief(error: string): string {
  const first = error.split('\n')[0].trim();
  return first.length > 80 ? `${first.slice(0, 79)}…` : first;
}
