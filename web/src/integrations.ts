/** The integrations page's own workings: how a standing is shown, what the metrics say, what the
 * copy-and-paste examples for the MCP tools look like, and what a channel form sends. The page
 * renders; this decides. */
import { currentLocale, lookup, translate, type Locale } from './i18n/core';
import { formatDuration } from './i18n/format';
import type { ChannelForm, ChannelMetrics, ChannelStanding, NotificationsForm } from './api';

/** How a channel's state reads, in the words of the page. */
export function shownState(state: ChannelStanding['state'], locale: Locale = currentLocale()): string {
  return {
    disabled: translate(locale, 'integrations.state.disabled'),
    connecting: translate(locale, 'integrations.state.connecting'),
    connected: translate(locale, 'integrations.state.connected'),
    error: translate(locale, 'integrations.state.error'),
    missing_dependency: translate(locale, 'integrations.state.missingDependency'),
  }[state];
}

/** How a channel is named, in the words of the page. An id the page does not know is shown as it is. */
export function channelName(name: string, locale: Locale = currentLocale()): string {
  return lookup(locale, `integrations.channel.names.${name}`) ?? name;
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
export function sourceShown(source: 'env' | 'file' | 'default', locale: Locale = currentLocale()): string {
  if (source === 'env') {
    return translate(locale, 'integrations.source.env')
      + translate(locale, 'common.misc.pairSeparator')
      + translate(locale, 'common.misc.readOnly');
  }
  return source === 'file'
    ? translate(locale, 'integrations.source.file')
    : translate(locale, 'integrations.source.default');
}

/** The MCP tools' standing, in the four ways it can be: closed, read alone, operate alone, or both
 * tokens named. */
export function mcpStanding(read: boolean, operate: boolean, locale: Locale = currentLocale()): { label: string; variant: string } {
  if (read && operate) return { label: translate(locale, 'integrations.mcp.standing.both'), variant: 'green' };
  if (read) return { label: translate(locale, 'integrations.mcp.standing.readOnly'), variant: 'blue' };
  if (operate) return { label: translate(locale, 'integrations.mcp.standing.operateOnly'), variant: 'blue' };
  return { label: translate(locale, 'integrations.mcp.standing.notConfigured'), variant: 'neutral' };
}

/** The numbers of a channel, as lines a maintainer reads: what was allowed in, what was answered,
 * how long it took, what failed — or that there is nothing yet to say. */
export function metricLines(metrics: ChannelMetrics, locale: Locale = currentLocale()): string[] {
  const separator = translate(locale, 'common.misc.pairSeparator');
  const done = metrics.answered + metrics.failed;
  if (!done && !metrics.refused && !metrics.busy) return [translate(locale, 'integrations.metric.none')];
  const rate = metrics.success_rate === null ? null : `${Math.round(metrics.success_rate * 100)}%`;
  const lines = [
    translate(locale, 'integrations.metric.taken',
      { taken: metrics.taken, answered: metrics.answered, failed: metrics.failed }),
  ];
  const spans = [rate && translate(locale, 'integrations.metric.successRate', { rate }),
    metrics.seconds_median !== null && translate(locale, 'integrations.metric.median',
      { time: formatDuration(metrics.seconds_median, locale) }),
    metrics.seconds_p95 !== null && translate(locale, 'integrations.metric.p95',
      { time: formatDuration(metrics.seconds_p95, locale) }),
    metrics.delivery_failures && translate(locale, 'integrations.metric.deliveryFailures', { n: metrics.delivery_failures }),
    metrics.busy && translate(locale, 'integrations.metric.busy', { n: metrics.busy }),
    metrics.refused && translate(locale, 'integrations.metric.refused', { n: metrics.refused }),
    metrics.answering && translate(locale, 'integrations.metric.answering', { n: metrics.answering })].filter(Boolean) as string[];
  if (spans.length) lines.push(spans.join(separator));
  if (metrics.recent_error) lines.push(translate(locale, 'integrations.metric.recentError',
    { error: metrics.recent_error.slice(0, 160) }));
  return lines;
}

/** The endpoint the MCP examples show: the public address the configuration names, or — until one
 * is named — where this very page is being read from, marked as nothing more than that. */
export function mcpEndpoint(publicUrl: string, here: string): { url: string; previewOnly: boolean } {
  if (publicUrl) return { url: `${publicUrl.replace(/\/$/, '')}/mcp`, previewOnly: false };
  return { url: `${here.replace(/\/$/, '')}/mcp`, previewOnly: true };
}

/** What the MCP tools are reached with, in the ways a caller sets them up: the three examples there
 * always were, and the three calls by which an agent checks a rule without a model. The token is
 * the one this page has just made, or a stand-in for the reader to replace. */
export function mcpExamples(url: string, token = '<TOKEN>'): { cursor: string; claude: string; python: string; rule: string } {
  return {
    cursor: JSON.stringify({ mcpServers: { kwiki: { url, headers: { Authorization: `Bearer ${token}` } } } },
                            null, 2),
    claude: `claude mcp add --transport http kwiki ${url} --header "Authorization: Bearer ${token}"`,
    python: `import requests\n\nreply = requests.post(${JSON.stringify(url)},\n    headers={"Authorization": "Bearer " + ${JSON.stringify(token)}},\n    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})`,
    rule: [
      'import requests',
      '',
      'def call(name, **arguments):',
      `    reply = requests.post(${JSON.stringify(url)},`,
      `        headers={"Authorization": "Bearer " + ${JSON.stringify(token)}, "Accept": "application/json"},`,
      '        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",',
      '              "params": {"name": name, "arguments": arguments}})',
      '    result = reply.json()["result"]',
      '    return result["structuredContent"] if "structuredContent" in result else result["content"][0]["text"]',
      '',
      '# 1. Find the page and the lines a rule stands at; no hit: change the words, or list_conflicts.',
      'found = call("search_wiki", query="<QUERY>")',
      '# 2. Read the page and confirm which issue is meant before going on.',
      'page = call("read_wiki_page", path="<PATH>")',
      '# 3. The rule as the team settled it, for the scope asked about. applicable_decision is null',
      '#    when it does not apply: then do not apply it, and read review_reasons.',
      'rule = call("get_rule_context", issue_id="<ISSUE_ID>", scope="<SCOPE>")',
    ].join('\n'),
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

export function fieldsOf(name: string, locale: Locale = currentLocale()): FieldSpec[] {
  if (name === 'feishu') {
    return [
      { key: 'enabled', label: translate(locale, 'integrations.channel.fields.enabled'), kind: 'switch' },
      { key: 'app_id', label: translate(locale, 'integrations.channel.fields.appId'), kind: 'text',
        placeholder: translate(locale, 'integrations.channel.fields.appIdPlaceholder') },
      { key: 'app_secret', label: translate(locale, 'integrations.channel.fields.appSecret'), kind: 'secret',
        placeholder: translate(locale, 'integrations.channel.fields.secretPlaceholder') },
      { key: 'reply_scope', label: translate(locale, 'integrations.channel.fields.replyScope'), kind: 'select', options: ['p2p', 'dm_and_mention'] },
    ];
  }
  return [
    { key: 'enabled', label: translate(locale, 'integrations.channel.fields.enabled'), kind: 'switch' },
    { key: 'bot_token', label: translate(locale, 'integrations.channel.fields.botToken'), kind: 'secret',
      placeholder: translate(locale, 'integrations.channel.fields.secretPlaceholder') },
    { key: 'app_token', label: translate(locale, 'integrations.channel.fields.appToken'), kind: 'secret',
      placeholder: translate(locale, 'integrations.channel.fields.secretPlaceholder') },
    { key: 'reply_scope', label: translate(locale, 'integrations.channel.fields.replyScope'), kind: 'select', options: ['dm', 'dm_and_mention'] },
    { key: 'allowed_workspaces', label: translate(locale, 'integrations.channel.fields.allowedWorkspaces'), kind: 'list',
      placeholder: translate(locale, 'integrations.channel.fields.workspacesPlaceholder') },
    { key: 'allowed_channels', label: translate(locale, 'integrations.channel.fields.allowedChannels'), kind: 'list',
      placeholder: translate(locale, 'integrations.channel.fields.channelsPlaceholder') },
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
      // a line is split on commas of every spelling a reader may type
      const items = Array.isArray(value) ? value
        : String(value ?? '').split(new RegExp('[,\\uFF0C\\u3001\\s]+', 'u')).map((s) => s.trim()).filter(Boolean);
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
export function slackManifest(workspaces: string[], channels: string[], locale: Locale = currentLocale()): string {
  const scopes = ['app_mentions:read', 'im:history', 'im:read', 'im:write', 'chat:write'];
  return JSON.stringify({
    display_information: { name: translate(locale, 'integrations.channel.manifestName') },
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
export function eventShown(name: string, locale: Locale = currentLocale()): string {
  const key: Record<string, string> = {
    'conflict.added': 'integrations.notifications.events.conflictAdded',
    'decision.stale': 'integrations.notifications.events.decisionStale',
    'build.failed': 'integrations.notifications.events.buildFailed',
  };
  return (key[name] && lookup(locale, key[name])) ?? name;
}

/** How a telling's standing reads, in the words of the page. */
export function deliveryShown(status: string, locale: Locale = currentLocale()): string {
  return {
    pending: translate(locale, 'integrations.notifications.delivery.pending'),
    sent: translate(locale, 'integrations.notifications.delivery.sent'),
    failed: translate(locale, 'integrations.notifications.delivery.failed'),
    cancelled: translate(locale, 'common.status.cancelled'),
  }[status] ?? status;
}

/** One telling of late, as a line: its standing, how far the trying went, and why it ended so —
 * the reason said shortly, never a path or a stack. */
export function deliveryLine(delivery: { status: string; attempts: number; error: string },
                             locale: Locale = currentLocale()): string {
  const parts = [deliveryShown(delivery.status, locale)];
  if (delivery.attempts && delivery.status === 'pending') {
    parts.push(translate(locale, 'integrations.notifications.retried', { n: delivery.attempts }));
  }
  if (delivery.error) parts.push(delivery.error.slice(0, 120));
  return parts.join(translate(locale, 'common.misc.pairSeparator'));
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
