/** The integrations page's own workings: how a standing is shown, what the metrics say, what the
 * copy-and-paste examples for the MCP tools look like, and what a channel form sends. The page
 * renders; this decides. */
import type { ChannelForm, ChannelMetrics, ChannelStanding, NotificationsForm } from './api';

/** How a channel's state reads, in the words of the page. */
export function shownState(state: ChannelStanding['state']): string {
  return {
    disabled: '未启用',
    connecting: '连接中',
    connected: '已连接',
    error: '连接失败',
    missing_dependency: '未安装 SDK',
  }[state];
}

/** How a channel's state colours its badge. */
export function stateVariant(state: ChannelStanding['state']): string {
  return {
    disabled: 'neutral',
    connecting: 'blue',
    connected: 'green',
    error: 'red',
    missing_dependency: 'yellow',
  }[state];
}

/** How a field's source reads, in the words of the page. */
export function sourceShown(source: 'env' | 'file' | 'default'): string {
  return { env: '环境变量 · 只读', file: '配置文件', default: '未设置' }[source];
}

/** The MCP tools' standing, in the four ways it can be: closed, read alone, operate alone, or both
 * tokens named. */
export function mcpStanding(read: boolean, operate: boolean): { label: string; variant: string } {
  if (read && operate) return { label: '只读 + 运维令牌', variant: 'green' };
  if (read) return { label: '仅只读令牌', variant: 'blue' };
  if (operate) return { label: '仅运维令牌', variant: 'blue' };
  return { label: '未配置（/mcp 关闭）', variant: 'neutral' };
}

/** The numbers of a channel, as lines a maintainer reads: what was allowed in, what was answered,
 * how long it took, what failed — or that there is nothing yet to say. */
export function metricLines(metrics: ChannelMetrics): string[] {
  const done = metrics.answered + metrics.failed;
  if (!done && !metrics.refused && !metrics.busy) return ['暂无数据'];
  const rate = metrics.success_rate === null ? null : `${Math.round(metrics.success_rate * 100)}%`;
  const seconds = (value: number | null) =>
    value === null ? null : value < 1 ? '不到 1 秒' : `${Math.round(value)} 秒`;
  const lines = [
    `获准提问 ${metrics.taken} · 成功 ${metrics.answered} · 失败 ${metrics.failed}`,
  ];
  const spans = [rate && `成功率 ${rate}`,
    seconds(metrics.seconds_median) && `回答中位数 ${seconds(metrics.seconds_median)}`,
    seconds(metrics.seconds_p95) && `P95 ${seconds(metrics.seconds_p95)}`,
    metrics.delivery_failures && `投递失败 ${metrics.delivery_failures}`,
    metrics.busy && `繁忙拒绝 ${metrics.busy}`,
    metrics.refused && `范围外 ${metrics.refused}`,
    metrics.answering && `正在回答 ${metrics.answering}`].filter(Boolean) as string[];
  if (spans.length) lines.push(spans.join(' · '));
  if (metrics.recent_error) lines.push(`最近错误：${metrics.recent_error.slice(0, 160)}`);
  return lines;
}

/** The endpoint the MCP examples show: the public address the configuration names, or — until one
 * is named — where this very page is being read from, marked as nothing more than that. */
export function mcpEndpoint(publicUrl: string, here: string): { url: string; previewOnly: boolean } {
  if (publicUrl) return { url: `${publicUrl.replace(/\/$/, '')}/mcp`, previewOnly: false };
  return { url: `${here.replace(/\/$/, '')}/mcp`, previewOnly: true };
}

/** What the MCP tools are reached with, in the three ways a caller sets them up. The token is the
 * one this page has just made, or a stand-in for the reader to replace. */
export function mcpExamples(url: string, token = '<TOKEN>'): { cursor: string; claude: string; python: string } {
  return {
    cursor: JSON.stringify({ mcpServers: { kwiki: { url, headers: { Authorization: `Bearer ${token}` } } } },
                            null, 2),
    claude: `claude mcp add --transport http kwiki ${url} --header "Authorization: Bearer ${token}"`,
    python: `import requests\n\nreply = requests.post(${JSON.stringify(url)},\n    headers={"Authorization": "Bearer " + ${JSON.stringify(token)}},\n    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})`,
  };
}

/** The fields a channel's form edits, in the order the card shows them. A secret is shown as the
 * mask until it is typed over; a list is edited as one comma-separated line. */
export interface FieldSpec {
  key: string;
  label: string;
  kind: 'switch' | 'text' | 'secret' | 'select' | 'list';
  options?: string[];
  hint?: string;
  placeholder?: string;
}

export function fieldsOf(name: string): FieldSpec[] {
  if (name === 'feishu') {
    return [
      { key: 'enabled', label: '启用', kind: 'switch' },
      { key: 'app_id', label: 'App ID', kind: 'text', placeholder: '留空复用 sync.feishu 凭据' },
      { key: 'app_secret', label: 'App Secret', kind: 'secret', placeholder: '留空沿用原值' },
      { key: 'reply_scope', label: '回复范围', kind: 'select', options: ['p2p', 'dm_and_mention'] },
    ];
  }
  return [
    { key: 'enabled', label: '启用', kind: 'switch' },
    { key: 'bot_token', label: 'Bot Token (xoxb-…)', kind: 'secret', placeholder: '留空沿用原值' },
    { key: 'app_token', label: 'App-Level Token (xapp-…)', kind: 'secret', placeholder: '留空沿用原值' },
    { key: 'reply_scope', label: '回复范围', kind: 'select', options: ['dm', 'dm_and_mention'] },
    { key: 'allowed_workspaces', label: '允许的工作区', kind: 'list', placeholder: 'T1, T2' },
    { key: 'allowed_channels', label: '允许的频道', kind: 'list', placeholder: 'C01, C02' },
  ];
}

/** One form's values as the request sends them: only what was filled in — the mask and an untouched
 * empty secret stand for what is there, an emptied list or text takes the key out when it had one,
 * and the version rides along. */
export function formOf(name: string, values: Record<string, string | boolean | string[]>,
                       version: string, had: Record<string, unknown>): ChannelForm {
  const form: ChannelForm = { version };
  for (const field of fieldsOf(name)) {
    const value = values[field.key];
    const before = had[field.key];
    if (field.kind === 'switch') {
      if (value !== undefined) form.enabled = Boolean(value);
      continue;
    }
    if (field.kind === 'list') {
      const items = Array.isArray(value) ? value : String(value ?? '').split(/[,，、\s]+/).map((s) => s.trim()).filter(Boolean);
      if (items.length) (form as Record<string, unknown>)[field.key] = items;
      else if (before !== undefined && Array.isArray(before) && before.length) (form as Record<string, unknown>)[field.key] = null;
      continue;
    }
    const typed = String(value ?? '').trim();
    if (!typed || typed === '********') continue; // untouched, or the mask keeping what is there
    (form as Record<string, unknown>)[field.key] = typed;
  }
  return form;
}

/** The mask, as this page spells it. */
export const MASK = '********';

/** A Slack App Manifest to start from, for the workspaces and channels the form names. */
export function slackManifest(workspaces: string[], channels: string[]): string {
  const scopes = ['app_mentions:read', 'im:history', 'im:read', 'im:write', 'chat:write'];
  return JSON.stringify({
    display_information: { name: 'kwiki 知识库问答' },
    features: { bot_user: { display_name: 'kwiki', always_online: true } },
    oauth_config: { scopes },
    settings: {
      event_subscriptions: { request_url: '', bot_events: ['app_mention', 'message.im'] },
      org_deploy_enabled: workspaces.length > 1,
      socket_mode_enabled: true,
    },
    channels: channels.map((id) => ({ id })),
  }, null, 2);
}

/** How an event a target may take reads, in the words of the page. */
export function eventShown(name: string): string {
  return { 'conflict.added': '新增冲突', 'decision.stale': '裁决待复核', 'build.failed': '构建失败' }[name] ?? name;
}

/** How a telling's standing reads, in the words of the page. */
export function deliveryShown(status: string): string {
  return { pending: '待投递', sent: '已送达', failed: '投递失败', cancelled: '已取消' }[status] ?? status;
}

/** One telling of late, as a line: its standing, how far the trying went, and why it ended so —
 * the reason said shortly, never a path or a stack. */
export function deliveryLine(delivery: { status: string; attempts: number; error: string }): string {
  const parts = [deliveryShown(delivery.status)];
  if (delivery.attempts && delivery.status === 'pending') parts.push(`已重试 ${delivery.attempts} 次`);
  if (delivery.error) parts.push(delivery.error.slice(0, 120));
  return parts.join(' · ');
}

/** What a target's choices become in a form: only what changed — untouched events, detail and
 * standing are not sent — with the version riding along. */
export function notificationForm(
  version: string,
  choices: { id: string; events?: string[]; detail?: string; enabled?: boolean }[],
  was: Record<string, { events: string[]; detail: string; enabled: boolean }>,
): NotificationsForm {
  const targets = choices
    .filter((choice) => {
      const before = was[choice.id];
      if (!before) return false;
      return (choice.events ?? before.events).join() !== before.events.join()
        || (choice.detail ?? before.detail) !== before.detail
        || (choice.enabled ?? before.enabled) !== before.enabled;
    })
    .map((choice) => ({
      id: choice.id,
      events: choice.events && choice.events.join() !== was[choice.id].events.join() ? choice.events : undefined,
      detail: choice.detail && choice.detail !== was[choice.id].detail ? choice.detail : undefined,
      enabled: choice.enabled !== undefined && choice.enabled !== was[choice.id].enabled ? choice.enabled : undefined,
    }));
  return { version, targets };
}
