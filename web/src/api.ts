/** Typed client for kwiki.server FastAPI & SSE endpoints. */

export interface WikiTreePage {
  path: string;
  slug: string;
  entity_type: string | null;
}

export interface WikiTreeGroup {
  name: string;
  count: number;
  pages: WikiTreePage[];
}

export interface WikiTree {
  count: number;
  groups: WikiTreeGroup[];
}

export interface SourceRef {
  doc_slug: string;
  title: string;
  url: string | null;
  revision_id: string | number | null;
  run_id: string | null;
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

export interface SearchResult {
  pages: string[];
  matches: string[];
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
}

export interface RunSummary {
  run_id: string;
  status: string;
  mode?: string;
  label?: string;
  error?: string | null;
  commit?: string;
  changes?: { added?: string[]; modified?: string[]; deleted?: string[] };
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
    skipped?: boolean;
    metadata_only?: boolean;
  } | null;
  checkpoint?: Record<string, unknown> | null;
  transcripts: string[];
}

export interface PromptDetail {
  name: string;
  content: string;
  builtin: string;
  overridden: boolean;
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
  let buffer = '';
  while (true) {
    if (signal?.aborted) break;
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let idx: number;
    while ((idx = buffer.indexOf('\n\n')) !== -1) {
      const raw = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);
      const dataLines: string[] = [];
      for (const line of raw.split(/\r?\n/)) {
        if (line.startsWith('data:')) {
          dataLines.push(line.slice(5).trimStart());
        }
      }
      if (dataLines.length > 0) {
        try {
          onEvent(JSON.parse(dataLines.join('\n')) as StreamEvent);
        } catch {
          // ignore malformed frame
        }
      }
    }
  }
}

export const api = {
  getWikiTree: () => request<WikiTree>('/api/wiki/tree'),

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
    request<{ sha: string }>('/api/wiki/rollback', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sha }),
    }),

  streamQuery: async (
    question: string,
    onEvent: (event: StreamEvent) => void,
    signal?: AbortSignal,
  ) => {
    const res = await fetch('/api/query', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question }),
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

  getSourceDoc: (slug: string, runId?: string | null) => {
    const qs = runId ? `?run_id=${encodeURIComponent(runId)}` : '';
    return request<{ doc_slug: string; text: string }>(`/api/docs/${encodeURIComponent(slug)}${qs}`);
  },

  syncFeishu: (dryRun = false) =>
    request<{ dry_run: boolean; added?: string[]; modified?: string[]; deleted?: string[]; run_id?: string }>(
      `/api/sync/feishu?dry_run=${dryRun ? 'true' : 'false'}`,
      { method: 'POST' },
    ),

  getRuns: () => request<RunSummary[]>('/api/runs'),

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

  getConfig: () => request<Record<string, unknown>>('/api/config'),

  saveConfig: (body: Record<string, unknown>) =>
    request<Record<string, unknown>>('/api/config', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),
};
