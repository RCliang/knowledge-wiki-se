import { createSSEReader } from './sse';

/** Typed client for kwiki.server FastAPI & SSE endpoints. */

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

export interface ConflictsResponse {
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

export interface StreamEvent {
  type: string;
  [key: string]: unknown;
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const data = await res.json();
      if (data?.detail) detail = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail);
    } catch {
      // keep status text
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

async function consumeSSE(
  res: Response,
  onEvent: (event: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  if (!res.ok || !res.body) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const data = await res.json();
      if (data?.detail) detail = String(data.detail);
    } catch {
      // ignore
    }
    throw new Error(detail);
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
}
export interface ProfileDraft {
  draft_id: string;
  revision: number;
  profile: DomainProfile;
  proposal?: { sampled: string[]; evidence: {kind: 'type' | 'relation'; id: string; name: string; doc_slug: string; quote: string}[] };
  discovery?: { job_id: string; status: string; error?: string };
}
export interface ProfileStatus {
  built: boolean;
  active: DomainProfile | null;
  configured: DomainProfile | null;
  draft: ProfileDraft | null;
  revision: string;
  read_only_config: boolean;
  configuration_error?: string | null;
}
export interface ProfilePreview {
  preview_id: string;
  documents: number;
  estimated_input_tokens: number;
  affected_pages: number;
  removed_types: string[];
  blockers: string[];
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
}
const jsonBody = (method: string, body: unknown): RequestInit => ({
  method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
});

export const api = {
  profiles: () => request<DomainProfile[]>('/api/profiles'),
  profileStatus: () => request<ProfileStatus>('/api/profile'),
  overview: () => request<SpaceOverview>('/api/overview'),
  getSetupModel: () => request<{base_url: string; model: string}>('/api/setup/model'),
  saveSetupModel: (base_url: string, model: string, api_key?: string) =>
    request<{base_url: string; model: string}>('/api/setup/model', jsonBody('POST', {base_url, model, api_key})),
  checkModel: () => request<{model?: string; text: string; tools: string; vision?: string; streaming?: string; error?: string}>(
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

  getConflicts: () => request<ConflictsResponse>('/api/wiki/conflicts'),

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

  getSourceDoc: (slug: string, runId?: string | null, demo = false) => {
    const qs = runId ? `?run_id=${encodeURIComponent(runId)}` : '';
    return request<{ doc_slug: string; text: string }>(`/api/${demo ? "demo/" : ""}docs/${encodeURIComponent(slug)}${qs}`);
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

  /** Writes the file as edited, and returns it as the page shows it. A secret left as `'********'`
   * keeps the value it had; the file is kept as it was before the save, one copy of it. */
  saveConfig: (text: string) =>
    request<ConfigFile>('/api/config', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
    }),
};


export const demoWiki: Pick<typeof api, 'getWikiTree' | 'getWikiRevision' | 'getWikiPage' | 'getWikiGraph' | 'searchWiki'> = {
  getWikiTree: () => request<WikiTree>('/api/demo/wiki/tree'),
  getWikiRevision: () => request<{ revision: string }>('/api/demo/wiki/revision'),
  getWikiPage: (path) => request<WikiPageData>(`/api/demo/wiki/page/${path.split('/').map(encodeURIComponent).join('/')}`),
  getWikiGraph: (params) => {
    const query = new URLSearchParams();
    if (params?.entity_type) query.set('entity_type', params.entity_type);
    if (params?.center) query.set('center', params.center);
    if (params?.hops !== undefined) query.set('hops', String(params.hops));
    return request<WikiGraph>(`/api/demo/wiki/graph?${query}`);
  },
  searchWiki: (q) => request<SearchResult>(`/api/demo/wiki/search?q=${encodeURIComponent(q)}`),
};
