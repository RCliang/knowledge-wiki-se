import { useState } from 'react';
import { Button } from '@astryxdesign/core/Button';
import { Text } from '@astryxdesign/core/Text';
import { TextArea } from '@astryxdesign/core/TextArea';
import { TextInput } from '@astryxdesign/core/TextInput';
import { Heading } from '@astryxdesign/core/Heading';
import { Grid } from '@astryxdesign/core/Grid';
import { HStack, VStack } from '@astryxdesign/core/Stack';
import { Card } from '@astryxdesign/core/Card';
import { Banner } from '@astryxdesign/core/Banner';
import { Selector } from '@astryxdesign/core/Selector';
import { Divider } from '@astryxdesign/core/Divider';
import { api, changeNames, statusNames, type ConflictsResponse, type Issue, type Status } from '../api';
import { SourceReader } from './SourceDrawer';

export function summary(item: Issue) {
  return item.text.replace(/^CONFLICT:\s*/, '').replace(/\[source:[^\]]*\]/gi, '').trim();
}

export function IssueReview({item, data, reload, jump}: {
  item: Issue; data: ConflictsResponse; reload: () => void; jump: (path: string) => void;
}) {
  const [pair, setPair] = useState([0, 1]);
  const [reason, setReason] = useState('');
  const [conclusion, setConclusion] = useState('');
  const [scope, setScope] = useState('');
  const [related, setRelated] = useState<string | null>(null);
  const missing = data.issues.filter(i => i.change === 'missing');
  const [token, setToken] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const archived = data.historical || item.change === 'removed' || item.change === 'missing';
  const last = item.history.at(-1);

  async function save(status: Status) {
    setBusy(true);
    setError('');
    try {
      await api.decide(item, data.revision, {status, reason, conclusion, scope, related_issue: related}, token);
      reload();
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(false);
    }
  }

  return <VStack gap={4}>
    <VStack gap={2}>
      <Heading level={3}>{item.topic[0] === 'legacy' ? item.slug : item.topic[1]}</Heading>
      {!item.verified && <Text size="sm" color="secondary">旧格式或缺少可验证的结构化引文，裁决前请核对下方原文。</Text>}
      <Text>{summary(item)}</Text>
      <HStack gap={1} wrap="wrap" vAlign="center">
        {item.occurrences.map(pos => <Button size="sm" variant="ghost" key={pos.path + pos.line}
          label={pos.path + ' · L' + pos.line} isDisabled={archived} onClick={() => jump(pos.path)} />)}
      </HStack>
    </VStack>
    {item.stale && <Banner status="warning" title="原证据已变化，历史处理记录仅供参考，请重新核对" />}
    {last && item.status === 'resolved' && !archived && <Banner status="success" title={'已裁决 · ' + last.conclusion}
      description={'依据 ' + last.reason + ' · 原文仍存在差异'} />}
    <Grid columns={{minWidth: 320, max: 2}} gap={3} align="start">
      {pair.map((index, side) => {
        const src = item.sources[index];
        const letter = side ? 'B' : 'A';
        return <Card key={side} variant={side ? 'blue' : 'yellow'} padding={3}>
          <VStack gap={3}>
            <Heading level={4}>{letter}　{src?.title || '缺少来源'}</Heading>
            {item.sources.length > 2 && <Selector label={'来源 ' + letter} isLabelHidden
              options={item.sources.map((s, i) => ({label: s.title, value: String(i), disabled: pair[1-side] === i}))}
              value={String(index)} onChange={v => setPair(pair.map((n, i) => i === side ? Number(v) : n))} />}
            {src && <>
              <HStack gap={2} wrap="wrap" vAlign="center">
                <Text size="sm" color="secondary">{src.doc_slug} · {src.revision_id || src.run_id?.slice(0, 8) || '本地文档'}</Text>
                {src.url && <Button label="飞书原文" size="sm" variant="ghost" href={src.url} target="_blank" rel="noopener noreferrer" />}
              </HStack>
              {archived && !src.run_id ? <Text>无历史语料快照，无法核验此版本。</Text> :
                <SourceReader compact source={src} />}
            </>}
          </VStack>
        </Card>;
      })}
    </Grid>
    {!archived && <>
      <Divider />
      <HStack hAlign="between" vAlign="center" gap={2} wrap="wrap">
        <Heading level={3}>处理议题 · {statusNames[item.status]}</Heading>
        {data.demo && <Text size="sm" color="secondary">演示裁决仅在本次浏览器会话中生效</Text>}
      </HStack>
      {item.ambiguous && <Banner status="warning" title="证据不完整或包含不同的主张组合，请补齐来源再裁决" />}
      {data.token_required && <TextInput type="password" label="维护者令牌" value={token} onChange={setToken} />}
      <HStack gap={2} wrap="wrap">
        {pair.map((n, side) => item.sources[n] && <Button key={side} size="sm" variant="secondary"
          label={side ? '采用 B 方案' : '采用 A 方案'} onClick={() => {
            const src = item.sources[n];
            setConclusion('以《' + src.title + '》为准' + (src.value ? '，采用 ' + src.value : ''));
          }} />)}
      </HStack>
      <Grid columns={{minWidth: 260, max: 2}} gap={3}>
        <TextInput label="裁决结论" placeholder="例如，未支付 30 分钟后关单" value={conclusion} onChange={setConclusion} />
        <TextInput label="适用范围" placeholder="默认适用于本议题，保存后生效" value={scope} onChange={setScope} />
      </Grid>
      <TextArea label="处理备注或裁决依据" placeholder="写明决策原因，可附上评审纪要链接" rows={2} value={reason} onChange={setReason} />
      {missing.length > 0 && <Selector label="关联本版未检出的旧议题" placeholder="可选，仅记录关联，不沿用旧裁决"
        value={related} onChange={setRelated} hasClear hasSearch
        options={missing.map(i => ({value: i.issue_id, label: summary(i)}))} />}
      {error && <Banner status="error" title={error} />}
      <HStack gap={2} wrap="wrap">
        <Button label={item.status === 'resolved' ? '更新裁决' : '保存裁决'}
          isDisabled={busy || item.ambiguous || !conclusion.trim() || !reason.trim()} onClick={() => save('resolved')} />
        {item.status === 'open' && <Button label="确认收到" variant="secondary" isDisabled={busy} onClick={() => save('acknowledged')} />}
        {item.status !== 'open' && <Button label="重新打开" variant="secondary" isDisabled={busy} onClick={() => save('open')} />}
      </HStack>
    </>}
    <Divider />
    <Heading level={3}>决策演进</Heading>
    {[...(item.publications ?? []), ...item.history].sort((a,b) => a.at.localeCompare(b.at)).map(e =>
      <VStack key={'seq' in e ? e.seq : e.revision} gap={1}>
      {'status' in e ? <>
        <Text weight="semibold">{new Date(e.at).toLocaleString()} · {e.actor} · {statusNames[e.status]}</Text>
        <Text>{[e.conclusion, e.reason, e.scope].filter(Boolean).join(' · ')}</Text>
        {e.related_evidence && <Text color="secondary">关联的旧议题 · {e.related_evidence}</Text>}
      </> : <Text weight="semibold">{e.change === 'baseline' ? '初始基线' :
        new Date(e.at).toLocaleString() + (e.rollback ? ' · 回滚 · ' : ' · ') + changeNames[e.change]}</Text>}
      <Text size="sm" color="secondary">{e.revision.slice(0, 16)} · {e.evidence}</Text>
    </VStack>)}
  </VStack>;
}
