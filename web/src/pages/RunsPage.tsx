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
import { api, type BotState, type Change, type CorpusChanges, type DocRecord, type RunDetail, type RunSummary, type SourceRef, type StreamEvent } from '../api';
import { BuildProgress } from '../components/BuildProgress';
import { brief, changeText, howLong, kept, kindOf, moment, stageName } from '../build';
import { currentLocale, describeErrorIn, lookup, useI18n } from '../i18n';
import { changeName } from '../labels';

function statusDotVariant(status?: string): 'success' | 'accent' | 'error' | 'warning' | 'neutral' {
  if (status === 'completed') return 'success';
  if (status === 'running' || status === 'queued') return 'accent';
  if (status === 'failed') return 'error';
  if (status === 'interrupted') return 'warning';
  return 'neutral';
}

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
  const { t, locale, format, describeError, describeCode } = useI18n();
  // What a run's status says in the language on show; a status the service names otherwise is shown as it is.
  const statusLabel = (status: string) => lookup(locale, `common.status.${status}`) ?? status;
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
      // The callback lives across renders, so the language is taken at the moment of the failure.
      setError(describeErrorIn(err, currentLocale()));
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
        // The effect outlives a language switch, so the language is taken at the moment of the failure.
        if (!cancelled) setError(describeErrorIn(err, currentLocale()));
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
      showToast({
        body: t('runs.toast.buildStarted', {
          kind: mode === 'full' ? t('build.kind.full') : t('build.kind.incremental'),
          id: res.run_id.slice(0, 8),
        }),
      });
      onSelectRun(res.run_id);
      await refreshAll();
    } catch (err) {
      setError(describeError(err));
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
        showToast({ body: t('runs.toast.dryRunDone') });
      } else {
        setDryRunResult(null);
        showToast({
          body: res.run_id
            ? t('runs.toast.syncStartedWithId', { id: res.run_id.slice(0, 8) })
            : t('runs.toast.syncStarted'),
        });
        if (res.run_id) onSelectRun(res.run_id);
        await refreshAll();
      }
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(null);
    }
  };

  const handleResume = async (runId: string) => {
    setBusy('resume');
    setError(null);
    try {
      await api.resumeRun(runId);
      showToast({ body: t('runs.toast.resumed', { id: runId.slice(0, 8) }) });
      // The same run continues, so its detail is reloaded and its event stream subscribed again.
      setReloadKey((key) => key + 1);
      await refreshAll();
    } catch (err) {
      setError(describeError(err));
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
      showToast({ body: t('runs.toast.cancelRequested') });
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(null);
    }
  };

  const handleDiscard = (run: RunDetail) => {
    confirm.show({
      title: t('runs.confirm.discard.title', { id: run.run_id.slice(0, 8) }),
      description: t('runs.confirm.discard.description'),
      actionLabel: t('runs.confirm.discard.action'),
      cancelLabel: t('common.action.cancel'),
      onAction: async () => {
        confirm.hide();
        setBusy('discard');
        setError(null);
        try {
          await api.discardRun(run.run_id);
          showToast({ body: t('runs.toast.discarded') });
          // The lists are read again first, so that what takes this run's place is one that still exists.
          await refreshAll();
          if (selectedRunId === run.run_id) {
            onSelectRun('', true);
            setDetail(null);
          }
        } catch (err) {
          setError(describeError(err));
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
    const lines = (report.failures ?? []).map((f) =>
      t('runs.warnings.failure', { stage: f.stage, task: f.task, reason: f.reason }),
    );
    const stopped = report.stopped_early ?? [];
    if (stopped.length > 0) {
      lines.push(
        t('runs.warnings.stoppedEarly', {
          tasks: stopped.map((s) => `${s.stage}/${s.task}`).join(t('common.misc.listSeparator')),
        }),
      );
    }
    return lines;
  }, [detail, t, locale]);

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
          failed.push(t('runs.upload.fileFailed', { name: file.name, error: describeError(err) }));
        }
      }
      if (uploaded.length > 0) {
        showToast({ body: t('runs.toast.uploaded', { n: uploaded.length }) });
        await refreshAll();
      }
      // After the lists are read again, which clears the error line.
      if (failed.length > 0) setError(t('runs.upload.failed', { list: failed.join(t('common.misc.sentenceSeparator')) }));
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
      title: t('runs.confirm.delete.title', { name }),
      description: t('runs.confirm.delete.description'),
      actionLabel: t('runs.confirm.delete.action'),
      cancelLabel: t('common.action.cancel'),
      onAction: async () => {
        confirm.hide();
        setBusy('delete');
        setError(null);
        try {
          await api.deleteDoc(doc.doc_slug);
          showToast({ body: t('runs.toast.deleted', { name }) });
          await refreshAll();
        } catch (err) {
          setError(describeError(err));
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
    `${slugs.slice(0, 5).map(nameOf).join(t('common.misc.listSeparator'))}${
      slugs.length > 5 ? t('runs.changes.more', { n: slugs.length }) : ''
    }`;
  const changeSummary = [
    waiting.length > 0 ? t('runs.changes.added', { n: waiting.length, list: listNames(waiting) }) : '',
    gone.length > 0 ? t('runs.changes.deleted', { n: gone.length, list: listNames(gone) }) : '',
  ]
    .filter(Boolean)
    .join(t('common.misc.sentenceSeparator'));
  const building = runs.some((r) => LIVE.includes(r.status));

  /** The second line of a run in the list: when, how long, what changed. */
  const runLine = (run: RunSummary) =>
    [
      moment(run.started_at ?? run.created_at ?? '', new Date(), locale),
      LIVE.includes(run.status) ? t('common.status.inProgress') : howLong(run.started_at, run.finished_at, undefined, locale),
      run.changes ? changeText(run, locale) : '',
      run.pruned ? t('runs.status.pruned') : '',
      run.error
        ? t('runs.list.errorLine', {
            word: lookup(locale, `build.ended.${run.status}`) ?? t('runs.list.errorWord'),
            error: brief(describeCode(run.error_code, run.error_params ?? undefined, run.error)),
          })
        : '',
    ]
      .filter(Boolean)
      .join(t('common.misc.pairSeparator'));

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
      setError(describeError(err));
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
              <Heading level={2}>{t('runs.header.title')}</Heading>
              <Badge label={t('runs.header.docCount', { n: docs.length })} variant="yellow" />
              <Badge label={t('common.count.runs', { n: runs.length })} variant="blue" />
              {bot?.enabled && (
                <HStack gap={1} vAlign="center">
                  <StatusDot
                    variant={bot.state === 'connected' ? 'success' : bot.state === 'refused' ? 'error' : 'accent'}
                    isPulsing={bot.state === 'connecting'}
                    label={t('runs.header.bot.label')}
                  />
                  <Text size="sm" color="secondary">
                    {bot.state === 'connected'
                      ? t('runs.header.bot.connected')
                      : bot.state === 'refused'
                        ? t('runs.header.bot.refused', { detail: bot.detail })
                        : t('runs.header.bot.connecting')}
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
                label={uploading
                  ? t('common.misc.uploadProgress', { done: uploading.done, total: uploading.total })
                  : t('runs.action.upload')}
                variant="secondary"
                size="sm"
                isLoading={busy === 'upload'}
                icon={<Icon icon={CloudArrowUpIcon} size="sm" />}
                onClick={() => fileInputRef.current?.click()}
              />
              <Button
                label={t('runs.action.previewSync')}
                variant="secondary"
                size="sm"
                isLoading={busy === 'dry_run'}
                icon={<Icon icon={CloudArrowDownIcon} size="sm" />}
                onClick={() => handleFeishuSync(true)}
              />
              <Button
                label={t('runs.action.syncAndBuild')}
                variant="primary"
                size="sm"
                isLoading={busy === 'sync'}
                icon={<Icon icon={CloudArrowDownIcon} size="sm" />}
                onClick={() => handleFeishuSync(false)}
              />
              <Button
                label={t('build.kind.incremental')}
                variant="secondary"
                size="sm"
                isLoading={busy === 'incremental'}
                icon={<Icon icon={PlayIcon} size="sm" />}
                onClick={() => handleBuild('incremental')}
              />
              <Button
                label={t('build.kind.full')}
                variant="secondary"
                size="sm"
                isLoading={busy === 'full'}
                icon={<Icon icon={PlayIcon} size="sm" />}
                onClick={() => handleBuild('full')}
              />
              <Button
                label={t('common.action.refresh')}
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
            {error && <Banner status="error" title={t('common.state.operationFailed')} description={error} isDismissable onDismiss={() => setError(null)} />}

            {(waiting.length > 0 || gone.length > 0) && changeKey !== noticed && (
              <Banner
                status="info"
                title={t('runs.changes.title')}
                description={t('runs.changes.description', { summary: changeSummary })}
                isDismissable
                onDismiss={() => setNoticed(changeKey)}
                endContent={
                  <Button
                    label={building ? t('runs.changes.building') : t('runs.changes.buildNow')}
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
                title={t('runs.drop.title')}
                description={t('runs.drop.description')}
              />
            )}

            {dryRunResult && (
              <Banner
                status="info"
                title={t('runs.dryRun.title')}
                description={t('runs.dryRun.summary', {
                  added: dryRunResult.added?.length || 0,
                  modified: dryRunResult.modified?.length || 0,
                  deleted: dryRunResult.deleted?.length || 0,
                })}
                isDismissable
                onDismiss={() => setDryRunResult(null)}
              />
            )}

            <Grid columns={{ minWidth: 360, max: 2 }} gap={4}>
              <Section variant="section" padding={4}>
                <VStack gap={3}>
                  <HStack hAlign="between" vAlign="center">
                    <Heading level={3}>{t('runs.docs.title')}</Heading>
                    <Badge label={docs.length} variant="neutral" />
                  </HStack>
                  <Text size="sm" color="secondary">
                    {t('runs.docs.hint')}
                  </Text>
                  {docs.length === 0 ? (
                    <EmptyState
                      title={t('runs.docs.empty.title')}
                      description={t('runs.docs.empty.description', { action: t('runs.action.upload') })}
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
                              label={doc.provider === 'feishu' ? t('common.provider.feishu') : t('common.provider.local')}
                              variant={doc.provider === 'feishu' ? 'blue' : 'yellow'}
                            />
                            {doc.status && doc.status !== 'active' && (
                              <Badge label={doc.status} variant="warning" />
                            )}
                            {doc.pictures && doc.pictures.skipped > 0 && (
                              <Badge label={t('runs.docs.picturesSkipped', { n: doc.pictures.skipped })} variant="warning" />
                            )}
                            {doc.pictures && doc.pictures.skipped === 0 && (
                              <Badge label={t('runs.docs.picturesDone', { n: doc.pictures.transcribed })} variant="neutral" />
                            )}
                            {doc.url && (
                              <Button
                                label={t('common.provider.openInFeishu')}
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
                                label={t('common.action.delete')}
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
                    <Heading level={3}>{t('runs.list.title')}</Heading>
                    <Badge label={runs.length} variant="neutral" />
                  </HStack>
                  {runs.length === 0 ? (
                    <EmptyState
                      title={t('runs.list.empty.title')}
                      description={t('runs.list.empty.description', {
                        full: t('build.kind.full'),
                        sync: t('runs.action.syncAndBuild'),
                      })}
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
                                    {kindOf(r, locale)}
                                  </Text>
                                  <Text size="sm" color="secondary">
                                    {r.run_id.slice(0, 8)}
                                  </Text>
                                </HStack>
                              }
                              description={<Text type="supporting">{runLine(r)}</Text>}
                              endContent={
                                <HStack gap={1} vAlign="center">
                                  <StatusDot variant={statusDotVariant(r.status)} label={statusLabel(r.status)} />
                                  <Text size="sm" color="secondary">
                                    {statusLabel(r.status)}
                                  </Text>
                                </HStack>
                              }
                            />
                          ))}
                        </List>
                      </VStack>
                      {hasMore && <Button label={t('runs.list.showEarlier')} variant="ghost" size="sm" onClick={showEarlier} />}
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
                      <Heading level={3}>{t('runs.detail.title', { id: detail.run_id })}</Heading>
                      <Badge label={statusLabel(detail.status)} variant={detail.status === 'completed' ? 'success' : detail.status === 'failed' ? 'error' : 'blue'} />
                      {detail.mode && <Badge label={kindOf(detail, locale)} variant="yellow" />}
                    </HStack>
                    <HStack gap={2} wrap="wrap">
                      {(detail.status === 'running' || detail.status === 'queued') && (
                        <Button
                          label={t('runs.action.cancelBuild')}
                          variant="destructive"
                          size="sm"
                          isLoading={busy === 'cancel'}
                          icon={<Icon icon={StopIcon} size="sm" />}
                          onClick={() => handleCancel(detail.run_id)}
                        />
                      )}
                      {unfinished && !detail.pruned && (
                        <Button
                          label={t('runs.action.resume')}
                          variant="primary"
                          size="sm"
                          isLoading={busy === 'resume'}
                          onClick={() => handleResume(detail.run_id)}
                        />
                      )}
                      {unfinished && (
                        <Button
                          label={t('runs.action.discard')}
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

                  {detail.error && <Banner status="error" title={t('runs.detail.errorTitle')} description={describeCode(detail.error_code, detail.error_params ?? undefined, detail.error)} />}
                  {unfinished && detail.pruned && (
                    <Banner
                      status="info"
                      title={t('runs.status.pruned')}
                      description={t('runs.detail.prunedDescription')}
                    />
                  )}
                  {warnings.length > 0 && (
                    <Banner status="warning" title={t('runs.detail.warningsTitle')} description={warnings.join(t('common.misc.sentenceSeparator'))} />
                  )}

                  {detail.metrics?.stages && (
                    <VStack gap={2}>
                      <Text type="label" weight="semibold" size="sm">
                        {t('runs.detail.metricsTitle')}
                      </Text>
                      <Grid columns={{ minWidth: 180, max: 5 }} gap={2}>
                        {Object.entries(detail.metrics.stages).map(([stage, st]) => (
                          <Card key={stage} variant="yellow" padding={3}>
                            <VStack gap={1}>
                              <Text type="label" weight="semibold" size="sm">
                                {stageName(stage, locale)}
                              </Text>
                              <Text size="sm" hasTabularNumbers>
                                {format.number((st.prompt_tokens || 0) + (st.completion_tokens || 0))} tokens
                              </Text>
                              <Text size="sm" color="secondary" hasTabularNumbers>
                                {t('common.count.toolCalls', { n: st.tool_calls || 0 })}
                                {t('common.misc.pairSeparator')}
                                {format.duration(st.seconds || 0)}
                              </Text>
                            </VStack>
                          </Card>
                        ))}
                      </Grid>
                    </VStack>
                  )}

                  {detail.status === 'completed' && detail.report?.conflict_delta && (
                    <VStack gap={2}>
                      <Text weight="semibold">
                        {t('runs.detail.conflictTitle')}
                        {t('common.misc.pairSeparator')}
                        {t('common.count.issues', { n: detail.report.issue_count ?? 0 })}
                      </Text>
                      {!detail.report.base_revision ? <Text color="secondary">{t('runs.detail.conflictFirst')}</Text> :
                        <HStack gap={2} wrap="wrap">
                          {(Object.keys(detail.report.conflict_delta) as Change[]).map(key =>
                            <Button key={key} size="sm" variant="secondary"
                              label={changeName(key, locale) + ' ' + detail.report!.conflict_delta![key].length}
                              href={'#/conflicts/' + key + '/' + encodeURIComponent(detail.report!.revision!)} />)}
                        </HStack>}
                    </VStack>
                  )}
                  {detail.report?.lint_summary && (
                    <VStack gap={2}>
                      <Text type="label" weight="semibold" size="sm">
                        {t('runs.detail.lintTitle')}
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
                          {t('runs.detail.transcriptsTitle', { n: detail.transcripts.length })}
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
