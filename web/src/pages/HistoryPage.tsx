import { useCallback, useEffect, useState } from 'react';
import { Layout, LayoutHeader, LayoutContent, LayoutPanel } from '@astryxdesign/core/Layout';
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
  const showToast = useToast();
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
      setError(err instanceof Error ? err.message : String(err));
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
        if (!cancelled) setDiffText(res.diff || '(本次提交无文件文本变更)');
      })
      .catch((err: Error) => {
        if (!cancelled) setError(err.message);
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
      title: `回滚知识库到 ${commit.sha.slice(0, 7)}？`,
      description: `将把线上 workspace/wiki/ 回滚至“${commit.message}”（${commit.date}）。该操作会创建一条新的回滚提交，可随时恢复。`,
      actionLabel: '确认回滚',
      cancelLabel: '取消',
      onAction: async () => {
        confirm.hide();
        try {
          const res = await api.rollback(commit.sha);
          showToast({ body: `已回滚，新提交：${res.sha.slice(0, 7)}` });
          if (res.warning) showToast({ body: res.warning });
          onSelectSha(res.sha);
          onWikiChanged?.();
          await loadHistory();
        } catch (err) {
          setError(err instanceof Error ? err.message : String(err));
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
            <HStack hAlign="between" vAlign="center">
              <HStack gap={2} vAlign="center">
                <Heading level={2}>版本历史与 Diff 审查</Heading>
                <Badge label={`${commits.length} 次快照`} variant="yellow" />
              </HStack>
              <HStack gap={2}>
                {selectedCommit && (
                  <Button
                    label="回滚到此版本"
                    variant="secondary"
                    size="sm"
                    icon={<Icon icon={ArrowUturnLeftIcon} size="sm" />}
                    onClick={() => handleRollback(selectedCommit)}
                  />
                )}
                <Button
                  label="刷新"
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
          <LayoutPanel width={320} hasDivider padding={3} label="Git 提交时间轴">
            <VStack gap={1.5}>
              {loading && (
                <HStack hAlign="center" padding={4}>
                  <Spinner size="sm" label="加载提交记录..." />
                </HStack>
              )}
              {!loading && commits.length === 0 && (
                <EmptyState
                  title="暂无 Git 快照"
                  description="完成一次构建或飞书同步后，每次变更都会在此留存可审查的快照。"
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
                    onClick={() => onSelectSha(c.sha)}
                  />
                  <Text size="2xs" color="secondary">
                    {c.date}
                  </Text>
                </VStack>
              ))}
            </VStack>
          </LayoutPanel>
        }
        content={
          <LayoutContent padding={5}>
            <VStack gap={4}>
              {error && <Banner status="error" title="加载失败" description={error} />}
              {loadingDiff && (
                <HStack hAlign="center" padding={6}>
                  <Spinner label="正在计算 Git Diff..." />
                </HStack>
              )}
              {!loadingDiff && selectedCommit && (
                <>
                  <HStack gap={2} vAlign="center" wrap="wrap">
                    <Heading level={3}>{selectedCommit.message}</Heading>
                    <Badge label={selectedCommit.sha.slice(0, 10)} variant="blue" />
                    <Text size="sm" color="secondary">
                      {selectedCommit.date}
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
                <EmptyState title="选择一个历史快照" description="从左侧点击任意提交查看逐行变更 Diff。" />
              )}
            </VStack>
          </LayoutContent>
        }
      />
      {confirm.element}
    </>
  );
}
