import { useCallback, useEffect, useState } from 'react';
import { Layout, LayoutHeader, LayoutContent } from '@astryxdesign/core/Layout';
import { useMediaQuery } from '@astryxdesign/core/hooks';
import { AdaptivePanel } from '../components/AdaptivePanel';
import { VStack, HStack } from '@astryxdesign/core/Stack';
import { Heading } from '@astryxdesign/core/Heading';
import { Text } from '@astryxdesign/core/Text';
import { Button } from '@astryxdesign/core/Button';
import { Badge } from '@astryxdesign/core/Badge';
import { Banner } from '@astryxdesign/core/Banner';
import { CodeBlock } from '@astryxdesign/core/CodeBlock';
import { EmptyState } from '@astryxdesign/core/EmptyState';
import { Spinner } from '@astryxdesign/core/Spinner';
import { useToast } from '@astryxdesign/core/Toast';
import { useImperativeAlertDialog } from '@astryxdesign/core/AlertDialog';
import { Icon } from '@astryxdesign/core/Icon';
import { ArrowPathIcon, ArrowUturnLeftIcon } from '@heroicons/react/24/outline';
import { api, type HistoryCommit } from '../api';
import { useI18n } from '../i18n';

export function HistoryPage({
  isHidden = false,
  selectedSha,
  onSelectSha,
  onWikiChanged,
}: {
  /** Shown as hidden rather than unmounted when another page is open. */
  isHidden?: boolean;
  /** The commit whose diff is shown; it is in the address, so `onSelectSha` changes that too. */
  selectedSha: string;
  onSelectSha: (sha: string, replace?: boolean) => void;
  /** Called when a rollback replaced the wiki. */
  onWikiChanged?: () => void;
}) {
  const { t, format, describeError } = useI18n();
  const showToast = useToast();
  const compact = useMediaQuery('(max-width: 64rem)');
  const [timelineOpen, setTimelineOpen] = useState(false);
  useEffect(() => { if (isHidden || !compact) setTimelineOpen(false); }, [isHidden, compact]);
  const confirm = useImperativeAlertDialog();
  const [commits, setCommits] = useState<HistoryCommit[]>([]);
  const [diffText, setDiffText] = useState<string>('');
  const [loading, setLoading] = useState(true);
  const [loadingDiff, setLoadingDiff] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Read when the page opens, on Refresh, and after a rollback. Choosing a commit does not change the list,
  // so it is not read again for that.
  const loadHistory = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setCommits(await api.getHistory(100));
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadHistory();
  }, [loadHistory]);

  // The latest commit is shown by default; that is not a move in the browser's history.
  useEffect(() => {
    if (commits.length > 0 && !selectedSha) onSelectSha(commits[0].sha, true);
  }, [commits, selectedSha, onSelectSha]);

  useEffect(() => {
    if (!selectedSha) return;
    let cancelled = false;
    setLoadingDiff(true);
    api
      .getDiff(selectedSha)
      .then((res) => {
        if (!cancelled) setDiffText(res.diff || t('common.misc.noDiff'));
      })
      .catch((err: Error) => {
        if (!cancelled) setError(describeError(err));
      })
      .finally(() => {
        if (!cancelled) setLoadingDiff(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedSha]);

  const selectedCommit = commits.find((c) => c.sha === selectedSha);

  const handleRollback = (commit: HistoryCommit) => {
    confirm.show({
      title: t('history.rollback.title', { sha: commit.sha.slice(0, 7) }),
      description: t('history.rollback.description', { message: commit.message, date: format.dateTime(commit.date) }),
      actionLabel: t('history.rollback.confirm'),
      cancelLabel: t('common.action.cancel'),
      onAction: async () => {
        confirm.hide();
        try {
          const res = await api.rollback(commit.sha);
          showToast({ body: t('history.rollback.done', { sha: res.sha.slice(0, 7) }) });
          if (res.warning) showToast({ body: res.warning });
          onSelectSha(res.sha);
          onWikiChanged?.();
          await loadHistory();
        } catch (err) {
          setError(describeError(err));
        }
      },
    });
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
              <HStack gap={2} vAlign="center" wrap="wrap">
                <Heading level={2}>{t('history.title')}</Heading>
                <Badge label={t('common.count.commits', { n: commits.length })} variant="yellow" />
              </HStack>
              <HStack gap={2} wrap="wrap">
                {compact && <Button label={t('history.timeline')} size="sm" onClick={() => setTimelineOpen(true)} />}
                {selectedCommit && (
                  <Button
                    label={t('history.rollbackHere')}
                    variant="secondary"
                    size="sm"
                    icon={<Icon icon={ArrowUturnLeftIcon} size="sm" />}
                    onClick={() => handleRollback(selectedCommit)}
                  />
                )}
                <Button
                  label={t('common.action.refresh')}
                  isIconOnly={compact}
                  variant="ghost"
                  size="sm"
                  icon={<Icon icon={ArrowPathIcon} size="sm" />}
                  onClick={loadHistory}
                />
              </HStack>
            </HStack>
          </LayoutHeader>
        }
        start={
          <AdaptivePanel compact={compact} open={timelineOpen} onClose={() => setTimelineOpen(false)}
            width={320} label={t('history.timeline')}>
            <VStack gap={1.5}>
              {loading && (
                <HStack hAlign="center" padding={4}>
                  <Spinner size="sm" label={t('history.loadingCommits')} />
                </HStack>
              )}
              {!loading && commits.length === 0 && (
                <EmptyState
                  title={t('history.emptyTitle')}
                  description={t('history.emptyDescription')}
                  isCompact
                />
              )}
              {commits.map((c) => (
                <VStack key={c.sha} gap={0.5}>
                  <Button
                    label={c.message || c.sha.slice(0, 8)}
                    variant={selectedSha === c.sha ? 'primary' : 'ghost'}
                    size="sm"
                    width="100%"
                    endContent={<Badge label={c.sha.slice(0, 7)} variant="neutral" />}
                    onClick={() => { setTimelineOpen(false); onSelectSha(c.sha); }}
                  />
                  <Text size="2xs" color="secondary">
                    {format.dateTime(c.date)}
                  </Text>
                </VStack>
              ))}
            </VStack>
          </AdaptivePanel>
        }
        content={
          <LayoutContent padding={5}>
            <VStack gap={4}>
              {error && <Banner status="error" title={t('common.state.loadFailed')} description={error} />}
              {loadingDiff && (
                <HStack hAlign="center" padding={6}>
                  <Spinner label={t('history.loadingDiff')} />
                </HStack>
              )}
              {!loadingDiff && selectedCommit && (
                <>
                  <HStack gap={2} vAlign="center" wrap="wrap">
                    <Heading level={3}>{selectedCommit.message}</Heading>
                    <Badge label={selectedCommit.sha.slice(0, 10)} variant="blue" />
                    <Text size="sm" color="secondary">
                      {format.dateTime(selectedCommit.date)}
                    </Text>
                  </HStack>
                  <CodeBlock
                    code={diffText}
                    language="markdown"
                    isDiff
                    title={`git show ${selectedCommit.sha.slice(0, 7)}`}
                    hasLineNumbers
                    width="100%"
                    maxHeight="72vh"
                  />
                </>
              )}
              {!loadingDiff && !selectedCommit && !loading && (
                <EmptyState title={t('history.pickTitle')} description={t('history.pickDescription')} />
              )}
            </VStack>
          </LayoutContent>
        }
      />
      {confirm.element}
    </>
  );
}
