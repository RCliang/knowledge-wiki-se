import { describe, expect, it } from 'vitest';
import type { StreamEvent } from '../api';
import { callText, changedDocuments, changeText, howLong, kept, kindOf, LEFT_UNFINISHED, moment, progress, span, taskName, timeline } from '../build';

it('counts only the documents omitted from the change list', () => {
  const docs = ['a', 'b', 'c', 'd', 'e'];
  expect(changedDocuments(docs, { a: 'First' }, 'en')).toBe('First, b, c, d, e');
  expect(changedDocuments([...docs, 'f'], {}, 'en')).toMatch(/ and 1 more$/);
  expect(changedDocuments([...docs, 'f', 'g'], {}, 'zh')).toMatch(/另有 2 份$/);
});

const at = (t: number, event: StreamEvent): StreamEvent => ({ t, ...event });

// Two batches extracted at the same time: the first goes well, the second needs a second attempt.
const EXTRACT: StreamEvent[] = [
  at(100, { type: 'stage_start', stage: 'extract' }),
  at(100, { type: 'task_start', stage: 'extract', task: 'batch-01', attempt: 1 }),
  at(101, { type: 'task_start', stage: 'extract', task: 'batch-02', attempt: 1 }),
  at(102, { type: 'step_start', step: 1, maxSteps: 40, stage: 'extract', task: 'batch-01', attempt: 1 }),
  at(103, { type: 'tool_call', step: 1, tool: 'read_file', args: { path: 'docs/order.txt' }, stage: 'extract', task: 'batch-01', attempt: 1 }),
  at(104, { type: 'tool_result', step: 1, tool: 'read_file', ok: true, preview: '…', stage: 'extract', task: 'batch-01', attempt: 1 }),
  at(105, { type: 'tool_call', step: 2, tool: 'write_file', args: { path: 'wiki/entities/order.md', content: '---\n' }, stage: 'extract', task: 'batch-01', attempt: 1 }),
  at(106, { type: 'tool_result', step: 2, tool: 'write_file', ok: false, preview: 'ERROR: name does not match', stage: 'extract', task: 'batch-01', attempt: 1 }),
  at(110, { type: 'task_end', stage: 'extract', task: 'batch-01', attempt: 1, status: 'ok', error: null, reason: null }),
  at(105, { type: 'task_end', stage: 'extract', task: 'batch-02', attempt: 1, status: 'max_steps', error: null, reason: 'ran out of steps' }),
];
const RETRY: StreamEvent[] = [
  at(120, { type: 'task_start', stage: 'extract', task: 'batch-02', attempt: 2 }),
  at(130, { type: 'task_end', stage: 'extract', task: 'batch-02', attempt: 2, status: 'ok', error: null, reason: null }),
];
const RESOLVE: StreamEvent[] = [
  at(131, { type: 'stage_start', stage: 'resolve' }),
  at(131, { type: 'task_start', stage: 'resolve', task: 'resolver', attempt: 1 }),
];

describe('how a task is named', () => {
  it('is a batch by its number, and the one task of a stage by the stage', () => {
    expect(taskName('extract', 'batch-03')).toBe('第 3 批');
    expect(taskName('resolve', 'resolver')).toBe('缺口补全');
    expect(taskName('organize', 'organizer')).toBe('全局整理');
    expect(taskName('review', 'something')).toBe('something');
  });
});

describe('what a tool call says it did', () => {
  it('is the doing and the place, in a few words', () => {
    expect(callText('read_file', { path: 'docs/order.txt' })).toBe('读 docs/order.txt');
    expect(callText('write_file', { path: 'wiki/entities/order.md', content: 'long' })).toBe('写 wiki/entities/order.md');
    expect(callText('patch_file', { path: 'wiki/_index.md' })).toBe('改 wiki/_index.md');
    expect(callText('list_dir', { path: 'wiki/entities' })).toBe('列出 wiki/entities');
    expect(callText('grep_search', { pattern: '超时', path: 'wiki' })).toBe('搜「超时」（wiki）');
  });

  it('says when the arguments were not JSON, and shows them for a tool it does not know', () => {
    expect(callText('read_file', null)).toBe('read_file（参数不是合法的 JSON）');
    expect(callText('summarize', { path: 'a' })).toBe('summarize a');
    expect(callText('summarize', { n: 3 })).toBe('summarize {"n":3}');
  });
});

describe('the events of a run, put in order of stage and task', () => {
  it('keeps the stages in the order the run got to them, and says which one it is in', () => {
    const view = timeline([...EXTRACT, ...RETRY, ...RESOLVE]);
    expect(view.stages.map((stage) => [stage.key, stage.reached, stage.done, stage.failed])).toEqual([
      ['extract', true, 2, 0],
      ['resolve', true, 0, 0],
    ]);
    expect(view.current).toBe('resolve');
  });

  it('tells a task that ended well from one still going on', () => {
    const [first, second] = timeline([...EXTRACT, ...RETRY]).stages[0].tasks;
    expect(first).toMatchObject({ key: 'extract/batch-01', name: '第 1 批', status: 'done', attempts: 1, seconds: 10 });
    expect(second).toMatchObject({ key: 'extract/batch-02', name: '第 2 批', status: 'done', attempts: 2, seconds: 14 });
    expect(second.error).toBeUndefined();
    expect(timeline([...EXTRACT, ...RESOLVE]).stages[0].tasks[1]).toMatchObject({
      status: 'failed', attempts: 1, seconds: 4, error: 'ran out of steps',
    });
  });

  it('lists the calls of a task with what the tool answered when it would not', () => {
    const calls = timeline(EXTRACT).stages[0].tasks[0].calls;
    expect(calls.map((call) => [call.step, call.text, call.ok])).toEqual([
      [1, '读 docs/order.txt', true],
      [2, '写 wiki/entities/order.md', false],
    ]);
    expect(calls[1].refused).toBe('ERROR: name does not match');
    expect(calls[1].args).toEqual({ path: 'wiki/entities/order.md', content: '---\n' });
  });

  it('is nothing at all without events', () => {
    expect(timeline([])).toEqual({ stages: [], current: undefined });
  });

  it('counts the task a stopped run was on as not finished', () => {
    // Cancelling lands at the task's next step, so nothing says it ended.
    const going = [...EXTRACT, ...RESOLVE];
    expect(timeline(going).stages[1].tasks[0]).toMatchObject({ status: 'running' });
    const stopped = timeline(going, true);
    expect(stopped.stages[1].tasks[0]).toMatchObject({ status: 'failed', error: LEFT_UNFINISHED });
    expect(stopped.stages[1]).toMatchObject({ done: 0, failed: 1 });
    expect(stopped.stages[0].tasks[0]).toMatchObject({ status: 'done' });
  });
});

describe('what is kept of a long run', () => {
  const answer: StreamEvent = at(200, { type: 'answer', stage: 'extract', task: 'batch-01' });

  it('keeps everything while there is room', () => {
    const room = EXTRACT.length + 2;
    expect(kept(EXTRACT, answer, room)).toEqual({ events: [...EXTRACT, answer], leftOut: false });
  });

  it('gives up the tool calls of the oldest tasks first, and keeps how every task ended', () => {
    // Ten events are in, so the eleventh costs the first of them: the step, then the calls.
    const first = kept(EXTRACT, answer, 10);
    expect(first.leftOut).toBe(true);
    expect(first.events.map((event) => event.type)).toEqual([
      'stage_start', 'task_start', 'task_start', 'tool_call', 'tool_result', 'tool_call', 'tool_result', 'task_end',
      'task_end', 'answer',
    ]);
    let events = first.events;
    for (let i = 0; i < 4; i++) events = kept(events, answer, 10).events;
    expect(events.map((event) => event.type)).toEqual([
      'stage_start', 'task_start', 'task_start', 'task_end', 'task_end', 'answer', 'answer', 'answer', 'answer', 'answer',
    ]);
    // ...and the timeline says the same about the tasks, and how long they took, as with every event.
    const says = (set: StreamEvent[]) =>
      timeline(set).stages[0].tasks.map((task) => [task.name, task.status, task.attempts, task.seconds]);
    expect(says(events)).toEqual(says(EXTRACT));
    expect(says(events)[0]).toEqual(['第 1 批', 'done', 1, 10]);
    // With nothing of the steps left, the oldest event goes, as before this change.
    expect(kept(events, answer, 10).events.map((event) => event.type)).not.toContain('stage_start');
  });
});

describe('how far a run has got', () => {
  const batches = ['batch-01', 'batch-02'];

  it('says where it is and how many tasks of the stage have ended well', () => {
    const running = timeline([...EXTRACT, ...RETRY, ...RESOLVE]);
    expect(progress(running, batches, 'running')).toEqual({
      stage: 1, finished: 2, expected: 6, line: '第 2 / 5 阶段 · 缺口补全：0 / 1 个任务完成',
    });
    expect(progress(timeline([...EXTRACT, ...RETRY]), batches, 'running').line).toBe('第 1 / 5 阶段 · 文档提取：2 / 2 批完成');
    expect(progress(timeline([...EXTRACT, ...RETRY]), undefined, 'running').line).toBe('第 1 / 5 阶段 · 文档提取：进行中，已完成 2 个任务');
    // One batch is still a batch.
    const one = timeline([EXTRACT[0], EXTRACT[1]]);
    expect(progress(one, ['batch-01'], 'running').line).toBe('第 1 / 5 阶段 · 文档提取：0 / 1 批完成');
  });

  it('counts the batches of the two stages that read them, and one task for each of the next two', () => {
    expect(progress(timeline(EXTRACT), batches, 'running').expected).toBe(6);
    expect(progress(timeline(EXTRACT), ['b1', 'b2', 'b3', 'b4', 'b5'], 'running').expected).toBe(12);
    expect(progress(timeline(EXTRACT), undefined, 'running').expected).toBeNull();
  });

  it('tells of tasks that did not count, and of a run that ended early', () => {
    const stuck = timeline(EXTRACT);
    expect(progress(stuck, batches, 'running').line).toBe('第 1 / 5 阶段 · 文档提取：1 / 2 批完成，1 批没有完成');
    expect(progress(stuck, batches, 'failed').line).toBe('第 1 / 5 阶段 · 文档提取：1 / 2 批完成，1 批没有完成（失败）');
    expect(progress(timeline([]), batches, 'failed')).toEqual({ stage: -1, finished: 0, expected: 6, line: '还没有进入第一个阶段就失败' });
    expect(progress(timeline([]), batches, 'running').line).toBe('正在准备');
  });

  it('has no task to wait for in the last stage, and is whole once the run is completed', () => {
    const last = timeline([...EXTRACT, { type: 'stage_start', stage: 'finalize' }]);
    expect(progress(last, batches, 'running').line).toBe('第 5 / 5 阶段 · 体检发布：检查知识库并发布');
    expect(progress(timeline([...EXTRACT, ...RETRY]), batches, 'completed')).toEqual({
      stage: 0, finished: 2, expected: 6, line: '1 个阶段都已完成，共 2 个任务',
    });
    expect(progress(timeline([]), batches, 'completed').line).toBe('已完成');
  });
});

describe('the row of a run in the list', () => {
  it('says how the run was started', () => {
    expect(kindOf({ mode: 'full', label: 'build' })).toBe('全量构建');
    expect(kindOf({ mode: 'incremental', label: 'build' })).toBe('增量构建');
    expect(kindOf({ mode: 'incremental', label: 'sync: feishu' })).toBe('飞书同步');
    expect(kindOf({ mode: 'organize' })).toBe('定时整理');
  });

  it('says when it started: the time today, the day before that', () => {
    const now = new Date(2026, 11, 12, 15, 30);
    const today = new Date(2026, 11, 12, 15, 50, 24).toISOString();
    const yesterday = new Date(2026, 11, 11, 15, 50, 24).toISOString();
    expect(moment(today, now)).toBe('15:50'); // as the browser's clock reads it
    expect(moment(yesterday, now)).toBe('2026-12-11');
    expect(moment('yesterday', now)).toBe('yesterday');
  });

  it('says how long it took, or that it is still going', () => {
    expect(howLong('2026-12-12T07:50:24Z', '2026-12-12T07:50:36Z')).toBe('12 秒');
    expect(howLong('2026-12-12T07:50:24Z', null, Date.parse('2026-12-12T07:52:29Z'))).toBe('2 分 05 秒');
    expect(howLong(undefined, undefined)).toBe('');
  });

  it('spells a length of time the short way', () => {
    expect(span(0)).toBe('不到 1 秒');
    expect(span(0.4)).toBe('不到 1 秒');
    expect(span(59.6)).toBe('1 分');
    expect(span(3600)).toBe('1 小时');
    expect(span(65)).toBe('1 分 05 秒');
    expect(span(3720)).toBe('1 小时 2 分');
  });

  it('says what the run took in, changed and cleared', () => {
    expect(changeText({ changes: { added: ['a', 'b'], modified: ['c'], deleted: [] } })).toBe('+2 ~1 -0');
    expect(changeText({ changes: { added: [], modified: [], deleted: [] } })).toBe('无变动');
    expect(changeText({})).toBe('无变动');
  });
});
