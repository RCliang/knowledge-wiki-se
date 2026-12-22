/** Version history and diff review (#/history). */
import type { TranslationOf } from '../../core';
import type { history as zhHistory } from '../zh/history';

export const history: TranslationOf<typeof zhHistory> = {
  title: 'Version history and diff review',
  timeline: 'Git commit timeline',
  loadingCommits: 'Loading commits...',
  loadingDiff: 'Computing the Git diff...',
  emptyTitle: 'No Git snapshots yet',
  emptyDescription: 'After a build or a Feishu sync, every change leaves a reviewable snapshot here.',
  pickTitle: 'Choose a snapshot',
  pickDescription: 'Pick any commit on the left to see its line-by-line diff.',
  rollbackHere: 'Roll back to this version',
  rollback: {
    title: 'Roll the wiki back to {sha}?',
    description: 'This rolls the live workspace/wiki/ back to “{message}” ({date}). It creates a new rollback commit, which you can undo at any time.',
    confirm: 'Roll back',
    done: 'Rolled back; new commit: {sha}',
  },
};
