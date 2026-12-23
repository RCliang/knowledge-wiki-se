/** Build progress: the stages, tasks, tool calls, what has happened so far, and the lengths of
 * time and lists of changes. Used by build.ts. */
import type { TranslationOf } from '../../core';
import type { build as zhBuild } from '../zh/build';

export const build: TranslationOf<typeof zhBuild> = {
  stage: {
    extract: 'Extract documents',
    resolve: 'Fill gaps',
    analyze: 'Verify & analyze',
    organize: 'Organize',
    finalize: 'Check & publish',
  },
  task: {
    batch: 'Batch {n}',
  },
  /** What a stage counts: batches or tasks. The form follows the number before it. */
  unit: {
    batch: { one: 'batch', other: 'batches' },
    task: { one: 'task', other: 'tasks' },
  },
  call: {
    read: 'Read {path}',
    write: 'Write {path}',
    patch: 'Patch {path}',
    list: 'List {path}',
    grep: 'Search “{pattern}”',
    grepIn: 'Search “{pattern}” ({path})',
    invalidArgs: '{tool} (arguments are not valid JSON)',
    notRun: 'Not run: {reason}',
  },
  unfinished: 'Still unfinished when the run ended',
  progress: {
    stageOf: 'Stage {n} / {total} · {line}',
    withEnded: '{line} ({ended})',
    completed: 'Completed',
    allDone: '{stages} done, {tasks} in all',
    stageCount: { one: '{n} stage', other: '{n} stages' },
    taskCount: { one: '{n} task', other: '{n} tasks' },
    preparing: 'Preparing',
    endedBeforeFirstStage: '{ended} before the first stage began',
    current: '{stage}: ',
    inProgress: 'in progress, {done} {unit} finished',
    doneOfCount: '{done} / {count} {unit} finished',
    checkingAndPublishing: 'Checking the knowledge base and publishing',
    someFailed: ', {failed} {unit} did not finish',
    unitBatch: 'batches',
    unitTask: 'tasks',
  },
  ended: {
    failed: 'Failed',
    cancelled: 'Cancelled',
    interrupted: 'Interrupted',
  },
  kind: {
    full: 'Full build',
    organize: 'Scheduled organize',
    sync: 'Feishu sync',
    incremental: 'Incremental build',
  },
  change: {
    none: 'No changes',
  },
};
