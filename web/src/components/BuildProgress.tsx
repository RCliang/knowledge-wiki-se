import { Fragment, useEffect, useMemo, useState, type ReactNode } from 'react';
import { Badge } from '@astryxdesign/core/Badge';
import { Banner } from '@astryxdesign/core/Banner';
import { CodeBlock } from '@astryxdesign/core/CodeBlock';
import { Collapsible } from '@astryxdesign/core/Collapsible';
import { ProgressBar } from '@astryxdesign/core/ProgressBar';
import { HStack, VStack } from '@astryxdesign/core/Stack';
import { StatusDot } from '@astryxdesign/core/StatusDot';
import { Text } from '@astryxdesign/core/Text';
import type { RunDetail, StreamEvent } from '../api';
import {
  STAGES,
  brief,
  expectedTasks,
  howLong,
  progress,
  span,
  stageName,
  timeline,
  unitName,
  type StageKey,
  type StageView,
  type TaskView,
} from '../build';
import { translate, useI18n, type Locale } from '../i18n';

const LIVE = ['queued', 'running'];
const ENDED: Record<string, 'success' | 'error' | 'warning'> = {
  completed: 'success',
  failed: 'error',
  cancelled: 'warning',
  interrupted: 'warning',
};

function batchesOf(value: unknown): string[] | undefined {
  return Array.isArray(value) && value.every((name) => typeof name === 'string') ? (value as string[]) : undefined;
}

/** A part of the run that opens when it is what is going on, or when something in it did not go well,
 * and that the reader can still close. */
function Part({ active, failed, trigger, children }: {
  active: boolean;
  failed: boolean;
  trigger: ReactNode;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(active || failed);
  useEffect(() => {
    if (active || failed) setOpen(true);
  }, [active, failed]);
  return (
    <Collapsible isOpen={open} onOpenChange={setOpen} trigger={trigger}>
      {children}
    </Collapsible>
  );
}

/** One tool call: what it did on a line; what it was given, for those that give more than a place. */
function CallRow({ step, text, args, refused }: { step: number; text: string; args: unknown; refused?: string }) {
  const { t } = useI18n();
  const line = (
    <HStack gap={1.5} vAlign="center">
      <Text size="sm" color="secondary" hasTabularNumbers>{t('common.count.steps', { n: step })}</Text>
      <Text size="sm">{text}</Text>
    </HStack>
  );
  const shown = JSON.stringify(args, null, 2);
  if (args === null || typeof args !== 'object' || Object.keys(args).length <= 1) {
    return (
      <VStack gap={0.5} paddingBlock={1}>
        {line}
        {refused && <Text type="supporting">{t('build.call.notRun', { reason: refused })}</Text>}
      </VStack>
    );
  }
  return (
    <Collapsible
      defaultIsOpen={false}
      trigger={line}
    >
      <VStack gap={2} paddingBlockStart={1}>
        {refused && <Text type="supporting">{t('build.call.notRun', { reason: refused })}</Text>}
        <CodeBlock code={shown.length > 4000 ? `${shown.slice(0, 4000)}\n…` : shown} language="json" maxHeight={240} width="100%" />
      </VStack>
    </Collapsible>
  );
}

function TaskRow({ task, live }: { task: TaskView; live: boolean }) {
  const { t, locale } = useI18n();
  const facts = [
    task.attempts > 1 ? t('common.count.attempt', { n: task.attempts }) : '',
    task.seconds !== undefined ? span(task.seconds, locale) : '',
    task.calls.length > 0 ? t('common.count.toolCalls', { n: task.calls.length }) : '',
  ].filter(Boolean).join(t('common.misc.pairSeparator'));
  const refused = task.calls.filter((call) => call.ok === false).length;
  const line = (
    <HStack gap={2} vAlign="center">
      <StatusDot
        variant={task.status === 'done' ? 'success' : task.status === 'failed' ? 'error' : 'accent'}
        isPulsing={live && task.status === 'running'}
        label={task.status === 'done' ? t('common.status.done') : task.status === 'failed' ? t('common.status.notDone') : t('common.status.inProgress')}
      />
      <Text size="sm">{task.name}</Text>
      {facts && (
        <Text size="sm" color="secondary">
          {facts}
          {refused ? t('runs.progress.refusedSuffix', { n: refused }) : ''}
        </Text>
      )}
      {task.error && (
        <Text size="sm" color="secondary">
          {brief(task.error)}
        </Text>
      )}
    </HStack>
  );
  if (task.calls.length === 0 && !task.error) return <VStack paddingBlock={1}>{line}</VStack>;
  return (
    <Collapsible defaultIsOpen={task.status === 'failed'} trigger={line}>
      <VStack gap={2} paddingBlockStart={2}>
        {task.error && (
          <Banner
            status={task.status === 'failed' ? 'error' : 'warning'}
            title={task.status === 'failed' ? t('runs.progress.taskFailedTitle') : t('runs.progress.taskRetryingTitle')}
            description={task.error}
          />
        )}
        {task.calls.map((call, index) => (
          <CallRow key={index} step={call.step} text={call.text} args={call.args} refused={call.refused} />
        ))}
      </VStack>
    </Collapsible>
  );
}

function stageLine(stage: StageView, batches: string[] | undefined, locale: Locale): string {
  const going = stage.tasks.length - stage.done - stage.failed;
  const expected = expectedTasks(stage.key, batches);
  const parts = [translate(locale, 'runs.progress.doneCount', { n: stage.done })];
  if (stage.failed) parts.push(translate(locale, 'runs.progress.failedCount', { n: stage.failed }));
  if (going) parts.push(translate(locale, 'runs.progress.goingCount', { n: going }));
  if (expected !== null && expected > stage.tasks.length) {
    parts.push(translate(locale, 'runs.progress.expectedBatches', { n: expected }));
  }
  return parts.join(translate(locale, 'runs.progress.clauseSeparator'));
}

/** How far a build has got and what it did: the five stages, the tasks of each, and the calls each task made.
 * `trimmed` says the run wrote more events than are kept, and the calls of its oldest tasks are gone. */
export function BuildProgress({ detail, events, trimmed = false }: {
  detail: RunDetail;
  events: StreamEvent[];
  trimmed?: boolean;
}) {
  const { t, locale } = useI18n();
  const live = LIVE.includes(detail.status);
  // The clock of a run still going: how long it has taken is read off it.
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!live) return;
    const clock = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(clock);
  }, [live]);

  const stopped = Boolean(ENDED[detail.status]);
  const view = useMemo(() => timeline(events, stopped, locale), [events, stopped, locale]);
  const batches = batchesOf(detail.checkpoint?.batches);
  const where = progress(view, batches, detail.status, locale);
  const elapsed = howLong(detail.started_at, live ? null : detail.finished_at, now, locale);
  const here = STAGES.indexOf(view.current as StageKey);
  const total = where.expected ?? 0;
  const quiet = detail.status === 'completed' && view.stages.length === 0;
  const nothing = Boolean(detail.report?.skipped || detail.report?.metadata_only);

  return (
    <VStack gap={4}>
      <HStack gap={1.5} vAlign="center" wrap="wrap">
        {STAGES.map((stage, index) => {
          const state = detail.status === 'completed' || index < here ? 'done' : index === here ? 'current' : 'pending';
          const seen = view.stages.find((s) => s.key === stage);
          const expected = expectedTasks(stage, batches);
          // How many of its batches have ended well, once the stage has started and has more than one.
          const tally =
            seen && expected !== null && expected > 1 && seen.tasks.length > 0 ? `${seen.done}/${expected}` : '';
          return (
            <Fragment key={stage}>
              {index > 0 && <Text color="secondary">›</Text>}
              <HStack gap={1} vAlign="center">
                <StatusDot
                  variant={state === 'done' ? 'success' : state === 'current' ? (live ? 'accent' : 'error') : 'neutral'}
                  isPulsing={state === 'current' && live}
                  label={stageName(stage, locale)}
                />
                <Text size="sm" weight={state === 'pending' ? 'normal' : 'semibold'} color={state === 'pending' ? 'secondary' : 'primary'}>
                  {stageName(stage, locale)}
                </Text>
                {tally && (
                  <Text size="sm" color="secondary" hasTabularNumbers>
                    {tally}
                  </Text>
                )}
              </HStack>
            </Fragment>
          );
        })}
      </HStack>

      <VStack gap={1}>
        <ProgressBar
          label={t('runs.progress.label')}
          value={detail.status === 'completed' ? Math.max(total, 1) : where.finished}
          max={Math.max(total, 1)}
          isIndeterminate={live && where.expected === null}
          isLabelHidden
          hasValueLabel={where.expected !== null}
          formatValueLabel={() =>
            detail.status === 'completed'
              ? t('common.status.done')
              : t('runs.progress.doneOfTotal', {
                  done: where.finished,
                  count: where.expected ?? 0,
                  unit: unitName('task', where.expected ?? 0, locale),
                })}
          variant={ENDED[detail.status] ?? 'accent'}
        />
        <Text size="sm" color="secondary">
          {quiet
            ? nothing
              ? t('runs.progress.nothingToDo')
              : t('runs.progress.noEventsKept')
            : `${where.line}${
                elapsed
                  ? `${t('common.misc.pairSeparator')}${live ? t('runs.progress.elapsedSoFar') : t('runs.progress.elapsedTotal')} ${elapsed}`
                  : ''
              }`}
        </Text>
        {live && (
          <Text size="sm" color="secondary">
            {t('runs.progress.worktreeNote')}
          </Text>
        )}
      </VStack>

      <VStack gap={2}>
        <Text type="label" weight="semibold" size="sm">
          {t('runs.progress.executionTitle')}
        </Text>
        {trimmed && (
          <Text size="sm" color="secondary">
            {t('runs.progress.trimmedNote')}
          </Text>
        )}
        {view.stages.length === 0 ? (
          <Text size="sm" color="secondary">
            {live ? t('runs.progress.notStarted') : t('runs.progress.noEventsRecorded')}
          </Text>
        ) : (
          [...view.stages].reverse().map((stage) => {
            const active = stage.key === view.current && live;
            const whole = stage.tasks.length > 0 && stage.tasks.every((task) => task.status === 'done');
            return (
              <Part
                key={stage.key}
                active={active}
                failed={stage.failed > 0}
                trigger={
                  <HStack gap={2} vAlign="center">
                    <StatusDot
                      variant={stage.failed ? 'error' : active ? 'accent' : whole ? 'success' : 'neutral'}
                      isPulsing={active}
                      label={stage.name}
                    />
                    <Text type="label" weight="semibold" size="sm">
                      {stage.name}
                    </Text>
                    <Text size="sm" color="secondary">
                      {stage.key === 'finalize' || stage.tasks.length === 0
                        ? stage.key === 'finalize'
                          ? t('runs.progress.finalizeNote')
                          : live
                            ? t('runs.progress.stageIdle')
                            : t('runs.progress.stageNoBatches')
                        : stageLine(stage, batches, locale)}
                    </Text>
                  </HStack>
                }>
                {stage.tasks.length > 0 && (
                  <VStack gap={0.5} paddingBlockStart={1}>
                    {stage.tasks.map((task) => (
                      <TaskRow key={task.key} task={task} live={live} />
                    ))}
                  </VStack>
                )}
              </Part>
            );
          })
        )}
      </VStack>

      {events.length > 0 && (
        <Collapsible
          defaultIsOpen={false}
          trigger={
            <HStack gap={1.5} vAlign="center">
              <Text type="label" size="sm" weight="semibold">
                {t('runs.progress.rawEvents')}
              </Text>
              <Badge label={events.length} variant="neutral" />
            </HStack>
          }>
          <CodeBlock
            code={events.map((event) => JSON.stringify(event)).join('\n')}
            language="json"
            maxHeight={320}
            width="100%"
            title="events.jsonl"
          />
        </Collapsible>
      )}
    </VStack>
  );
}
