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
import { Section } from '@astryxdesign/core/Section';
import { List, ListItem } from '@astryxdesign/core/List';
import { Selector } from '@astryxdesign/core/Selector';
import { api, type AuditReport, type ConflictsResponse, type DemoSample, type Issue, type RuleStanding } from '../api';
import { useI18n } from '../i18n';
import { decisionLine, earlierRuling, reasonKey, reasonsOf, stateKey, titleOf } from '../rules';

export function AuditPreview({data, onOpenIssue}: {data: ConflictsResponse; onOpenIssue?: (issueId: string) => void}) {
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
  // The rule a passage is compared with. A passage the retrieval matched to exactly one issue is
  // compared with that one; otherwise the reviewer names the issue — a match is a candidate, never
  // a finding — and until then the passage waits under “association to be confirmed”.
  const [named, setNamed] = useState<Record<number, string | undefined>>({});
  const compareOf = (r: AuditReport['rows'][number], index: number): string | undefined =>
    named[index] ?? (r.rule_candidates?.length === 1 ? r.rule_candidates[0].issue_id : undefined);
  const ruleOf = (issueId: string): Issue | RuleStanding | undefined =>
    report?.rules?.[issueId] ?? data.issues.find((issue) => issue.issue_id === issueId);
  const comparable = data.issues.filter((issue) => issue.active !== false && issue.change !== 'removed' && issue.change !== 'missing');
  const unlinked = report ? report.rows.map((r, index) => ({ r, index })).filter(({ r, index }) => !compareOf(r, index)) : [];
  const compared = row && compareOf(row, selected) ? ruleOf(compareOf(row, selected)!) : undefined;
  const earlier = compared ? earlierRuling(compared) : undefined;
  const candidates = row?.rule_candidates?.map((candidate) => candidate.issue_id) ?? [];
  const options = [
    ...[...new Set([...candidates, ...comparable.map((issue) => issue.issue_id)])].map((issueId) => {
      const issue = ruleOf(issueId);
      return issue ? {
        value: issueId,
        label: `${titleOf(issue)}${candidates.includes(issueId) ? t('common.misc.pairSeparator') + t('conflicts.preview.ruleCandidate') : ''}`,
      } : null;
    }),
  ].filter((option): option is { value: string; label: string } => option !== null);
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
          {report.mode !== 'replay' && <VStack gap={2}>
            <Heading level={4}>{t('conflicts.preview.ruleCompare')}</Heading>
            <Selector label={t('conflicts.preview.rulePick')} isLabelHidden hasClear hasSearch value={compareOf(row, selected) ?? null}
              onChange={(value) => setNamed((was) => ({ ...was, [selected]: value || undefined }))}
              options={options} placeholder={t('conflicts.preview.rulePick')} />
            {compared ? <>
              {/* The way back sits beside the banner, not inside it: on the banner's blue ground a
                  button's accent colour cannot be read. */}
              <Banner status="info" title={t('conflicts.preview.ruleNotInForce')} />
              {onOpenIssue && compared.active !== false && (
                <HStack>
                  <Button size="sm" variant="secondary" label={t('conflicts.preview.ruleBackToDecision')}
                    onClick={() => onOpenIssue(compared.issue_id)} />
                </HStack>
              )}
              <Grid columns={{minWidth: 280, max: 2}} gap={3}>
                <Card variant="blue" padding={4}>
                  <VStack gap={2}>
                    <Text color="secondary" weight="semibold">{t('conflicts.preview.ruleCurrent')}</Text>
                    {/* How the issue stands, before any value: when the ruling needs review, the reason
                        is read first. */}
                    <Text size="sm" color="secondary">
                      {[t(`wiki.rule.status.${stateKey(compared)}`), ...reasonsOf(compared, false).map((reason) => t(reasonKey(reason)))]
                        .join(t('common.misc.sentenceSeparator'))}
                    </Text>
                    {compared.current_decision ? <>
                      <Heading level={4}>{decisionLine(compared.current_decision, t('wiki.rule.scopeUnspecified'))}</Heading>
                      <Text>{t('wiki.rule.basis', { reason: compared.current_decision.reason })}</Text>
                      <Text size="sm" color="secondary">
                        {t('wiki.rule.decidedBy', { actor: compared.current_decision.actor, at: format.dateTime(compared.current_decision.at) })}
                      </Text>
                    </> : <Text>{t('conflicts.preview.ruleUnsettled')}</Text>}
                    {earlier && (
                      // The latest ruling once it no longer holds: shown as history alone, never beside
                      // the draft as what is in force.
                      <Section variant="muted" padding={3}>
                        <VStack gap={1}>
                          <Text type="label" size="sm" color="secondary">{t('wiki.rule.history')}</Text>
                          <Text weight="semibold">{decisionLine(earlier, t('wiki.rule.scopeUnspecified'))}</Text>
                          <Text size="sm" color="secondary">
                            {t('wiki.rule.decidedBy', { actor: earlier.actor, at: format.dateTime(earlier.at) })}
                          </Text>
                        </VStack>
                      </Section>
                    )}
                  </VStack>
                </Card>
                <Card variant="yellow" padding={4}>
                  <VStack gap={2}>
                    <Text color="secondary" weight="semibold">{t('conflicts.preview.ruleDraft')}</Text>
                    <Heading level={4}>{row.claim}</Heading>
                    <Text size="sm" color="secondary">{reasonOf(row)}</Text>
                  </VStack>
                </Card>
              </Grid>
            </> : <Text color="secondary" size="sm">{t('conflicts.preview.rulePendingBody')}</Text>}
          </VStack>}
        </>}
      <List hasDividers>
        {report.rows.map((r, i) => <ListItem key={i} label={r.title} description={reasonOf(r)}
          endContent={<Text weight="semibold">{kinds[r.kind]}</Text>} isSelected={i === selected}
          onClick={() => setSelected(i)} />)}
      </List>
      {report.mode !== 'replay' && unlinked.length > 0 && <VStack gap={1}>
        <Text type="label" size="sm" color="secondary">
          {`${t('conflicts.preview.rulePendingTitle')}${t('common.misc.pairSeparator')}${unlinked.length}`}
        </Text>
        <List density="compact">
          {unlinked.map(({ r, index }) => <ListItem key={index} label={r.title} description={reasonOf(r)}
            isSelected={index === selected} onClick={() => setSelected(index)} />)}
        </List>
      </VStack>}
    </>}
  </VStack>;
}
