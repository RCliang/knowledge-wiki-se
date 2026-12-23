import { createSSEReader } from './sse';
import { ApiError } from './apiError';
import { currentLocale } from './i18n/core';
import type { DemoSample } from './route';

/** Typed client for kwiki.server FastAPI & SSE endpoints. */

export type { DemoSample };

export interface WikiTreePage {
  path: string;
  slug: string;
  entity_type: string | null;
  /** The page's frontmatter name, which the wiki's rules keep equal to its slug. */
  name: string;
  aliases: string[];
  /** The frontmatter description: in the wiki's own words, what the page is about. */
  description: string;
}

export interface WikiTreeGroup {
  name: string;
  count: number;
  pages: WikiTreePage[];
}

export interface WikiTree {
  count: number;
  groups: WikiTreeGroup[];
  /** What the wiki is at (its commit): it changes whenever what is published does. */
  revision: string;
}

export interface SourceRef {
  doc_slug: string;
  title: string;
  url: string | null;
  revision_id: string | number | null;
  run_id: string | null;
  /** The sentence of the wiki that cites the document, when one was clicked: the viewer looks for the
   * passage it was written from. */
  quote?: string;
  demo?: boolean;
  source_line?: number;
  approximate?: boolean;
  value?: string;
  /** Which pre-built sample the document is from, when it is from one rather than the workspace. */
  sample?: DemoSample;
}

/** An earlier question and its answer, sent along with a follow-up question. */
export interface HistoryTurn {
  question: string;
  answer: string;
}

export interface WikiPageData {
  path: string;
  markdown: string;
  frontmatter: Record<string, unknown>;
  outlinks: string[];
  backlinks: string[];
  conflicts: string[];
  sources: SourceRef[];
}

export interface WikiGraphNode {
  id: string;
  slug: string;
  entity_type: string | null;
}

export interface WikiGraphEdge {
  source: string;
  target: string;
}

export interface WikiGraph {
  nodes: WikiGraphNode[];
  edges: WikiGraphEdge[];
}

export interface ConflictItem {
  path: string;
  slug: string;
  entity_type: string | null;
  line: number;
  text: string;
  sources: SourceRef[];
}

/** How a publication changed an issue, and how it stands: named in messages under `conflicts` by
 * these keys (`changeName`, `statusName` in labels.ts). */
export type Change = 'added' | 'changed' | 'returned' | 'removed' | 'missing';
export type Status = 'open' | 'acknowledged' | 'resolved';
export interface Decision {
  status: Status;
  related_issue?: string | null;
  related_evidence?: string | null;
  reason: string;
  conclusion: string;
  scope: string;
}
export interface Issue extends ConflictItem {
  issue_id: string;
  evidence_hash: string;
  topic: string[];
  status: Status;
  change: Change | null;
  occurrences: {path: string; line: number}[];
  publications: {change: Change | 'baseline'; revision: string; at: string; evidence: string; rollback: boolean}[];
  stale: boolean;
  verified: boolean;
  ambiguous: boolean;
  seq: number;
  history: (Decision & {seq: number; actor: string; at: string; revision: string; evidence: string})[];
}
export interface AuditReport {
  revision: string;
  decision_version: number;
  mode: 'replay' | 'model' | 'retrieval';
  checked: number;
  unchecked: number;
  skipped: number;
  /** The draft a sample was replayed from; a live check has none. */
  sample?: string;
  rows: {
    kind: 'new' | 'existing' | 'consistent' | 'change' | 'unknown'; title: string; claim: string;
    /** What the service itself says of a passage is named by `reason_code`, so that the page can say
     * it in the reader's language; a reason the model wrote is kept as it came. */
    reason: string; reason_code?: string; sources: SourceRef[];
  }[];
}
export interface ConflictsResponse {
  revision: string;
  base_revision: string | null;
  demo: boolean;
  sample: string;
  token_required: boolean;
  rollback: boolean;
  historical: boolean;
  decision_version: number;
  issues: Issue[];
  summary: Record<Change, number>;
  issue_count: number;
  count: number;
  items: ConflictItem[];
  escalations: string;
}

export interface SearchHit {
  path: string;
  /** The line of the page's markdown, counted from 1. */
  line: number;
  text: string;
}

export interface SearchResult {
  /** Every page with a match, in its path, name or text. */
  pages: string[];
  /** Matching lines of the page bodies, which are what the page shows. */
  hits: SearchHit[];
  /** True when matching lines were left out. */
  truncated: boolean;
}

export interface HistoryCommit {
  sha: string;
  date: string;
  message: string;
}

export interface DocRecord {
  doc_slug: string;
  provider?: string;
  title?: string;
  url?: string;
  revision_id?: string | number;
  status?: string;
  updated_at?: string | number;
  last_synced_at?: string;
  /** Set when the conversion involved pictures (scans, diagrams, screenshots). */
  pictures?: { transcribed: number; skipped: number };
}

/** How the documents on hand differ from those behind the published wiki: what the next incremental
 * build would take in, change or clear. `titles` names each document mentioned. */
export interface CorpusChanges {
  added: string[];
  modified: string[];
  deleted: string[];
  titles: Record<string, string>;
}

export interface RunSummary {
  run_id: string;
  status: string;
  mode?: string;
  label?: string;
  error?: string | null;
  commit?: string;
  changes?: { added?: string[]; modified?: string[]; deleted?: string[] };
  /** True once runs_retention dropped the staging area: the run can no longer be resumed. */
  pruned?: boolean;
  created_at?: string;
  started_at?: string;
  finished_at?: string;
  /** The service's stable name for `error`, when the failure is one it names. */
  error_code?: string | null;
  error_params?: Record<string, unknown> | null;
}

export interface RunDetail extends RunSummary {
  metrics?: {
    stages?: Record<string, Record<string, number>>;
    tasks?: Array<{
      stage: string;
      task: string;
      model: string;
      status: string;
      attempt: number;
      error?: string | null;
      usage: {
        prompt_tokens: number;
        completion_tokens: number;
        cached_tokens: number;
        requests: number;
        tool_calls: number;
        tool_errors: number;
        seconds: number;
      };
    }>;
  } | null;
  report?: {
    conflict_delta?: Record<Change, string[]>;
    revision?: string;
    base_revision?: string | null;
    issue_count?: number;
    run_id?: string;
    batches_expected?: number;
    batches_extracted?: number;
    batches_analyzed?: number;
    resolved?: number | null;
    organized?: boolean;
    stubs_removed?: number;
    lint_blocking?: Record<string, unknown[]>;
    lint_summary?: string;
    failures?: Array<{ stage: string; task: string; reason: string }>;
    /** Tasks a guard ended early because the agent was spinning; usually complete, worth a spot check. */
    stopped_early?: Array<{ stage: string; task: string }>;
    skipped?: boolean;
    metadata_only?: boolean;
  } | null;
  checkpoint?: Record<string, unknown> | null;
  transcripts: string[];
}

export interface PromptDetail {
  pending?: boolean;
  name: string;
  content: string;
  builtin: string;
  overridden: boolean;
}

/** How the Feishu bot is: it answers in private chats once its `state` is `connected`. */
export interface BotState {
  enabled: boolean;
  state: 'off' | 'connecting' | 'connected' | 'refused';
  /** Why there is no connection while the configuration asks for one, or why Feishu refused the app. */
  detail: string;
  /** The questions being answered. */
  answering?: number;
}

/** The configuration file as the page edits it: as written, comments and layout included, each
 * secret in its place as `'********'`. */
export interface ConfigFile {
  text: string;
}

/** How one chat channel stands, as the integrations page shows it. */
export interface ChannelStanding {
  name: string;
  enabled: boolean;
  installed: boolean;
  state: 'disabled' | 'connecting' | 'connected' | 'error' | 'missing_dependency';
  detail: string;
  sdk: boolean;
  settings: Record<string, unknown>;
  metrics: ChannelMetrics;
}

export interface ChannelMetrics {
  started_at: number;
  taken: number;
  answered: number;
  failed: number;
  refused: number;
  busy: number;
  delivery_failures: number;
  success_rate: number | null;
  seconds_median: number | null;
  seconds_p95: number | null;
  last_received_at: number | null;
  last_delivered_at: number | null;
  recent_error: string;
  answering: number;
}

/** The integrations as a whole, for the page that manages them. */
export interface IntegrationsDetail {
  version: string;
  channels: ChannelStanding[];
  mcp: { read: boolean; operate: boolean; public_url: string; endpoint: string };
}

/** One entrance and whether it stands, for the page that only asks questions. */
export interface IntegrationsSummaryEntry {
  name: string;
  state: ChannelStanding['state'];
}

/** What a channel form sends: the fields it has, each optional — absent means untouched, the mask
 * means kept, null takes the key out — and the version of the configuration as it was shown. */
export interface ChannelForm {
  version?: string;
  enabled?: boolean | null;
  app_id?: string | null;
  app_secret?: string | null;
  reply_scope?: string | null;
  bot_token?: string | null;
  app_token?: string | null;
  allowed_workspaces?: string[] | null;
  allowed_channels?: string[] | null;
}

/** How one MCP field stands: which value it takes, from where — the environment above the file
 * above the default — and whether the page may write it at all. */
export interface McpField {
  configured?: boolean;
  value?: string;
  source: 'env' | 'file' | 'default';
  editable: boolean;
}

/** The MCP tools' standing, field by field, with the copy-and-paste examples. */
export interface McpStanding {
  version: string;
  endpoint: string;
  public_url: McpField & { value: string };
  read: McpField;
  operate: McpField;
  examples: { cursor: string; claude: string; python: string };
}

/** One registered notification target as the page shows it: its alias, what it takes, its
 * problems in words, and how its tellings have gone of late. What it is reached with is not
 * the page's to see. */
export interface TargetShown {
  id: string;
  type: string;
  events: string[];
  detail: 'summary' | 'detailed';
  enabled: boolean;
  problem: string;
  deliveries: { event_id: string; kind: string; status: string; attempts: number; error: string; at: number }[];
}

/** The notification settings as they stand, for whoever keeps the service. */
export interface NotificationsStanding {
  version: string;
  enabled: boolean;
  targets: TargetShown[];
}

/** What the notifications form sends: the choices among the registered targets, against the
 * version of the configuration as it was shown. */
export interface NotificationsForm {
  version?: string;
  enabled?: boolean | null;
  targets?: { id: string; enabled?: boolean | null; events?: string[] | null; detail?: string | null }[];
}

/** What the MCP form sends: a token set by hand, made anew, or taken out — by its role — and the
 * address the tools are reached at. */
export interface McpForm {
  version?: string;
  public_url?: string | null;
  role?: 'read' | 'operate' | null;
  value?: string | null;
  generate?: boolean;
  clear?: boolean;
}

export interface StreamEvent {
  type: string;
  [key: string]: unknown;
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) throw (await ApiError.from(res)) ?? new ApiError(`${res.status} ${res.statusText}`, res.status);
  return res.json() as Promise<T>;
}

async function consumeSSE(
  res: Response,
  onEvent: (event: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  if (!res.ok || !res.body) {
    throw (await ApiError.from(res)) ?? new ApiError(`${res.status} ${res.statusText}`, res.status);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  const read = createSSEReader(onEvent);
  while (true) {
    if (signal?.aborted) break;
    const { done, value } = await reader.read();
    if (done) break;
    read(decoder.decode(value, { stream: true }));
  }
}

/** A built-in domain's title, type descriptions and example questions in the reader's language, by
 * stable id. The fields above stay as they are saved and built with; a description the reader
 * changed is shown as it is, not translated. */
export interface ProfileDisplay {
  title: string;
  entity_types: Record<string, string>;
  examples: string[];
}
export interface DomainProfile {
  schema_version: 1;
  id: string;
  version: number;
  title: string;
  domain_context: string;
  entity_types: Record<string, string>;
  relations: Record<string, { from: string[]; to: string[] }>;
  rules: string[];
  templates: Record<string, string>;
  examples: string[];
  /** Present when the service was asked for a language. */
  display?: ProfileDisplay;
}
/** A reason the service names for why a build cannot start: its stable code, what its message was
 * filled with, and that message. */
export interface Coded {
  code: string;
  params?: Record<string, unknown>;
  message: string;
}
export interface ProfileDraft {
  draft_id: string;
  revision: number;
  profile: DomainProfile;
  proposal?: { sampled: string[]; evidence: {kind: 'type' | 'relation'; id: string; name: string; doc_slug: string; quote: string}[] };
  discovery?: { job_id: string; status: string; error?: string; code?: string; params?: Record<string, unknown> };
}
export interface ProfileStatus {
  built: boolean;
  active: DomainProfile | null;
  configured: DomainProfile | null;
  draft: ProfileDraft | null;
  revision: string;
  read_only_config: boolean;
  configuration_error?: string | null;
  /** True while the service runs on the built-in sample workspace (`serve --demo`). */
  demo?: boolean;
}
export interface ProfilePreview {
  preview_id: string;
  documents: number;
  estimated_input_tokens: number;
  affected_pages: number;
  removed_types: string[];
  blockers: string[];
  /** The same reasons as `blockers`, named: what the page shows in the reader's language. */
  blocker_codes?: Coded[];
  mode: string;
}
export interface SpaceOverview {
  revision: string;
  entries: WikiTreePage[];
  groups: { type: string; count: number }[];
  entity_count: number;
  conflict_mentions: number;
  open_questions: string[];
  latest_change?: {sha: string; date: string; subject: string} | null;
  /** What each entity type is called, as a sample's domain names it in the language asked for. */
  type_names?: Record<string, string>;
}
const jsonBody = (method: string, body: unknown): RequestInit => ({
  method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
});

export const api = {
  /** The built-in domains. `lang` names the language their title, type descriptions and example
   * questions are shown in; what is saved and built with does not change with it. */
  profiles: (lang?: string) => request<DomainProfile[]>('/api/profiles' + (lang ? '?lang=' + encodeURIComponent(lang) : '')),
  profileStatus: (lang?: string) => request<ProfileStatus>('/api/profile' + (lang ? '?lang=' + encodeURIComponent(lang) : '')),
  overview: () => request<SpaceOverview>('/api/overview'),
  getSetupModel: () => request<{base_url: string; model: string}>('/api/setup/model'),
  saveSetupModel: (base_url: string, model: string, api_key?: string) =>
    request<{base_url: string; model: string}>('/api/setup/model', jsonBody('POST', {base_url, model, api_key})),
  checkModel: () => request<{model?: string; text: string; tools: string; vision?: string; streaming?: string; error?: string; error_code?: string}>(
    '/api/setup/check', { method: 'POST' }),
  createDraft: (profile_id: string, version: number) =>
    request<ProfileDraft>('/api/profile/drafts', jsonBody('POST', {profile_id, version})),
  updateDraft: (draft: ProfileDraft, profile: DomainProfile) =>
    request<ProfileDraft>(`/api/profile/drafts/${draft.draft_id}`, jsonBody('PUT', {revision: draft.revision, profile})),
  getDraft: (id: string) => request<ProfileDraft>(`/api/profile/drafts/${id}`),
  discover: (draft: ProfileDraft, selected_docs: string[]) =>
    request<{job_id: string; status: string}>(`/api/profile/drafts/${draft.draft_id}/discover`, jsonBody('POST', {revision: draft.revision, selected_docs})),
  cancelDiscovery: (draft: ProfileDraft) =>
    request<ProfileDraft>(`/api/profile/drafts/${draft.draft_id}/discover/cancel`, jsonBody('POST', {revision: draft.revision})),
  resetDiscovery: (draft: ProfileDraft) =>
    request<ProfileDraft>(`/api/profile/drafts/${draft.draft_id}/discover/reset`, jsonBody('POST', {revision: draft.revision})),
  previewProfile: (draft: ProfileDraft) =>
    request<ProfilePreview>(`/api/profile/drafts/${draft.draft_id}/preview`, jsonBody('POST', {revision: draft.revision})),
  applyProfile: (draft: ProfileDraft, preview: ProfilePreview) =>
    request<{run_id: string}>(`/api/profile/drafts/${draft.draft_id}/apply`, jsonBody('POST',
      {revision: draft.revision, preview_id: preview.preview_id, idempotency_key: preview.preview_id, archive_removed_types: preview.removed_types.length > 0})),


  getWikiTree: () => request<WikiTree>('/api/wiki/tree'),

  getWikiRevision: () => request<{ revision: string }>('/api/wiki/revision'),

  getConflicts: (revision?: string) => request<ConflictsResponse>('/api/wiki/conflicts' +
    (revision ? '?revision=' + encodeURIComponent(revision) : '')),

  decide: (issue: Issue, revision: string, decision: Decision, token: string) =>
    request('/api/wiki/conflicts/' + issue.issue_id + '/events', {
      method: 'POST', headers: { 'Content-Type': 'application/json', ...(token ? {Authorization: 'Bearer ' + token} : {}) },
      body: JSON.stringify({...decision, revision, evidence_hash: issue.evidence_hash, seq: issue.seq}),
    }),

  preview: (text: string, replay: boolean, retrieve_only: boolean, signal: AbortSignal) =>
    request<AuditReport>('/api/audits/preview', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({text, replay, retrieve_only}), signal}),

  /** The fixed report on a pre-built sample's own draft, read from that sample's documents. */
  sampleReplay: (sample: DemoSample, signal: AbortSignal) =>
    request<AuditReport>(`/api/demo/${encodeURIComponent(sample)}/audits/replay`, {signal}),

  getWikiPage: (path: string) =>
    request<WikiPageData>(`/api/wiki/page/${path.split('/').map(encodeURIComponent).join('/')}`),

  getWikiGraph: (params?: { entity_type?: string; center?: string; hops?: number }) => {
    const q = new URLSearchParams();
    if (params?.entity_type) q.set('entity_type', params.entity_type);
    if (params?.center) q.set('center', params.center);
    if (params?.hops !== undefined) q.set('hops', String(params.hops));
    const qs = q.toString();
    return request<WikiGraph>(`/api/wiki/graph${qs ? `?${qs}` : ''}`);
  },

  searchWiki: (q: string) => request<SearchResult>(`/api/wiki/search?q=${encodeURIComponent(q)}`),

  getHistory: (limit = 100) => request<HistoryCommit[]>(`/api/wiki/history?limit=${limit}`),

  getDiff: (sha: string) => request<{ sha: string; diff: string }>(`/api/wiki/diff/${encodeURIComponent(sha)}`),

  rollback: (sha: string) =>
    request<{ sha: string; warning?: string }>('/api/wiki/rollback', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sha }),
    }),

  streamQuery: async (
    question: string,
    history: HistoryTurn[],
    onEvent: (event: StreamEvent) => void,
    signal?: AbortSignal,
  ) => {
    const res = await fetch('/api/query', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question, history }),
      signal,
    });
    await consumeSSE(res, onEvent, signal);
  },

  getDocs: () => request<DocRecord[]>('/api/docs'),

  uploadDoc: (file: File) => {
    const form = new FormData();
    form.append('file', file);
    return request<{ doc_slug: string }>('/api/docs/upload', { method: 'POST', body: form });
  },

  /** Removes a document that was uploaded by hand, with the file it came from. The wiki keeps what it
   * drew from the document until the next incremental build. */
  deleteDoc: (slug: string) =>
    request<{ doc_slug: string }>(`/api/docs/${encodeURIComponent(slug)}`, { method: 'DELETE' }),

  getCorpusChanges: () => request<CorpusChanges>('/api/corpus/changes'),

  getBot: () => request<BotState>('/api/bot'),

  /** The text of a source document. `sample` names the pre-built sample it is from; without it the
   * document is the workspace's own, as of the run that published it when `runId` is given. */
  getSourceDoc: (slug: string, runId?: string | null, sample?: DemoSample) => {
    const qs = runId ? `?run_id=${encodeURIComponent(runId)}` : '';
    const base = sample ? `/api/demo/${encodeURIComponent(sample)}` : '/api';
    return request<{ doc_slug: string; text: string }>(`${base}/docs/${encodeURIComponent(slug)}${qs}`);
  },

  syncFeishu: (dryRun = false, stageOnly = false) =>
    request<{ dry_run: boolean; added?: string[]; modified?: string[]; deleted?: string[]; run_id?: string }>(
      `/api/sync/feishu?dry_run=${dryRun ? 'true' : 'false'}&stage_only=${stageOnly}`,
      { method: 'POST' },
    ),

  /** The most recent runs first, at most `limit` of them. */
  getRuns: (limit = 50) => request<RunSummary[]>(`/api/runs?limit=${limit}`),

  startBuild: (mode: 'full' | 'incremental') =>
    request<{ run_id: string }>('/api/runs/build', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode }),
    }),

  getRunDetail: (runId: string) => request<RunDetail>(`/api/runs/${encodeURIComponent(runId)}`),

  getTranscript: (runId: string, name: string) =>
    request<unknown[]>(`/api/runs/${encodeURIComponent(runId)}/transcripts/${encodeURIComponent(name)}`),

  resumeRun: (runId: string) =>
    request<{ run_id: string }>(`/api/runs/${encodeURIComponent(runId)}/resume`, { method: 'POST' }),

  /** Stops the active build at its next step; the staging area stays, so the run can be resumed. */
  cancelRun: (runId: string) =>
    request<{ run_id: string }>(`/api/runs/${encodeURIComponent(runId)}/cancel`, { method: 'POST' }),

  /** Deletes a run that is neither active nor published, staging area included. */
  discardRun: (runId: string) =>
    request<{ run_id: string }>(`/api/runs/${encodeURIComponent(runId)}`, { method: 'DELETE' }),

  streamRunEvents: async (
    runId: string,
    onEvent: (event: StreamEvent) => void,
    signal?: AbortSignal,
    after = 0,
  ) => {
    const res = await fetch(`/api/runs/${encodeURIComponent(runId)}/events?after=${after}`, { signal });
    await consumeSSE(res, onEvent, signal);
  },

  listPrompts: () => request<string[]>('/api/prompts'),

  getPrompt: (name: string) => request<PromptDetail>(`/api/prompts/${encodeURIComponent(name)}`),

  savePrompt: (name: string, content: string) =>
    request<PromptDetail>(`/api/prompts/${encodeURIComponent(name)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ content }),
    }),

  getConfig: () => request<ConfigFile>('/api/config'),

  getConfigExample: () => request<ConfigFile>('/api/config/example'),

  /** Writes the file as edited, and returns it as the page shows it. A secret left as `'********'`
   * keeps the value it had; the file is kept as it was before the save, one copy of it. */
  saveConfig: (text: string) =>
    request<ConfigFile>('/api/config', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
    }),

  /** The integrations as they stand, for anyone who may ask a question: which entrances there
   * are, and whether they stand. */
  getIntegrationsSummary: () => request<IntegrationsSummaryEntry[]>('/api/integrations/summary'),

  /** How every channel stands and what it runs on, for whoever keeps the service. */
  getIntegrations: () => request<IntegrationsDetail>('/api/integrations'),

  /** How the MCP tools stand, field by field: sources, editability, examples with a stand-in token. */
  getMcp: () => request<McpStanding>('/api/integrations/mcp'),

  /** Saves a channel's declared fields as the form says them. */
  saveChannel: (name: string, form: ChannelForm) =>
    request<{ saved: boolean; state: string; connected: boolean; detail: string; version: string }>(
      `/api/integrations/channels/${encodeURIComponent(name)}`,
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(form),
      },
    ),

  /** Checks a channel's configuration against its platform: nothing started, nothing sent. */
  testChannel: (name: string) =>
    request<{ name: string; state: string; detail: string }>(
      `/api/integrations/channels/${encodeURIComponent(name)}/test`,
      { method: 'POST' },
    ),

  /** Asks for a channel to be connected again as it is configured. */
  reconnectChannel: (name: string) =>
    request<{ reconnected: string }>(`/api/integrations/channels/${encodeURIComponent(name)}/reconnect`, {
      method: 'POST',
    }),

  /** The notification targets as they stand, with their tellings of late. */
  getNotifications: () => request<NotificationsStanding>('/api/notifications'),

  /** Chooses among the registered targets: which stand, what they take, how much they show. */
  saveNotifications: (form: NotificationsForm) =>
    request<{ saved: boolean; version: string }>('/api/notifications', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(form),
    }),

  /** Sends one fictional telling, marked as a test, by the same sender as any other. */
  testNotification: (id: string) =>
    request<{ sent: boolean; error?: string; permanent?: boolean }>(
      `/api/notifications/${encodeURIComponent(id)}/test`, { method: 'POST' }),

  /** Sets, makes, turns or takes out an MCP token, and names where the tools are reached. */
  saveMcp: (form: McpForm) =>
    request<{ role?: string; token?: string; saved: boolean; read?: boolean; operate?: boolean; public_url?: string; version?: string }>(
      '/api/integrations/mcp',
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(form),
      },
    ),
};


export type WikiLibrary = Pick<typeof api, 'getWikiTree' | 'getWikiRevision' | 'getWikiPage' | 'getWikiGraph' | 'searchWiki' | 'overview'>;

/** The library of one pre-built sample. A sample is read through its own address, so that nothing
 * of one sample is ever shown as another's. */
export const demoWiki = (sample: DemoSample): WikiLibrary => {
  const root = `/api/demo/${encodeURIComponent(sample)}`;
  return {
    getWikiTree: () => request<WikiTree>(`${root}/wiki/tree`),
    getWikiRevision: () => request<{ revision: string }>(`${root}/wiki/revision`),
    getWikiPage: (path) => request<WikiPageData>(`${root}/wiki/page/${path.split('/').map(encodeURIComponent).join('/')}`),
    getWikiGraph: (params) => {
      const query = new URLSearchParams();
      if (params?.entity_type) query.set('entity_type', params.entity_type);
      if (params?.center) query.set('center', params.center);
      if (params?.hops !== undefined) query.set('hops', String(params.hops));
      return request<WikiGraph>(`${root}/wiki/graph?${query}`);
    },
    searchWiki: (q) => request<SearchResult>(`${root}/wiki/search?q=${encodeURIComponent(q)}`),
    overview: () => request<SpaceOverview>(`${root}/overview?lang=${currentLocale()}`),
  };
};
