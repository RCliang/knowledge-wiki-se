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
import { NotificationsPanel } from './NotificationsPanel';
import { MASK, fieldsOf, formOf, mcpEndpoint, mcpExamples, mcpStanding, metricLines, slackManifest, shownState, sourceShown, stateVariant } from '../integrations';

/** The MCP card: the tools' standing, its tokens and public address, and the examples a caller
 * copies to reach them. A token made here is shown once — this answer alone. Each field says
 * where it takes its value from, and one the environment holds is read-only here. */
function McpCard({ onSaved }: { onSaved: () => void }) {
  const showToast = useToast();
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
      showToast({ type: 'error', body: err instanceof Error ? err.message : String(err) });
    }
  }, [showToast]);
  useEffect(() => {
    load();
  }, [load]);

  if (!detail) return null;
  const endpoint = mcpEndpoint(detail.public_url.value, typeof window === 'undefined' ? '' : window.location.origin);
  const standing = mcpStanding(Boolean(detail.read.configured), Boolean(detail.operate.configured));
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
      showToast({ type: 'error', body: err instanceof Error ? err.message : String(err) });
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
        知识库作为 MCP 工具（{detail.endpoint}）供机器人、智能体与工作流调用。只读令牌可提问与阅读；运维令牌还可构建与同步。
        两者均不授予渠道管理权。
      </Text>
      <HStack gap={2} vAlign="center" wrap="wrap">
        <Badge label={`只读令牌：${sourceShown(detail.read.source)}`} variant="neutral" />
        <Badge label={`运维令牌：${sourceShown(detail.operate.source)}`} variant="neutral" />
        <Badge label={`public_url：${sourceShown(detail.public_url.source)}`} variant="neutral" />
      </HStack>

      <HStack gap={2} vAlign="center" wrap="wrap">
        <select
          aria-label="令牌角色"
          value={role}
          onChange={(e) => setRole(e.target.value as 'read' | 'operate' | '')}
          style={{ padding: '6px 10px' }}
        >
          <option value="">选择令牌角色…</option>
          <option value="read">只读令牌（mcp_token）</option>
          <option value="operate">运维令牌（mcp_operate_token）</option>
        </select>
        <Button label="生成新令牌" size="sm" isDisabled={!role || working}
                onClick={() => role && run({ version: detail.version, role, generate: true }, '令牌已生成，只显示这一次，请立即复制保存')} />
        <Button label="设置为输入的值" size="sm" isDisabled={!role || !handSet || working}
                onClick={() => role && run({ version: detail.version, role, value: handSet }, '令牌已设置并生效')} />
        <Button label="撤销该令牌" size="sm" variant="secondary" isDisabled={!role || working}
                onClick={() => role && run({ version: detail.version, role, clear: true }, '令牌已撤销，端点对它关闭')} />
      </HStack>
      <TextArea label="手工输入令牌值（至少 8 位，无空格）" value={handSet} onChange={setHandSet} rows={1}
                isLabelHidden hasSpellCheck={false} />
      <TextArea label={`public_url（站外链接的基地址）${detail.public_url.editable ? '' : ' · 环境变量提供，只读'}`}
                value={publicUrl} onChange={setPublicUrl} rows={1} hasSpellCheck={false}
                isDisabled={!detail.public_url.editable} />
      {detail.public_url.editable && (
        <Button label="保存 public_url" size="sm" isDisabled={publicUrl === detail.public_url.value || working}
                onClick={() => run({ version: detail.version, public_url: publicUrl }, 'public_url 已保存')} />
      )}

      {made && (
        <Banner status="info" title="新令牌（只显示这一次，关闭后无法再查看）" description={made} />
      )}
      {endpoint.previewOnly && (
        <Banner status="warning" title="端点预览使用当前浏览器地址"
                description="未配置 public_url，以下示例使用你当前的访问地址，仅代表当前访问位置；对外接入请先配置 public_url。" />
      )}
      <VStack gap={2}>
        <Text size="sm" color="secondary">Cursor · .cursor/mcp.json</Text>
        <pre style={{ margin: 0, padding: 12, background: 'var(--sys-color-surface-variant, #f5f5f5)', borderRadius: 8, overflowX: 'auto', fontSize: 12 }}>{examples.cursor}</pre>
        <Text size="sm" color="secondary">Claude Code</Text>
        <pre style={{ margin: 0, padding: 12, background: 'var(--sys-color-surface-variant, #f5f5f5)', borderRadius: 8, overflowX: 'auto', fontSize: 12 }}>{examples.claude}</pre>
        <Text size="sm" color="secondary">Python</Text>
        <pre style={{ margin: 0, padding: 12, background: 'var(--sys-color-surface-variant, #f5f5f5)', borderRadius: 8, overflowX: 'auto', fontSize: 12 }}>{examples.python}</pre>
      </VStack>
    </VStack>
  );
}

/** One channel's card: its standing, its fields as a form, and what to do with it — save, test
 * the configuration against the platform, connect again. */
function ChannelCard({ standing, version, onSaved }: { standing: ChannelStanding; version: string; onSaved: () => void }) {
  const showToast = useToast();
  const name = standing.name;
  const [values, setValues] = useState<Record<string, string | boolean>>({});
  const [working, setWorking] = useState('');
  const [shownGuide, setShownGuide] = useState(false);

  const fields = fieldsOf(name);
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
      showToast({ type: 'error', body: err instanceof Error ? err.message : String(err) });
    } finally {
      setWorking('');
    }
  };

  return (
    <VStack gap={3}>
      <HStack gap={2} vAlign="center">
        <Heading level={3}>{name === 'feishu' ? '飞书' : 'Slack'}</Heading>
        <Badge label={shownState(standing.state)} variant={stateVariant(standing.state) as 'neutral'} />
        {!standing.installed && (
          <Badge label={`未安装 SDK：pip install ${name === 'feishu' ? 'lark-oapi' : 'slack-bolt'}`} variant="yellow" />
        )}
      </HStack>
      {standing.detail && (
        <Banner status={standing.state === 'error' ? 'error' : 'info'} title="渠道状态"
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
        <Button label="保存并应用" size="sm" isLoading={working === 'save'} isDisabled={!standing.installed && Boolean(values.enabled)}
                onClick={() => call('save', async () => {
                  const reply = await api.saveChannel(name, formOf(name, values, version, standing.settings));
                  return { said: `已保存并应用（${shownState(reply.state as ChannelStanding['state'])}）` };
                })} />
        <Button label="测试连接" size="sm" variant="secondary" isLoading={working === 'test'}
                onClick={() => call('test', async () => {
                  const reply = await api.testChannel(name);
                  return { said: reply.detail || shownState(reply.state as ChannelStanding['state']) };
                })} />
        <Button label="重连" size="sm" variant="secondary" isLoading={working === 'reconnect'} isDisabled={!standing.enabled}
                onClick={() => call('reconnect', async () => {
                  await api.reconnectChannel(name);
                  return { said: '已请求重连' };
                })} />
        {name === 'feishu' && (
          <Button label={shownGuide ? '收起接入指引' : '展开接入指引'} size="sm" variant="ghost"
                  onClick={() => setShownGuide((was) => !was)} />
        )}
      </HStack>

      {name === 'feishu' && shownGuide && (
        <VStack gap={1}>
          <Text size="sm" color="secondary">① 在飞书开放平台创建企业自建应用，记下 App ID 与 App Secret；</Text>
          <Text size="sm" color="secondary">② 为应用开通「接收消息 im:message」「发送消息 im:message:send」等权限；</Text>
          <Text size="sm" color="secondary">③ 在「事件与回调」选择长连接（WebSocket）模式，订阅「接收消息 im.message.receive_v1」；</Text>
          <Text size="sm" color="secondary">④ 发布应用版本并等待审核通过，然后把凭据填入上方表单保存。</Text>
        </VStack>
      )}
      {name === 'slack' && (
        <details>
          <summary style={{ cursor: 'pointer', fontSize: 13 }}>Slack App Manifest 模板（Socket Mode）</summary>
          <pre style={{ margin: '8px 0 0', padding: 12, background: 'var(--sys-color-surface-variant, #f5f5f5)', borderRadius: 8, overflowX: 'auto', fontSize: 12 }}>
            {slackManifest([], [])}
          </pre>
        </details>
      )}

      <VStack gap={1}>
        <Text size="sm" color="secondary">运行指标</Text>
        {metricLines(standing.metrics).map((line) => (
          <Text key={line} size="sm" color="secondary">{line}</Text>
        ))}
      </VStack>
    </VStack>
  );
}

/** The whole integrations tab: the MCP tools and every chat channel, for a maintainer alone —
 * anyone else is told so, and shown which entrances there are instead. */
export function IntegrationsPanel({ isMaintainer = true }: { isMaintainer?: boolean }) {
  const [detail, setDetail] = useState<IntegrationsDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setDetail(await api.getIntegrations());
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  if (loading) {
    return (
      <HStack hAlign="center" padding={6}>
        <Spinner label="加载集成状态..." />
      </HStack>
    );
  }
  if (error) {
    return <Banner status="error" title="无法读取集成状态" description={error} isDismissable onDismiss={() => setError(null)} />;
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
        <Heading level={3}>社区及工作流</Heading>
        <Text size="sm" color="secondary">
          钉钉、企微、Discord、Teams 等可通过适配器接入（社区指南与贡献模板整理中）；Dify、n8n
          等工作流平台可直接使用上方的 MCP 端点，或经授权的 /api/query REST 接口。对外暴露管理端口前请先配置访问控制与请求限额。
        </Text>
      </VStack>
    </VStack>
  );
}
