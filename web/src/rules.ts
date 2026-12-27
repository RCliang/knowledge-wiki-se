/** The rules a page shows, decided outside the drawing of them: which issues are rules and in what
 * order, how each stands for a reader, and what a page may say when the service told it nothing. */
import type { AnswerBasis, CarriedIssue, CurrentDecision, Issue, ReadingSnapshot, ReviewReason, RuleStanding } from './api';
import type { MessageKey } from './i18n/core';

/** How an issue stands for a reader: the four states the summary is drawn by. */
export type RuleState = 'review' | 'unresolved' | 'resolved' | 'inactive';
/** The message, under `wiki.rule.status`, that names how an issue stands: an undecided one by whether
 * it was merely acknowledged. */
export type RuleStateKey = Exclude<RuleState, 'unresolved'> | 'open' | 'acknowledged';

export interface ShownRule {
  issue: Issue;
  state: RuleState;
}

/** What of an issue says how it stands: a page's issue or the standing a draft check names. */
export type StandingIssue = Pick<Issue, 'active' | 'stale' | 'ambiguous' | 'current_decision'>;

/** Whether an issue carries the reading a summary is drawn from. An older service, or a static
 * sample, sends issues without it — and nothing is then inferred from what is missing. */
export function isProjected(issue: Issue): boolean {
  return 'current_decision' in issue;
}

export function stateOf(issue: StandingIssue): RuleState {
  if (issue.active === false) return 'inactive';
  if (issue.stale || issue.ambiguous) return 'review';
  if (issue.current_decision) return 'resolved';
  return 'unresolved';
}

const FIRST: Record<RuleState, number> = { review: 0, unresolved: 1, resolved: 2, inactive: 3 };

/** The issues that are rules for a reader, once each by id: what waits for them first — review, then
 * what is undecided — then the settled, then what is no longer in this release; in the service's
 * order within each. */
export function sortRules(issues: Issue[] | undefined): ShownRule[] {
  const once = new Map<string, Issue>();
  for (const issue of issues ?? []) if (!once.has(issue.issue_id)) once.set(issue.issue_id, issue);
  return [...once.values()]
    .map((issue) => ({ issue, state: stateOf(issue) }))
    .sort((a, b) => FIRST[a.state] - FIRST[b.state]);
}

/** Whether the page must say that it was told nothing: its text has conflicts, and the service sent
 * no issues, or issues without the reading. A page without conflicts says nothing either way. */
export function rulesUnavailable(issues: Issue[] | undefined, hasConflicts: boolean): boolean {
  if (!hasConflicts) return false;
  return issues === undefined || (issues.length > 0 && !issues.every(isProjected));
}

/** What an issue is called on a page: the setting it is about, or the page a legacy issue stood on. */
export function titleOf(issue: { topic?: string[]; slug?: string }): string {
  return issue.topic?.[0] !== 'legacy' && issue.topic?.[1] ? issue.topic[1] : (issue.slug ?? '');
}

/** The reasons that keep a decision from being applied, as the page says them. A page asks about no
 * scope in particular, so the scope reasons — which are about a question's scope — are not shown
 * there; the scope a ruling named is shown beside its conclusion instead. */
export function reasonsOf(issue: Pick<Issue, 'review_reasons'>, askedScope: boolean): ReviewReason[] {
  return (issue.review_reasons ?? []).filter((reason) => askedScope || !reason.startsWith('scope_'));
}

/** The message that names how an issue stands. */
export function stateKey(issue: StandingIssue & Pick<Issue, 'status'>): RuleStateKey {
  const state = stateOf(issue);
  return state === 'unresolved' && issue.status === 'acknowledged' ? 'acknowledged' : (state === 'unresolved' ? 'open' : state);
}

/** What a reading was made from, as one string to compare with another reading. */
export function standingOf(reading: ReadingSnapshot | { revision: string; decision_seq?: number }): string {
  const revision = 'knowledge_revision' in reading ? reading.knowledge_revision : reading.revision;
  return `${revision}|${'decision_seq' in reading ? reading.decision_seq ?? '' : ''}`;
}

/** Whether what is published and decided now differs from what a reading was made from. An older
 * service tells no decision number: then the revision alone is compared. */
export function movedSince(snapshot: ReadingSnapshot | undefined, now: { revision: string; decision_seq?: number } | null): boolean {
  if (!snapshot || !now) return false;
  return now.revision !== snapshot.knowledge_revision
    || (now.decision_seq !== undefined && now.decision_seq !== snapshot.decision_seq);
}

/** A decision and its scope as one line, the scope first. A ruling that named no scope says so, in
 * the words of the page. */
export function decisionLine(decision: CurrentDecision, scopeUnstated: string): string {
  return `${decision.scope.trim() || scopeUnstated} · ${decision.conclusion}`;
}

/** The latest ruling of an issue once it no longer holds, to be shown as history and nothing else. */
export interface EarlierRuling extends CurrentDecision {
  historical: true;
}

/** That ruling from either shape a comparison reads: the standing a draft check sends, where it is
 * `decision`, or an issue of the conflicts list, where it is the last resolved entry of `history`.
 * Nothing while a decision is in force, and nothing before any was made. */
export function earlierRuling(issue: Issue | RuleStanding): EarlierRuling | undefined {
  if (issue.current_decision) return undefined;
  if ('decision' in issue) return issue.decision?.historical ? { ...issue.decision, historical: true } : undefined;
  const last = [...(('history' in issue ? issue.history : undefined) ?? [])].reverse().find((entry) => entry.status === 'resolved');
  return last ? { seq: last.seq, conclusion: last.conclusion, reason: last.reason, scope: last.scope, actor: last.actor, at: last.at, historical: true } : undefined;
}

/** What a turn keeps of its basis in the browser: the version it was said from and, for each related
 * issue, its id, how it stands and the decision in force — a summary and a pointer, never a passage
 * of a source nor the record of how an issue came to be decided. */
export interface StoredBasis {
  snapshot?: ReadingSnapshot;
  conflicts?: Pick<CarriedIssue, 'issue_id' | 'topic' | 'text' | 'status' | 'stale' | 'paths'>[];
  decisions?: (Pick<CarriedIssue, 'issue_id' | 'topic' | 'text' | 'status' | 'paths'> & { current_decision: CarriedIssue['current_decision'] })[];
  verification_status?: AnswerBasis['verification_status'];
  unanswered?: boolean;
}

export function slimBasis(basis: AnswerBasis | undefined): StoredBasis | undefined {
  if (!basis) return undefined;
  const pick = (issue: CarriedIssue) => ({
    issue_id: issue.issue_id, topic: issue.topic, text: issue.text, status: issue.status, stale: issue.stale, paths: issue.paths ?? [],
  });
  return {
    ...(basis.snapshot ? { snapshot: basis.snapshot } : {}),
    conflicts: (basis.conflicts ?? []).map(pick),
    decisions: (basis.decisions ?? []).map((issue) => ({ ...pick(issue), current_decision: issue.current_decision ?? null })),
    ...(basis.verification_status ? { verification_status: basis.verification_status } : {}),
    ...(basis.unanswered !== undefined ? { unanswered: basis.unanswered } : {}),
  };
}

/** Whether the model answered: it did, it said the wiki does not hold it, or it gave nothing. Which
 * of the first two is the service's word — `unanswered`, on the final event — never the page's
 * reading of the answer's wording; an event that does not carry it is read as answered. */
export type ModelStance = 'answered' | 'unanswered' | 'failed';
export function stanceOf(status: string, answer: string, unanswered?: boolean): ModelStance {
  if (status !== 'done' || !answer.trim()) return 'failed';
  return unanswered === true ? 'unanswered' : 'answered';
}

/** The message of a review reason, under `wiki.rule.reasons`. */
export function reasonKey(reason: ReviewReason): MessageKey {
  return `wiki.rule.reasons.${reason}` as MessageKey;
}
