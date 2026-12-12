import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Layout, LayoutHeader, LayoutContent } from '@astryxdesign/core/Layout';
import { VStack, HStack, StackItem } from '@astryxdesign/core/Stack';
import { Grid } from '@astryxdesign/core/Grid';
import { Heading } from '@astryxdesign/core/Heading';
import { Text } from '@astryxdesign/core/Text';
import { Card } from '@astryxdesign/core/Card';
import { Section } from '@astryxdesign/core/Section';
import { Button } from '@astryxdesign/core/Button';
import { Badge } from '@astryxdesign/core/Badge';
import { Banner } from '@astryxdesign/core/Banner';
import { StatusDot } from '@astryxdesign/core/StatusDot';
import { ProgressBar } from '@astryxdesign/core/ProgressBar';
import { CodeBlock } from '@astryxdesign/core/CodeBlock';
import { Collapsible } from '@astryxdesign/core/Collapsible';
import { EmptyState } from '@astryxdesign/core/EmptyState';
import { Divider } from '@astryxdesign/core/Divider';
import { useToast } from '@astryxdesign/core/Toast';
import { useImperativeAlertDialog } from '@astryxdesign/core/AlertDialog';
import { Icon } from '@astryxdesign/core/Icon';
import {
  PlayIcon,
  ArrowPathIcon,
  CloudArrowUpIcon,
  CloudArrowDownIcon,
  DocumentTextIcon,
  ArrowTopRightOnSquareIcon,
  StopIcon,
  TrashIcon,
} from '@heroicons/react/24/outline';
import { api, type DocRecord, type RunDetail, type RunSummary, type SourceRef, type StreamEvent } from '../api';

const STATUS_LABELS: Record<string, string> = {
  queued: '排队中',
  running: '运行中',
  completed: '已完成',
  failed: '失败',
  interrupted: '已中断',
  cancelled: '已取消',
};

function statusDotVariant(status?: string): 'success' | 'accent' | 'error' | 'warning' | 'neutral' {
  if (status === 'completed') return 'success';
  if (status === 'running' || status === 'queued') return 'accent';
  if (status === 'failed') return 'error';
  if (status === 'interrupted') return 'warning';
  return 'neutral';
}

/** Statuses that leave a staging area behind, which can be resumed or discarded. */
const UNFINISHED = ['failed', 'interrupted', 'cancelled'];

export function RunsPage({
  isHidden = false,
  selectedRunId,
  onSelectRun,
  onWikiChanged,
  onOpenSource,
}: {
  /** Shown as hidden rather than unmounted when another page is open, so a build in view is not lost. */
  isHidden?: boolean;
  /** The run whose detail is shown; its id is in the address, so `onSelectRun` changes that too. */
  selectedRunId: string;
  onSelectRun: (id: string, replace?: boolean) => void;
  /** Called when a build published a new wiki. */
  onWikiChanged?: () => void;
  onOpenSource: (source: SourceRef) => void;
}) {
  const showToast = useToast();
  const confirm = useImperativeAlertDialog();
  const [docs, setDocs] = useState<DocRecord[]>([]);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [detail, setDetail] = useState<RunDetail | null>(null);
  const [liveEvents, setLiveEvents] = useState<StreamEvent[]>([]);
  const [dryRunResult, setDryRunResult] = useState<{
    added?: string[];
    modified?: string[];
    deleted?: string[];
  } | null>(null);
  const [transcriptText, setTranscriptText] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  // Bumped when the selected run is resumed: same run id, but its event stream must be subscribed again.
  const [reloadKey, setReloadKey] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  // Read when the page opens, on Refresh, and after anything that changes the lists. Choosing a run does
  // not change them, so they are not read again for that.
  const refreshAll = useCallback(async () => {
    setError(null);
    try {
      const [d, r] = await Promise.all([api.getDocs(), api.getRuns()]);
      setDocs(d);
      setRuns(r);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  useEffect(() => {
    refreshAll();
  }, [refreshAll]);

  // The latest run is shown by default, and takes the place of one discarded while it was being shown.
  // Neither is a move in the browser's history.
  useEffect(() => {
    if (runs.length > 0 && !selectedRunId) onSelectRun(runs[0].run_id, true);
  }, [runs, selectedRunId, onSelectRun]);

  useEffect(() => {
    if (!selectedRunId) return;
    let cancelled = false;
    const controller = new AbortController();
    setTranscriptText(null);
    setLiveEvents([]);

    api
      .getRunDetail(selectedRunId)
      .then((d) => {
        if (cancelled) return;
        setDetail(d);
        if (d.status === 'running' || d.status === 'queued') {
          api
            .streamRunEvents(
              selectedRunId,
              (ev) => {
                if (cancelled) return;
                setLiveEvents((prev) => [...prev.slice(-100), ev]);
                if (ev.type === 'published') onWikiChanged?.();
                if (ev.type === 'done' || ev.type === 'published') {
                  api.getRunDetail(selectedRunId).then((updated) => {
                    if (!cancelled) setDetail(updated);
                  });
                  refreshAll();
                }
              },
              controller.signal,
            )
            .catch(() => {
              // stream ended
            });
        }
      })
      .catch((err: Error) => {
        if (!cancelled) setError(err.message);
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [selectedRunId, reloadKey, refreshAll, onWikiChanged]);

  const handleBuild = async (mode: 'full' | 'incremental') => {
    setBusy(mode);
    setError(null);
    try {
      const res = await api.startBuild(mode);
      showToast({ body: `已启动${mode === 'full' ? '全量' : '增量'}构建：${res.run_id.slice(0, 8)}` });
      onSelectRun(res.run_id);
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const handleFeishuSync = async (dryRun: boolean) => {
    setBusy(dryRun ? 'dry_run' : 'sync');
    setError(null);
    try {
      const res = await api.syncFeishu(dryRun);
      if (dryRun) {
        setDryRunResult({ added: res.added, modified: res.modified, deleted: res.deleted });
        showToast({ body: '已完成飞书变更预览（未写入）' });
      } else {
        setDryRunResult(null);
        showToast({ body: `飞书同步已触发增量构建${res.run_id ? `：${res.run_id.slice(0, 8)}` : ''}` });
        if (res.run_id) onSelectRun(res.run_id);
        await refreshAll();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const handleResume = async (runId: string) => {
    setBusy('resume');
    setError(null);
    try {
      await api.resumeRun(runId);
      showToast({ body: `已恢复断点续传：${runId.slice(0, 8)}` });
      // The same run continues, so its detail is reloaded and its event stream subscribed again.
      setReloadKey((key) => key + 1);
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const handleCancel = async (runId: string) => {
    setBusy('cancel');
    setError(null);
    try {
      await api.cancelRun(runId);
      // The event stream reports the end of the run; the staging area stays for a resume.
      showToast({ body: '已请求取消，当前步骤结束后停止；暂存区会保留，可断点续传' });
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const handleDiscard = (run: RunDetail) => {
    confirm.show({
      title: `丢弃这次运行（${run.run_id.slice(0, 8)}）？`,
      description:
        '将删除它的暂存区、断点和执行轨迹，之后不能再断点续传。已发布的 Wiki 不受影响。',
      actionLabel: '确认丢弃',
      onAction: async () => {
        confirm.hide();
        setBusy('discard');
        setError(null);
        try {
          await api.discardRun(run.run_id);
          showToast({ body: '已丢弃该运行' });
          // The lists are read again first, so that what takes this run's place is one that still exists.
          await refreshAll();
          if (selectedRunId === run.run_id) {
            onSelectRun('', true);
            setDetail(null);
          }
        } catch (err) {
          setError(err instanceof Error ? err.message : String(err));
        } finally {
          setBusy(null);
        }
      },
    });
  };

  const unfinished = detail ? UNFINISHED.includes(detail.status) : false;
  const warnings = useMemo(() => {
    const report = detail?.status === 'completed' ? detail.report : undefined;
    if (!report) return [];
    const lines = (report.failures ?? []).map((f) => `${f.stage}/${f.task}：${f.reason}`);
    const stopped = report.stopped_early ?? [];
    if (stopped.length > 0) {
      lines.push(
        `被空转护栏提前结束的任务（结果通常完整，建议抽查）：${stopped.map((s) => `${s.stage}/${s.task}`).join('、')}`,
      );
    }
    return lines;
  }, [detail]);

  const handleUpload = async (file: File | undefined) => {
    if (!file) return;
    setBusy('upload');
    setError(null);
    try {
      const res = await api.uploadDoc(file);
      showToast({ body: `上传并预处理完成：${res.doc_slug}` });
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  const viewTranscript = async (name: string) => {
    if (!selectedRunId) return;
    try {
      const rows = await api.getTranscript(selectedRunId, name);
      setTranscriptText(JSON.stringify(rows, null, 2));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <>
      <Layout
      hidden={isHidden}
      height="fill"
      defaultHasDividers
      header={
        <LayoutHeader padding={3} hasDivider>
          <HStack hAlign="between" vAlign="center" wrap="wrap" gap={2}>
            <HStack gap={2} vAlign="center">
              <Heading level={2}>语料同步与构建控制台</Heading>
              <Badge label={`${docs.length} 份语料`} variant="yellow" />
              <Badge label={`${runs.length} 次运行`} variant="blue" />
            </HStack>
            <HStack gap={2} wrap="wrap">
              <input
                ref={fileInputRef}
                type="file"
                hidden
                accept=".txt,.md,.docx,.pdf,.xlsx,.pptx,.eml,.csv"
                onChange={(e) => handleUpload(e.target.files?.[0])}
              />
              <Button
                label="上传本地文档"
                variant="secondary"
                size="sm"
                isLoading={busy === 'upload'}
                icon={<Icon icon={CloudArrowUpIcon} size="sm" />}
                onClick={() => fileInputRef.current?.click()}
              />
              <Button
                label="预览飞书变更"
                variant="secondary"
                size="sm"
                isLoading={busy === 'dry_run'}
                icon={<Icon icon={CloudArrowDownIcon} size="sm" />}
                onClick={() => handleFeishuSync(true)}
              />
              <Button
                label="同步飞书并构建"
                variant="primary"
                size="sm"
                isLoading={busy === 'sync'}
                icon={<Icon icon={CloudArrowDownIcon} size="sm" />}
                onClick={() => handleFeishuSync(false)}
              />
              <Button
                label="增量构建"
                variant="secondary"
                size="sm"
                isLoading={busy === 'incremental'}
                icon={<Icon icon={PlayIcon} size="sm" />}
                onClick={() => handleBuild('incremental')}
              />
              <Button
                label="全量构建"
                variant="secondary"
                size="sm"
                isLoading={busy === 'full'}
                icon={<Icon icon={PlayIcon} size="sm" />}
                onClick={() => handleBuild('full')}
              />
              <Button
                label="刷新"
                variant="ghost"
                size="sm"
                icon={<Icon icon={ArrowPathIcon} size="sm" />}
                onClick={refreshAll}
              />
            </HStack>
          </HStack>
        </LayoutHeader>
      }
      content={
        <LayoutContent padding={5}>
          <VStack gap={5}>
            {error && <Banner status="error" title="操作失败" description={error} isDismissable onDismiss={() => setError(null)} />}

            {dryRunResult && (
              <Banner
                status="info"
                title="飞书变更预览（Dry Run）"
                description={`新增 ${dryRunResult.added?.length || 0} 篇 · 修改 ${dryRunResult.modified?.length || 0} 篇 · 删除 ${dryRunResult.deleted?.length || 0} 篇`}
                isDismissable
                onDismiss={() => setDryRunResult(null)}
              />
            )}

            <Grid columns={{ minWidth: 360, max: 2 }} gap={4}>
              <Section variant="section" padding={4}>
                <VStack gap={3}>
                  <HStack hAlign="between" vAlign="center">
                    <Heading level={3}>已接入语料清单</Heading>
                    <Badge label={docs.length} variant="neutral" />
                  </HStack>
                  {docs.length === 0 ? (
                    <EmptyState
                      title="尚无预处理语料"
                      description="点击右上角上传本地文档，或配置并同步飞书文档。"
                      isCompact
                    />
                  ) : (
                    <VStack gap={1.5} height={340} isScrollable>
                      {docs.map((doc) => (
                        <HStack key={doc.doc_slug} hAlign="between" vAlign="center" gap={2}>
                          <StackItem size="fill">
                            <Button
                              label={doc.title || doc.doc_slug}
                              variant="ghost"
                              size="sm"
                              width="100%"
                              icon={<Icon icon={DocumentTextIcon} size="sm" />}
                              onClick={() =>
                                onOpenSource({
                                  doc_slug: doc.doc_slug,
                                  title: doc.title || doc.doc_slug,
                                  url: doc.url || null,
                                  revision_id: doc.revision_id || null,
                                  run_id: null,
                                })
                              }
                            />
                          </StackItem>
                          <HStack gap={1} vAlign="center">
                            <Badge
                              label={doc.provider === 'feishu' ? '飞书' : '本地'}
                              variant={doc.provider === 'feishu' ? 'blue' : 'yellow'}
                            />
                            {doc.status && doc.status !== 'active' && (
                              <Badge label={doc.status} variant="warning" />
                            )}
                            {doc.pictures && doc.pictures.skipped > 0 && (
                              <Badge label={`${doc.pictures.skipped} 张图片未转写`} variant="warning" />
                            )}
                            {doc.pictures && doc.pictures.skipped === 0 && (
                              <Badge label={`${doc.pictures.transcribed} 张图片已转写`} variant="neutral" />
                            )}
                            {doc.url && (
                              <Button
                                label="在飞书中打开"
                                isIconOnly
                                variant="ghost"
                                size="sm"
                                href={doc.url}
                                target="_blank"
                                rel="noopener noreferrer"
                                icon={<Icon icon={ArrowTopRightOnSquareIcon} size="sm" />}
                              />
                            )}
                          </HStack>
                        </HStack>
                      ))}
                    </VStack>
                  )}
                </VStack>
              </Section>

              <Section variant="section" padding={4}>
                <VStack gap={3}>
                  <HStack hAlign="between" vAlign="center">
                    <Heading level={3}>构建历史</Heading>
                    <Badge label={runs.length} variant="neutral" />
                  </HStack>
                  {runs.length === 0 ? (
                    <EmptyState
                      title="暂无构建记录"
                      description="点击右上角“全量构建”或“同步飞书并构建”开始首次蒸馏。"
                      isCompact
                    />
                  ) : (
                    <VStack gap={1.5} height={340} isScrollable>
                      {runs.map((r) => (
                        <HStack key={r.run_id} hAlign="between" vAlign="center" gap={2}>
                          <StackItem size="fill">
                            <Button
                              label={`${r.run_id.slice(0, 15)} · ${r.label || r.mode || 'build'}`}
                              variant={selectedRunId === r.run_id ? 'primary' : 'ghost'}
                              size="sm"
                              width="100%"
                              onClick={() => onSelectRun(r.run_id)}
                            />
                          </StackItem>
                          <HStack gap={1.5} vAlign="center">
                            <StatusDot variant={statusDotVariant(r.status)} label={STATUS_LABELS[r.status] || r.status} />
                            <Text size="sm" color="secondary">
                              {STATUS_LABELS[r.status] || r.status}
                            </Text>
                          </HStack>
                        </HStack>
                      ))}
                    </VStack>
                  )}
                </VStack>
              </Section>
            </Grid>

            {detail && (
              <Card variant="default" padding={4}>
                <VStack gap={4}>
                  <HStack hAlign="between" vAlign="center" wrap="wrap" gap={2}>
                    <HStack gap={2} vAlign="center">
                      <Heading level={3}>运行详情 · {detail.run_id}</Heading>
                      <Badge label={STATUS_LABELS[detail.status] || detail.status} variant={detail.status === 'completed' ? 'success' : detail.status === 'failed' ? 'error' : 'blue'} />
                      {detail.mode && <Badge label={detail.mode} variant="yellow" />}
                    </HStack>
                    <HStack gap={2} wrap="wrap">
                      {(detail.status === 'running' || detail.status === 'queued') && (
                        <Button
                          label="取消构建"
                          variant="destructive"
                          size="sm"
                          isLoading={busy === 'cancel'}
                          icon={<Icon icon={StopIcon} size="sm" />}
                          onClick={() => handleCancel(detail.run_id)}
                        />
                      )}
                      {unfinished && !detail.pruned && (
                        <Button
                          label="断点续传 (Resume)"
                          variant="primary"
                          size="sm"
                          isLoading={busy === 'resume'}
                          onClick={() => handleResume(detail.run_id)}
                        />
                      )}
                      {unfinished && (
                        <Button
                          label="丢弃"
                          variant="secondary"
                          size="sm"
                          isDisabled={busy !== null}
                          icon={<Icon icon={TrashIcon} size="sm" />}
                          onClick={() => handleDiscard(detail)}
                        />
                      )}
                    </HStack>
                  </HStack>

                  {(detail.status === 'running' || detail.status === 'queued') && (
                    <ProgressBar label="构建流水线运行中（在独立 git worktree 隔离执行，不影响线上问答）" isIndeterminate />
                  )}

                  {detail.error && <Banner status="error" title="运行报错" description={detail.error} />}
                  {unfinished && detail.pruned && (
                    <Banner
                      status="info"
                      title="暂存区已清理"
                      description="按保留策略（runs_retention）清理了这次运行的暂存区，不能再断点续传；需要时请发起新的构建。"
                    />
                  )}
                  {warnings.length > 0 && (
                    <Banner status="warning" title="已完成，但留有告警" description={warnings.join('；')} />
                  )}

                  {detail.metrics?.stages && (
                    <VStack gap={2}>
                      <Text type="label" weight="semibold" size="sm">
                        各阶段耗时与 Token 统计
                      </Text>
                      <Grid columns={{ minWidth: 180, max: 5 }} gap={2}>
                        {Object.entries(detail.metrics.stages).map(([stage, st]) => (
                          <Card key={stage} variant="yellow" padding={3}>
                            <VStack gap={1}>
                              <Text type="label" weight="semibold" size="sm">
                                {stage}
                              </Text>
                              <Text size="sm" hasTabularNumbers>
                                {(st.prompt_tokens || 0) + (st.completion_tokens || 0)} tokens
                              </Text>
                              <Text size="sm" color="secondary" hasTabularNumbers>
                                {st.tool_calls || 0} 工具调用 · {(st.seconds || 0).toFixed(1)}s
                              </Text>
                            </VStack>
                          </Card>
                        ))}
                      </Grid>
                    </VStack>
                  )}

                  {detail.report?.lint_summary && (
                    <VStack gap={2}>
                      <Text type="label" weight="semibold" size="sm">
                        静态体检报告 (wiki_lint)
                      </Text>
                      <CodeBlock
                        code={detail.report.lint_summary}
                        language="plaintext"
                        title="lint_summary"
                        width="100%"
                      />
                    </VStack>
                  )}

                  {liveEvents.length > 0 && (
                    <Collapsible
                      defaultIsOpen
                      trigger={
                        <HStack gap={1.5} vAlign="center">
                          <Text type="label" size="sm" weight="semibold">
                            实时事件流
                          </Text>
                          <Badge label={liveEvents.length} variant="blue" />
                        </HStack>
                      }>
                      <CodeBlock
                        code={liveEvents.map((e) => JSON.stringify(e)).join('\n')}
                        language="json"
                        maxHeight={240}
                        width="100%"
                      />
                    </Collapsible>
                  )}

                  {detail.transcripts.length > 0 && (
                    <>
                      <Divider />
                      <VStack gap={2}>
                        <Text type="label" weight="semibold" size="sm">
                          Agent 执行轨迹 ({detail.transcripts.length})
                        </Text>
                        <HStack gap={1} wrap="wrap">
                          {detail.transcripts.map((name) => (
                            <Button
                              key={name}
                              label={name.replace(/\.jsonl$/, '')}
                              variant="secondary"
                              size="sm"
                              onClick={() => viewTranscript(name)}
                            />
                          ))}
                        </HStack>
                        {transcriptText && (
                          <CodeBlock
                            code={transcriptText}
                            language="json"
                            title="transcript"
                            maxHeight={360}
                            width="100%"
                          />
                        )}
                      </VStack>
                    </>
                  )}
                </VStack>
              </Card>
            )}
          </VStack>
        </LayoutContent>
      }
    />
    {confirm.element}
    </>
  );
}
