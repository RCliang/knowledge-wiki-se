import { useRef, useState } from 'react';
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
} from '@heroicons/react/24/outline';
import { api, type SourceRef, type StreamEvent } from '../api';
import { WikiMarkdown } from '../components/WikiMarkdown';

interface TraceStep {
  type: string;
  step?: number;
  tool?: string;
  args?: unknown;
  ok?: boolean;
  preview?: string;
}

interface QATurn {
  id: string;
  question: string;
  status: 'streaming' | 'done' | 'error';
  traces: TraceStep[];
  answer: string;
  sources: SourceRef[];
  outlinks: string[];
  usage?: {
    prompt_tokens?: number;
    completion_tokens?: number;
    tool_calls?: number;
    seconds?: number;
  };
  error?: string;
}

const STARTER_PROMPTS = [
  '当前知识库里有哪些核心系统、服务和关键冲突（CONFLICT）？',
  'escalations.md 中优先级最高的风险项有哪些？',
  '请汇总目前还未解决的待澄清问题（open_questions）。',
];

export function QueryPage({
  onJumpToSlug,
  onOpenSource,
}: {
  onJumpToSlug: (slug: string) => void;
  onOpenSource: (source: SourceRef) => void;
}) {
  const showToast = useToast();
  const [turns, setTurns] = useState<QATurn[]>([]);
  const [input, setInput] = useState('');
  const [isStreaming, setIsStreaming] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  const submitQuestion = async (questionText: string) => {
    const q = questionText.trim();
    if (!q || isStreaming) return;
    setInput('');
    const id = `${Date.now()}`;
    const initialTurn: QATurn = {
      id,
      question: q,
      status: 'streaming',
      traces: [],
      answer: '',
      sources: [],
      outlinks: [],
    };
    setTurns((prev) => [...prev, initialTurn]);
    setIsStreaming(true);

    const controller = new AbortController();
    abortRef.current = controller;

    const patchTurn = (updater: (t: QATurn) => QATurn) => {
      setTurns((prev) => prev.map((t) => (t.id === id ? updater(t) : t)));
    };

    try {
      await api.streamQuery(
        q,
        (event: StreamEvent) => {
          if (event.type === 'tool_call' || event.type === 'tool_result' || event.type === 'step_start') {
            patchTurn((t) => ({
              ...t,
              traces: [
                ...t.traces,
                {
                  type: event.type,
                  step: typeof event.step === 'number' ? event.step : undefined,
                  tool: typeof event.tool === 'string' ? event.tool : undefined,
                  args: event.args,
                  ok: typeof event.ok === 'boolean' ? event.ok : undefined,
                  preview: typeof event.preview === 'string' ? event.preview : undefined,
                },
              ],
            }));
          } else if (event.type === 'answer') {
            patchTurn((t) => ({
              ...t,
              status: 'done',
              answer: String(event.text || ''),
              sources: Array.isArray(event.sources) ? (event.sources as SourceRef[]) : [],
              outlinks: Array.isArray(event.outlinks) ? (event.outlinks as string[]) : [],
              usage: (event.usage as QATurn['usage']) || undefined,
            }));
          } else if (event.type === 'error') {
            patchTurn((t) => ({
              ...t,
              status: 'error',
              error: String(event.error || '查询失败'),
            }));
          }
        },
        controller.signal,
      );
      patchTurn((t) => (t.status === 'streaming' ? { ...t, status: 'done' } : t));
    } catch (err) {
      if ((err as Error).name === 'AbortError') {
        patchTurn((t) => ({ ...t, status: 'done', error: '已手动中止检索' }));
      } else {
        patchTurn((t) => ({
          ...t,
          status: 'error',
          error: err instanceof Error ? err.message : String(err),
        }));
      }
    } finally {
      setIsStreaming(false);
      abortRef.current = null;
    }
  };

  return (
    <Layout
      height="fill"
      contentWidth={900}
      defaultHasDividers
      header={
        <LayoutHeader padding={3} hasDivider>
          <HStack hAlign="between" vAlign="center">
            <HStack gap={2} vAlign="center">
              <Heading level={2}>溯源只读问答</Heading>
              <Badge label="只读沙箱 · 强制带出处" variant="yellow" />
            </HStack>
            {turns.length > 0 && (
              <Button
                label="清空对话"
                variant="ghost"
                size="sm"
                icon={<Icon icon={TrashIcon} size="sm" />}
                isDisabled={isStreaming}
                onClick={() => setTurns([])}
              />
            )}
          </HStack>
        </LayoutHeader>
      }
      content={
        <LayoutContent padding={5}>
          <VStack gap={5}>
            {turns.length === 0 && (
              <VStack gap={4} paddingBlockStart={6}>
                <EmptyState
                  icon={<Icon icon={SparklesIcon} size="lg" />}
                  title="向知识库提问"
                  description="问答 Agent 仅使用 list_dir / read_file / grep_search 检索本地稳定快照，每条结论附原始文档出处，遇 CONFLICT 同时呈现双方口径。"
                />
                <HStack gap={2} wrap="wrap" hAlign="center">
                  {STARTER_PROMPTS.map((sp) => (
                    <Button
                      key={sp}
                      label={sp}
                      variant="secondary"
                      size="sm"
                      onClick={() => submitQuestion(sp)}
                    />
                  ))}
                </HStack>
              </VStack>
            )}

            {turns.map((turn) => (
              <VStack key={turn.id} gap={3}>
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
                            turn.status === 'streaming'
                              ? 'accent'
                              : turn.status === 'error'
                                ? 'error'
                                : 'success'
                          }
                          label={
                            turn.status === 'streaming'
                              ? '正在检索知识库'
                              : turn.status === 'error'
                                ? '检索失败'
                                : '已完成'
                          }
                        />
                        <Text weight="semibold" size="sm">
                          {turn.status === 'streaming' ? '正在检索知识库...' : '知识库回答'}
                        </Text>
                      </HStack>
                      {turn.usage && (
                        <HStack gap={1.5} wrap="wrap">
                          {turn.usage.tool_calls !== undefined && (
                            <Badge label={`${turn.usage.tool_calls} 次工具调用`} variant="neutral" />
                          )}
                          {turn.usage.prompt_tokens !== undefined && (
                            <Badge
                              label={`${turn.usage.prompt_tokens + (turn.usage.completion_tokens || 0)} tokens`}
                              variant="blue"
                            />
                          )}
                          {turn.usage.seconds !== undefined && (
                            <Badge label={`${turn.usage.seconds.toFixed(1)}s`} variant="neutral" />
                          )}
                          {turn.answer && (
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
                        </HStack>
                      )}
                    </HStack>

                    {turn.traces.length > 0 && (
                      <Collapsible
                        defaultIsOpen={turn.status === 'streaming'}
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
                                <Badge label={tr.type} variant={tr.type === 'tool_call' ? 'blue' : 'neutral'} />
                                {tr.tool && <Text type="code" size="sm">{tr.tool}</Text>}
                                {tr.args !== undefined && (
                                  <Text size="sm" color="secondary" maxLines={1}>
                                    {JSON.stringify(tr.args)}
                                  </Text>
                                )}
                                {tr.preview && (
                                  <Text size="sm" color="secondary" maxLines={1}>
                                    {tr.preview}
                                  </Text>
                                )}
                              </HStack>
                            ))}
                          </VStack>
                        </Card>
                      </Collapsible>
                    )}

                    {turn.status === 'streaming' && !turn.answer && (
                      <HStack padding={2}>
                        <Spinner size="sm" label="Agent 正在阅读相关页面..." />
                      </HStack>
                    )}

                    {turn.error && <Banner status="error" title="问答异常" description={turn.error} />}

                    {turn.answer && (
                      <WikiMarkdown
                        markdown={turn.answer}
                        sources={turn.sources}
                        onSelectSlug={onJumpToSlug}
                        onSelectSource={onOpenSource}
                      />
                    )}

                    {turn.sources.length > 0 && (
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
                                  onClick={() => onOpenSource(src)}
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
                placeholder="输入你的技术问题（例如：订单服务的幂等策略和关单超时是否存在冲突？）"
                value={input}
                onChange={setInput}
                rows={2}
                isDisabled={isStreaming}
              />
            </StackItem>
            {isStreaming ? (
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
                onClick={() => submitQuestion(input)}
              />
            )}
          </HStack>
        </LayoutFooter>
      }
    />
  );
}
