import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { changeNames, type Change } from '../api';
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
import { CodeBlock } from '@astryxdesign/core/CodeBlock';
import { EmptyState } from '@astryxdesign/core/EmptyState';
import { Divider } from '@astryxdesign/core/Divider';
import { List, ListItem } from '@astryxdesign/core/List';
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
import { api, type BotState, type CorpusChanges, type DocRecord, type RunDetail, type RunSummary, type SourceRef, type StreamEvent } from '../api';
import { BuildProgress } from '../components/BuildProgress';
import { brief, changeText, howLong, kept, kindOf, moment, stageName } from '../build';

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

const ENDED_WORDS: Record<string, string> = { failed: '失败', cancelled: '已取消', interrupted: '已中断' };

/** Statuses that leave a staging area behind, which can be resumed or discarded. */
const UNFINISHED = ['failed', 'interrupted', 'cancelled'];
/** How many runs the list shows at first; the rest on request. */
const RUNS_SHOWN = 50;
/** How many events of a run are kept for its timeline; a long build writes thousands. */
const KEPT_EVENTS = 5000;
const LIVE = ['queued', 'running'];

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
  // What the run on show did, as the service reported it: live while it goes on, read back afterwards.
  const [events, setEvents] = useState<StreamEvent[]>([]);
  // True once a run wrote more events than are kept: the calls of its oldest tasks are no longer shown.
  const [trimmed, setTrimmed] = useState(false);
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
  // How many events the run on show has written, kept or not.
  const seen = useRef(0);
  // How the documents on hand differ from those behind the published wiki. It comes from the service, so
  // it is still right after a reload, and after a build that failed.
  const [changes, setChanges] = useState<CorpusChanges | null>(null);
  // The changes whose notice was closed; anything later is told of again.
  const [noticed, setNoticed] = useState('');
  const [uploading, setUploading] = useState<{ done: number; total: number } | null>(null);
  // How many runs the list has asked for, and whether there may be more than it got.
  const shownRuns = useRef(RUNS_SHOWN);
  const [hasMore, setHasMore] = useState(false);
  const [dragging, setDragging] = useState(false);
  // How the Feishu bot is. Its connection comes up in its own time, and it is switched on in another
  // page: looked at again while this one is in view, more often while the connection is still coming up.
  const [bot, setBot] = useState<BotState | null>(null);

  useEffect(() => {
    if (isHidden) return;
    const look = () => api.getBot().then(setBot).catch(() => undefined);
    look();
    const timer = window.setInterval(look, bot?.state === 'connecting' ? 2000 : 10000);
    return () => window.clearInterval(timer);
  }, [isHidden, bot?.state]);

  // Read when the page opens, on Refresh, and after anything that changes the lists. Choosing a run does
  // not change them, so they are not read again for that.
  const refreshAll = useCallback(async () => {
    setError(null);
    try {
      const [d, r, c] = await Promise.all([api.getDocs(), api.getRuns(shownRuns.current), api.getCorpusChanges()]);
      setDocs(d);
      setRuns(r);
      setHasMore(r.length >= shownRuns.current);
      setChanges(c);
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
    setEvents([]);
    seen.current = 0;
    setTrimmed(false);

    api
      .getRunDetail(selectedRunId)
      .then((d) => {
        if (cancelled) return;
        setDetail(d);
        // A run still going reports its events as they happen. One that is over hands over what it wrote,
        // for its timeline, and then ends by itself: nothing else is read again for it.
        const live = LIVE.includes(d.status);
        let stagesSeen = 0;
        api
          .streamRunEvents(
            selectedRunId,
            (ev) => {
              if (cancelled) return;
              if (ev.type === 'done') {
                if (!live) return;
                api.getRunDetail(selectedRunId).then((updated) => {
                  if (!cancelled) setDetail(updated);
                });
                refreshAll();
                return;
              }
              if (ev.type === 'published' && live) onWikiChanged?.();
              // The batches are cut by the time the first stage starts: read the run again for how many.
              if (ev.type === 'stage_start' && live && stagesSeen++ === 0) {
                api.getRunDetail(selectedRunId).then((updated) => {
                  if (!cancelled) setDetail(updated);
                });
              }
              seen.current += 1;
              if (seen.current > KEPT_EVENTS) setTrimmed(true);
              setEvents((prev) => kept(prev, ev, KEPT_EVENTS).events);
            },
            controller.signal,
          )
          .catch(() => {
            // stream ended
          });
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
      cancelLabel: '取消',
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

  // One at a time: converting the pictures of a document takes the model. Each file is reported on its
  // own, so that one that cannot be read does not keep the others out.
  const handleUpload = async (list: FileList | File[] | null | undefined) => {
    const files = Array.from(list ?? []);
    if (files.length === 0) return;
    setBusy('upload');
    setError(null);
    const uploaded: string[] = [];
    const failed: string[] = [];
    try {
      for (const [index, file] of files.entries()) {
        setUploading({ done: index, total: files.length });
        try {
          await api.uploadDoc(file);
          uploaded.push(file.name);
        } catch (err) {
          failed.push(`${file.name}：${err instanceof Error ? err.message : String(err)}`);
        }
      }
      if (uploaded.length > 0) {
        showToast({ body: `已上传 ${uploaded.length} 份文档，还没有进入知识库` });
        await refreshAll();
      }
      // After the lists are read again, which clears the error line.
      if (failed.length > 0) setError(`这些文件没有上传成功：${failed.join('；')}`);
    } finally {
      setUploading(null);
      setBusy(null);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  // Files dragged over this page are uploaded wherever on it they are let go.
  const dropped = useRef(handleUpload);
  useEffect(() => {
    dropped.current = handleUpload;
  });
  const dragDepth = useRef(0);
  useEffect(() => {
    if (isHidden) return;
    const carries = (event: DragEvent) => Array.from(event.dataTransfer?.types ?? []).includes('Files');
    // Entering and leaving a child of the page both count, so the page is being dragged over as long
    // as more were entered than left.
    const cross = (event: DragEvent) => {
      if (!carries(event)) return;
      event.preventDefault(); // without it the browser opens the file in this tab
      dragDepth.current += event.type === 'dragenter' ? 1 : -1;
      setDragging(dragDepth.current > 0);
    };
    const hover = (event: DragEvent) => {
      if (carries(event)) event.preventDefault();
    };
    const drop = (event: DragEvent) => {
      if (!carries(event)) return;
      event.preventDefault();
      dragDepth.current = 0;
      setDragging(false);
      void dropped.current(event.dataTransfer?.files);
    };
    window.addEventListener('dragenter', cross);
    window.addEventListener('dragleave', cross);
    window.addEventListener('dragover', hover);
    window.addEventListener('drop', drop);
    return () => {
      window.removeEventListener('dragenter', cross);
      window.removeEventListener('dragleave', cross);
      window.removeEventListener('dragover', hover);
      window.removeEventListener('drop', drop);
    };
  }, [isHidden]);

  const handleDelete = (doc: DocRecord) => {
    const name = doc.title || doc.doc_slug;
    confirm.show({
      title: `删除「${name}」？`,
      description:
        '原始文件和转换后的文本会从工作区删除。知识库里出自它的内容还在，要到下一次增量构建才清除；已发布版本里的快照不受影响。',
      actionLabel: '确认删除',
      cancelLabel: '取消',
      onAction: async () => {
        confirm.hide();
        setBusy('delete');
        setError(null);
        try {
          await api.deleteDoc(doc.doc_slug);
          showToast({ body: `已删除「${name}」` });
          await refreshAll();
        } catch (err) {
          setError(err instanceof Error ? err.message : String(err));
        } finally {
          setBusy(null);
        }
      },
    });
  };

  // What is on hand but not in the wiki: documents put on hand or changed since the last publish, and
  // documents taken away whose content the wiki still carries.
  const waiting = changes ? [...changes.added, ...changes.modified] : [];
  const gone = changes?.deleted ?? [];
  const changeKey = [...waiting, ...gone].join(',');
  const nameOf = (slug: string) => changes?.titles[slug] ?? slug;
  const listNames = (slugs: string[]) =>
    `${slugs.slice(0, 5).map(nameOf).join('、')}${slugs.length > 5 ? ` 等 ${slugs.length} 份` : ''}`;
  const changeSummary = [
    waiting.length > 0 ? `新增或更新了 ${waiting.length} 份：${listNames(waiting)}` : '',
    gone.length > 0 ? `删除了 ${gone.length} 份：${listNames(gone)}，它们在知识库里的内容还在` : '',
  ]
    .filter(Boolean)
    .join('；');
  const building = runs.some((r) => LIVE.includes(r.status));

  /** The second line of a run in the list: when, how long, what changed. */
  const runLine = (run: RunSummary) =>
    [
      moment(run.started_at ?? run.created_at ?? ''),
      LIVE.includes(run.status) ? '进行中' : howLong(run.started_at, run.finished_at),
      run.changes ? changeText(run) : '',
      run.pruned ? '暂存区已清理' : '',
      run.error ? `${ENDED_WORDS[run.status] ?? '出错'}：${brief(run.error)}` : '',
    ]
      .filter(Boolean)
      .join(' · ');

  const showEarlier = () => {
    shownRuns.current += RUNS_SHOWN;
    void refreshAll();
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
              {bot?.enabled && (
                <HStack gap={1} vAlign="center">
                  <StatusDot
                    variant={bot.state === 'connected' ? 'success' : bot.state === 'refused' ? 'error' : 'accent'}
                    isPulsing={bot.state === 'connecting'}
                    label="飞书问答机器人"
                  />
                  <Text size="sm" color="secondary">
                    {bot.state === 'connected'
                      ? '飞书问答机器人：已连接'
                      : bot.state === 'refused'
                        ? `飞书问答机器人没有连上：${bot.detail}`
                        : '飞书问答机器人：连接中'}
                  </Text>
                </HStack>
              )}
            </HStack>
            <HStack gap={2} wrap="wrap">
              <input
                ref={fileInputRef}
                type="file"
                hidden
                multiple
                accept=".txt,.md,.docx,.pdf,.xlsx,.pptx,.eml,.csv"
                onChange={(e) => handleUpload(e.target.files)}
              />
              <Button
                label={uploading ? `正在上传 ${uploading.done}/${uploading.total}` : '上传本地文档'}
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

            {(waiting.length > 0 || gone.length > 0) && changeKey !== noticed && (
              <Banner
                status="info"
                title="知识库还没有跟着语料更新"
                description={`${changeSummary}。增量构建只处理有变动的部分。`}
                isDismissable
                onDismiss={() => setNoticed(changeKey)}
                endContent={
                  <Button
                    label={building ? '构建进行中' : '立即增量构建'}
                    variant="primary"
                    size="sm"
                    isDisabled={building || busy !== null}
                    icon={<Icon icon={PlayIcon} size="sm" />}
                    onClick={() => handleBuild('incremental')}
                  />
                }
              />
            )}

            {dragging && (
              <Banner
                status="info"
                title="松开鼠标，把这些文件上传到知识库"
                description="每个文件成为一份文档，可以一次拖多份；同名文件会覆盖旧版本。"
              />
            )}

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
                  <Text size="sm" color="secondary">
                    可以一次选多份，或把文件拖到这个页面的任意位置；同名文件再传一次会覆盖旧版本。上传后要构建一次，文档才会进入知识库。
                  </Text>
                  {docs.length === 0 ? (
                    <EmptyState
                      title="尚无预处理语料"
                      description="点击右上角「上传本地文档」，或把文件拖到这个页面；也可以配置并同步飞书文档。"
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
                            {doc.provider !== 'feishu' && (
                              <Button
                                label="删除"
                                isIconOnly
                                variant="ghost"
                                size="sm"
                                isDisabled={busy !== null}
                                icon={<Icon icon={TrashIcon} size="sm" />}
                                onClick={() => handleDelete(doc)}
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
                    <VStack gap={1.5}>
                      <VStack height={340} isScrollable>
                        <List density="compact">
                          {runs.map((r) => (
                            <ListItem
                              key={r.run_id}
                              isSelected={selectedRunId === r.run_id}
                              onClick={() => onSelectRun(r.run_id)}
                              label={
                                <HStack gap={1.5} vAlign="center">
                                  <Text size="sm" weight="semibold">
                                    {kindOf(r)}
                                  </Text>
                                  <Text size="sm" color="secondary">
                                    {r.run_id.slice(0, 8)}
                                  </Text>
                                </HStack>
                              }
                              description={<Text type="supporting">{runLine(r)}</Text>}
                              endContent={
                                <HStack gap={1} vAlign="center">
                                  <StatusDot variant={statusDotVariant(r.status)} label={STATUS_LABELS[r.status] || r.status} />
                                  <Text size="sm" color="secondary">
                                    {STATUS_LABELS[r.status] || r.status}
                                  </Text>
                                </HStack>
                              }
                            />
                          ))}
                        </List>
                      </VStack>
                      {hasMore && <Button label="显示更早的运行" variant="ghost" size="sm" onClick={showEarlier} />}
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
                      {detail.mode && <Badge label={kindOf(detail)} variant="yellow" />}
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

                  <BuildProgress detail={detail} events={events} trimmed={trimmed} />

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
                                {stageName(stage)}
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

                  {detail.status === 'completed' && detail.report?.conflict_delta && (
                    <VStack gap={2}>
                      <Text weight="semibold">冲突审计 · {detail.report.issue_count} 个议题</Text>
                      {!detail.report.base_revision ? <Text color="secondary">首次发布，已建立基线</Text> :
                        <HStack gap={2} wrap="wrap">
                          {(Object.keys(changeNames) as Change[]).map(key =>
                            <Button key={key} size="sm" variant="secondary"
                              label={changeNames[key] + ' ' + detail.report!.conflict_delta![key].length}
                              href={'#/conflicts/' + key + '/' + encodeURIComponent(detail.report!.revision!)} />)}
                        </HStack>}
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
