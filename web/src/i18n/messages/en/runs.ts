/** The documents & builds page (#/runs) and the build progress component. */
import type { TranslationOf } from '../../core';
import type { runs as zhRuns } from '../zh/runs';

export const runs: TranslationOf<typeof zhRuns> = {
  /** Page header: the title, the counts, and how the Feishu bot is. */
  header: {
    title: 'Documents & builds',
    docCount: { one: '{n} document', other: '{n} documents' },
    bot: {
      label: 'Feishu Q&A bot',
      connected: 'Feishu Q&A bot: connected',
      refused: 'Feishu Q&A bot could not connect: {detail}',
      connecting: 'Feishu Q&A bot: connecting',
    },
  },
  /** The actions of this page. */
  action: {
    upload: 'Upload documents',
    previewSync: 'Preview Feishu changes',
    syncAndBuild: 'Sync Feishu and build',
    cancelBuild: 'Cancel build',
    resume: 'Resume',
    discard: 'Discard',
  },
  /** How the documents on hand differ from the published knowledge base. */
  changes: {
    title: 'The knowledge base is behind the documents',
    description: '{summary}. An incremental build takes in only what has changed.',
    buildNow: 'Build now',
    building: 'Build in progress',
    added: {
      one: '{n} document added or updated: {list}',
      other: '{n} documents added or updated: {list}',
    },
    deleted: {
      one: '{n} document removed: {list}. What the knowledge base took from it stays.',
      other: '{n} documents removed: {list}. What the knowledge base took from them stays.',
    },
    more: ' and {n} more',
  },
  /** Dragging files in to upload them. */
  drop: {
    title: 'Drop the files to upload them to the knowledge base',
    description:
      'Each file becomes a document, and you can drop several at once; a file under an existing name overwrites the older version.',
  },
  /** The Feishu change preview (dry run). */
  dryRun: {
    title: 'Feishu change preview (dry run)',
    summary: '{added} added · {modified} changed · {deleted} deleted',
  },
  /** The documents on hand. */
  docs: {
    title: 'Documents on hand',
    hint: 'Select several at once, or drop files anywhere on this page; uploading a file again under the same name overwrites its older version. A build brings new documents into the knowledge base.',
    empty: {
      title: 'No documents yet',
      description:
        'Click “{action}” at the top right, or drop files on this page; you can also set up and sync Feishu documents.',
    },
    picturesSkipped: { one: '{n} picture not transcribed', other: '{n} pictures not transcribed' },
    picturesDone: { one: '{n} picture transcribed', other: '{n} pictures transcribed' },
  },
  /** The list of builds. */
  list: {
    title: 'Build history',
    empty: {
      title: 'No builds yet',
      description: 'Click “{full}” or “{sync}” at the top right to run the first build.',
    },
    showEarlier: 'Show earlier runs',
    errorWord: 'Error',
    errorLine: '{word}: {error}',
  },
  /** Words for how a run stands, shared by the list and the detail. */
  status: {
    pruned: 'Staging area cleaned up',
  },
  /** The detail of one run. */
  detail: {
    title: 'Run detail · {id}',
    errorTitle: 'The run reported an error',
    prunedDescription:
      'The retention policy (runs_retention) cleaned up the staging area of this run, so it can no longer be resumed; start a new build when you need one.',
    warningsTitle: 'Completed with warnings',
    metricsTitle: 'Time and tokens by stage',
    conflictTitle: 'Conflict audit',
    conflictFirst: 'First release; the baseline is set.',
    lintTitle: 'Static checks (wiki_lint)',
    transcriptsTitle: { one: 'Agent transcript ({n})', other: 'Agent transcripts ({n})' },
  },
  /** The lines of warning a build report carries. */
  warnings: {
    failure: '{stage}/{task}: {reason}',
    stoppedEarly:
      'Tasks the spin guard ended early (their results are usually complete, so a spot check is worth making): {tasks}',
  },
  /** Confirmations. */
  confirm: {
    discard: {
      title: 'Discard this run ({id})?',
      description:
        'Its staging area, checkpoint and event trace are deleted, and the run can no longer be resumed. The published wiki is not affected.',
      action: 'Discard run',
    },
    delete: {
      title: 'Delete “{name}”?',
      description:
        'The original file and its converted text are removed from the workspace. What the knowledge base took from it stays until the next incremental build, and snapshots in published versions are not affected.',
      action: 'Delete',
    },
  },
  /** What an operation that has run says it did. */
  toast: {
    buildStarted: '{kind} started: {id}',
    syncStarted: 'Feishu sync started an incremental build',
    syncStartedWithId: 'Feishu sync started an incremental build: {id}',
    dryRunDone: 'Feishu change preview finished; nothing was written',
    resumed: 'Resumed from the staging area: {id}',
    cancelRequested:
      'Cancellation requested: the run stops when the current step ends; the staging area is kept so the run can be resumed',
    discarded: 'Run discarded',
    uploaded: {
      one: 'Uploaded {n} document; it is not in the knowledge base yet.',
      other: 'Uploaded {n} documents; they are not in the knowledge base yet.',
    },
    deleted: 'Deleted “{name}”',
  },
  /** Uploading local documents. */
  upload: {
    fileFailed: '{name}: {error}',
    failed: 'These files did not upload: {list}',
  },
  /** The build progress component (BuildProgress). */
  progress: {
    label: 'Build progress',
    clauseSeparator: ', ',
    doneCount: '{n} done',
    failedCount: '{n} not done',
    goingCount: '{n} in progress',
    expectedBatches: { one: '{n} batch in total', other: '{n} batches in total' },
    doneOfTotal: '{done} / {count} {unit}',
    elapsedSoFar: 'running for',
    elapsedTotal: 'took',
    nothingToDo: 'Completed: there was nothing to process, and the model was not called.',
    noEventsKept: 'Completed. The event record of this run is no longer kept.',
    worktreeNote: 'The build runs in its own git worktree, so live question answering is not affected.',
    executionTitle: 'Execution',
    trimmedNote:
      'This run wrote a great many events: the tool calls of its earliest tasks are no longer kept; which stage it reached and how each batch ended are not affected.',
    notStarted: 'No task has started yet.',
    noEventsRecorded: 'This run left no event record.',
    finalizeNote: 'Checks the knowledge base and publishes; the model is not called',
    stageIdle: 'No task has started',
    stageNoBatches: 'This stage has no batches to process',
    rawEvents: 'Raw events',
    taskFailedTitle: 'Not finished; the result of this batch does not count',
    taskRetryingTitle: 'The last attempt did not count; retrying',
    refusedSuffix: { one: ', {n} of them was refused', other: ', {n} of them were refused' },
  },
};
