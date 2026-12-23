/** The knowledge space (#/overview): its headings, labels and empty state. */
import type { TranslationOf } from '../../core';
import type { overview as zhOverview } from '../zh/overview';

export const overview: TranslationOf<typeof zhOverview> = {
  untitled: 'Knowledge base',
  hint: 'Read published knowledge from its topic entries, or browse the full catalog.',
  notBuilt: 'No knowledge base yet',
  cards: {
    entities: 'Knowledge entities',
    types: 'Knowledge types',
    conflicts: 'Conflict mentions',
  },
  types: 'Knowledge types',
  recommended: 'Recommended reading',
  browseAll: 'Full catalog',
  latestChange: 'Latest publication',
  pendingReview: 'Pending verification',
  viewConflicts: { one: 'View {n} conflict mention', other: 'View {n} conflict mentions' },
};
