import { useCallback, useEffect, useState } from 'react';
import { VStack, HStack } from '@astryxdesign/core/Stack';
import { Heading } from '@astryxdesign/core/Heading';
import { Text } from '@astryxdesign/core/Text';
import { Button } from '@astryxdesign/core/Button';
import { Badge } from '@astryxdesign/core/Badge';
import { Banner } from '@astryxdesign/core/Banner';
import { Spinner } from '@astryxdesign/core/Spinner';
import { CheckboxInput } from '@astryxdesign/core/CheckboxInput';
import { useToast } from '@astryxdesign/core/Toast';
import { api, type NotificationsStanding, type TargetShown } from '../api';
import { deliveryLine, eventShown, notificationForm } from '../integrations';

const EVENTS = ['conflict.added', 'decision.stale', 'build.failed'] as const;

/** One target's card: what it takes, how much it shows, whether it stands — the deployment's
 * own registered target, chosen among here — and how its tellings have gone of late. A test
 * telling tries it with a fiction, by the same sender as any other. */
function TargetCard({ target, version, onSaved }: { target: TargetShown; version: string; onSaved: () => void }) {
  const showToast = useToast();
  const [events, setEvents] = useState<string[]>(target.events);
  const [detail, setDetail] = useState<'summary' | 'detailed'>(target.detail);
  const [enabled, setEnabled] = useState(target.enabled);
  const [working, setWorking] = useState(false);

  useEffect(() => {
    setEvents(target.events);
    setDetail(target.detail);
    setEnabled(target.enabled);
  }, [target]);

  const was = { [target.id]: { events: target.events, detail: target.detail, enabled: target.enabled } };
  const form = notificationForm(version, [{ id: target.id, events, detail, enabled }], was);

  const run = async (go: () => Promise<void>) => {
    setWorking(true);
    try {
      await go();
      onSaved();
    } catch (err) {
      showToast({ type: 'error', body: err instanceof Error ? err.message : String(err) });
    } finally {
      setWorking(false);
    }
  };

  return (
    <VStack gap={2}>
      <HStack gap={2} vAlign="center">
        <Heading level={4}>{target.id}</Heading>
        <Badge label={target.type === 'feishu' ? '飞书私信' : 'Webhook'} variant="neutral" />
        <Badge label={enabled ? '已启用' : '已停用'} variant={enabled ? 'green' : 'neutral'} />
      </HStack>
      {target.problem && <Banner status="warning" title="该目标当前无法投递" description={target.problem} isDismissable={false} />}
      <HStack gap={3} vAlign="center" wrap="wrap">
        {EVENTS.map((name) => (
          <CheckboxInput
            key={name}
            label={eventShown(name)}
            value={events.includes(name)}
            onChange={(checked) =>
              setEvents((was) => (checked ? [...was, name] : was.filter((item) => item !== name)))}
          />
        ))}
        <select aria-label="展示范围" value={detail}
                onChange={(e) => setDetail(e.target.value as 'summary' | 'detailed')}
                style={{ padding: '6px 10px' }}>
          <option value="summary">摘要（计数与入口）</option>
          <option value="detailed">详细（最多 3 个议题）</option>
        </select>
        <CheckboxInput label="启用" value={enabled} onChange={setEnabled} />
      </HStack>
      <HStack gap={2}>
        <Button label="保存选择" size="sm" isDisabled={!form.targets?.length || working}
                onClick={() => run(async () => {
                  await api.saveNotifications(form);
                  showToast({ body: `已保存并生效：${target.id}` });
                })} />
        <Button label="发送测试通知" size="sm" variant="secondary" isDisabled={working || !enabled || !!target.problem}
                onClick={() => run(async () => {
                  const reply = await api.testNotification(target.id);
                  showToast(reply.sent ? { body: `测试通知已发送到 ${target.id}` } : {
                    type: 'error', body: `测试发送失败：${reply.error ?? '未知原因'}`,
                  });
                })} />
      </HStack>
      {target.deliveries.length > 0 && (
        <VStack gap={1}>
          <Text size="sm" color="secondary">近期投递</Text>
          {target.deliveries.slice(0, 5).map((delivery) => (
            <Text key={delivery.event_id} size="sm" color="secondary">
              {deliveryLine(delivery)}
            </Text>
          ))}
        </VStack>
      )}
    </VStack>
  );
}

/** The notifications card: the telling as the page manages it — the targets the deployment
 * registered, the choices among them, and what came of the tellings. Nothing a target is
 * reached with is the page's to see. */
export function NotificationsPanel() {
  const showToast = useToast();
  const [standing, setStanding] = useState<NotificationsStanding | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setStanding(await api.getNotifications());
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const run = async (go: () => Promise<void>) => {
    try {
      await go();
    } catch (err) {
      showToast({ type: 'error', body: err instanceof Error ? err.message : String(err) });
    }
  };

  if (loading) {
    return (
      <HStack hAlign="center" padding={4}>
        <Spinner label="加载通知设置..." />
      </HStack>
    );
  }
  if (error) {
    return <Banner status="error" title="无法读取通知设置" description={error} isDismissable onDismiss={() => setError(null)} />;
  }
  if (!standing) return null;

  return (
    <VStack gap={3}>
      <HStack gap={2} vAlign="center">
        <Heading level={3}>事件通知</Heading>
        <Badge label={standing.enabled ? '已开启' : '已关闭'} variant={standing.enabled ? 'green' : 'neutral'} />
        {!standing.enabled && (
          <Button label="开启通知" size="sm" variant="secondary" isLoading={loading}
                  onClick={() => run(async () => {
                    await api.saveNotifications({ version: standing.version, enabled: true });
                    await load();
                  })} />
        )}
        {standing.enabled && (
          <Button label="关闭通知" size="sm" variant="ghost"
                  onClick={() => run(async () => {
                    await api.saveNotifications({ version: standing.version, enabled: false });
                    await load();
                  })} />
        )}
      </HStack>
      <Text size="sm" color="secondary">
        知识库发布后的新增冲突、待复核裁决与构建失败，会按下面的订阅主动告知维护者：飞书私信卡片或签名
        Webhook。目标与凭据在部署侧的配置中登记，这里只做选择；发送不经过模型。
      </Text>
      {standing.targets.length === 0 && (
        <Banner status="info" title="还没有已登记的通知目标"
                description="在 config.yaml 的 notifications.targets 中登记目标（类型、凭据的环境变量名、订阅事件），保存后即可在这里选择和测试。"
                isDismissable={false} />
      )}
      {standing.targets.map((target) => (
        <TargetCard key={target.id} target={target} version={standing.version} onSaved={load} />
      ))}
    </VStack>
  );
}
