/** Copy for the source drawer and the source reader. */
import type { TranslationOf } from '../../core';
import type { source as zhSource } from '../zh/source';

export const source: TranslationOf<typeof zhSource> = {
  drawerLabel: 'Source document: {title}',
  drawerPreview: 'Source document preview',
  fallbackTitle: 'Source document',
  wikiSentence: 'Wiki sentence',
  passage: 'Passage in the source',
  passageByKeyword: 'Passage in the source ({lines}, matched by keyword)',
  notLocated: 'This paraphrase could not be located in the source.',
  notLocatedKeyword: 'Highlighted “{keyword}” instead; keep looking with the search box below.',
  notLocatedHint: 'Use the search box below to find it.',
  notPrecise: 'Not located exactly; search manually',
  matchValue: 'Value match',
  matchQuote: 'Exact quote',
  matchKeyword: 'Keyword match',
  searchLabel: 'Search in the source',
  searchPlaceholder: 'Search the source...',
  previous: 'Previous match',
  next: 'Next match',
  noFind: '“{keyword}” does not appear in the source.',
  loading: 'Loading the source document...',
  loadFailed: 'Failed to load the source document',
  empty: 'The document is empty.',
};
