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
import { api, changeNames, statusNames, type Change, type ConflictsResponse, type Issue, type SourceRef } from '../api';
import { WikiMarkdown } from '../components/WikiMarkdown';
import { IssueReview, summary } from '../components/IssueReview';
import { AuditPreview } from '../components/AuditPreview';

const changes = Object.keys(changeNames) as Change[];
const current = (item: Issue) => item.change !== 'removed' && item.change !== 'missing';

export function ConflictsPage({isHidden, selection, select, onJumpToPath, onJumpToSlug, onOpenSource}: {
  isHidden: boolean;
  selection?: string;
  select: (selection?: string) => void;
  onJumpToPath: (path: string) => void;
  onJumpToSlug: (slug: string) => void;
  onOpenSource: (source: SourceRef) => void;
}) {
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
    }).catch(e => { if (active) setError(String(e)); });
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
        <Heading level={2}>{mode === 'preview' ? '文档冲突体检' : id ? '原文对照与裁决' : '冲突与风险中心'}</Heading>
        <HStack gap={2} wrap="wrap">
          {(mode !== 'all' || id || base) && <Button label={id ? '返回清单' : '全部议题'} variant="secondary"
            onClick={() => select(id ? address(mode) : undefined)} />}
          {mode !== 'preview' && <Button label="刷新" size="sm" variant="ghost" onClick={reload} />}
          {mode !== 'preview' && !id && <Button label="检查一份新文档" onClick={() => select('preview')} />}
        </HStack>
      </HStack>
    </LayoutHeader>
  } content={
    <LayoutContent padding={5} key={selection}>
      <VStack gap={4} maxWidth={1180}>
        {error && <Banner status="error" title="加载失败" description={error} />}
        {!data && !error && <Spinner label="读取审计记录…" />}
        {data && (mode === 'preview' ? <AuditPreview data={data} /> : <>
          {data.historical && <Banner status="info" title={'历史发布 · ' + data.revision.slice(4, 14)} description="仅查看当时的证据，不能修改裁决。" />}
          {id ? detail ? <IssueReview key={id + ':' + detail.seq} data={data} item={detail} reload={reload} jump={onJumpToPath} />
            : <Banner status="warning" title="该版本中没有此议题" /> : <>
            <VStack gap={2}>
              <Heading level={3}>{data.historical ? '发布差异' : '待处理与已确认 ' + active.filter(i => i.status !== 'resolved').length + ' 项'}</Heading>
              <Text color="secondary" size="sm">{data.rollback ? '回滚后重新核对' : data.base_revision ? '本次发布' : '初始基线 · 暂无上版可比较'}
                {'　'}{data.revision.slice(0, 15)} · {data.issue_count} 个议题
                {!data.historical && ' · ' + data.count + ' 处引用'}</Text>
              <HStack gap={2} wrap="wrap">
                <Button label="全部现存" variant={mode === 'all' ? 'primary' : 'secondary'} onClick={() => select(address('all'))} />
                {changes.map(key => <Button key={key} label={changeNames[key] + ' ' + data.summary[key]}
                  variant={mode === key ? 'primary' : 'secondary'} onClick={() => select(address(key))} />)}
              </HStack>
            </VStack>
            <Grid columns={{minWidth: 190, max: 3}} gap={3}>
              <Selector label="实体类型" placeholder="全部类型" hasClear value={entity} onChange={setEntity}
                options={Array.from(new Set(issues.flatMap(i => i.entity_type ? [i.entity_type] : [])))} />
              <Selector label="来源文档" placeholder="全部来源" hasSearch hasClear value={source} onChange={setSource}
                options={Array.from(docs, ([value,label]) => ({value, label}))} />
              {!data.historical && <Selector label="处理状态" placeholder="全部状态" hasClear value={status} onChange={setStatus}
                options={Object.entries(statusNames).map(([value,label]) => ({value,label}))} />}
            </Grid>
            <HStack hAlign="between" vAlign="center">
              <Text weight="semibold">符合条件 {visible.length} 项</Text>
              <Button label="清空筛选" size="sm" variant="ghost" onClick={reset} />
            </HStack>
            {rows.length > 0 && <List hasDividers>
              {rows.map(item => <ListItem key={item.issue_id}
                label={summary(item)}
                description={[item.slug, item.entity_type, item.sources.length + ' 份来源', item.occurrences.length + ' 处引用',
                  item.change && changeNames[item.change], item.ambiguous && '待核对'].filter(Boolean).join(' · ')}
                endContent={<Text color="accent" weight="semibold">{!current(item) || data.historical ? '查看证据' :
                  item.stale ? '待复核' : statusNames[item.status]} ›</Text>}
                onClick={() => select(mode + '/' + (base || 'live') + '/' + item.issue_id)} />)}
            </List>}
            {!visible.length && <Text color="secondary">没有符合条件的议题。</Text>}
            {closed.length > 0 && status !== 'resolved' && <Button label={(expanded ? '收起' : '展开') + '已裁决 ' + closed.length + ' 项'}
              variant="secondary" onClick={() => setExpanded(v => !v)} />}
            {data.escalations && <>
              <Divider />
              <HStack gap={2} wrap="wrap">
                <Button label={risks ? '收起风险清单' : '查看优先级风险清单'} variant="secondary" onClick={() => setRisks(!risks)} />
                <Button label="在知识库中打开" variant="ghost" onClick={() => onJumpToPath('escalations.md')} />
              </HStack>
              {risks && <WikiMarkdown markdown={data.escalations} onSelectSlug={onJumpToSlug} onSelectSource={onOpenSource} />}
            </>}
          </>}
        </>)}
      </VStack>
    </LayoutContent>
  } />;
}
