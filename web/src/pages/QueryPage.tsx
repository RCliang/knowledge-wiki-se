import { useEffect, useMemo, useRef, useState } from 'react';
import yaml from 'js-yaml';
import { Layout, LayoutHeader, LayoutContent, LayoutFooter } from '@astryxdesign/core/Layout';
import { VStack, HStack, StackItem } from '@astryxdesign/core/Stack';
import { Heading } from '@astryxdesign/core/Heading';
import { Text } from '@astryxdesign/core/Text';
import { Card } from '@astryxdesign/core/Card';
import { Button } from '@astryxdesign/core/Button';
import { TextArea } from '@astryxdesign/core/TextArea';
import { Badge } from '@astryxdesign/core/Badge';
import { Banner } from '@astryxdesign/core/Banner';
import { Collapsible } from '@astryxdesign/core/Collapsible';
import { EmptyState } from '@astryxdesign/core/EmptyState';
import { Spinner } from '@astryxdesign/core/Spinner';
import { StatusDot } from '@astryxdesign/core/StatusDot';
import { Divider } from '@astryxdesign/core/Divider';
import { Icon } from '@astryxdesign/core/Icon';
import { useToast } from '@astryxdesign/core/Toast';
import {
  PaperAirplaneIcon,
  StopIcon,
  SparklesIcon,
  DocumentTextIcon,
  ArrowTopRightOnSquareIcon,
  TrashIcon,
  ClipboardDocumentIcon,
  ArrowPathIcon,
} from '@heroicons/react/24/outline';
import { api, type AnswerBasis, type CarriedIssue, type EvidenceStatus, type IntegrationsSummaryEntry, type ReadingSnapshot, type SourceRef, type StreamEvent } from '../api';
import { channelName, shownState } from '../integrations';
import { WikiMarkdown } from '../components/WikiMarkdown';
import { citationQuote } from '../locate';
import { useI18n } from '../i18n';
import { currentLocale, translate, type Locale } from '../i18n/core';
import { decisionLine, movedSince, slimBasis, stanceOf, titleOf } from '../rules';

const KEPT_TURNS = 20; // turns kept on the page and in the browser
const HISTORY_TURNS = 5; // earlier turns a follow-up question is sent with
const IN_PROGRESS = ['queued', 'streaming'];

function isSearch(value: unknown): value is {count: number; best?: string} {
  return typeof value === 'object' && value !== null && typeof (value as {count?: unknown}).count === 'number';
}

type Status = 'queued' | 'streaming' | 'done' | 'error' | 'aborted';

interface TraceStep {
  type: 'step_start' | 'tool_call' | 'tool_result' | 'narration';
  step?: number;
  tool?: string;
  args?: unknown;
  ok?: boolean;
  preview?: string;
  /** What the search before the agent found, as facts; the page says it in the reader's language. */
  search?: {count: number; best?: string};
}

interface QATurn {
  id: string;
  question: string;
  status: Status;
  /** While answering: the text received so far. Once done: the answer. */
  answer: string;
  sources: SourceRef[];
  outlinks: string[];
  /** The wiki pages the answer names, by path: where its related issues are looked for. */
  pages: string[];
  usage?: {
    prompt_tokens?: number;
    completion_tokens?: number;
    tool_calls?: number;
    seconds?: number;
  };
  /** True when the tool-call step limit cut the agent off before it finished on its own. */
  truncated?: boolean;
  error?: string;
  /** While queued: how many questions are waiting ahead of this one. */
  ahead?: number;
  /** What the answer was said from, as its final event carried it: the version, and the issues on
   * the pages the answer names, as they stood when it was generated. Kept in the browser as a
   * summary alone. */
  basis?: AnswerBasis;
  /** The agent's steps. Bulky, and over once the answer is in: never kept in the browser. */
  traces: TraceStep[];
}

/** What the final event of an answer says it was said from; only what the event carries. */
function basisOf(event: StreamEvent): AnswerBasis {
  const text = (value: unknown) => (typeof value === 'string' ? value : undefined);
  const list = (value: unknown) => (Array.isArray(value) ? (value as CarriedIssue[]) : undefined);
  return {
    snapshot: (event.snapshot as ReadingSnapshot | undefined) ?? undefined,
    conflicts: list(event.conflicts),
    decisions: list(event.decisions),
    knowledge_revision: text(event.knowledge_revision),
    build_run_id: text(event.build_run_id),
    decision_version: text(event.decision_version),
    verification_status: (event.verification_status as EvidenceStatus | undefined) ?? undefined,
    unanswered: typeof event.unanswered === 'boolean' ? event.unanswered : undefined,
  };
}

function storageKey(text: string): string {
  // One conversation per knowledge base: the demo and a real workspace on the same address do not mix.
  const config = (yaml.load(text) ?? {}) as Record<string, unknown>;
  return `kwiki.qa.${String(config.workspace ?? 'default')}`;
}

function loadTurns(key: string, locale: Locale = currentLocale()): QATurn[] {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(key) ?? '[]');
    if (!Array.isArray(stored)) return [];
    return stored
      .filter((turn) => turn && typeof turn.id === 'string' && typeof turn.question === 'string')
      .map((turn) => ({
        ...turn,
        traces: [],
        // Whatever was being answered when the page was closed or reloaded never finished.
        status: IN_PROGRESS.includes(turn.status) ? 'error' : turn.status,
        error: IN_PROGRESS.includes(turn.status) ? translate(locale, 'query.staleTurnError') : turn.error,
      }));
  } catch {
    return []; // nothing stored, or storage the browser will not give out
  }
}

function saveTurns(key: string, turns: QATurn[]): void {
  try {
    // The steps are not kept; of the basis, only the summary and the pointers — never a passage of
    // a source, a token, or the record of how an issue came to be decided.
    localStorage.setItem(key, JSON.stringify(turns.map(({ traces, basis, ...turn }) => (
      { ...turn, ...(basis ? { basis: slimBasis(basis) } : {}) }))));
  } catch {
    // Storage is full or unavailable: the conversation then lasts this visit.
  }
}

function scrollerOf(element: HTMLElement): HTMLElement | null {
  for (let node = element.parentElement; node; node = node.parentElement) {
    const { overflowY } = getComputedStyle(node);
    if (overflowY === 'auto' || overflowY === 'scroll') return node;
  }
  return null;
}

/** The basis of one answer, as its event carried it: whether the model answered, the version it was
 * said from and how the evidence stood over the whole library, and — apart from that — how each
 * issue it named stands. Shown separately, because they say different things. An answer from before
 * the basis was kept says so; it is never read as free of conflict. */
function AnswerBasis({ basis, pages, sources, stance, onJumpToPath }: {
  basis: AnswerBasis | undefined;
  /** The wiki pages the answer names, as paths. */
  pages: string[];
  sources: SourceRef[];
  stance: ReturnType<typeof stanceOf>;
  onJumpToPath?: (path: string) => void;
}) {
  const { t } = useI18n();
  const snapshot = basis?.snapshot;
  const issues = (title: string, named: CarriedIssue[] | undefined, settled: boolean) => (
    <VStack gap={1}>
      <Text type="label" size="sm" color="secondary">
        {`${title}${t('common.misc.pairSeparator')}${named?.length ?? 0}`}
      </Text>
      {!named?.length ? (
        <Text size="sm" color="secondary">{t('common.misc.none')}</Text>
      ) : (
        named.map((issue) => (
          <VStack key={issue.issue_id} gap={0.5}>
            <HStack gap={2} wrap="wrap" vAlign="center">
              <Text size="sm" weight="semibold">{titleOf(issue) || issue.issue_id.slice(0, 8)}</Text>
              <Text type="label" size="sm">
                {t(issue.stale ? 'wiki.rule.status.review' : issue.status === 'resolved' ? 'wiki.rule.status.resolved'
                  : issue.status === 'acknowledged' ? 'wiki.rule.status.acknowledged' : 'wiki.rule.status.open')}
              </Text>
            </HStack>
            {settled && issue.current_decision && (
              <Text size="sm">{decisionLine(issue.current_decision, t('wiki.rule.scopeUnspecified'))}</Text>
            )}
            {issue.paths?.[0] && onJumpToPath && (
              <HStack>
                <Button size="sm" variant="ghost" label={issue.paths[0]} onClick={() => onJumpToPath(issue.paths[0])} />
              </HStack>
            )}
          </VStack>
        ))
      )}
    </VStack>
  );
  return (
    <VStack gap={3}>
      <Text size="sm">
        {t(stance === 'answered' ? 'query.basis.modelAnswered' : stance === 'unanswered' ? 'query.basis.modelUnanswered' : 'query.basis.modelFailed')}
      </Text>
      {snapshot ? (
        <VStack gap={1}>
          <Text type="label" size="sm" color="secondary">{t('query.basis.version')}</Text>
          <Text size="sm">{t('query.basis.revision', { revision: snapshot.knowledge_revision.slice(0, 16) })}</Text>
          <Text size="sm">{t('query.basis.decisionSeq', { n: snapshot.decision_seq })}</Text>
          <Text size="sm">{t(`query.basis.verification.${snapshot.verification_status}`)}</Text>
        </VStack>
      ) : (
        <Text size="sm" color="secondary">{t('query.basis.notRecorded')}</Text>
      )}
      <Text size="sm" color="secondary">{t('query.basis.coverage')}</Text>
      {pages.length === 0 && <Text size="sm">{t('query.basis.noPages')}</Text>}
      <Text type="label" size="sm" color="secondary">
        {`${t('query.basis.citations')}${t('common.misc.pairSeparator')}${sources.length}`}
      </Text>
      {issues(t('query.basis.conflicts'), basis?.conflicts, false)}
      {issues(t('query.basis.decisions'), basis?.decisions, true)}
    </VStack>
  );
}

export function QueryPage({
  isHidden = false,
  onJumpToSlug,
  onJumpToPath,
  onOpenSource,
  wikiVersion = 0,
}: {
  /** The page stays mounted while another one is shown, so an answer in progress is not cut off. */
  isHidden?: boolean;
  onJumpToSlug: (slug: string) => void;
  /** Opens a wiki page by its path: where an issue the answer names stands. */
  onJumpToPath?: (path: string) => void;
  onOpenSource: (source: SourceRef) => void;
  /** Changes whenever this app saw the wiki published or rolled back — or a decision saved. The
   * answer on show is then compared with what stands now, and told of a change, never rewritten. */
  wikiVersion?: number;
}) {
  const showToast = useToast();
  const { t, locale, describeError } = useI18n();
  // What a turn's status reads as, in the language on show.
  const statusLabel = (status: Status): string =>
    ({
      queued: t('common.status.queued'),
      streaming: t('query.status.streaming'),
      done: t('common.status.completed'),
      error: t('query.status.error'),
      aborted: t('query.status.aborted'),
    })[status];
  const [entrances, setEntrances] = useState<IntegrationsSummaryEntry[]>([]);
  useEffect(() => {
    api.getIntegrationsSummary().then(setEntrances).catch(() => {
      // the entrances are a courtesy: nothing turns on them
    });
  }, []);
  const [turns, setTurns] = useState<QATurn[]>([]);
  const [ready, setReady] = useState(false);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  // The questions offered before anything has been asked, in the language on show.
  const defaultPrompts = useMemo(
    () => [t('query.starter.topics'), t('query.starter.disagreements'), t('query.starter.openQuestions')],
    [t, locale],
  );
  const [starterPrompts, setStarterPrompts] = useState<string[]>(defaultPrompts);
  useEffect(() => {
    if (!isHidden) void api.profileStatus(locale).then((status) => {
      // The profile keeps what it was asked for in the language on show, when it has it.
      const examples =
        status.active?.display?.examples ??
        status.active?.examples ??
        status.configured?.display?.examples ??
        status.configured?.examples;
      setStarterPrompts(examples?.length ? examples : defaultPrompts);
    }).catch(() => {});
  }, [isHidden, locale, defaultPrompts]);
  const key = useRef('kwiki.qa.default');
  // True when the Feishu bot is answering: the same questions can be asked there.
  const [fromFeishu, setFromFeishu] = useState(false);
  const latest = useRef<QATurn[]>([]);
  const abortRef = useRef<AbortController | null>(null);
  const inFlight = useRef(false);
  const follow = useRef(true); // bring the next answer into view, wherever the reader has scrolled
  const tailRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    latest.current = turns;
  }, [turns]);

  useEffect(() => {
    let cancelled = false;
    api
      .getConfig()
      .then((file) => {
        if (!cancelled) key.current = storageKey(file.text);
      })
      .catch(() => undefined) // without the configuration, the conversation is kept under one name
      .finally(() => {
        if (cancelled) return;
        setTurns(loadTurns(key.current));
        setReady(true);
      });
    // Worth saying when the team can ask from Feishu as well as here.
    api.getBot().then((bot) => setFromFeishu(bot.state === 'connected')).catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (ready) saveTurns(key.current, turns);
  }, [turns, ready]);

  const last = turns[turns.length - 1];
  const answering = !!last && IN_PROGRESS.includes(last.status);

  // Whether what is published and decided now differs from what the latest answer was said from:
  // asked when this app saw a change, and when the reader comes back to the page. The answer stays
  // as it was, with the basis it was generated from; the reader is told they can ask again.
  const [moved, setMoved] = useState(false);
  const latestDone = useMemo(() => [...turns].reverse().find((turn) => turn.status === 'done'), [turns]);
  useEffect(() => {
    if (isHidden) return;
    let active = true;
    const check = async () => {
      try {
        const now = await api.getWikiRevision();
        if (active) setMoved(movedSince(latestDone?.basis?.snapshot, now));
      } catch {
        // not told this time: nothing is said about a change
      }
    };
    void check();
    const onVisible = () => {
      if (document.visibilityState === 'visible') void check();
    };
    window.addEventListener('focus', check);
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      active = false;
      window.removeEventListener('focus', check);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, [isHidden, wikiVersion, latestDone]);

  // Keep a growing answer in view while the reader is at its end, and jump to a question just asked.
  // A reader who scrolled up to read something earlier is left there.
  useEffect(() => {
    const tail = tailRef.current;
    if (isHidden || !tail) return;
    if (!answering) {
      follow.current = true;
      return;
    }
    const box = scrollerOf(tail);
    const atEnd = !box || box.scrollHeight - box.scrollTop - box.clientHeight < 160;
    const move = follow.current || atEnd;
    follow.current = false;
    if (move) tail.scrollIntoView({ block: 'end' });
  }, [turns, answering, isHidden]);

  const ask = async (text: string, replacing?: string) => {
    const question = text.trim();
    if (!question || inFlight.current) return;
    inFlight.current = true;
    follow.current = true;
    setInput('');
    const id = replacing ?? `${Date.now()}`;
    const turn: QATurn = { id, question, status: 'streaming', answer: '', sources: [], outlinks: [], pages: [], traces: [] };
    setTurns((prev) =>
      replacing ? prev.map((t) => (t.id === replacing ? turn : t)) : [...prev.slice(1 - KEPT_TURNS), turn],
    );
    // A follow-up is read in the light of the turns before it: the finished ones, and a stopped one
    // with what it had said. A failed one said nothing.
    const history = latest.current
      .filter((t) => t.id !== id && (t.status === 'done' || (t.status === 'aborted' && t.answer)))
      .slice(-HISTORY_TURNS)
      .map(({ question: q, answer }) => ({ question: q, answer }));
    const patch = (change: (t: QATurn) => QATurn) =>
      setTurns((prev) => prev.map((t) => (t.id === id ? change(t) : t)));
    const controller = new AbortController();
    abortRef.current = controller;
    setBusy(true);
    try {
      await api.streamQuery(
        question,
        history,
        (event: StreamEvent) => {
          if (event.type === 'answer_delta') {
            patch((t) => ({ ...t, status: 'streaming', answer: t.answer + String(event.text ?? '') }));
          } else if (event.type === 'answer_reset') {
            // What was shown of this step was the agent's narration before a tool call, not the answer.
            patch((t) =>
              t.answer
                ? { ...t, answer: '', traces: [...t.traces, { type: 'narration', preview: t.answer }] }
                : t,
            );
          } else if (['step_start', 'tool_call', 'tool_result'].includes(event.type)) {
            patch((t) => ({
              ...t,
              status: t.status === 'queued' ? 'streaming' : t.status,
              traces: [
                ...t.traces.slice(-200),
                {
                  type: event.type as TraceStep['type'],
                  step: typeof event.step === 'number' ? event.step : undefined,
                  tool: typeof event.tool === 'string' ? event.tool : undefined,
                  args: event.args,
                  ok: typeof event.ok === 'boolean' ? event.ok : undefined,
                  preview: typeof event.preview === 'string' ? event.preview : undefined,
                  search: isSearch(event.search) ? event.search : undefined,
                },
              ],
            }));
          } else if (event.type === 'answer') {
            if (event.status === 'failed') {
              // What streamed before the failure stays: it is what the reader was shown.
              patch((turn) => ({ ...turn, status: 'error', error: String(event.error || t('query.status.error')), ahead: undefined }));
            } else {
              patch((t) => ({
                ...t,
                status: 'done',
                answer: String(event.text ?? ''),
                sources: Array.isArray(event.sources) ? (event.sources as SourceRef[]) : [],
                outlinks: Array.isArray(event.outlinks) ? (event.outlinks as string[]) : [],
                pages: Array.isArray(event.pages) ? (event.pages as string[]) : [],
                usage: (event.usage as QATurn['usage']) || undefined,
                truncated: event.stop_reason === 'budget',
                ahead: undefined,
                basis: basisOf(event),
              }));
            }
          } else if (event.type === 'queued') {
            patch((t) => ({
              ...t,
              status: 'queued',
              ahead: typeof event.ahead === 'number' ? event.ahead : undefined,
            }));
          } else if (event.type === 'error') {
            patch((turn) => ({ ...turn, status: 'error', error: String(event.error || t('query.errorQuery')) }));
          }
        },
        controller.signal,
      );
      // A stream that ends without an answer did not finish: the connection went before the answer did.
      patch((turn) =>
        IN_PROGRESS.includes(turn.status)
          ? {
              ...turn,
              status: 'error',
              error: turn.answer ? t('query.errorPartial') : t('query.errorNoAnswer'),
            }
          : turn,
      );
    } catch (err) {
      if ((err as Error).name === 'AbortError') {
        patch((turn) => ({ ...turn, status: 'aborted', ahead: undefined }));
      } else {
        patch((turn) => ({ ...turn, status: 'error', error: describeError(err) }));
      }
    } finally {
      inFlight.current = false;
      setBusy(false);
      abortRef.current = null;
    }
  };

  const openSource = (turn: QATurn, source: SourceRef) =>
    onOpenSource({ ...source, quote: citationQuote(turn.answer, source.doc_slug) });

  return (
    <Layout
      hidden={isHidden}
      height="fill"
      contentWidth={900}
      defaultHasDividers
      header={
        <LayoutHeader padding={3} hasDivider>
          <HStack hAlign="between" vAlign="center" wrap="wrap" gap={2}>
            <HStack gap={2} vAlign="center" wrap="wrap">
              <Heading level={2}>{t('query.title')}</Heading>
              <Badge label={t('query.sandboxBadge')} variant="yellow" />
              {entrances.length > 0 && (
                <Badge
                  label={t('query.otherEntrances', {
                    entrances: entrances
                      .map((entry) => `${channelName(entry.name, locale)} ${shownState(entry.state, locale)}`)
                      .join(t('common.misc.pairSeparator')),
                  })}
                  variant="neutral"
                />
              )}
            </HStack>
            {turns.length > 0 && (
              <Button
                label={t('query.clearConversation')}
                variant="ghost"
                size="sm"
                icon={<Icon icon={TrashIcon} size="sm" />}
                isDisabled={busy}
                onClick={() => {
                  setTurns([]);
                  try {
                    localStorage.removeItem(key.current);
                  } catch {
                    // nothing to remove
                  }
                }}
              />
            )}
          </HStack>
        </LayoutHeader>
      }
      content={
        <LayoutContent padding={5}>
          <VStack gap={5}>
            {ready && turns.length === 0 && (
              <VStack gap={4} paddingBlockStart={6}>
                <EmptyState
                  icon={<Icon icon={SparklesIcon} size="lg" />}
                  title={t('query.emptyTitle')}
                  description={t('query.emptyBody') + (fromFeishu ? t('query.emptyBodyFeishu') : '')}
                />
                <HStack gap={2} wrap="wrap" hAlign="center">
                  {starterPrompts.map((sp) => (
                    <Button key={sp} label={sp} variant="secondary" size="sm" onClick={() => ask(sp)} />
                  ))}
                </HStack>
              </VStack>
            )}

            {turns.map((turn, index) => (
              <VStack
                key={turn.id}
                gap={3}
                ref={index === turns.length - 1 ? tailRef : undefined}
              >
                <HStack hAlign="end">
                  <Card variant="yellow" padding={3} maxWidth="80%">
                    <Text weight="medium">{turn.question}</Text>
                  </Card>
                </HStack>

                <Card variant="default" padding={4}>
                  <VStack gap={3}>
                    <HStack hAlign="between" vAlign="center">
                      <HStack gap={2} vAlign="center">
                        <StatusDot
                          variant={
                            turn.status === 'streaming' || turn.status === 'queued'
                              ? 'accent'
                              : turn.status === 'error'
                                ? 'error'
                                : turn.status === 'aborted'
                                  ? 'warning'
                                  : 'success'
                          }
                          label={statusLabel(turn.status)}
                        />
                        <Text weight="semibold" size="sm">
                          {turn.status === 'queued'
                            ? turn.ahead
                              ? t('query.queuedAhead', { n: turn.ahead })
                              : t('query.queuedWaiting')
                            : turn.status === 'streaming'
                              ? t('query.searching')
                              : statusLabel(turn.status)}
                        </Text>
                      </HStack>
                      <HStack gap={1.5} wrap="wrap" vAlign="center">
                        {turn.usage &&
                          (turn.usage.prompt_tokens ?? 0) + (turn.usage.completion_tokens ?? 0) > 0 && (
                            <Badge
                              label={`${(turn.usage.prompt_tokens ?? 0) + (turn.usage.completion_tokens ?? 0)} tokens`}
                              variant="blue"
                            />
                          )}
                        {turn.usage?.seconds !== undefined && (
                          <Badge label={`${turn.usage.seconds.toFixed(1)}s`} variant="neutral" />
                        )}
                        {turn.answer && turn.status !== 'streaming' && (
                          <Button
                            label={t('common.action.copy')}
                            variant="ghost"
                            size="sm"
                            icon={<Icon icon={ClipboardDocumentIcon} size="sm" />}
                            onClick={() => {
                              navigator.clipboard?.writeText(turn.answer);
                              showToast({ body: t('query.copiedMarkdown') });
                            }}
                          />
                        )}
                        {turn.status === 'error' && (
                          <Button
                            label={t('common.action.retry')}
                            variant="secondary"
                            size="sm"
                            icon={<Icon icon={ArrowPathIcon} size="sm" />}
                            isDisabled={busy}
                            onClick={() => ask(turn.question, turn.id)}
                          />
                        )}
                      </HStack>
                    </HStack>

                    {turn.traces.length > 0 && (
                      <Collapsible
                        defaultIsOpen={IN_PROGRESS.includes(turn.status)}
                        trigger={
                          <HStack gap={1.5} vAlign="center">
                            <Text size="sm" color="secondary" weight="medium">
                              {t('query.trace.title')}
                            </Text>
                            <Badge label={turn.traces.length} variant="neutral" />
                          </HStack>
                        }>
                        <Card variant="muted" padding={2}>
                          <VStack gap={1}>
                            {turn.traces.map((tr, idx) => (
                              <HStack key={idx} gap={2} vAlign="center" wrap="wrap">
                                <Badge
                                  label={tr.type === 'narration' ? t('query.trace.narration') : tr.type}
                                  variant={tr.type === 'tool_call' ? 'blue' : 'neutral'}
                                />
                                {tr.tool && (
                                  <Text type="code" size="sm">
                                    {tr.tool}
                                  </Text>
                                )}
                                {tr.args !== undefined && (
                                  <Text size="sm" color="secondary" maxLines={1}>
                                    {JSON.stringify(tr.args)}
                                  </Text>
                                )}
                                {tr.search ? (
                                  <Text size="sm" color="secondary" maxLines={1}>
                                    {tr.search.best
                                      ? t('query.trace.search', {n: tr.search.count, best: tr.search.best})
                                      : t('query.trace.searchNone')}
                                  </Text>
                                ) : (
                                  tr.preview && (
                                    <Text size="sm" color="secondary" maxLines={tr.type === 'narration' ? 3 : 1}>
                                      {tr.preview}
                                    </Text>
                                  )
                                )}
                              </HStack>
                            ))}
                          </VStack>
                        </Card>
                      </Collapsible>
                    )}

                    {IN_PROGRESS.includes(turn.status) && !turn.answer && (
                      <HStack gap={2} padding={2} vAlign="center">
                        <Spinner
                          size="sm"
                          label={turn.status === 'queued' ? t('query.waitingSlot') : t('query.agentReading')}
                        />
                      </HStack>
                    )}

                    {turn.status === 'error' && (
                      <Banner
                        status="error"
                        title={turn.answer ? t('query.errorInterrupted') : t('query.errorFailed')}
                        description={turn.error}
                      />
                    )}
                    {turn.status === 'aborted' && (
                      <Banner
                        status="info"
                        title={turn.answer ? t('query.abortedPartial') : t('query.aborted')}
                      />
                    )}
                    {turn.truncated && (
                      <Banner
                        status="warning"
                        title={t('query.truncatedTitle')}
                        description={t('query.truncatedBody')}
                      />
                    )}
                    {moved && latestDone?.id === turn.id && (
                      <Banner status="info" title={t('query.basis.changed')} />
                    )}

                    {turn.answer && (
                      <WikiMarkdown
                        markdown={turn.answer}
                        sources={turn.sources}
                        onSelectSlug={onJumpToSlug}
                        onSelectSource={(source) => onOpenSource(source)}
                      />
                    )}

                    {/* What the answer was said from, as it stood when it was generated: the version,
                        whether the model answered, and the issues on the pages the answer names. */}
                    {turn.status === 'done' && (
                      <>
                        <Divider />
                        <Collapsible
                          defaultIsOpen={false}
                          trigger={
                            <Text size="sm" color="secondary" weight="medium">
                              {t('query.basis.title')}
                            </Text>
                          }
                        >
                          <Card variant="muted" padding={3}>
                            <AnswerBasis basis={turn.basis} pages={turn.pages ?? []} sources={turn.sources}
                              stance={stanceOf(turn.status, turn.answer, turn.basis?.unanswered)} onJumpToPath={onJumpToPath} />
                          </Card>
                        </Collapsible>
                      </>
                    )}

                    {turn.status === 'done' && turn.sources.length > 0 && (
                      <>
                        <Divider />
                        <VStack gap={2}>
                          <Text type="label" size="sm" color="secondary">
                            {t('query.sourcesLabel')}
                          </Text>
                          <HStack gap={1.5} wrap="wrap">
                            {turn.sources.map((src) => (
                              <HStack key={src.doc_slug} gap={0.5} vAlign="center">
                                <Button
                                  label={src.title || src.doc_slug}
                                  variant="secondary"
                                  size="sm"
                                  icon={<Icon icon={DocumentTextIcon} size="sm" />}
                                  onClick={() => openSource(turn, src)}
                                />
                                {src.url && (
                                  <Button
                                    label={t('common.provider.openInFeishu')}
                                    isIconOnly
                                    variant="ghost"
                                    size="sm"
                                    href={src.url}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    icon={<Icon icon={ArrowTopRightOnSquareIcon} size="sm" />}
                                  />
                                )}
                              </HStack>
                            ))}
                          </HStack>
                        </VStack>
                      </>
                    )}
                  </VStack>
                </Card>
              </VStack>
            ))}
          </VStack>
        </LayoutContent>
      }
      footer={
        <LayoutFooter hasDivider padding={3}>
          <HStack gap={2} vAlign="end">
            <StackItem size="fill">
              <TextArea
                label={t('query.inputLabel')}
                isLabelHidden
                placeholder={t('query.inputPlaceholder')}
                value={input}
                onChange={setInput}
                rows={2}
                isDisabled={busy}
              />
            </StackItem>
            {busy ? (
              <Button
                label={t('common.action.stop')}
                variant="destructive"
                icon={<Icon icon={StopIcon} size="sm" />}
                onClick={() => abortRef.current?.abort()}
              />
            ) : (
              <Button
                label={t('query.ask')}
                variant="primary"
                icon={<Icon icon={PaperAirplaneIcon} size="sm" />}
                isDisabled={!input.trim()}
                onClick={() => ask(input)}
              />
            )}
          </HStack>
        </LayoutFooter>
      }
    />
  );
}
