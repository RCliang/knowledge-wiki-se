/** Copy for ask-with-sources (#/query). */
import type { TranslationOf } from '../../core';
import type { query as zhQuery } from '../zh/query';

export const query: TranslationOf<typeof zhQuery> = {
  title: 'Ask with sources',
  sandboxBadge: 'Read-only sandbox · sources required',
  otherEntrances: 'Other entrances: {entrances}',
  clearConversation: 'Clear conversation',
  status: {
    streaming: 'Searching the knowledge base',
    error: 'Answer failed',
    aborted: 'Stopped',
  },
  starter: {
    topics: 'What main topics does this knowledge base cover?',
    disagreements: 'Which sources say different things?',
    openQuestions: 'Which questions still lack supporting evidence?',
  },
  emptyTitle: 'Ask the knowledge base',
  emptyBody: 'A question is first matched against the knowledge base by its wording, and the sentences it hits become candidates; the agent reads and checks them in local stable snapshots with list_dir / read_file / grep_search alone, attaches the original document to every conclusion, and where sources conflict, presents both sides. Follow-up questions are welcome, and the conversation is kept in this browser.',
  emptyBodyFeishu: 'You can also ask the bot in a private Feishu chat.',
  queuedAhead: { one: 'Queued: {n} question ahead of this one', other: 'Queued: {n} questions ahead of this one' },
  queuedWaiting: 'Queued: waiting for the question being answered to finish',
  searching: 'Searching the knowledge base...',
  copiedMarkdown: 'Copied the answer as Markdown',
  trace: {
    title: 'Retrieval trace',
    narration: 'Narration',
    search: {one: '{n} candidate passage; the closest is {best}', other: '{n} candidate passages; the closest is {best}'},
    searchNone: 'No match: the knowledge base has no sentence close to the wording of the question',
  },
  waitingSlot: 'Waiting for a free answering slot...',
  agentReading: 'The agent is reading the relevant pages...',
  errorInterrupted: 'The answer was cut off',
  errorFailed: 'The question could not be answered',
  errorQuery: 'The query failed',
  errorPartial: 'The connection dropped before the answer finished; what arrived is above.',
  errorNoAnswer: 'The connection dropped before any answer arrived.',
  abortedPartial: 'Stopped by hand; what had been generated before the stop is above.',
  aborted: 'Stopped by hand.',
  truncatedTitle: 'The answer may be incomplete',
  truncatedBody: 'The tool-call step limit was reached and the retrieval ended early. Raise limits.max_steps in the configuration and ask again.',
  sourcesLabel: 'Source documents (click to preview the source or open Feishu)',
  inputLabel: 'Your question',
  inputPlaceholder: 'Ask about the documents; follow-up questions are welcome',
  ask: 'Ask',
  staleTurnError: 'The page was closed before the answer finished; this turn has no result.',
};
