import type { RunSummary, StreamEvent } from './api';
import { currentLocale, lookup, translate, type Locale } from './i18n/core';
import { formatDuration } from './i18n/format';

/** The stages a build goes through, in order: as the service names them. What a reader knows them
 * by is a message under `build.stage`. */
export const STAGES = ['extract', 'resolve', 'analyze', 'organize', 'finalize'] as const;
export type StageKey = (typeof STAGES)[number];

export function changedDocuments(slugs: string[], titles: Record<string, string>, locale: Locale): string {
  const shown = slugs.slice(0, 5);
  const list = shown.map((slug) => titles[slug] ?? slug).join(translate(locale, 'common.misc.listSeparator'));
  const remaining = slugs.length - shown.length;
  return remaining ? list + translate(locale, 'runs.changes.more', { n: remaining }) : list;
}

type StageMessage = `build.stage.${StageKey}`;

function isStage(stage: string): stage is StageKey {
  return (STAGES as readonly string[]).includes(stage);
}

export function stageName(stage: string, locale: Locale = currentLocale()): string {
  return isStage(stage) ? translate(locale, `build.stage.${stage}` as StageMessage) : stage;
}

/** The word for what a stage counts — batches, or tasks — in the number before it. */
export function unitName(kind: 'batch' | 'task', count: number, locale: Locale = currentLocale()): string {
  return lookup(locale, `build.unit.${kind}`, { n: count }) ?? kind;
}

/** A batch goes by its number, and the resolver and the organizer, each the one task of its stage, by
 * the stage's name. Anything else goes by what the service calls it. */
export function taskName(stage: string, task: string, locale: Locale = currentLocale()): string {
  const batch = /^(?:batch|b)[-_]?(\d+)$/i.exec(task);
  if (batch) return translate(locale, 'build.task.batch', { n: Number(batch[1]) });
  return task === 'resolver' || task === 'organizer' ? stageName(stage, locale) : task;
}

/** One line for a tool call: what it did, and where. */
export function callText(tool: string, args: unknown, locale: Locale = currentLocale()): string {
  const named = (args ?? {}) as Record<string, unknown>;
  const path = typeof named.path === 'string' ? named.path : '';
  if (args === null || args === undefined) return translate(locale, 'build.call.invalidArgs', { tool });
  switch (tool) {
    case 'read_file':
      return translate(locale, 'build.call.read', { path });
    case 'write_file':
      return translate(locale, 'build.call.write', { path });
    case 'patch_file':
      return translate(locale, 'build.call.patch', { path });
    case 'list_dir':
      return translate(locale, 'build.call.list', { path: path || '.' });
    case 'grep_search': {
      const pattern = String(named.pattern ?? '');
      return path
        ? translate(locale, 'build.call.grepIn', { pattern, path })
        : translate(locale, 'build.call.grep', { pattern });
    }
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
export const span = (seconds: number, locale: Locale = currentLocale()): string => formatDuration(seconds, locale);

/** What the tool-call step limit left: the text of a task that was still going when the run ended. */
export const LEFT_UNFINISHED = translate('zh', 'build.unfinished');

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
 * `ended`, that task is marked as not finished. What things are called is said in `locale`. */
export function timeline(events: StreamEvent[], ended = false, locale: Locale = currentLocale()): Timeline {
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
      stage = { key, name: stageName(key, locale), reached: false, tasks: [], done: 0, failed: 0 };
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
      task = { key, stage: stage.key, name: taskName(stage.key, String(event.task ?? ''), locale), status: 'running', attempts: 0, calls: [] };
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
      task.error = failed
        ? String(event.reason || event.error || event.status || translate(locale, 'common.status.notDone'))
        : undefined;
    } else if (event.type === 'tool_call') {
      const task = taskOf(event);
      if (!task) continue;
      const tool = String(event.tool ?? '');
      task.calls.push({ step: Number(event.step), tool, text: callText(tool, event.args, locale), args: event.args });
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
    const unfinished = translate(locale, 'build.unfinished');
    for (const task of tasks.values()) {
      if (task.status === 'running') {
        task.status = 'failed';
        task.error = unfinished;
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

const endedWord = (status: string, locale: Locale): string | undefined => {
  const key = `build.ended.${status}` as 'build.ended.failed' | 'build.ended.cancelled' | 'build.ended.interrupted';
  return status === 'failed' || status === 'cancelled' || status === 'interrupted' ? translate(locale, key) : undefined;
};

/** The statuses that end a run before it is done. */
export const ENDED_STATUSES = ['failed', 'cancelled', 'interrupted'] as const;

export function progress(view: Timeline, batches: string[] | undefined, status: string,
                         locale: Locale = currentLocale()): Progress {
  const finished = view.stages.reduce((sum, stage) => sum + stage.done, 0);
  const stage = view.current ? STAGES.indexOf(view.current as StageKey) : -1;
  const expected = batches ? batches.length * 2 + 2 : null;
  const ended = endedWord(status, locale);
  if (status === 'completed') {
    return {
      stage, finished, expected,
      line: view.stages.length
        ? translate(locale, 'build.progress.allDone', {
            stages: translate(locale, 'build.progress.stageCount', { n: view.stages.length }),
            tasks: translate(locale, 'build.progress.taskCount', { n: finished }),
          })
        : translate(locale, 'build.progress.completed'),
    };
  }
  if (stage < 0) {
    return {
      stage, finished, expected,
      line: ended ? translate(locale, 'build.progress.endedBeforeFirstStage', { ended }) : translate(locale, 'build.progress.preparing'),
    };
  }
  const here = view.stages.find((s) => s.key === view.current);
  const current = view.current ?? '';
  const count = expectedTasks(current, batches);
  // The two stages that read the documents count batches, even when there is one of them; until
  // the run has cut them, what is counted are tasks.
  const byBatch = count !== null && (current === 'extract' || current === 'analyze');
  const unit = (n: number) => unitName(byBatch ? 'batch' : 'task', n, locale);
  let line = translate(locale, 'build.progress.current', { stage: stageName(current, locale) });
  const done = here?.done ?? 0;
  if (count === null) line += translate(locale, 'build.progress.inProgress', { done, unit: unit(done) });
  else if (count === 0) line += translate(locale, 'build.progress.checkingAndPublishing');
  else line += translate(locale, 'build.progress.doneOfCount', { done, count, unit: unit(count) });
  if (here?.failed) line += translate(locale, 'build.progress.someFailed', { failed: here.failed, unit: unit(here.failed) });
  const said = translate(locale, 'build.progress.stageOf', { n: stage + 1, total: STAGES.length, line });
  return { stage, finished, expected, line: ended ? translate(locale, 'build.progress.withEnded', { line: said, ended }) : said };
}

/** How a run was started, as a reader would say it. */
export function kindOf(run: Pick<RunSummary, 'mode' | 'label'>, locale: Locale = currentLocale()): string {
  const kind = run.mode === 'full' ? 'full' : run.mode === 'organize' ? 'organize' : run.label?.startsWith('sync') ? 'sync' : 'incremental';
  return translate(locale, `build.kind.${kind}` as 'build.kind.full' | 'build.kind.organize' | 'build.kind.sync' | 'build.kind.incremental');
}

/** When something happened: the time of day if it was today, else the day. */
export function moment(iso: string, now = new Date(), locale: Locale = currentLocale()): string {
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return iso;
  const tag = locale === 'zh' ? 'zh-CN' : 'en-US';
  if (at.toDateString() === now.toDateString()) {
    return locale === 'zh'
      ? `${pad(at.getHours())}:${pad(at.getMinutes())}`
      : at.toLocaleTimeString(tag, { hour: 'numeric', minute: '2-digit' });
  }
  return locale === 'zh'
    ? `${at.getFullYear()}-${pad(at.getMonth() + 1)}-${pad(at.getDate())}`
    : at.toLocaleDateString(tag, {
        month: 'short', day: 'numeric', ...(at.getFullYear() === now.getFullYear() ? {} : { year: 'numeric' }),
      });
}

/** How long a run took, or has been going if it has not ended. */
export function howLong(started?: string, finished?: string | null, now = Date.now(), locale: Locale = currentLocale()): string {
  if (!started) return '';
  const from = new Date(started).getTime();
  const to = finished ? new Date(finished).getTime() : now;
  if (Number.isNaN(from) || Number.isNaN(to)) return '';
  return span((to - from) / 1000, locale);
}

/** What a run took in, changed and cleared, the way its commit message says it. */
export function changeText(run: Pick<RunSummary, 'changes'>, locale: Locale = currentLocale()): string {
  const { added = [], modified = [], deleted = [] } = run.changes ?? {};
  if (!added.length && !modified.length && !deleted.length) return translate(locale, 'build.change.none');
  return `+${added.length} ~${modified.length} -${deleted.length}`;
}

/** The first line of an error, as far as a list row has room for. */
export function brief(error: string): string {
  const first = error.split('\n')[0].trim();
  return first.length > 80 ? `${first.slice(0, 79)}…` : first;
}
