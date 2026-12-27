import { useEffect, useMemo, useRef, useState } from 'react';
import { VStack, HStack } from '@astryxdesign/core/Stack';
import { Text } from '@astryxdesign/core/Text';
import { Button } from '@astryxdesign/core/Button';
import { Card } from '@astryxdesign/core/Card';
import { Grid } from '@astryxdesign/core/Grid';
import { Banner } from '@astryxdesign/core/Banner';
import { Collapsible } from '@astryxdesign/core/Collapsible';
import { Divider } from '@astryxdesign/core/Divider';
import { Section } from '@astryxdesign/core/Section';
import { Icon } from '@astryxdesign/core/Icon';
import { DocumentTextIcon } from '@heroicons/react/24/outline';
import type { CurrentDecision, DemoSample, Issue, SourceRef } from '../api';
import { useI18n } from '../i18n';
import {
  decisionLine,
  reasonKey,
  reasonsOf,
  rulesUnavailable,
  sortRules,
  stateKey,
  titleOf,
  type ShownRule,
} from '../rules';

/** The rule summary that sits under a page's title and before its body: for each issue standing on
 * the page, the decision in force with its scope, grounds, who ruled and when, what the sources
 * say, and — first of all — whatever waits to be reviewed. Drawn only from what the service sent:
 * when it sent nothing about a page's conflicts, the page says so and offers to ask again, and never
 * infers that they are settled or absent. A page with no issues shows nothing here. */
export function RuleSummary({
  issues,
  hasConflicts,
  focusId = null,
  locateId = null,
  sample,
  onRetry,
  onOpenSource,
  onOpenIssue,
  onCheckDocument,
}: {
  /** The issues on the page as the service sent them; undefined when it sent none. */
  issues: Issue[] | undefined;
  /** True when the page's own text holds conflicts: told nothing about them, the page says so. */
  hasConflicts: boolean;
  /** The issue a search hit pointed at: open by default. */
  focusId?: string | null;
  /** The issue the reader asked to see from within the page's body: opened and brought into view. */
  locateId?: string | null;
  /** A source read from a sample stays on that sample. */
  sample?: DemoSample;
  /** Asks the service again for the page; when it cannot be asked, the banner says so alone. */
  onRetry?: () => void;
  onOpenSource: (source: SourceRef) => void;
  onOpenIssue?: (issueId: string) => void;
  onCheckDocument?: () => void;
}) {
  const { t } = useI18n();
  const rules = useMemo(() => sortRules(issues), [issues]);
  const unavailable = rulesUnavailable(issues, hasConflicts);
  const [opened, setOpened] = useState<ReadonlySet<string>>(new Set());
  const root = useRef<HTMLDivElement | null>(null);
  // Open by default: the issue the reader was led to, else the first of those waiting — a review
  // before an undecided one.
  const first = focusId && rules.some((rule) => rule.issue.issue_id === focusId) ? focusId : rules[0]?.issue.issue_id;

  useEffect(() => {
    if (!locateId) return;
    setOpened((was) => (was.has(locateId) ? was : new Set(was).add(locateId)));
    root.current?.querySelector(`[data-kwiki-rule="${locateId}"]`)?.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }, [locateId]);

  if (rules.length === 0 && !unavailable) return null;
  const isOpen = (id: string) => opened.has(id) || id === first;
  const toggle = (id: string, open: boolean) =>
    setOpened((was) => {
      const next = new Set(was);
      if (open) next.add(id);
      else next.delete(id);
      return next;
    });

  return (
    <VStack ref={root} gap={3} data-kwiki-rules="">
      {unavailable && (
        <Banner
          status="warning"
          title={t('wiki.rule.unavailable')}
          description={t('wiki.rule.unavailableBody')}
          endContent={onRetry ? <Button size="sm" variant="secondary" label={t('common.action.retry')} onClick={onRetry} /> : undefined}
        />
      )}
      {rules.length > 0 && <Text type="label" size="sm" color="secondary">{t('wiki.rule.summaryTitle')}</Text>}
      {rules.map((rule) => (
        <VStack key={rule.issue.issue_id} data-kwiki-rule={rule.issue.issue_id}>
          <RuleItem
            rule={rule}
            isOpen={isOpen(rule.issue.issue_id)}
            onOpenChange={(open) => toggle(rule.issue.issue_id, open)}
            sample={sample}
            onOpenSource={onOpenSource}
            onOpenIssue={onOpenIssue}
            onCheckDocument={onCheckDocument}
          />
        </VStack>
      ))}
    </VStack>
  );
}

function RuleItem({
  rule,
  isOpen,
  onOpenChange,
  sample,
  onOpenSource,
  onOpenIssue,
  onCheckDocument,
}: {
  rule: ShownRule;
  isOpen: boolean;
  onOpenChange: (open: boolean) => void;
  sample?: DemoSample;
  onOpenSource: (source: SourceRef) => void;
  onOpenIssue?: (issueId: string) => void;
  onCheckDocument?: () => void;
}) {
  const { t, format } = useI18n();
  const { issue, state } = rule;
  const decision = issue.current_decision ?? null;
  // What stands in the way of applying a decision, as the page says it: a page asks about no scope,
  // says that nothing is concluded where it says so, and says how the evidence stands on its own
  // line below — so those are left out here.
  const reasons = reasonsOf(issue, false)
    .filter((reason) => reason !== 'unresolved' && !reason.startsWith('evidence_'))
    .map((reason) => t(reasonKey(reason)));
  const said = reasons.join(t('common.misc.sentenceSeparator'));
  const when = (at: string) => format.dateTime(at);
  // The latest ruling on record, when there is one: what is in force, or — once it no longer is —
  // history, shown only as such.
  const ruled = [...(issue.history ?? [])].reverse().find((entry) => entry.status === 'resolved') ?? null;
  const history = ruled && !(state === 'resolved' && decision) ? ruled : null;
  const more = (issue.history?.length ?? 0) > (history ? 1 : 0);

  return (
    <Collapsible isOpen={isOpen} onOpenChange={onOpenChange}
      trigger={
        <HStack gap={2} vAlign="center" wrap="wrap">
          <Text weight="semibold">{titleOf(issue)}</Text>
          <Text type="label" size="sm">{t(`wiki.rule.status.${stateKey(issue)}`)}</Text>
          {state === 'resolved' && decision && (
            <Text size="sm">{decisionLine(decision, t('wiki.rule.scopeUnspecified'))}</Text>
          )}
        </HStack>
      }>
      <VStack gap={3} paddingBlockStart={2}>
        {state === 'review' && <Banner status="warning" title={t('wiki.rule.reviewFirst')} description={said} />}
        {state === 'inactive' && <Text color="secondary">{said}</Text>}
        {state === 'unresolved' && <Text>{said ? `${t('wiki.rule.noConclusion')} ${said}` : t('wiki.rule.noConclusion')}</Text>}
        {state === 'resolved' && decision && <Ruling decision={decision} />}
        {state === 'resolved' && said && <Text size="sm">{said}</Text>}

        {history && (
          <Section variant="muted" padding={3}>
            <VStack gap={1}>
              <Text type="label" size="sm" color="secondary">{t('wiki.rule.history')}</Text>
              <Text weight="semibold">{decisionLine(history, t('wiki.rule.scopeUnspecified'))}</Text>
              <Text size="sm" color="secondary">{t('wiki.rule.decidedBy', { actor: history.actor, at: when(history.at) })}</Text>
            </VStack>
          </Section>
        )}

        <Sources issue={issue} sample={sample} onOpenSource={onOpenSource} />
        {issue.active !== false && issue.evidence_status === 'pending' && (
          <Text size="sm">{t('wiki.rule.evidencePending')}</Text>
        )}
        {issue.active !== false && issue.evidence_status === 'unknown' && (
          <Text size="sm">{t('wiki.rule.evidenceUnknown')}</Text>
        )}
        {issue.occurrences?.length > 0 && (
          <Text size="sm" color="secondary">
            {t('wiki.rule.occurrences', {
              places: issue.occurrences.map((place) => `${place.path} L${place.line}`).join(t('common.misc.listSeparator')),
            })}
          </Text>
        )}

        {more && (
          <Collapsible
            defaultIsOpen={false}
            trigger={
              <Text type="label" size="sm">
                {t('wiki.rule.historyOf')}
              </Text>
            }
          >
            <VStack gap={1} paddingBlockStart={1}>
              {(issue.history ?? []).map((entry) => (
                <Text key={entry.seq} size="sm">
                  {`${when(entry.at)} ${t('common.misc.pairSeparator')} ${entry.actor} ${t('common.misc.pairSeparator')} ${entry.conclusion || t(`common.issueStatus.${entry.status}`)}`}
                </Text>
              ))}
            </VStack>
          </Collapsible>
        )}

        <HStack gap={2} wrap="wrap" vAlign="center">
          {onOpenIssue && issue.active !== false && (
            <Button size="sm" variant="secondary" label={t('wiki.rule.viewDecision')} onClick={() => onOpenIssue(issue.issue_id)} />
          )}
          {onCheckDocument && (
            <Button size="sm" variant="ghost" label={t('wiki.rule.checkDocument')} onClick={onCheckDocument} />
          )}
        </HStack>
      </VStack>
    </Collapsible>
  );
}

/** A decision in force: conclusion and the scope it named at one level, the grounds, who ruled and
 * when, what is still to be checked, and the line a ruling does not cross. */
function Ruling({ decision }: { decision: CurrentDecision }) {
  const { t, format } = useI18n();
  return (
    <VStack gap={3}>
      <VStack gap={1}>
        <HStack gap={1.5} wrap="wrap" vAlign="center">
          <Text weight="semibold">{decision.scope.trim() || t('wiki.rule.scopeUnspecified')}</Text>
          <Text>·</Text>
          <Text weight="semibold">{decision.conclusion}</Text>
        </HStack>
        <Text>{t('wiki.rule.basis', { reason: decision.reason })}</Text>
        <Text size="sm" color="secondary">{t('wiki.rule.decidedBy', { actor: decision.actor, at: format.dateTime(decision.at) })}</Text>
      </VStack>
      <Text size="sm" color="secondary">{t('wiki.rule.boundary')}</Text>
    </VStack>
  );
}

/** What each source says and where: the line of the original document, marked as estimated when the
 * audit could only estimate it, and the way to read it in place. */
function Sources({
  issue,
  sample,
  onOpenSource,
}: {
  issue: Issue;
  sample?: DemoSample;
  onOpenSource: (source: SourceRef) => void;
}) {
  const { t } = useI18n();
  if (!issue.sources?.length) return null;
  return (
    <VStack gap={2}>
      <Text type="label" size="sm">{t('wiki.rule.original')}</Text>
      <Grid columns={{ minWidth: 240, max: 2 }} gap={3}>
        {issue.sources.map((source, index) => {
          const title = source.title || source.doc_slug;
          const value = source.value ?? source.quote ?? '';
          // What the source says and where; with neither a line nor a wording, that it could not be placed.
          const said = value
            ? source.source_line
              ? t(source.approximate ? 'wiki.rule.sourceWritesApprox' : 'wiki.rule.sourceWrites', { title, n: source.source_line, value })
              : value
            : !source.source_line ? t('wiki.rule.sourceNoLine', { title }) : null;
          return (
            <Card key={`${source.doc_slug}:${index}`} variant={index % 2 ? 'blue' : 'yellow'} padding={3}>
              <VStack gap={2}>
                {said && <Text size="sm">{said}</Text>}
                <HStack gap={1} wrap="wrap" vAlign="center">
                  {/* The document is named on the line above; the button keeps its name for readers
                      of the accessible name and the tooltip alone, so a long file name does not
                      crowd the card. */}
                  <Button
                    size="sm"
                    variant="secondary"
                    icon={<Icon icon={DocumentTextIcon} size="sm" />}
                    label={t('wiki.rule.viewSource', { title })}
                    tooltip={t('wiki.rule.viewSource', { title })}
                    onClick={() => onOpenSource({ ...source, sample, passage: true })}
                  >
                    {t('wiki.rule.viewSourceShort')}
                  </Button>
                </HStack>
              </VStack>
            </Card>
          );
        })}
      </Grid>
    </VStack>
  );
}
