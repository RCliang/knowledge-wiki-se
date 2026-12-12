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
  timeline,
  type StageView,
  type TaskView,
} from '../build';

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
  const line = (
    <HStack gap={1.5} vAlign="center">
      <Text size="sm" color="secondary" hasTabularNumbers>{`第 ${step} 步`}</Text>
      <Text size="sm">{text}</Text>
    </HStack>
  );
  const shown = JSON.stringify(args, null, 2);
  if (args === null || typeof args !== 'object' || Object.keys(args).length <= 1) {
    return (
      <VStack gap={0.5} paddingBlock={1}>
        {line}
        {refused && <Text type="supporting">{`没有执行：${refused}`}</Text>}
      </VStack>
    );
  }
  return (
    <Collapsible
      defaultIsOpen={false}
      trigger={line}
    >
      <VStack gap={2} paddingBlockStart={1}>
        {refused && <Text type="supporting">{`没有执行：${refused}`}</Text>}
        <CodeBlock code={shown.length > 4000 ? `${shown.slice(0, 4000)}\n…` : shown} language="json" maxHeight={240} width="100%" />
      </VStack>
    </Collapsible>
  );
}

function TaskRow({ task, live }: { task: TaskView; live: boolean }) {
  const facts = [
    task.attempts > 1 ? `第 ${task.attempts} 次尝试` : '',
    task.seconds !== undefined ? span(task.seconds) : '',
    task.calls.length > 0 ? `${task.calls.length} 次工具调用` : '',
  ].filter(Boolean).join(' · ');
  const refused = task.calls.filter((call) => call.ok === false).length;
  const line = (
    <HStack gap={2} vAlign="center">
      <StatusDot
        variant={task.status === 'done' ? 'success' : task.status === 'failed' ? 'error' : 'accent'}
        isPulsing={live && task.status === 'running'}
        label={task.status === 'done' ? '完成' : task.status === 'failed' ? '没有完成' : '进行中'}
      />
      <Text size="sm">{task.name}</Text>
      {facts && (
        <Text size="sm" color="secondary">
          {facts}
          {refused ? `，其中 ${refused} 次被拒绝` : ''}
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
            title={task.status === 'failed' ? '没有完成，这一批的结果不计入' : '上一次尝试没有计入，正在重试'}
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

function stageLine(stage: StageView, batches: string[] | undefined): string {
  const going = stage.tasks.length - stage.done - stage.failed;
  const expected = expectedTasks(stage.key, batches);
  const parts = [`${stage.done} 完成`];
  if (stage.failed) parts.push(`${stage.failed} 没有完成`);
  if (going) parts.push(`${going} 进行中`);
  if (expected !== null && expected > stage.tasks.length) parts.push(`共 ${expected} 批`);
  return parts.join('，');
}

/** How far a build has got and what it did: the five stages, the tasks of each, and the calls each task made.
 * `trimmed` says the run wrote more events than are kept, and the calls of its oldest tasks are gone. */
export function BuildProgress({ detail, events, trimmed = false }: {
  detail: RunDetail;
  events: StreamEvent[];
  trimmed?: boolean;
}) {
  const live = LIVE.includes(detail.status);
  // The clock of a run still going: how long it has taken is read off it.
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!live) return;
    const clock = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(clock);
  }, [live]);

  const stopped = Boolean(ENDED[detail.status]);
  const view = useMemo(() => timeline(events, stopped), [events, stopped]);
  const batches = batchesOf(detail.checkpoint?.batches);
  const where = progress(view, batches, detail.status);
  const elapsed = howLong(detail.started_at, live ? null : detail.finished_at, now);
  const here = STAGES.findIndex((stage) => stage.key === view.current);
  const total = where.expected ?? 0;
  const quiet = detail.status === 'completed' && view.stages.length === 0;
  const nothing = Boolean(detail.report?.skipped || detail.report?.metadata_only);

  return (
    <VStack gap={4}>
      <HStack gap={1.5} vAlign="center" wrap="wrap">
        {STAGES.map((stage, index) => {
          const state = detail.status === 'completed' || index < here ? 'done' : index === here ? 'current' : 'pending';
          const seen = view.stages.find((s) => s.key === stage.key);
          const expected = expectedTasks(stage.key, batches);
          // How many of its batches have ended well, once the stage has started and has more than one.
          const tally =
            seen && expected !== null && expected > 1 && seen.tasks.length > 0 ? `${seen.done}/${expected}` : '';
          return (
            <Fragment key={stage.key}>
              {index > 0 && <Text color="secondary">›</Text>}
              <HStack gap={1} vAlign="center">
                <StatusDot
                  variant={state === 'done' ? 'success' : state === 'current' ? (live ? 'accent' : 'error') : 'neutral'}
                  isPulsing={state === 'current' && live}
                  label={stage.name}
                />
                <Text size="sm" weight={state === 'pending' ? 'normal' : 'semibold'} color={state === 'pending' ? 'secondary' : 'primary'}>
                  {stage.name}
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
          label="构建进度"
          value={detail.status === 'completed' ? Math.max(total, 1) : where.finished}
          max={Math.max(total, 1)}
          isIndeterminate={live && where.expected === null}
          isLabelHidden
          hasValueLabel={where.expected !== null}
          formatValueLabel={() => (detail.status === 'completed' ? '完成' : `${where.finished} / ${where.expected} 个任务`)}
          variant={ENDED[detail.status] ?? 'accent'}
        />
        <Text size="sm" color="secondary">
          {quiet
            ? nothing
              ? '已完成：没有需要处理的变动，没有调用模型。'
              : '已完成。这次运行的事件记录已经不在了。'
            : `${where.line}${elapsed ? ` · ${live ? '已用' : '用时'} ${elapsed}` : ''}`}
        </Text>
        {live && (
          <Text size="sm" color="secondary">
            在独立的 git worktree 里执行，不影响线上问答。
          </Text>
        )}
      </VStack>

      <VStack gap={2}>
        <Text type="label" weight="semibold" size="sm">
          执行过程
        </Text>
        {trimmed && (
          <Text size="sm" color="secondary">
            这次运行的事件很多：较早任务的工具调用明细没有保留；到了哪个阶段、每一批的结果不受影响。
          </Text>
        )}
        {view.stages.length === 0 ? (
          <Text size="sm" color="secondary">
            {live ? '还没有开始任何任务。' : '这次运行没有留下事件记录。'}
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
                          ? '检查知识库并发布，不调用模型'
                          : live
                            ? '还没有开始任务'
                            : '这一阶段没有要处理的批次'
                        : stageLine(stage, batches)}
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
                原始事件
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
