import type { EvalReport, AgentEvent, ArticleDetail, AskResponse, Community, GlobalResponse, ArticleItem, EdgeEvidence, EntityDetail, Graph, SearchResponse } from './types'

const BASE = '/api'

async function get<T>(path: string, params: Record<string, string | number | boolean | null | undefined> = {}) {
  const qs = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined) qs.set(k, String(v))
  const res = await fetch(`${BASE}${path}${qs.size ? `?${qs}` : ''}`)
  if (!res.ok) throw new Error(`${res.status} ${await res.text()}`)
  return (await res.json()) as T
}

async function post<T>(path: string, body: unknown) {
  const res = await fetch(`${BASE}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!res.ok) throw new Error(`${res.status} ${await res.text()}`)
  return (await res.json()) as T
}

// EventSource only does GET, so the investigate stream is read with fetch and split on blank lines.
async function stream(path: string, body: unknown, onEvent: (e: AgentEvent) => void) {
  const res = await fetch(`${BASE}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!res.ok || !res.body) throw new Error(`${res.status} ${await res.text()}`)
  const reader = res.body.getReader()
  const dec = new TextDecoder()
  let buf = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buf += dec.decode(value, { stream: true })
    let i
    while ((i = buf.indexOf('\n\n')) >= 0) {
      const block = buf.slice(0, i)
      buf = buf.slice(i + 2)
      const data = block.split('\n').find((l) => l.startsWith('data: '))
      if (data) onEvent(JSON.parse(data.slice(6)) as AgentEvent)
    }
  }
}

const live = {
  graph: (asOf: string | null) => get<Graph>('/graph', { as_of: asOf }),
  articles: () => get<ArticleItem[]>('/articles'),
  article: (id: string) => get<ArticleDetail>(`/articles/${id}`),
  entity: (id: string) => get<EntityDetail>(`/entities/${id}`),
  evidence: (id: string) => get<EdgeEvidence>(`/edges/${id}/evidence`),
  ask: (question: string, asOf: string | null) => post<AskResponse>('/ask', { question, as_of: asOf }),
  askGlobal: (question: string) => post<GlobalResponse>('/ask', { question, scope: 'global' }),
  communities: () => get<{ modularity: number; communities: Community[] }>('/communities'),
  investigate: (task: string, onEvent: (e: AgentEvent) => void) => stream('/investigate', { task }, onEvent),
  search: (q: string, mode: string, debug: boolean) => get<SearchResponse>('/search', { q, mode, k: 10, debug }),
  evalReport: () => get<EvalReport>('/eval'),
}

// --- Static snapshot (GitHub Pages): no server. scripts/build_site.py wrote every response the app can
// ask for as a JSON file under data/, and recorded the example queries; this reads those files instead.
export const STATIC = import.meta.env.VITE_STATIC === '1'
export type Examples = Record<string, string[]>

const files = new Map<string, Promise<unknown>>()
function file<T>(path: string): Promise<T> {
  if (!files.has(path))
    files.set(
      path,
      fetch(`${import.meta.env.BASE_URL}data/${path}`).then((r) => {
        if (!r.ok) throw new Error(`not in this snapshot: ${path}`)
        return r.json()
      }),
    )
  return files.get(path) as Promise<T>
}

export const examples = (): Promise<Examples> => (STATIC ? file<Examples>('examples.json') : Promise.resolve({}))

const norm = (q: string) => q.trim().toLowerCase().replace(/[?.!\s]+$/, '')
async function recorded<T>(kind: string, dir: string, q: string): Promise<T> {
  const ex = await examples()
  const i = (ex[kind] ?? []).findIndex((e) => norm(e) === norm(q))
  if (i < 0) throw new Error('This public snapshot has no server behind it, so it replays recorded queries. Ask, Global and Investigate replay recorded examples: pick one from the list under the search box. Keyword, Semantic and Hybrid search accept any query.')
  await new Promise((r) => setTimeout(r, 350)) // long enough to see that something ran
  return file<T>(`${dir}/${i}.json`)
}

const snapshot: typeof live = {
  graph: async (asOf) => {
    if (!asOf) return file<Graph>('graph/latest.json')
    const dates = await file<string[]>('graph/index.json')
    const d = dates.filter((x) => x <= asOf).pop()
    return d ? file<Graph>(`graph/${d}.json`) : { as_of: asOf, nodes: [], edges: [] }
  },
  articles: () => file('articles.json'),
  article: (id) => file(`articles/${id}.json`),
  entity: (id) => file(`entities/${id}.json`),
  evidence: (id) => file(`edges/${id}.json`),
  ask: (q) => recorded('ask', 'ask', q),
  askGlobal: (q) => recorded('global', 'global', q),
  communities: () => file('communities.json'),
  evalReport: () => file('eval.json'),
  investigate: async (task, onEvent) => {
    const events = await recorded<AgentEvent[]>('investigate', 'investigate', task)
    for (const ev of events) {
      await new Promise((r) => setTimeout(r, ev.type === 'tool_result' ? 700 : 350))
      onEvent(ev)
    }
  },
  search: async (q, mode) => (await import('./localSearch')).localSearch(q, mode), // runs in the browser
}

export const api = STATIC ? snapshot : live
