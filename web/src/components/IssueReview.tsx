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
import { api, type ConflictsResponse, type Issue, type Status } from '../api';
import { ApiError } from '../apiError';
import { changeName, statusName } from '../labels';
import { useI18n } from '../i18n';
import { SourceReader } from './SourceDrawer';

export function summary(item: Issue) {
  return item.text.replace(/^CONFLICT:\s*/, '').replace(/\[source:[^\]]*\]/gi, '').trim();
}

export function IssueReview({item, data, reload, jump, onDecided}: {
  item: Issue; data: ConflictsResponse; reload: () => void; jump: (path: string) => void;
  /** Called once a decision is saved, so that every page showing this issue reads it again. */
  onDecided?: () => void;
}) {
  const { t, format, describeError } = useI18n();
  const [pair, setPair] = useState([0, 1]);
  const [reason, setReason] = useState('');
  const [conclusion, setConclusion] = useState('');
  const [scope, setScope] = useState('');
  const [related, setRelated] = useState<string | null>(null);
  const missing = data.issues.filter(i => i.change === 'missing');
  const [token, setToken] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ message: string; refused: boolean } | null>(null);
  const archived = data.historical || item.change === 'removed' || item.change === 'missing';
  const last = item.history.at(-1);

  async function save(status: Status) {
    setBusy(true);
    setError(null);
    try {
      await api.decide(item, data.revision, {status, reason, conclusion, scope, related_issue: related}, token);
      // Saved against the record as it was read: the list is read again, and so is whatever else
      // shows this issue. What another window saved meanwhile was never written over: that is the
      // refusal below, and the record is then read again before anyone rules on it.
      reload();
      onDecided?.();
    } catch (err) {
      // A 409 is the service saying the record moved on since it was read: the way on is to look
      // at it again, not to send the same ruling twice.
      setError({ message: describeError(err), refused: err instanceof ApiError && err.status === 409 });
    } finally {
      setBusy(false);
    }
  }

  return <VStack gap={4}>
    <VStack gap={2}>
      <Heading level={3}>{item.topic[0] === 'legacy' ? item.slug : item.topic[1]}</Heading>
      {!item.verified && <Text size="sm" color="secondary">{t('conflicts.review.unverified')}</Text>}
      <Text>{summary(item)}</Text>
      <HStack gap={1} wrap="wrap" vAlign="center">
        {item.occurrences.map(pos => <Button size="sm" variant="ghost" key={pos.path + pos.line}
          label={pos.path + t('common.misc.pairSeparator') + 'L' + pos.line} isDisabled={archived} onClick={() => jump(pos.path)} />)}
      </HStack>
    </VStack>
    {item.stale && <Banner status="warning" title={t('conflicts.review.staleBanner')} />}
    {last && item.status === 'resolved' && !archived && <Banner status="success" title={t('conflicts.review.decidedTitle', {conclusion: last.conclusion})}
      description={t('conflicts.review.decidedBasis', {reason: last.reason})} />}
    <Grid columns={{minWidth: 320, max: 2}} gap={3} align="start">
      {pair.map((index, side) => {
        const src = item.sources[index];
        const letter = side ? 'B' : 'A';
        return <Card key={side} variant={side ? 'blue' : 'yellow'} padding={3}>
          <VStack gap={3}>
            <Heading level={4}>{t('conflicts.review.sourceHeading', {letter, title: src?.title || t('conflicts.review.missingSource')})}</Heading>
            {item.sources.length > 2 && <Selector label={t('conflicts.review.sourceLetter', {letter})} isLabelHidden
              options={item.sources.map((s, i) => ({label: s.title, value: String(i), disabled: pair[1-side] === i}))}
              value={String(index)} onChange={v => setPair(pair.map((n, i) => i === side ? Number(v) : n))} />}
            {src && <>
              <HStack gap={2} wrap="wrap" vAlign="center">
                <Text size="sm" color="secondary">{src.doc_slug + t('common.misc.pairSeparator') + (src.revision_id || src.run_id?.slice(0, 8) || t('conflicts.review.localDocument'))}</Text>
                {src.url && <Button label={t('common.provider.feishuSource')} size="sm" variant="ghost" href={src.url} target="_blank" rel="noopener noreferrer" />}
              </HStack>
              {archived && !src.run_id ? <Text>{t('conflicts.review.noSnapshot')}</Text> :
                <SourceReader compact source={src} />}
            </>}
          </VStack>
        </Card>;
      })}
    </Grid>
    {!archived && <>
      <Divider />
      <HStack hAlign="between" vAlign="center" gap={2} wrap="wrap">
        <Heading level={3}>{t('conflicts.review.handleTitle', {status: statusName(item.status)})}</Heading>
        {data.demo && <Text size="sm" color="secondary">{t('conflicts.review.demoNote')}</Text>}
      </HStack>
      {item.ambiguous && <Banner status="warning" title={t('conflicts.review.ambiguousBanner')} />}
      {data.token_required && <TextInput type="password" label={t('conflicts.review.tokenLabel')} value={token} onChange={setToken} />}
      <HStack gap={2} wrap="wrap">
        {pair.map((n, side) => item.sources[n] && <Button key={side} size="sm" variant="secondary"
          label={side ? t('conflicts.review.adoptB') : t('conflicts.review.adoptA')} onClick={() => {
            const src = item.sources[n];
            setConclusion(t('conflicts.review.conclusionFromSource', {title: src.title})
              + (src.value ? t('conflicts.review.conclusionValue', {value: src.value}) : ''));
          }} />)}
      </HStack>
      <Grid columns={{minWidth: 260, max: 2}} gap={3}>
        <TextInput label={t('conflicts.review.conclusionLabel')} placeholder={t('conflicts.review.conclusionPlaceholder')} value={conclusion} onChange={setConclusion} />
        <TextInput label={t('conflicts.review.scopeLabel')} placeholder={t('conflicts.review.scopePlaceholder')} value={scope} onChange={setScope} />
      </Grid>
      <TextArea label={t('conflicts.review.reasonLabel')} placeholder={t('conflicts.review.reasonPlaceholder')} rows={2} value={reason} onChange={setReason} />
      {missing.length > 0 && <Selector label={t('conflicts.review.relatedLabel')} placeholder={t('conflicts.review.relatedPlaceholder')}
        value={related} onChange={setRelated} hasClear hasSearch
        options={missing.map(i => ({value: i.issue_id, label: summary(i)}))} />}
      {error && <Banner status={error.refused ? 'warning' : 'error'} title={error.message}
        endContent={error.refused ? <Button size="sm" variant="secondary" label={t('common.action.refresh')} onClick={reload} /> : undefined} />}
      <HStack gap={2} wrap="wrap">
        <Button label={item.status === 'resolved' ? t('conflicts.review.updateDecision') : t('conflicts.review.saveDecision')}
          isDisabled={busy || item.ambiguous || !conclusion.trim() || !reason.trim()} onClick={() => save('resolved')} />
        {item.status === 'open' && <Button label={t('conflicts.review.acknowledge')} variant="secondary" isDisabled={busy} onClick={() => save('acknowledged')} />}
        {item.status !== 'open' && <Button label={t('conflicts.review.reopen')} variant="secondary" isDisabled={busy} onClick={() => save('open')} />}
      </HStack>
    </>}
    <Divider />
    <Heading level={3}>{t('conflicts.history.title')}</Heading>
    {[...(item.publications ?? []), ...item.history].sort((a,b) => a.at.localeCompare(b.at)).map(e =>
      <VStack key={'seq' in e ? e.seq : e.revision} gap={1}>
      {'status' in e ? <>
        <Text weight="semibold">{format.dateTime(e.at) + t('common.misc.pairSeparator') + e.actor + t('common.misc.pairSeparator') + statusName(e.status)}</Text>
        <Text>{[e.conclusion, e.reason, e.scope].filter(Boolean).join(t('common.misc.pairSeparator'))}</Text>
        {e.related_evidence && <Text color="secondary">{t('conflicts.history.relatedIssue', {issue: e.related_evidence})}</Text>}
      </> : <Text weight="semibold">{e.change === 'baseline' ? t('conflicts.history.baseline') :
        format.dateTime(e.at) + t('common.misc.pairSeparator') + (e.rollback ? t('conflicts.history.rollback') + t('common.misc.pairSeparator') : '') + changeName(e.change)}</Text>}
      <Text size="sm" color="secondary">{e.revision.slice(0, 16) + t('common.misc.pairSeparator') + e.evidence}</Text>
    </VStack>)}
  </VStack>;
}
