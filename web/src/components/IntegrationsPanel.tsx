import { useCallback, useEffect, useState } from 'react';
import { VStack, HStack } from '@astryxdesign/core/Stack';
import { Heading } from '@astryxdesign/core/Heading';
import { Text } from '@astryxdesign/core/Text';
import { Button } from '@astryxdesign/core/Button';
import { Badge } from '@astryxdesign/core/Badge';
import { Banner } from '@astryxdesign/core/Banner';
import { Spinner } from '@astryxdesign/core/Spinner';
import { useToast } from '@astryxdesign/core/Toast';
import { TextArea } from '@astryxdesign/core/TextArea';
import { CheckboxInput } from '@astryxdesign/core/CheckboxInput';
import { api, type ChannelStanding, type IntegrationsDetail, type McpStanding } from '../api';
import { useI18n } from '../i18n';
import { NotificationsPanel } from './NotificationsPanel';
import { MASK, channelName, fieldsOf, formOf, mcpEndpoint, mcpExamples, mcpStanding, metricLines, slackManifest, shownState, sourceShown, stateVariant } from '../integrations';

/** The MCP card: the tools' standing, its tokens and public address, and the examples a caller
 * copies to reach them. A token made here is shown once — this answer alone. Each field says
 * where it takes its value from, and one the environment holds is read-only here. */
function McpCard({ onSaved }: { onSaved: () => void }) {
  const showToast = useToast();
  const { t, locale, describeError } = useI18n();
  const [detail, setDetail] = useState<McpStanding | null>(null);
  const [publicUrl, setPublicUrl] = useState('');
  const [role, setRole] = useState<'read' | 'operate' | ''>('');
  const [handSet, setHandSet] = useState('');
  const [working, setWorking] = useState(false);
  const [made, setMade] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const standing = await api.getMcp();
      setDetail(standing);
      setPublicUrl(standing.public_url.value);
    } catch (err) {
      showToast({ type: 'error', body: describeError(err) });
    }
  }, [showToast, describeError]);
  useEffect(() => {
    load();
  }, [load]);

  if (!detail) return null;
  const endpoint = mcpEndpoint(detail.public_url.value, typeof window === 'undefined' ? '' : window.location.origin);
  const standing = mcpStanding(Boolean(detail.read.configured), Boolean(detail.operate.configured), locale);
  const examples = mcpExamples(endpoint.url, made ?? undefined);

  const run = async (form: Parameters<typeof api.saveMcp>[0], said: string) => {
    setWorking(true);
    try {
      const reply = await api.saveMcp(form);
      setMade(reply.token ?? null);
      showToast({ body: said });
      await load();
      onSaved();
    } catch (err) {
      showToast({ type: 'error', body: describeError(err) });
    } finally {
      setWorking(false);
    }
  };

  return (
    <VStack gap={3}>
      <HStack gap={2} vAlign="center">
        <Heading level={3}>MCP Server</Heading>
        <Badge label={standing.label} variant={standing.variant as 'neutral'} />
      </HStack>
      <Text size="sm" color="secondary">
        {t('integrations.mcp.intro', { endpoint: detail.endpoint })}
      </Text>
      <HStack gap={2} vAlign="center" wrap="wrap">
        <Badge label={t('integrations.mcp.readTokenSource', { source: sourceShown(detail.read.source, locale) })} variant="neutral" />
        <Badge label={t('integrations.mcp.operateTokenSource', { source: sourceShown(detail.operate.source, locale) })} variant="neutral" />
        <Badge label={t('integrations.mcp.publicUrlSource', { source: sourceShown(detail.public_url.source, locale) })} variant="neutral" />
      </HStack>

      <HStack gap={2} vAlign="center" wrap="wrap">
        <select
          aria-label={t('integrations.mcp.roleLabel')}
          value={role}
          onChange={(e) => setRole(e.target.value as 'read' | 'operate' | '')}
          style={{ padding: '6px 10px' }}
        >
          <option value="">{t('integrations.mcp.rolePlaceholder')}</option>
          <option value="read">{t('integrations.mcp.roleRead')}</option>
          <option value="operate">{t('integrations.mcp.roleOperate')}</option>
        </select>
        <Button label={t('integrations.mcp.generate')} size="sm" isDisabled={!role || working}
                onClick={() => role && run({ version: detail.version, role, generate: true }, t('integrations.mcp.generatedToast'))} />
        <Button label={t('integrations.mcp.setEntered')} size="sm" isDisabled={!role || !handSet || working}
                onClick={() => role && run({ version: detail.version, role, value: handSet }, t('integrations.mcp.setToast'))} />
        <Button label={t('integrations.mcp.revoke')} size="sm" variant="secondary" isDisabled={!role || working}
                onClick={() => role && run({ version: detail.version, role, clear: true }, t('integrations.mcp.revokedToast'))} />
      </HStack>
      <TextArea label={t('integrations.mcp.handSetValue')} value={handSet} onChange={setHandSet} rows={1}
                isLabelHidden hasSpellCheck={false} />
      <TextArea label={`${t('integrations.mcp.publicUrlLabel')}${detail.public_url.editable ? '' : t('integrations.mcp.publicUrlReadonly')}`}
                value={publicUrl} onChange={setPublicUrl} rows={1} hasSpellCheck={false}
                isDisabled={!detail.public_url.editable} />
      {detail.public_url.editable && (
        <Button label={t('integrations.mcp.savePublicUrl')} size="sm" isDisabled={publicUrl === detail.public_url.value || working}
                onClick={() => run({ version: detail.version, public_url: publicUrl }, t('integrations.mcp.publicUrlSavedToast'))} />
      )}

      {made && (
        <Banner status="info" title={t('integrations.mcp.newTokenTitle')} description={made} />
      )}
      {endpoint.previewOnly && (
        <Banner status="warning" title={t('integrations.mcp.previewTitle')}
                description={t('integrations.mcp.previewBody')} />
      )}
      <VStack gap={2}>
        <Text size="sm" color="secondary">{t('integrations.mcp.exampleCursor')}</Text>
        <pre style={{ margin: 0, padding: 12, background: 'var(--sys-color-surface-variant, #f5f5f5)', borderRadius: 8, overflowX: 'auto', fontSize: 12 }}>{examples.cursor}</pre>
        <Text size="sm" color="secondary">{t('integrations.mcp.exampleClaude')}</Text>
        <pre style={{ margin: 0, padding: 12, background: 'var(--sys-color-surface-variant, #f5f5f5)', borderRadius: 8, overflowX: 'auto', fontSize: 12 }}>{examples.claude}</pre>
        <Text size="sm" color="secondary">{t('integrations.mcp.examplePython')}</Text>
        <pre style={{ margin: 0, padding: 12, background: 'var(--sys-color-surface-variant, #f5f5f5)', borderRadius: 8, overflowX: 'auto', fontSize: 12 }}>{examples.python}</pre>
        <Text size="sm" color="secondary">{t('integrations.mcp.exampleRule')}</Text>
        <pre style={{ margin: 0, padding: 12, background: 'var(--sys-color-surface-variant, #f5f5f5)', borderRadius: 8, overflowX: 'auto', fontSize: 12 }}>{examples.rule}</pre>
      </VStack>
    </VStack>
  );
}

/** One channel's card: its standing, its fields as a form, and what to do with it — save, test
 * the configuration against the platform, connect again. */
function ChannelCard({ standing, version, onSaved }: { standing: ChannelStanding; version: string; onSaved: () => void }) {
  const showToast = useToast();
  const { t, locale, describeError } = useI18n();
  const name = standing.name;
  const [values, setValues] = useState<Record<string, string | boolean>>({});
  const [working, setWorking] = useState('');
  const [shownGuide, setShownGuide] = useState(false);

  const fields = fieldsOf(name, locale);
  const set = (key: string, value: string | boolean) => setValues((was) => ({ ...was, [key]: value }));
  useEffect(() => {
    const initial: Record<string, string | boolean> = {};
    for (const field of fields) {
      const value = standing.settings[field.key];
      if (field.kind === 'switch') initial[field.key] = Boolean(value ?? false);
      else if (field.kind === 'list') initial[field.key] = Array.isArray(value) ? (value as string[]).join(', ') : '';
      else initial[field.key] = field.kind === 'secret' && value ? MASK : String(value ?? '');
    }
    setValues(initial);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [standing]);

  const call = async (what: string, go: () => Promise<{ said: string; note?: string }>) => {
    setWorking(what);
    try {
      const { said, note } = await go();
      showToast({ body: said });
      if (note) showToast({ body: note });
      onSaved();
    } catch (err) {
      showToast({ type: 'error', body: describeError(err) });
    } finally {
      setWorking('');
    }
  };

  return (
    <VStack gap={3}>
      <HStack gap={2} vAlign="center">
        <Heading level={3}>{channelName(name, locale)}</Heading>
        <Badge label={shownState(standing.state, locale)} variant={stateVariant(standing.state) as 'neutral'} />
        {!standing.installed && (
          <Badge label={t('integrations.channel.sdkMissing', { package: name === 'feishu' ? 'lark-oapi' : 'slack-bolt' })} variant="yellow" />
        )}
      </HStack>
      {standing.detail && (
        <Banner status={standing.state === 'error' ? 'error' : 'info'} title={t('integrations.channel.statusTitle')}
                description={standing.detail} isDismissable={false} />
      )}

      <VStack gap={2}>
        {fields.map((field) => (
          <HStack key={field.key} gap={2} vAlign="center">
            <label style={{ minWidth: 140, fontSize: 13 }}>{field.label}</label>
            {field.kind === 'switch' ? (
              <CheckboxInput label={field.label} isLabelHidden value={Boolean(values[field.key])}
                             onChange={(v) => set(field.key, v)} />
            ) : field.kind === 'select' ? (
              <select aria-label={field.label} value={String(values[field.key] ?? '')}
                      onChange={(e) => set(field.key, e.target.value)} style={{ padding: '6px 10px', flex: 1 }}>
                {(field.options ?? []).map((option) => <option key={option} value={option}>{option}</option>)}
              </select>
            ) : (
              <input aria-label={field.label} value={String(values[field.key] ?? '')}
                     placeholder={field.placeholder} onChange={(e) => set(field.key, e.target.value)}
                     style={{ padding: '6px 10px', flex: 1 }} />
            )}
          </HStack>
        ))}
      </VStack>

      <HStack gap={2}>
        <Button label={t('integrations.channel.saveApply')} size="sm" isLoading={working === 'save'} isDisabled={!standing.installed && Boolean(values.enabled)}
                onClick={() => call('save', async () => {
                  const reply = await api.saveChannel(name, formOf(name, values, version, standing.settings));
                  return { said: t('integrations.channel.savedApplyToast', { state: shownState(reply.state as ChannelStanding['state'], locale) }) };
                })} />
        <Button label={t('integrations.channel.test')} size="sm" variant="secondary" isLoading={working === 'test'}
                onClick={() => call('test', async () => {
                  const reply = await api.testChannel(name);
                  return { said: reply.detail || shownState(reply.state as ChannelStanding['state'], locale) };
                })} />
        <Button label={t('integrations.channel.reconnect')} size="sm" variant="secondary" isLoading={working === 'reconnect'} isDisabled={!standing.enabled}
                onClick={() => call('reconnect', async () => {
                  await api.reconnectChannel(name);
                  return { said: t('integrations.channel.reconnectToast') };
                })} />
        {name === 'feishu' && (
          <Button label={shownGuide ? t('integrations.channel.guideCollapse') : t('integrations.channel.guideExpand')} size="sm" variant="ghost"
                  onClick={() => setShownGuide((was) => !was)} />
        )}
      </HStack>

      {name === 'feishu' && shownGuide && (
        <VStack gap={1}>
          <Text size="sm" color="secondary">{t('integrations.guide.step1')}</Text>
          <Text size="sm" color="secondary">{t('integrations.guide.step2')}</Text>
          <Text size="sm" color="secondary">{t('integrations.guide.step3')}</Text>
          <Text size="sm" color="secondary">{t('integrations.guide.step4')}</Text>
        </VStack>
      )}
      {name === 'slack' && (
        <details>
          <summary style={{ cursor: 'pointer', fontSize: 13 }}>{t('integrations.channel.manifestSummary')}</summary>
          <pre style={{ margin: '8px 0 0', padding: 12, background: 'var(--sys-color-surface-variant, #f5f5f5)', borderRadius: 8, overflowX: 'auto', fontSize: 12 }}>
            {slackManifest([], [], locale)}
          </pre>
        </details>
      )}

      <VStack gap={1}>
        <Text size="sm" color="secondary">{t('integrations.metric.title')}</Text>
        {metricLines(standing.metrics, locale).map((line) => (
          <Text key={line} size="sm" color="secondary">{line}</Text>
        ))}
      </VStack>
    </VStack>
  );
}

/** The whole integrations tab: the MCP tools and every chat channel, for a maintainer alone —
 * anyone else is told so, and shown which entrances there are instead. */
export function IntegrationsPanel({ isMaintainer = true }: { isMaintainer?: boolean }) {
  const { t, describeError } = useI18n();
  const [detail, setDetail] = useState<IntegrationsDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setDetail(await api.getIntegrations());
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, [describeError]);

  useEffect(() => {
    load();
  }, [load]);

  if (loading) {
    return (
      <HStack hAlign="center" padding={6}>
        <Spinner label={t('integrations.panel.loading')} />
      </HStack>
    );
  }
  if (error) {
    return <Banner status="error" title={t('integrations.panel.loadFailed')} description={error} isDismissable onDismiss={() => setError(null)} />;
  }
  if (!detail) return null;

  return (
    <VStack gap={5} maxWidth={860}>
      <McpCard onSaved={load} />
      <NotificationsPanel />
      {detail.channels.map((standing) => (
        <ChannelCard key={standing.name} standing={standing} version={detail.version} onSaved={load} />
      ))}
      <VStack gap={2}>
        <Heading level={3}>{t('integrations.community.title')}</Heading>
        <Text size="sm" color="secondary">
          {t('integrations.community.body')}
        </Text>
      </VStack>
    </VStack>
  );
}
