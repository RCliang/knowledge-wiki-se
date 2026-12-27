import { describe, expect, it } from 'vitest';
import type { AnswerBasis, CarriedIssue, CurrentDecision, Issue, ReadingSnapshot } from '../api';
import { decisionLine, earlierRuling, movedSince, reasonsOf, rulesUnavailable, slimBasis, sortRules, stanceOf, standingOf, stateKey, stateOf } from '../rules';

const ruled = (over: Partial<CurrentDecision> = {}): CurrentDecision => ({
  seq: 3, conclusion: '30 分钟', reason: '产品需求为准', scope: '普通订单', actor: 'reviewer-a', at: '2026-04-02T10:00:00+08:00', ...over,
});

/** An issue as a service that projects decisions sends it; the fields a summary never reads are
 * filled with what the service sends, and matter to none of these tests. */
const issue = (id: string, over: Partial<Issue> = {}): Issue => ({
  issue_id: id, evidence_hash: 'e' + id, topic: ['setting', `setting-${id}`], status: 'open', change: null,
  path: 'entities/a.md', slug: 'a', entity_type: 'service', line: 9, text: `${id} says one thing, another says other`,
  sources: [], occurrences: [{ path: 'entities/a.md', line: 9 }], publications: [], stale: false, ambiguous: false, seq: 0,
  history: [], active: true, current_decision: null, ...over,
});

describe('how an issue stands for a reader', () => {
  it('is in review when its evidence moved or is ambiguous, whatever was ruled', () => {
    expect(stateOf(issue('a', { stale: true, current_decision: ruled() }))).toBe('review');
    expect(stateOf(issue('b', { ambiguous: true, current_decision: ruled() }))).toBe('review');
  });

  it('is resolved only while a decision is in force, and undecided otherwise', () => {
    expect(stateOf(issue('a', { current_decision: ruled() }))).toBe('resolved');
    expect(stateOf(issue('b'))).toBe('unresolved');
    expect(stateOf(issue('c', { current_decision: null }))).toBe('unresolved');
  });

  it('is inactive once it is no longer of this release, before anything else is looked at', () => {
    expect(stateOf(issue('a', { active: false, stale: true }))).toBe('inactive');
  });

  it('is named as acknowledged only when nothing is decided and it was acknowledged', () => {
    expect(stateKey(issue('a', { status: 'acknowledged' }))).toBe('acknowledged');
    expect(stateKey(issue('b', { status: 'open' }))).toBe('open');
    expect(stateKey(issue('c', { status: 'acknowledged', stale: true }))).toBe('review');
    expect(stateKey(issue('d', { status: 'resolved', current_decision: ruled() }))).toBe('resolved');
    expect(stateKey(issue('e', { active: false }))).toBe('inactive');
  });
});

describe('the issues a page shows as rules', () => {
  it('puts what waits for the reader first — review, then the undecided — and keeps the service’s order within each', () => {
    const shown = sortRules([
      issue('gone', { active: false }), issue('settled', { current_decision: ruled() }),
      issue('open-1'), issue('stale', { stale: true }), issue('open-2'), issue('ambiguous', { ambiguous: true }),
    ]);
    expect(shown.map((rule) => rule.issue.issue_id)).toEqual(['stale', 'ambiguous', 'open-1', 'open-2', 'settled', 'gone']);
    expect(shown.map((rule) => rule.state)).toEqual(['review', 'review', 'unresolved', 'unresolved', 'resolved', 'inactive']);
  });

  it('shows an issue once, however many pages named it, and nothing for nothing', () => {
    const once = issue('a');
    expect(sortRules([once, { ...once }, issue('b')]).map((rule) => rule.issue.issue_id)).toEqual(['a', 'b']);
    expect(sortRules(undefined)).toEqual([]);
  });
});

describe('when the page was told nothing about its conflicts', () => {
  const read = (over: Partial<Issue>[]) => over as Issue[];

  it('says so when the text has conflicts and no issues came, or came without the reading', () => {
    expect(rulesUnavailable(undefined, true)).toBe(true);
    expect(rulesUnavailable(read([{ issue_id: 'a' } as Partial<Issue>]), true)).toBe(true);
  });

  it('takes an empty list as the service’s own word that none stand there, not as a lack of telling', () => {
    expect(rulesUnavailable([], true)).toBe(false);
  });

  it('says nothing when the issues carry the reading — settled or not — nor on a page without conflicts', () => {
    expect(rulesUnavailable([issue('a'), issue('b', { current_decision: ruled() })], true)).toBe(false);
    expect(rulesUnavailable(undefined, false)).toBe(false);
    expect(rulesUnavailable([], false)).toBe(false);
  });
});

describe('what keeps a decision from being applied', () => {
  const reasons = ['scope_unspecified', 'evidence_pending', 'stale'] as const;
  const carried = issue('a', { review_reasons: [...reasons] });

  it('is said in full to a question that asked about a scope', () => {
    expect(reasonsOf(carried, true)).toEqual([...reasons]);
  });

  it('leaves the scope reasons out on a page, which asks about no scope', () => {
    expect(reasonsOf(carried, false)).toEqual(['evidence_pending', 'stale']);
    expect(reasonsOf(issue('b'), false)).toEqual([]);
  });
});

describe('a reading and what stands now', () => {
  const snapshot: ReadingSnapshot = { knowledge_revision: 'r1', decision_seq: 4, effective_decision_digest: 'd', verification_status: 'standard' };

  it('is the same while the knowledge and the newest decision are', () => {
    expect(movedSince(snapshot, { revision: 'r1', decision_seq: 4 })).toBe(false);
  });

  it('moved when the knowledge was published again, or a decision was saved under the same knowledge', () => {
    expect(movedSince(snapshot, { revision: 'r2', decision_seq: 4 })).toBe(true);
    expect(movedSince(snapshot, { revision: 'r1', decision_seq: 5 })).toBe(true);
  });

  it('is compared by the revision alone with an older service, that tells no decision number', () => {
    expect(movedSince(snapshot, { revision: 'r1' })).toBe(false);
    expect(movedSince(snapshot, { revision: 'r2' })).toBe(true);
  });

  it('is never said to have moved without something to compare', () => {
    expect(movedSince(undefined, { revision: 'r1', decision_seq: 4 })).toBe(false);
    expect(movedSince(snapshot, null)).toBe(false);
  });

  it('is named by one string, the same for a page’s reading and the wiki’s version', () => {
    expect(standingOf(snapshot)).toBe('r1|4');
    expect(standingOf({ revision: 'r1', decision_seq: 4 })).toBe('r1|4');
    expect(standingOf({ revision: 'r1' })).toBe('r1|');
  });
});

describe('a decision as one line', () => {
  it('is its scope and its conclusion; a ruling that named no scope says so', () => {
    expect(decisionLine(ruled(), '(none)')).toBe('普通订单 · 30 分钟');
    expect(decisionLine(ruled({ scope: '  ' }), '(none)')).toBe('(none) · 30 分钟');
  });
});

describe('the latest ruling once it no longer holds', () => {
  const record = { seq: 2, conclusion: '25 分钟', reason: '评审纪要', scope: '普通订单', actor: 'reviewer', at: '2026-04-10T10:00:00+08:00' };
  const history = (conclusion: string, status: 'open' | 'resolved') => ({ ...record, conclusion, status, revision: 'r1', evidence: 'e' });

  it('is history from the standing a draft check sends it in, and nothing while a decision is in force', () => {
    const stale = { ...issue('a', { stale: true }), decision: { ...record, historical: true } };
    expect(earlierRuling(stale)).toEqual({ ...record, historical: true });
    expect(earlierRuling({ ...stale, current_decision: ruled() })).toBeUndefined();
    expect(earlierRuling({ ...issue('b'), decision: undefined })).toBeUndefined();
  });

  it('is the last resolved entry of a conflicts-list issue’s history, and nothing when none was made', () => {
    const kept = earlierRuling(issue('a', { stale: true, history: [history('20 分钟', 'open'), history('30 分钟', 'resolved'), history('25 分钟', 'open')] }));
    expect(kept?.conclusion).toBe('30 分钟');
    expect(kept?.historical).toBe(true);
    expect(earlierRuling(issue('b', { history: [history('20 分钟', 'open')] }))).toBeUndefined();
    expect(earlierRuling(issue('c', { current_decision: ruled(), history: [history('30 分钟', 'resolved')] }))).toBeUndefined();
  });
});

describe('what the browser keeps of an answer’s basis', () => {
  const carried = (id: string, decision: CurrentDecision | null = null): CarriedIssue => ({
    issue_id: id, topic: ['setting', id], text: 'one says 30, another says 900', status: decision ? 'resolved' : 'open',
    stale: false, active: true, paths: ['entities/a.md'], current_decision: decision,
    sources: [{ doc_slug: 'prd', title: 'PRD', url: null, quote: '订单创建后 30 分钟未支付则自动关闭', source_line: 9 }],
    decision: decision ? { ...decision, status: 'resolved', historical: true } : undefined,
  });
  const snapshot: ReadingSnapshot = { knowledge_revision: 'r1', decision_seq: 2, effective_decision_digest: 'abc', verification_status: 'pending' };
  const basis: AnswerBasis = {
    snapshot, conflicts: [carried('open')], decisions: [carried('settled', ruled())], verification_status: 'pending',
    build_run_id: 'run-1', unanswered: true,
  };

  it('is the version, how the evidence stands, and of each issue its id, standing and the decision in force', () => {
    const kept = slimBasis(basis);
    expect(kept?.snapshot).toEqual(snapshot);
    expect(kept?.verification_status).toBe('pending');
    expect(kept?.unanswered).toBe(true);
    expect(kept?.conflicts).toEqual([{ issue_id: 'open', topic: ['setting', 'open'], text: 'one says 30, another says 900',
      status: 'open', stale: false, paths: ['entities/a.md'] }]);
    expect(kept?.decisions).toEqual([{ issue_id: 'settled', topic: ['setting', 'settled'], text: 'one says 30, another says 900',
      status: 'resolved', stale: false, paths: ['entities/a.md'], current_decision: ruled() }]);
  });

  it('never a passage of a source, nor the record of how an issue came to be decided, nor the run — the conclusion is kept', () => {
    const kept = JSON.stringify(slimBasis(basis));
    expect(kept).not.toContain('订单创建后 30 分钟未支付则自动关闭'); // the source's passage
    expect(kept).not.toContain('prd'); // the source's document
    expect(kept).not.toContain('historical'); // the record of handling
    expect(kept).not.toContain('run-1'); // the build
    expect(JSON.parse(kept).decisions[0].current_decision.conclusion).toBe('30 分钟');
  });

  it('is nothing when there was no basis, and leaves out what the event did not carry', () => {
    expect(slimBasis(undefined)).toBeUndefined();
    const bare = slimBasis({ conflicts: [] });
    expect(bare).toEqual({ conflicts: [], decisions: [] });
  });
});

describe('whether the model answered', () => {
  it('is the service’s word when the event carries it, and never the page’s reading of the wording', () => {
    expect(stanceOf('done', '知识库中未收录：没有相关文档', true)).toBe('unanswered');
    expect(stanceOf('done', '知识库中未收录：没有相关文档')).toBe('answered'); // an older service said nothing
    expect(stanceOf('done', '按需求，30 分钟。', false)).toBe('answered');
  });

  it('is that nothing was given when the answer failed, was stopped, or came out empty', () => {
    expect(stanceOf('error', '', false)).toBe('failed');
    expect(stanceOf('aborted', 'half an answer', false)).toBe('failed');
    expect(stanceOf('done', '  \n ', false)).toBe('failed');
  });
});
