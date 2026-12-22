export type Status =
  | 'reported'
  | 'alleged_by_officials'
  | 'charged'
  | 'confirmed_by_party'
  | 'admitted'
  | 'pleaded_guilty'
  | 'convicted'

export const STATUSES: Status[] = [
  'reported',
  'alleged_by_officials',
  'charged',
  'confirmed_by_party',
  'admitted',
  'pleaded_guilty',
  'convicted',
]

export interface GNode {
  id: string
  type: 'Person' | 'Organization' | 'GovernmentBody' | 'LegalCase' | 'Location' | 'Product'
  label: string
  descriptor: string | null
  n_mentions: number
  placeholder: boolean
  generic?: boolean
  community?: string | null
}

export interface GEdge {
  id: string
  source: string
  target: string
  predicate: string
  status: Status
  n_sources: number
  disputed: boolean
  value_conflict: boolean
  first_reported_at: string | null
  qualifiers: string[]
  claim_ids: string[]
}

export interface Graph {
  as_of: string | null
  nodes: GNode[]
  edges: GEdge[]
}

export interface ArticleItem {
  id: string
  outlet: string
  title: string
  published_at: string
  url: string
  paywalled: boolean
  n_claims: number
  copies: { id: string; outlet: string; url: string }[]
}

export interface EvidenceSpan {
  claim_id: string
  quote: string
  status: Status
  attributed_to: string | null
  start: number
  end: number
}

export interface ArticleDetail extends ArticleItem {
  summary: string | null
  excerpts: string[]
  evidence: EvidenceSpan[]
  entity_ids: string[]
  claim_ids: string[]
  edge_ids: string[]
  text: string | null
}

export interface EntityClaim {
  claim_id: string
  edge_id: string | null
  direction: 'in' | 'out'
  other: GNode
  qualifier: string | null
  value: string | null
  status: Status | null
  n_sources: number
  disputed: boolean
  value_conflict: boolean
  first_reported_at: string | null
  n_denials: number
}

export interface EntityDetail extends GNode {
  aliases: string[]
  claims_by_predicate: Record<string, EntityClaim[]>
}

export interface Quote {
  quote: string
  status: Status
  attributed_to: string | null
  outlet: string
  published_at: string
  article_id: string
  url: string
  start: number
  end: number
}

export interface EdgeEvidence {
  edge: GEdge & { source: GNode; target: GNode } & { subject: string; object: string }
  claims: {
    id: string
    qualifier: string | null
    value: string | null
    status: Status | null
    n_sources: number
    disputed: boolean
    value_conflict: boolean
    supporting: Quote[]
    disputing: Quote[]
  }[]
}

export interface SearchDebug {
  bm25_rank: number | null
  bm25_score: number | null
  dense_rank: number | null
  dense_score: number | null
  rrf: number | null
  rerank?: number
  boost?: number
  final_rank: number
  final_score: number
}

export interface SearchResult {
  chunk_id: string
  article_id: string
  outlet: string
  published_at: string
  title: string
  rank: number
  score: number
  snippet: string
  entity_ids: string[]
  claim_ids: string[]
  debug?: SearchDebug
}

export interface SearchResponse {
  query: string
  mode: string
  results: SearchResult[]
  linked?: Record<string, string>
  paths?: { nodes: string[]; hops: { from: string; predicate: string; to: string; status: Status }[] }[]
}

export interface AskSource {
  kind: 'chunk' | 'claim'
  text: string
  chunk_id?: string
  article_id?: string
  start?: number
  end?: number
  outlet?: string
  published_at?: string
  claim_id?: string
  edge_id?: string | null
}

export interface AskResponse {
  question: string
  as_of: string | null
  answer_markdown: string
  citations: string[]
  unknown_citations: string[]
  used_claim_ids: string[]
  path: string[]
  abstained: boolean
  missing: string | null
  sources: Record<string, AskSource>
  linked: Record<string, string>
  subgraph: { node_ids: string[]; edge_ids: string[] }
}

export type AgentEvent =
  | { type: 'plan'; task: string; sub_questions: string[] }
  | { type: 'thought'; text: string }
  | { type: 'tool_call'; n: number; name: string; input: Record<string, unknown> }
  | { type: 'tool_result'; n: number; name: string; summary: string; entity_ids: string[]; claim_ids: string[]; ms: number }
  | { type: 'hypothesis'; hypothesis: string; confidence: string }
  | { type: 'draft'; answer_markdown: string; confidence: string }
  | { type: 'verify'; passed: boolean; support_rate: number | null; dropped: { sentence: string; reason: string }[]; unknown_ids: string[] }
  | { type: 'budget'; reason: string }
  | { type: 'error'; message: string }
  | {
      type: 'final'
      answer_markdown: string
      confidence: string
      evidence: { finding: string; status: string; ids: string[] }[]
      open_questions: string[]
      verified: boolean
      support_rate: number | null
      dropped: number
      revisions: number
      claim_ids: string[]
      chunk_ids: string[]
      tool_calls: number
      llm_calls: number
      tokens: number
      seconds: number
    }

export interface GlobalResponse {
  question: string
  scope: 'global'
  abstained: boolean
  answer_markdown: string
  citations: string[]
  unknown_citations: string[]
  coverage: number
  verification: { passed: boolean; support_rate: number | null; dropped: { sentence: string; reason: string }[] }
  communities: { community: string; title: string; relevance: number }[]
  used_communities: string[]
  subgraph: { node_ids: string[]; edge_ids: string[] }
}

export interface Community {
  id: string
  title: string
  summary: string
  key_entities: string[]
  entities: string[]
  claim_ids: string[]
  n_sources: number
  pooled: boolean
}

export interface RetrievalConfig {
  'recall@10': number | null
  mrr: number | null
  'ndcg@10': number | null
  'judged@10': number | null
  p50_ms: number | null
  by_type: Record<string, number>
  per_question?: Record<string, number>
}

interface RetrievalRun {
  ts: string
  n_questions: number
  n_labels: number
  configs: Record<string, RetrievalConfig>
  other?: { rejected_by_reason?: Record<string, number>; entity_resolution?: { alias_pairs_merged: string; never_merge_kept_apart: string } } | null
}

interface AnswersRun {
  ts: string
  n: number
  citation_precision: number
  citation_coverage: number
  abstention_accuracy: string
  status_ok: string
  correctness_answerable: Record<'correct' | 'partial' | 'incorrect' | 'abstained', number>
}

interface AgentRun {
  ts: string
  tasks: number
  success: string
  mean_coverage: number | null
  status_ok: string
  verified_first_time: string
  within_budget: string
  cost_usd: number | null
  rows?: { id: string; task: string; success: boolean; coverage: number | null; tool_calls: number | null; seconds: number | null }[]
}

interface CorpusStats { articles: number; headlines: number; chunks: number; entities: number; threads: number; threads_one_source: number; threads_three_plus: number }

export interface EvalReport {
  corpus: CorpusStats
  baseline_corpus: Pick<CorpusStats, 'articles' | 'headlines' | 'chunks' | 'entities' | 'threads'>
  gold: {
    n: number
    n_original: number
    n_answerable: number
    types: Record<string, number>
    questions: { id: string; type: string; question: string }[]
    n_labels: number
    labels_by_grade: Record<string, number>
    labels_by_judge: Record<string, number>
  }
  // now = every question; original / added = the first 30 and the 30 added later, same run; before = earlier corpus
  retrieval: { now: RetrievalRun | null; original: RetrievalRun | null; added: RetrievalRun | null; before: RetrievalRun | null }
  answers: { now: AnswersRun | null; original: AnswersRun | null; added: AnswersRun | null; before: AnswersRun | null }
  agent: { now: AgentRun | null; before: AgentRun | null }
}
