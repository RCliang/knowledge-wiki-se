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
import { useI18n } from '../i18n';
import { deliveryLine, eventShown, notificationForm } from '../integrations';

const EVENTS = ['conflict.added', 'decision.stale', 'build.failed'] as const;

/** One target's card: what it takes, how much it shows, whether it stands — the deployment's
 * own registered target, chosen among here — and how its tellings have gone of late. A test
 * telling tries it with a fiction, by the same sender as any other. */
function TargetCard({ target, version, onSaved }: { target: TargetShown; version: string; onSaved: () => void }) {
  const showToast = useToast();
  const { t, locale, describeError } = useI18n();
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
      showToast({ type: 'error', body: describeError(err) });
    } finally {
      setWorking(false);
    }
  };

  return (
    <VStack gap={2}>
      <HStack gap={2} vAlign="center">
        <Heading level={4}>{target.id}</Heading>
        <Badge label={target.type === 'feishu' ? t('integrations.notifications.typeFeishu') : 'Webhook'} variant="neutral" />
        <Badge label={enabled ? t('integrations.notifications.enabled') : t('integrations.notifications.disabled')} variant={enabled ? 'green' : 'neutral'} />
      </HStack>
      {target.problem && <Banner status="warning" title={t('integrations.notifications.problemTitle')} description={target.problem} isDismissable={false} />}
      <HStack gap={3} vAlign="center" wrap="wrap">
        {EVENTS.map((name) => (
          <CheckboxInput
            key={name}
            label={eventShown(name, locale)}
            value={events.includes(name)}
            onChange={(checked) =>
              setEvents((was) => (checked ? [...was, name] : was.filter((item) => item !== name)))}
          />
        ))}
        <select aria-label={t('integrations.notifications.detailLabel')} value={detail}
                onChange={(e) => setDetail(e.target.value as 'summary' | 'detailed')}
                style={{ padding: '6px 10px' }}>
          <option value="summary">{t('integrations.notifications.detailSummary')}</option>
          <option value="detailed">{t('integrations.notifications.detailDetailed')}</option>
        </select>
        <CheckboxInput label={t('integrations.notifications.enable')} value={enabled} onChange={setEnabled} />
      </HStack>
      <HStack gap={2}>
        <Button label={t('integrations.notifications.saveChoices')} size="sm" isDisabled={!form.targets?.length || working}
                onClick={() => run(async () => {
                  await api.saveNotifications(form);
                  showToast({ body: t('integrations.notifications.savedToast', { id: target.id }) });
                })} />
        <Button label={t('integrations.notifications.sendTest')} size="sm" variant="secondary" isDisabled={working || !enabled || !!target.problem}
                onClick={() => run(async () => {
                  const reply = await api.testNotification(target.id);
                  showToast(reply.sent ? { body: t('integrations.notifications.testSentToast', { id: target.id }) } : {
                    type: 'error', body: t('integrations.notifications.testFailedToast',
                      { reason: reply.error ?? t('integrations.notifications.unknownReason') }),
                  });
                })} />
      </HStack>
      {target.deliveries.length > 0 && (
        <VStack gap={1}>
          <Text size="sm" color="secondary">{t('integrations.notifications.recentDeliveries')}</Text>
          {target.deliveries.slice(0, 5).map((delivery) => (
            <Text key={delivery.event_id} size="sm" color="secondary">
              {deliveryLine(delivery, locale)}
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
  const { t, describeError } = useI18n();
  const [standing, setStanding] = useState<NotificationsStanding | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setStanding(await api.getNotifications());
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, [describeError]);

  useEffect(() => {
    load();
  }, [load]);

  const run = async (go: () => Promise<void>) => {
    try {
      await go();
    } catch (err) {
      showToast({ type: 'error', body: describeError(err) });
    }
  };

  if (loading) {
    return (
      <HStack hAlign="center" padding={4}>
        <Spinner label={t('integrations.notifications.loading')} />
      </HStack>
    );
  }
  if (error) {
    return <Banner status="error" title={t('integrations.notifications.loadFailed')} description={error} isDismissable onDismiss={() => setError(null)} />;
  }
  if (!standing) return null;

  return (
    <VStack gap={3}>
      <HStack gap={2} vAlign="center">
        <Heading level={3}>{t('integrations.notifications.title')}</Heading>
        <Badge label={standing.enabled ? t('integrations.notifications.on') : t('integrations.notifications.off')} variant={standing.enabled ? 'green' : 'neutral'} />
        {!standing.enabled && (
          <Button label={t('integrations.notifications.turnOn')} size="sm" variant="secondary" isLoading={loading}
                  onClick={() => run(async () => {
                    await api.saveNotifications({ version: standing.version, enabled: true });
                    await load();
                  })} />
        )}
        {standing.enabled && (
          <Button label={t('integrations.notifications.turnOff')} size="sm" variant="ghost"
                  onClick={() => run(async () => {
                    await api.saveNotifications({ version: standing.version, enabled: false });
                    await load();
                  })} />
        )}
      </HStack>
      <Text size="sm" color="secondary">
        {t('integrations.notifications.intro')}
      </Text>
      {standing.targets.length === 0 && (
        <Banner status="info" title={t('integrations.notifications.emptyTitle')}
                description={t('integrations.notifications.emptyBody')}
                isDismissable={false} />
      )}
      {standing.targets.map((target) => (
        <TargetCard key={target.id} target={target} version={standing.version} onSaved={load} />
      ))}
    </VStack>
  );
}
