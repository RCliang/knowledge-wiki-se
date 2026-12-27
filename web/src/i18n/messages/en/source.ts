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
  /** A place the audit estimated from the value: the source is of an older form, and no more is known. */
  passageEstimated: 'Passage in the source (around line {n}, a place the audit estimated from the value)',
  /** A rule's evidence: the quote is the source document's own sentence, not the wiki's retelling. */
  passageOfSource: 'Recorded passage',
  /** A line the audit estimated: the source is of an older form, and the place was inferred from the value. */
  approxLine: 'around line {n}',
  /** When there is no line to give: the document opens all the same, and the reader finds the place. */
  noLine: 'This source has no line to point at; the document is open — use the search box below to find the place.',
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
