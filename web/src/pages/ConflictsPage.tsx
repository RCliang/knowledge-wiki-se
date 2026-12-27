import { useEffect, useState } from 'react';
import { Layout, LayoutHeader, LayoutContent } from '@astryxdesign/core/Layout';
import { VStack, HStack } from '@astryxdesign/core/Stack';
import { Grid } from '@astryxdesign/core/Grid';
import { Heading } from '@astryxdesign/core/Heading';
import { Text } from '@astryxdesign/core/Text';
import { Button } from '@astryxdesign/core/Button';
import { Banner } from '@astryxdesign/core/Banner';
import { Spinner } from '@astryxdesign/core/Spinner';
import { Divider } from '@astryxdesign/core/Divider';
import { List, ListItem } from '@astryxdesign/core/List';
import { Selector } from '@astryxdesign/core/Selector';
import { api, type Change, type ConflictsResponse, type Issue, type SourceRef, type Status } from '../api';
import { changeName, statusName } from '../labels';
import { useI18n } from '../i18n';
import { WikiMarkdown } from '../components/WikiMarkdown';
import { IssueReview, summary } from '../components/IssueReview';
import { AuditPreview } from '../components/AuditPreview';

const changes: Change[] = ['added', 'changed', 'returned', 'removed', 'missing', 'index_migrated'];
const statuses: Status[] = ['open', 'acknowledged', 'resolved'];
const current = (item: Issue) => item.change !== 'removed' && item.change !== 'missing';

export function ConflictsPage({isHidden, selection, select, onJumpToPath, onJumpToSlug, onOpenSource, onDecided}: {
  isHidden: boolean;
  selection?: string;
  select: (selection?: string) => void;
  onJumpToPath: (path: string) => void;
  onJumpToSlug: (slug: string) => void;
  onOpenSource: (source: SourceRef) => void;
  /** Called once a decision is saved: what the open pages and the search on show say of the rules
   * is then read again, here and in the other pages of this app. */
  onDecided?: () => void;
}) {
  const { t, describeError } = useI18n();
  const [mode, revision, id] = (selection || 'all').split('/');
  const [data, setData] = useState<ConflictsResponse>();
  const [error, setError] = useState('');
  const [refresh, setRefresh] = useState(0);
  const [entity, setEntity] = useState<string | null>(null);
  const [source, setSource] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [risks, setRisks] = useState(false);
  const reload = () => setRefresh(n => n + 1);
  const base = revision && revision !== 'live' ? revision : undefined;
  useEffect(() => {
    if (isHidden) return;
    let active = true;
    setData(undefined);
    setError('');
    api.getConflicts(base).then(result => {
      if (active) setData({...result, issues: result.issues.map(item => ({
        ...item, sources: item.sources.map(src => ({...src, quote: src.quote ||
          item.text.replace(/\[source:[^\]]*\]|\d{4}-\d\d-\d\d/gi, '')})),
      }))});
    }).catch(e => { if (active) setError(describeError(e)); });
    return () => { active = false; };
  }, [isHidden, base, refresh]);

  function reset() {
    setEntity(null);
    setSource(null);
    setStatus(null);
    setExpanded(false);
  }
  useEffect(reset, [mode, base]);
  const issues = data?.issues || [];
  const detail = issues.find(item => item.issue_id === id);
  const active = issues.filter(current);
  const visible = issues.filter(item => (mode === 'all' ? current(item) : item.change === mode)
    && (!entity || item.entity_type === entity) && (!source || item.sources.some(s => s.doc_slug === source))
    && (!status || item.status === status));
  const closed = visible.filter(item => item.status === 'resolved' && current(item));
  const rows = expanded || status === 'resolved' ? visible : visible.filter(item => !closed.includes(item));
  const docs = new Map(issues.flatMap(item => item.sources.map(src => [src.doc_slug, src.title] as const)));
  const address = (key: string) => key + (base ? '/' + base : '');
  return <Layout hidden={isHidden} height="fill" defaultHasDividers header={
    <LayoutHeader padding={3} hasDivider>
      <HStack hAlign="between" vAlign="center" wrap="wrap" gap={2}>
        <Heading level={2}>{mode === 'preview' ? t('conflicts.header.auditTitle')
          : id ? t('conflicts.header.reviewTitle') : t('conflicts.header.title')}</Heading>
        <HStack gap={2} wrap="wrap">
          {(mode !== 'all' || id || base) && <Button label={id ? t('conflicts.header.backToList') : t('conflicts.header.allIssues')} variant="secondary"
            onClick={() => select(id ? address(mode) : undefined)} />}
          {mode !== 'preview' && <Button label={t('common.action.refresh')} size="sm" variant="ghost" onClick={reload} />}
          {mode !== 'preview' && !id && <Button label={t('conflicts.header.checkNewDocument')} onClick={() => select('preview')} />}
        </HStack>
      </HStack>
    </LayoutHeader>
  } content={
    <LayoutContent padding={5} key={selection}>
      <VStack gap={4} maxWidth={1180}>
        {error && <Banner status="error" title={t('common.state.loadFailed')} description={error} />}
        {!data && !error && <Spinner label={t('conflicts.list.loading')} />}
        {data && (mode === 'preview' ? <AuditPreview data={data} onOpenIssue={(issueId) => select('all/live/' + issueId)} /> : <>
          {data.historical && <Banner status="info" title={t('conflicts.list.historicalTitle', {revision: data.revision.slice(4, 14)})}
            description={t('conflicts.list.historicalNote')} />}
          {id ? detail ? <IssueReview key={id + ':' + detail.seq} data={data} item={detail} reload={reload} jump={onJumpToPath}
            onDecided={onDecided} />
            : <Banner status="warning" title={t('conflicts.list.issueMissing')} /> : <>
            {data.demo && <Banner status="info" title={t('conflicts.list.demoNote')} />}
            <VStack gap={2}>
              <Heading level={3}>{data.historical ? t('conflicts.list.releaseChanges')
                : t('conflicts.list.openCount', {n: active.filter(i => i.status !== 'resolved').length})}</Heading>
              <Text color="secondary" size="sm">{(data.rollback ? t('conflicts.list.afterRollback') : data.base_revision
                ? t('conflicts.list.thisRelease') : t('conflicts.list.initialBaseline'))
                + t('common.misc.pairSeparator') + data.revision.slice(0, 15)
                + t('common.misc.pairSeparator') + t('common.count.issues', {n: data.issue_count})
                + (!data.historical ? t('common.misc.pairSeparator') + t('common.count.references', {n: data.count}) : '')}</Text>
              <HStack gap={2} wrap="wrap">
                <Button label={t('conflicts.list.allCurrent')} variant={mode === 'all' ? 'primary' : 'secondary'} onClick={() => select(address('all'))} />
                {changes.map(key => <Button key={key} label={changeName(key) + ' ' + (data.summary[key] ?? 0)}
                  variant={mode === key ? 'primary' : 'secondary'} onClick={() => select(address(key))} />)}
              </HStack>
            </VStack>
            <Grid columns={{minWidth: 190, max: 3}} gap={3}>
              <Selector label={t('conflicts.filter.entityType')} placeholder={t('conflicts.filter.allTypes')} hasClear value={entity} onChange={setEntity}
                options={Array.from(new Set(issues.flatMap(i => i.entity_type ? [i.entity_type] : [])))} />
              <Selector label={t('conflicts.filter.sourceDocs')} placeholder={t('conflicts.filter.allSources')} hasSearch hasClear value={source} onChange={setSource}
                options={Array.from(docs, ([value,label]) => ({value, label}))} />
              {!data.historical && <Selector label={t('conflicts.filter.status')} placeholder={t('conflicts.filter.allStatuses')} hasClear value={status} onChange={setStatus}
                options={statuses.map(s => ({value: s, label: statusName(s)}))} />}
            </Grid>
            <HStack hAlign="between" vAlign="center">
              <Text weight="semibold">{t('conflicts.list.matches', {n: visible.length})}</Text>
              <Button label={t('conflicts.filter.clear')} size="sm" variant="ghost" onClick={reset} />
            </HStack>
            {rows.length > 0 && <List hasDividers>
              {rows.map(item => <ListItem key={item.issue_id}
                label={summary(item)}
                description={[item.slug, item.entity_type, t('common.count.sources', {n: item.sources.length}),
                  t('common.count.references', {n: item.occurrences.length}),
                  item.change && changeName(item.change), item.ambiguous && t('conflicts.list.needsCheck')].filter(Boolean).join(t('common.misc.pairSeparator'))}
                endContent={<Text color="accent" weight="semibold">{!current(item) || data.historical ? t('conflicts.list.viewEvidence') :
                  item.stale ? t('conflicts.list.needsReview') : statusName(item.status)} ›</Text>}
                onClick={() => select(mode + '/' + (base || 'live') + '/' + item.issue_id)} />)}
            </List>}
            {!visible.length && <Text color="secondary">{t('conflicts.list.empty')}</Text>}
            {closed.length > 0 && status !== 'resolved' && <Button label={(expanded ? t('conflicts.list.collapseDecided', {n: closed.length})
              : t('conflicts.list.expandDecided', {n: closed.length}))}
              variant="secondary" onClick={() => setExpanded(v => !v)} />}
            {data.escalations && <>
              <Divider />
              <HStack gap={2} wrap="wrap">
                <Button label={risks ? t('conflicts.list.hideEscalations') : t('conflicts.list.showEscalations')} variant="secondary" onClick={() => setRisks(!risks)} />
                <Button label={t('conflicts.list.openInWiki')} variant="ghost" onClick={() => onJumpToPath('escalations.md')} />
              </HStack>
              {risks && <WikiMarkdown markdown={data.escalations} onSelectSlug={onJumpToSlug} onSelectSource={onOpenSource} />}
            </>}
          </>}
        </>)}
      </VStack>
    </LayoutContent>
  } />;
}
