import { useEffect, useRef, useState } from 'react';
import { Button } from '@astryxdesign/core/Button';
import { Text } from '@astryxdesign/core/Text';
import { TextArea } from '@astryxdesign/core/TextArea';
import { FileInput } from '@astryxdesign/core/FileInput';
import { Heading } from '@astryxdesign/core/Heading';
import { Grid } from '@astryxdesign/core/Grid';
import { HStack, VStack } from '@astryxdesign/core/Stack';
import { Card } from '@astryxdesign/core/Card';
import { Banner } from '@astryxdesign/core/Banner';
import { List, ListItem } from '@astryxdesign/core/List';
import { api, type AuditReport, type ConflictsResponse, type DemoSample } from '../api';
import { useI18n } from '../i18n';

export function AuditPreview({data}: {data: ConflictsResponse}) {
  const { t, format, describeError, describeCode, locale } = useI18n();
  const kinds = {new: t('conflicts.preview.kind.new'), existing: t('conflicts.preview.kind.existing'),
    consistent: t('conflicts.preview.kind.consistent'), change: t('conflicts.preview.kind.change'),
    unknown: t('conflicts.preview.kind.unknown')};
  const modes = {replay: t('conflicts.preview.mode.replay'), retrieval: t('conflicts.preview.mode.retrieval'),
    model: t('conflicts.preview.mode.model')};
  // Under the built-in demo each language tries its own sample first; the other stays one click away.
  const samples: [DemoSample, 'conflicts.preview.trySample' | 'conflicts.preview.tryOtherSample'][] =
    locale === 'en' ? [['reading', 'conflicts.preview.trySample'], ['engineering', 'conflicts.preview.tryOtherSample']]
      : [['engineering', 'conflicts.preview.trySample'], ['reading', 'conflicts.preview.tryOtherSample']];
  // What the service says of a passage itself is said in the reader's language; what a model wrote is kept.
  const reasonOf = (r: AuditReport['rows'][number]) => r.reason_code ? describeCode(r.reason_code, null, r.reason) : r.reason;
  const [draft, setDraft] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [report, setReport] = useState<AuditReport>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const [selected, setSelected] = useState(0);
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);

  function edit(value: string) {
    controller.current?.abort();
    setBusy(false);
    setReport(undefined);
    setDraft(value);
    setError('');
    setCopied(false);
  }

  async function run(replay = false, retrieve = false, sample?: DemoSample) {
    const text = sample ? '' : replay ? data.sample : draft;
    if (replay || sample) setFile(null);
    edit(text);
    setBusy(true);
    const c = new AbortController();
    controller.current = c;
    try {
      const result = sample ? await api.sampleReplay(sample, c.signal)
        : await api.preview(text, replay, retrieve, c.signal);
      if (!c.signal.aborted) {
        if (sample) setDraft(result.sample ?? '');
        setSelected(0);
        setReport(result);
      }
    } catch (err) {
      if (!c.signal.aborted) setError(describeError(err));
    } finally {
      if (!c.signal.aborted) setBusy(false);
    }
  }

  async function copy() {
    if (!report) return;
    const lines = report.rows.map(row => [
      kinds[row.kind] + t('common.misc.pairSeparator') + row.claim, reasonOf(row),
      ...row.sources.map(src => src.title + ' L' + src.source_line + ' — ' + src.quote),
    ].join('\n'));
    try {
      await navigator.clipboard.writeText([modes[report.mode], report.revision, ...lines].join('\n\n'));
      setCopied(true);
    } catch {
      setError(t('common.misc.copyFailed'));
    }
  }

  const row = report?.rows[selected];
  return <VStack gap={4}>
    <HStack hAlign="between" wrap="wrap" vAlign="center" gap={2}>
      <Heading level={3}>{t('conflicts.preview.title')}</Heading>
      {data.demo && <HStack gap={2} wrap="wrap">
        {samples.filter(([name]) => name !== 'engineering' || !data.decision_version).map(([name, key]) =>
          <Button key={name} label={t(key)} variant="secondary" onClick={() => run(true, false, name)} />)}
      </HStack>}
    </HStack>
    {data.demo && <Text color="secondary" size="sm">{t('conflicts.preview.sampleNote')}</Text>}
    <TextArea label={t('conflicts.preview.draftLabel')} placeholder={t('conflicts.preview.draftPlaceholder')} rows={4}
      value={draft} onChange={v => {setFile(null); edit(v);}} />
    <FileInput label={t('conflicts.preview.fileLabel')} isLabelHidden placeholder={t('conflicts.preview.filePlaceholder')} accept=".md,.txt,.markdown"
      maxSize={120000} value={file} onChange={async value => {
        const f = Array.isArray(value) ? value[0] : value;
        setFile(f);
        edit('');
        if (f) {
          try { edit(await f.text()); } catch { setError(t('conflicts.preview.fileReadFailed')); }
        }
      }} />
    <Text color="secondary" size="sm">{t('conflicts.preview.explain')}</Text>
    <HStack gap={2} wrap="wrap" vAlign="center">
      <Button label={busy ? t('conflicts.preview.checking') : t('conflicts.preview.check')} isDisabled={busy || !draft.trim() || draft.length > 30000} onClick={() => run()} />
      <Button label={t('conflicts.preview.retrieveOnly')} variant="secondary" isDisabled={busy || !draft.trim() || draft.length > 30000} onClick={() => run(false, true)} />
      {busy && <Button label={t('common.action.cancel')} variant="ghost" onClick={() => edit(draft)} />}
      {report && <Button label={copied ? t('common.action.copied') : t('conflicts.preview.copyReview')} variant="secondary" onClick={copy} />}
    </HStack>
    {error && <Banner status="error" title={error} />}
    {report && <>
      <Banner status={report.mode === 'retrieval' ? 'warning' : 'info'} title={modes[report.mode]}
        description={t('conflicts.preview.reportSummary', {checked: format.number(report.checked), unchecked: format.number(report.unchecked),
          skipped: format.number(report.skipped), revision: report.revision.slice(0, 16), version: format.number(report.decision_version)})} />
      {row && <>
        <Heading level={3}>{row.title}</Heading>
        <Grid columns={{minWidth: 280, max: 2}} gap={3}>
          <Card variant="yellow" padding={4}>
            <VStack gap={3}><Text color="secondary" weight="semibold">{t('conflicts.preview.sideADraft')}</Text>
              <Heading level={4}>{row.claim}</Heading><Text>{reasonOf(row)}</Text></VStack>
          </Card>
          <Card variant="blue" padding={4}>
            <VStack gap={3}><Text color="secondary" weight="semibold">{t('conflicts.preview.sideBPublished')}</Text>
              {!row.sources.length && <Text>{t('conflicts.preview.noSources')}</Text>}
              {row.sources.map(src => <VStack key={src.doc_slug + ':' + src.source_line} gap={1}>
                <Text color="secondary" size="sm">{src.title + t('common.misc.pairSeparator') + t('common.misc.line', {n: src.source_line ?? ''})}</Text>
                <Text weight="semibold">{src.quote}</Text>
              </VStack>)}
            </VStack>
          </Card>
        </Grid>
      </>}
      <List hasDividers>
        {report.rows.map((r, i) => <ListItem key={i} label={r.title} description={reasonOf(r)}
          endContent={<Text weight="semibold">{kinds[r.kind]}</Text>} isSelected={i === selected}
          onClick={() => setSelected(i)} />)}
      </List>
    </>}
  </VStack>;
}
