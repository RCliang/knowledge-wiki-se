import { describe, expect, it } from 'vitest';
import type { ChannelMetrics, ChannelStanding } from '../api';
import { MASK, channelName, deliveryLine, deliveryShown, eventShown, fieldsOf, formOf, mcpEndpoint, mcpExamples, mcpStanding, metricLines, notificationForm, shownState, slackManifest, sourceShown, stateVariant } from '../integrations';

const quiet: ChannelMetrics = {
  started_at: 0, taken: 0, answered: 0, failed: 0, refused: 0, busy: 0, delivery_failures: 0,
  success_rate: null, seconds_median: null, seconds_p95: null, last_received_at: null,
  last_delivered_at: null, recent_error: '', answering: 0,
};

const busy: ChannelMetrics = {
  ...quiet, taken: 9, answered: 8, failed: 1, delivery_failures: 2, busy: 3, refused: 1,
  success_rate: 0.8889, seconds_median: 0.4, seconds_p95: 21.7, answering: 2,
  recent_error: 'Feishu would not take the card: 230027 no permission',
};

describe('how a standing is shown', () => {
  it('says each state in the words of the page, and colours it', () => {
    const states: ChannelStanding['state'][] = ['disabled', 'connecting', 'connected', 'error', 'missing_dependency'];
    expect(states.map((state) => shownState(state))).toEqual(['未启用', '连接中', '已连接', '连接失败', '未安装 SDK']);
    expect(states.map(stateVariant)).toEqual(['neutral', 'blue', 'green', 'red', 'yellow']);
  });

  it('shows the MCP tools in one of their four ways', () => {
    expect(mcpStanding(false, false).label).toBe('未配置（/mcp 关闭）');
    expect(mcpStanding(true, false)).toEqual({ label: '仅只读令牌', variant: 'blue' });
    expect(mcpStanding(false, true).label).toBe('仅运维令牌');
    expect(mcpStanding(true, true)).toEqual({ label: '只读 + 运维令牌', variant: 'green' });
  });
});

describe('what the metrics say', () => {
  it('says there is nothing yet, when there is nothing', () => {
    expect(metricLines(quiet)).toEqual(['暂无数据']);
  });

  it('counts and spans, without the empty parts', () => {
    const lines = metricLines(busy);
    expect(lines[0]).toBe('获准提问 9 · 成功 8 · 失败 1');
    expect(lines[1]).toContain('成功率 89%');
    expect(lines[1]).toContain('回答中位数 不到 1 秒');
    expect(lines[1]).toContain('P95 22 秒');
    expect(lines[1]).toContain('投递失败 2');
    expect(lines[1]).toContain('繁忙拒绝 3');
    expect(lines[1]).toContain('范围外 1');
    expect(lines[1]).toContain('正在回答 2');
    expect(lines[2]).toContain('最近错误：Feishu would not take the card');
    // a quiet number is not said at all
    expect(metricLines({ ...busy, busy: 0, refused: 0, delivery_failures: 0, answering: 0, recent_error: '' }).length).toBe(2);
  });
});

describe('where the MCP tools are reached', () => {
  it('prefers the public address the configuration names', () => {
    expect(mcpEndpoint('https://kb.example.com/', 'http://localhost:5173'))
      .toEqual({ url: 'https://kb.example.com/mcp', previewOnly: false });
  });

  it('falls back to where the page is being read, marked as no more than that', () => {
    expect(mcpEndpoint('', 'http://localhost:5173/'))
      .toEqual({ url: 'http://localhost:5173/mcp', previewOnly: true });
  });

  it('gives the examples a caller copies, with the token it was given', () => {
    const examples = mcpExamples('https://kb.example.com/mcp', 'tok-123');
    expect(examples.cursor).toContain('"url": "https://kb.example.com/mcp"');
    expect(examples.cursor).toContain('"Authorization": "Bearer tok-123"');
    expect(examples.claude).toBe('claude mcp add --transport http kwiki https://kb.example.com/mcp --header "Authorization: Bearer tok-123"');
    expect(examples.python).toContain('requests.post("https://kb.example.com/mcp"');
    // a caller without a token yet is told to bring one
    expect(mcpExamples('https://kb.example.com/mcp').python).toContain('<TOKEN>');
  });

  it('shows the three calls by which a rule is checked with no model, each named as the tools are', () => {
    const { rule } = mcpExamples('https://kb.example.com/mcp', 'tok-123');
    expect(rule).toContain('requests.post("https://kb.example.com/mcp"');
    expect(rule).toContain('+ "tok-123"');
    // find, read, then ask about the rule — in that order, each through tools/call
    const calls = [...rule.matchAll(/call\("([a-z_]+)"/g)].map((found) => found[1]);
    expect(calls).toEqual(['search_wiki', 'read_wiki_page', 'get_rule_context']);
    expect(rule).toContain('"method": "tools/call"');
    // what a caller has to bring: the words, the page, the issue and the scope are theirs to fill in
    expect(rule).toContain('<QUERY>');
    expect(rule).toContain('<PATH>');
    expect(rule).toContain('<ISSUE_ID>');
    expect(rule).toContain('<SCOPE>');
    // never the model: no question is asked along the way
    expect(rule).not.toContain('ask_question');
  });
});

describe('what a channel form sends', () => {
  it('names the fields each channel declares, in the order the card shows them', () => {
    expect(fieldsOf('feishu').map((field) => field.key)).toEqual(['enabled', 'app_id', 'app_secret', 'reply_scope']);
    expect(fieldsOf('slack').map((field) => field.key)).toEqual(
      ['enabled', 'bot_token', 'app_token', 'reply_scope', 'allowed_workspaces', 'allowed_channels']);
  });

  it('sends only what was filled in, and the version rides along', () => {
    const form = formOf('feishu', { enabled: true, app_id: 'cli_x', app_secret: '', reply_scope: 'p2p' },
                        'v1', { app_secret: 's3cret' });
    expect(form).toEqual({ version: 'v1', enabled: true, app_id: 'cli_x', reply_scope: 'p2p' });
    // the untouched empty secret and the mask both stand for what is there: neither is sent
    expect(form.app_secret).toBeUndefined();
    const masked = formOf('feishu', { app_secret: MASK }, 'v1', { app_secret: 's3cret' });
    expect(masked.app_secret).toBeUndefined();
  });

  it('splits a list as it is typed, and clears it only when it had one', () => {
    const form = formOf('slack', { allowed_workspaces: 'T1, T2、T3', allowed_channels: '' }, 'v1',
                        { allowed_workspaces: ['T9'], allowed_channels: ['C9'] });
    expect(form.allowed_workspaces).toEqual(['T1', 'T2', 'T3']);
    expect(form.allowed_channels).toBeNull(); // emptied, and it had one: the key goes
    const untouched = formOf('slack', { allowed_channels: '' }, 'v1', {});
    expect(untouched.allowed_channels).toBeUndefined(); // never had one: nothing is sent
  });

  it('the mask is spelled as the page shows it, and the manifest is JSON a Slack app takes', () => {
    expect(MASK).toBe('********');
    const manifest = JSON.parse(slackManifest(['T1'], ['C01']));
    expect(manifest.settings.socket_mode_enabled).toBe(true);
    expect(manifest.oauth_config.scopes).toContain('chat:write');
  });
});

describe('how a field\'s source reads', () => {
  it('says the three places a value can come from, in the words of the page', () => {
    expect(sourceShown('env')).toBe('环境变量 · 只读');
    expect(sourceShown('file')).toBe('配置文件');
    expect(sourceShown('default')).toBe('未设置');
  });
});

describe('the telling as the page words it', () => {
  it('names the events a target may take, and a telling\'s standing', () => {
    expect(eventShown('conflict.added')).toBe('新增冲突');
    expect(eventShown('decision.stale')).toBe('裁决待复核');
    expect(eventShown('build.failed')).toBe('构建失败');
    expect(eventShown('unknown.event')).toBe('unknown.event');
    expect(deliveryShown('pending')).toBe('待投递');
    expect(deliveryShown('sent')).toBe('已送达');
    expect(deliveryShown('failed')).toBe('投递失败');
    expect(deliveryShown('cancelled')).toBe('已取消');
  });

  it('says how a telling of late went, in one line', () => {
    expect(deliveryLine({ status: 'sent', attempts: 2, error: '' })).toBe('已送达');
    expect(deliveryLine({ status: 'pending', attempts: 3, error: '' })).toBe('待投递 · 已重试 3 次');
    expect(deliveryLine({ status: 'failed', attempts: 4, error: 'webhook 应答 404' })).toBe(
      '投递失败 · webhook 应答 404');
    const long = deliveryLine({ status: 'failed', attempts: 4, error: 'x'.repeat(300) });
    expect(long.length).toBeLessThan(140);  // the reason is said shortly
  });

  it('sends only what changed, with the version riding along', () => {
    const was = { owner: { events: ['conflict.added'], detail: 'summary', enabled: true } };
    // nothing changed: nothing is sent
    expect(notificationForm('v1', [{ id: 'owner', events: ['conflict.added'], detail: 'summary', enabled: true }], was))
      .toEqual({ version: 'v1', targets: [] });
    // the events and the standing changed: both are sent, the untouched detail is not
    const form = notificationForm('v1', [{ id: 'owner', events: ['conflict.added', 'build.failed'],
                                          detail: 'summary', enabled: false }], was);
    expect(form.targets).toEqual([{ id: 'owner', events: ['conflict.added', 'build.failed'], enabled: false }]);
    // a target the page did not know is not sent
    expect(notificationForm('v1', [{ id: 'stranger', enabled: false }], was).targets).toEqual([]);
  });
});

describe('the same helpers in English', () => {
  it('says the states, the sources and the MCP standing in the language it was given', () => {
    expect(channelName('feishu')).toBe('飞书');
    expect(channelName('slack')).toBe('Slack');
    expect(channelName('feishu', 'en')).toBe('Feishu');
    expect(channelName('mattermost', 'en')).toBe('mattermost'); // not known to the page: as it is
    expect(shownState('connected', 'en')).toBe('Connected');
    expect(shownState('missing_dependency', 'en')).toBe('SDK not installed');
    expect(sourceShown('env', 'en')).toBe('Environment variable · Read-only');
    expect(sourceShown('file', 'en')).toBe('Configuration file');
    expect(mcpStanding(true, true, 'en')).toEqual({ label: 'Read-only + operate tokens', variant: 'green' });
    expect(mcpStanding(false, false, 'en').label).toBe('Not configured (/mcp off)');
  });

  it('reads the metrics in English, with the durations of the language', () => {
    const lines = metricLines(busy, 'en');
    expect(lines[0]).toBe('Allowed to ask 9 · answered 8 · failed 1');
    expect(lines[1]).toContain('Success rate 89%');
    expect(lines[1]).toContain('Median answer under 1 s');
    expect(lines[1]).toContain('P95 22s');
    expect(lines[1]).toContain('2 delivery failures');
    expect(lines[1]).toContain('3 busy refusals');
    expect(lines[1]).toContain('1 refused as out of scope');
    expect(lines[1]).toContain('2 answering now');
    expect(lines[2]).toBe('Latest error: Feishu would not take the card: 230027 no permission');
    expect(metricLines(quiet, 'en')).toEqual(['No data yet']);
  });

  it('names the fields, events, deliveries and the manifest in English', () => {
    expect(fieldsOf('slack', 'en').map((field) => field.label)).toEqual(
      ['Enabled', 'Bot Token (xoxb-…)', 'App-Level Token (xapp-…)', 'Reply scope', 'Allowed workspaces', 'Allowed channels']);
    expect(fieldsOf('feishu', 'en')[1].placeholder).toBe('Leave empty to reuse the sync.feishu credentials');
    expect(eventShown('conflict.added', 'en')).toBe('New conflict');
    expect(eventShown('unknown.event', 'en')).toBe('unknown.event');
    expect(deliveryShown('sent', 'en')).toBe('Delivered');
    expect(deliveryShown('cancelled', 'en')).toBe('Cancelled');
    expect(deliveryLine({ status: 'pending', attempts: 1, error: '' }, 'en')).toBe('Pending · retried 1 time');
    expect(deliveryLine({ status: 'pending', attempts: 3, error: '' }, 'en')).toBe('Pending · retried 3 times');
    expect(JSON.parse(slackManifest([], [], 'en')).display_information.name).toBe('kwiki knowledge base Q&A');
  });
});
