import { useEffect, useRef, useState } from 'react';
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
import { api, type IntegrationsSummaryEntry, type SourceRef, type StreamEvent } from '../api';
import { shownState } from '../integrations';
import { WikiMarkdown } from '../components/WikiMarkdown';
import { citationQuote } from '../locate';

const KEPT_TURNS = 20; // turns kept on the page and in the browser
const HISTORY_TURNS = 5; // earlier turns a follow-up question is sent with
const IN_PROGRESS = ['queued', 'streaming'];

type Status = 'queued' | 'streaming' | 'done' | 'error' | 'aborted';

interface TraceStep {
  type: 'step_start' | 'tool_call' | 'tool_result' | 'narration';
  step?: number;
  tool?: string;
  args?: unknown;
  ok?: boolean;
  preview?: string;
}

interface QATurn {
  id: string;
  question: string;
  status: Status;
  /** While answering: the text received so far. Once done: the answer. */
  answer: string;
  sources: SourceRef[];
  outlinks: string[];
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
  /** The agent's steps. Bulky, and over once the answer is in: never kept in the browser. */
  traces: TraceStep[];
}

function storageKey(text: string): string {
  // One conversation per knowledge base: the demo and a real workspace on the same address do not mix.
  const config = (yaml.load(text) ?? {}) as Record<string, unknown>;
  return `kwiki.qa.${String(config.workspace ?? 'default')}`;
}

function loadTurns(key: string): QATurn[] {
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
        error: IN_PROGRESS.includes(turn.status) ? '页面在回答完成前已关闭，这一轮没有结果。' : turn.error,
      }));
  } catch {
    return []; // nothing stored, or storage the browser will not give out
  }
}

function saveTurns(key: string, turns: QATurn[]): void {
  try {
    localStorage.setItem(key, JSON.stringify(turns.map(({ traces, ...turn }) => turn)));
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

const STATUS_LABELS: Record<Status, string> = {
  queued: '排队中',
  streaming: '正在检索知识库',
  done: '已完成',
  error: '回答失败',
  aborted: '已停止',
};

const STARTER_PROMPTS = [
  '这份知识库覆盖哪些主要主题？',
  '哪些资料存在不同说法？',
  '目前有哪些问题仍缺少依据？',
];

export function QueryPage({
  isHidden = false,
  onJumpToSlug,
  onOpenSource,
}: {
  /** The page stays mounted while another one is shown, so an answer in progress is not cut off. */
  isHidden?: boolean;
  onJumpToSlug: (slug: string) => void;
  onOpenSource: (source: SourceRef) => void;
}) {
  const showToast = useToast();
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
  const [starterPrompts, setStarterPrompts] = useState(STARTER_PROMPTS);
  useEffect(() => {
    if (!isHidden) void api.profileStatus().then((status) => {
      const examples = status.active?.examples ?? status.configured?.examples;
      setStarterPrompts(examples?.length ? examples : STARTER_PROMPTS);
    }).catch(() => {});
  }, [isHidden]);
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
    const turn: QATurn = { id, question, status: 'streaming', answer: '', sources: [], outlinks: [], traces: [] };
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
                },
              ],
            }));
          } else if (event.type === 'answer') {
            if (event.status === 'failed') {
              // What streamed before the failure stays: it is what the reader was shown.
              patch((t) => ({ ...t, status: 'error', error: String(event.error || '回答失败'), ahead: undefined }));
            } else {
              patch((t) => ({
                ...t,
                status: 'done',
                answer: String(event.text ?? ''),
                sources: Array.isArray(event.sources) ? (event.sources as SourceRef[]) : [],
                outlinks: Array.isArray(event.outlinks) ? (event.outlinks as string[]) : [],
                usage: (event.usage as QATurn['usage']) || undefined,
                truncated: event.stop_reason === 'budget',
                ahead: undefined,
              }));
            }
          } else if (event.type === 'queued') {
            patch((t) => ({
              ...t,
              status: 'queued',
              ahead: typeof event.ahead === 'number' ? event.ahead : undefined,
            }));
          } else if (event.type === 'error') {
            patch((t) => ({ ...t, status: 'error', error: String(event.error || '查询失败') }));
          }
        },
        controller.signal,
      );
      // A stream that ends without an answer did not finish: the connection went before the answer did.
      patch((t) =>
        IN_PROGRESS.includes(t.status)
          ? {
              ...t,
              status: 'error',
              error: t.answer ? '连接在回答完成前中断，以上是已收到的部分。' : '连接中断，没有收到回答。',
            }
          : t,
      );
    } catch (err) {
      if ((err as Error).name === 'AbortError') {
        patch((t) => ({ ...t, status: 'aborted', ahead: undefined }));
      } else {
        patch((t) => ({ ...t, status: 'error', error: err instanceof Error ? err.message : String(err) }));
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
          <HStack hAlign="between" vAlign="center">
            <HStack gap={2} vAlign="center">
              <Heading level={2}>溯源问答</Heading>
              <Badge label="只读沙箱 · 强制带出处" variant="yellow" />
              {entrances.length > 0 && (
                <Badge
                  label={`其它入口：${entrances.map((entry) => `${entry.name} ${shownState(entry.state)}`).join(' · ')}`}
                  variant="neutral"
                />
              )}
            </HStack>
            {turns.length > 0 && (
              <Button
                label="清空对话"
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
                  title="向知识库提问"
                  description={`提问时先按问题的用词在知识库里检索，命中的原句作为候选；问答 Agent 仅使用 list_dir / read_file / grep_search 在本地稳定快照里阅读核实，每条结论附原始文档出处，遇 CONFLICT 同时呈现双方口径。可以追问，对话会保存在本浏览器中。${fromFeishu ? '也可以在飞书里私聊机器人提问。' : ''}`}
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
                          label={STATUS_LABELS[turn.status]}
                        />
                        <Text weight="semibold" size="sm">
                          {turn.status === 'queued'
                            ? turn.ahead
                              ? `排队中，前面还有 ${turn.ahead} 个问题`
                              : '排队中，等待正在回答的问题完成'
                            : turn.status === 'streaming'
                              ? '正在检索知识库...'
                              : STATUS_LABELS[turn.status]}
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
                            label="复制"
                            variant="ghost"
                            size="sm"
                            icon={<Icon icon={ClipboardDocumentIcon} size="sm" />}
                            onClick={() => {
                              navigator.clipboard?.writeText(turn.answer);
                              showToast({ body: '已复制 Markdown 回答' });
                            }}
                          />
                        )}
                        {turn.status === 'error' && (
                          <Button
                            label="重试"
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
                              检索轨迹
                            </Text>
                            <Badge label={turn.traces.length} variant="neutral" />
                          </HStack>
                        }>
                        <Card variant="muted" padding={2}>
                          <VStack gap={1}>
                            {turn.traces.map((tr, idx) => (
                              <HStack key={idx} gap={2} vAlign="center" wrap="wrap">
                                <Badge
                                  label={tr.type === 'narration' ? '说明' : tr.type}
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
                                {tr.preview && (
                                  <Text size="sm" color="secondary" maxLines={tr.type === 'narration' ? 3 : 1}>
                                    {tr.preview}
                                  </Text>
                                )}
                              </HStack>
                            ))}
                          </VStack>
                        </Card>
                      </Collapsible>
                    )}

                    {IN_PROGRESS.includes(turn.status) && !turn.answer && (
                      <HStack gap={2} padding={2} vAlign="center">
                        <Spinner size="sm" label={turn.status === 'queued' ? '等待可用的回答名额...' : 'Agent 正在阅读相关页面...'} />
                      </HStack>
                    )}

                    {turn.status === 'error' && (
                      <Banner
                        status="error"
                        title={turn.answer ? '回答中断' : '没能回答这个问题'}
                        description={turn.error}
                      />
                    )}
                    {turn.status === 'aborted' && (
                      <Banner
                        status="info"
                        title={turn.answer ? '已手动停止，以上是停止前已生成的内容。' : '已手动停止。'}
                      />
                    )}
                    {turn.truncated && (
                      <Banner
                        status="warning"
                        title="回答可能不完整"
                        description="已到达工具调用步数上限，检索被提前结束。可在配置中调高 limits.max_steps 后重新提问。"
                      />
                    )}

                    {turn.answer && (
                      <WikiMarkdown
                        markdown={turn.answer}
                        sources={turn.sources}
                        onSelectSlug={onJumpToSlug}
                        onSelectSource={(source) => onOpenSource(source)}
                      />
                    )}

                    {turn.status === 'done' && turn.sources.length > 0 && (
                      <>
                        <Divider />
                        <VStack gap={2}>
                          <Text type="label" size="sm" color="secondary">
                            引用源文档（点击预览原文或直达飞书）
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
                                    label="在飞书中打开"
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
                label="输入问题"
                isLabelHidden
                placeholder="输入关于资料的问题，可以继续追问"
                value={input}
                onChange={setInput}
                rows={2}
                isDisabled={busy}
              />
            </StackItem>
            {busy ? (
              <Button
                label="停止"
                variant="destructive"
                icon={<Icon icon={StopIcon} size="sm" />}
                onClick={() => abortRef.current?.abort()}
              />
            ) : (
              <Button
                label="提问"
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
