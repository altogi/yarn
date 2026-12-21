// Right drawer: entity, yarn (evidence), article reader, search results with the debug panel, or a cited answer.
import { type ReactNode, useEffect, useRef, useState } from 'react'
import { api, STATIC } from './api'
import { COMMUNITY_COLOURS, TYPES } from './cards'
import type { AgentEvent, ArticleDetail, AskResponse, GlobalResponse, EdgeEvidence, EntityDetail, Quote, SearchResponse } from './types'

export type View =
  | { kind: 'entity'; id: string }
  | { kind: 'edge'; id: string }
  | { kind: 'reader'; articleId: string; start?: number; end?: number }
  | { kind: 'search'; response: SearchResponse; debug: boolean }
  | { kind: 'ask'; response: AskResponse }
  | { kind: 'investigate'; task: string; events: AgentEvent[]; running: boolean }
  | { kind: 'global'; response: GlobalResponse }
  | null

interface Props {
  view: View
  onView: (v: View) => void
  onClose: () => void
  edgeForClaim?: (claimId: string) => string | undefined
}

const human = (s: string | null) => (s ?? 'no support').replaceAll('_', ' ')

export default function Drawer({ view, onView, onClose, edgeForClaim }: Props) {
  if (!view) {
    return (
      <aside className="drawer empty">
        <p className="kicker">How to read the board</p>
        <h2>Every thread is a sourced claim</h2>
        <p className="muted">
          Nodes are the people, companies, government bodies, court cases and places in the story. A thread between two of them is something
          a source said, with its strongest status: charged, alleged, reported or under investigation.
        </p>
        <ul className="key">
          {Object.entries(TYPES).slice(0, 5).map(([t, m]) => (
            <li key={t}>
              <i className={`glyph g-${t}`} style={{ background: m.colour }} /> {m.label}
            </li>
          ))}
        </ul>
        <ul className="how">
          <li><b>Click a node</b> for everything claimed about it.</li>
          <li><b>Click a thread</b> for the quotes and sources behind it.</li>
          <li><b>Click a headline</b> to see what that article supports.</li>
          <li><b>Ask</b> a question above for a cited answer traced on the board.</li>
        </ul>
      </aside>
    )
  }
  return (
    <aside className="drawer">
      <button className="close" onClick={onClose} aria-label="close">×</button>
      {view.kind === 'entity' && <EntityView id={view.id} onView={onView} />}
      {view.kind === 'edge' && <EdgeView id={view.id} onView={onView} />}
      {view.kind === 'reader' && <Reader {...view} />}
      {view.kind === 'global' && <GlobalView response={view.response} onView={onView} edgeForClaim={edgeForClaim} />}
      {view.kind === 'investigate' && <InvestigateView {...view} onView={onView} edgeForClaim={edgeForClaim} />}
      {view.kind === 'ask' && <AskView response={view.response} onView={onView} />}
      {view.kind === 'search' && <SearchView response={view.response} debug={view.debug} onView={onView} />}
    </aside>
  )
}

function useFetch<T>(fn: () => Promise<T>, key: string): T | null {
  // keep the key with the data, so a stale response never shows under a new key
  const [state, setState] = useState<{ key: string; data: T } | null>(null)
  useEffect(() => {
    let live = true
    fn().then((data) => live && setState({ key, data }))
    return () => {
      live = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
  return state?.key === key ? state.data : null
}

// "A Malaysian company …" and "Malaysian company …" are the same text to a reader
const same = (t: string) => t.toLowerCase().replace(/^(a|an|the)\s+/, '').replace(/[.\s]+$/, '')
const aka = (e: EntityDetail) => e.aliases.filter((a) => same(a) !== same(e.label) && same(a) !== same(e.descriptor ?? ''))

function EntityView({ id, onView }: { id: string; onView: (v: View) => void }) {
  const e = useFetch<EntityDetail>(() => api.entity(id), id)
  if (!e) return <p className="muted">Loading…</p>
  return (
    <div>
      <p className="kicker">
        <i className={`glyph g-${e.type}`} style={{ background: TYPES[e.type as keyof typeof TYPES]?.colour }} /> {TYPES[e.type as keyof typeof TYPES]?.one ?? e.type}
        {e.placeholder && ' · unnamed in court papers'}
        {e.generic && ' · not named in the sources'}
      </p>
      <h2>{e.label}</h2>
      {e.descriptor && same(e.descriptor) !== same(e.label) && <p className="muted">{e.descriptor}</p>}
      {aka(e).length > 0 && <p className="small">Also: {aka(e).slice(0, 6).join(' · ')}</p>}
      {e.placeholder && (
        <p className="note">
          <b>A court-paper label, not a name.</b> Prosecutors refer to this party by a placeholder, and the graph keeps it exactly as written. It does not guess who is behind it, even where press reports do: an identification only appears here if a source states it, as its own thread.
        </p>
      )}
      {e.generic && (
        <p className="note">
          <b>A description, not a name.</b> The sources mention this party without naming it, so it stays a separate card. It may be the same as a named card on the board; the graph only merges two cards when the sources say they are the same.
        </p>
      )}
      {Object.entries(e.claims_by_predicate).map(([pred, cs]) => (
        <section key={pred}>
          <h3>{pred.replaceAll('_', ' ').toLowerCase()}</h3>
          <ul className="claims">
            {cs.map((c) => (
              <li key={c.claim_id}>
                <button className="link" disabled={!c.edge_id} onClick={() => c.edge_id && onView({ kind: 'edge', id: c.edge_id })}>
                  {c.direction === 'in' ? '← ' : '→ '}
                  {c.other.label}
                  {c.qualifier && <em> ({c.qualifier})</em>}
                  {c.value && <em> · {c.value}</em>}
                </button>
                <span className={`status s-${c.status}`}>{human(c.status)}</span>
                <span className="small"> {c.n_sources} src</span>
                {(c.disputed || c.n_denials > 0) && <b className="badge" title="disputed">!</b>}
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  )
}

function QuoteItem({ q, onView }: { q: Quote; onView: (v: View) => void }) {
  return (
    <li className="quote">
      <blockquote>“{q.quote}”</blockquote>
      <div className="small">
        <span className={`status s-${q.status}`}>{human(q.status)}</span>
        {q.attributed_to && <> per {q.attributed_to}</>} — {q.outlet}, {q.published_at}{' '}
        <button className="link" onClick={() => onView({ kind: 'reader', articleId: q.article_id, start: q.start, end: q.end })}>
          in context
        </button>{' '}
        <a href={q.url} target="_blank" rel="noreferrer">source ↗</a>
      </div>
    </li>
  )
}

function EdgeView({ id, onView }: { id: string; onView: (v: View) => void }) {
  const ev = useFetch<EdgeEvidence>(() => api.evidence(id), id)
  if (!ev) return <p className="muted">Loading…</p>
  const { edge } = ev
  return (
    <div>
      <p className="kicker">Yarn · first reported {edge.first_reported_at}</p>
      <h2>
        <button className="link" onClick={() => onView({ kind: 'entity', id: edge.source.id })}>{edge.source.label}</button>{' '}
        <span className="pred">{edge.predicate.replaceAll('_', ' ').toLowerCase()}</span>{' '}
        <button className="link" onClick={() => onView({ kind: 'entity', id: edge.target.id })}>{edge.target.label}</button>
      </h2>
      <p>
        <span className={`status s-${edge.status}`}>{human(edge.status)}</span> · {edge.n_sources} independent source
        {edge.n_sources === 1 ? '' : 's'}
        {edge.disputed && <> · <b className="badge">!</b> disputed</>}
      </p>
      {ev.claims.map((c) => (
        <section key={c.id}>
          {(c.qualifier || c.value) && (
            <h3>
              {c.qualifier}
              {c.value && <> · {c.value}</>}
              {c.value_conflict && <span className="warn"> (sources give different figures)</span>}
            </h3>
          )}
          <ul className="quotes">{c.supporting.map((q, i) => <QuoteItem key={i} q={q} onView={onView} />)}</ul>
          {c.disputing.length > 0 && (
            <>
              <h3 className="deny">Disputed by</h3>
              <ul className="quotes">{c.disputing.map((q, i) => <QuoteItem key={i} q={q} onView={onView} />)}</ul>
            </>
          )}
        </section>
      ))}
    </div>
  )
}

function Reader({ articleId, start, end }: { articleId: string; start?: number; end?: number }) {
  const a = useFetch<ArticleDetail>(() => api.article(articleId), articleId)
  const mark = useRef<HTMLElement>(null)
  useEffect(() => {
    mark.current?.scrollIntoView({ block: 'center' })
  }, [a, start])
  if (!a) return <p className="muted">Loading…</p>
  const text = a.text ?? ''
  return (
    <div>
      <p className="kicker">{a.outlet} · {a.published_at} · <a href={a.url} target="_blank" rel="noreferrer">source ↗</a></p>
      <h2>{a.title}</h2>
      {!a.text ? (
        <div>
          <p className="muted">
            {STATIC ? 'The full text is not republished here. ' : 'No local text (paywalled or not fetched). '}
            {a.evidence.length ? 'These are the sentences the graph quotes from this article:' : ''}
          </p>
          {a.evidence.map((e, i) => (
            <blockquote key={i} className={e.start === start ? 'quote on' : 'quote'}>“{e.quote}”</blockquote>
          ))}
          <p><a href={a.url} target="_blank" rel="noreferrer">Read the original at {a.outlet} ↗</a></p>
        </div>
      ) : start !== undefined && end !== undefined ? (
        <div className="article-text">
          {text.slice(0, start)}
          <mark ref={mark}>{text.slice(start, end)}</mark>
          {text.slice(end)}
        </div>
      ) : (
        <div className="article-text">{text}</div>
      )}
    </div>
  )
}

function SearchView({ response, debug, onView }: { response: SearchResponse; debug: boolean; onView: (v: View) => void }) {
  return (
    <div>
      <p className="kicker">{response.mode} · “{response.query}”</p>
      {debug && <DebugPanel response={response} />}
      <ol className="results">
        {response.results.map((r) => (
          <li key={r.chunk_id}>
            <button className="link" onClick={() => onView({ kind: 'reader', articleId: r.article_id })}>{r.title}</button>
            <div className="small">{r.outlet} · {r.published_at}</div>
            <p className="snippet">{r.snippet}…</p>
          </li>
        ))}
      </ol>
    </div>
  )
}

const fmt = (x: number | null | undefined, d = 3) => (x === null || x === undefined ? '—' : x.toFixed(d))

function DebugPanel({ response }: { response: SearchResponse }) {
  return (
    <div className="debug" data-testid="debug-panel">
      <h3>Retrieval debug</h3>
      {response.linked && Object.keys(response.linked).length > 0 && (
        <p className="small">Linked: {Object.values(response.linked).join(', ')}</p>
      )}
      {response.paths?.slice(0, 2).map((p, i) => (
        <p className="small" key={i}>Path: {p.hops.map((h) => `${h.from} –${h.predicate}→ ${h.to} (${h.status})`).join(' · ')}</p>
      ))}
      <div className="scroll">
      <table>
        <thead>
          <tr><th>#</th><th>source</th><th>BM25</th><th>dense</th><th>RRF</th><th>rerank</th><th>boost</th><th>final</th></tr>
        </thead>
        <tbody>
          {response.results.map((r) => {
            const d = r.debug
            return (
              <tr key={r.chunk_id}>
                <td>{r.rank}</td>
                <td title={r.title}>{r.outlet.slice(0, 14)}</td>
                <td>{d?.bm25_rank ? `${fmt(d.bm25_score, 1)} #${d.bm25_rank}` : '—'}</td>
                <td>{d?.dense_rank ? `${fmt(d.dense_score, 3)} #${d.dense_rank}` : '—'}</td>
                <td>{fmt(d?.rrf, 4)}</td>
                <td>{fmt(d?.rerank, 2)}</td>
                <td>{d?.boost ?? '—'}</td>
                <td>{fmt(d?.final_score, 3)}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
      </div>
      <p className="small muted">— = not in that retriever's top 50. Final = σ(rerank) + λ·boost in graph mode.</p>
    </div>
  )
}

// Minimal markdown: paragraphs, "- " bullets, **bold**, *italic*, and [C3]/[K7] citation chips.
const ASK_ID = '[CK]\\d+'
const AGENT_ID = 'a_[0-9a-f]{12}_c\\d{3}|cl_[0-9a-f]{12}'

function Inline({ text, cite, ids = ASK_ID }: { text: string; cite: (id: string) => ReactNode; ids?: string }) {
  const parts = text.split(new RegExp(`(\\[(?:${ids})\\]|\\*\\*[^*]+\\*\\*|\\*[^*]+\\*)`, 'g'))
  return (
    <>
      {parts.map((p, i) => {
        const c = p.match(new RegExp(`^\\[(${ids})\\]$`))
        if (c) return <span key={i}>{cite(c[1])}</span>
        if (p.startsWith('**') && p.endsWith('**')) return <strong key={i}>{p.slice(2, -2)}</strong>
        if (p.length > 2 && p.startsWith('*') && p.endsWith('*')) return <em key={i}>{p.slice(1, -1)}</em>
        return p
      })}
    </>
  )
}

function AskView({ response, onView }: { response: AskResponse; onView: (v: View) => void }) {
  const [open, setOpen] = useState<string | null>(null)
  const cite = (id: string) => {
    const s = response.sources[id]
    if (!s) return <span className="cite bad" title="not in the context">[{id}]</span>
    return (
      <button className={`cite ${s.kind}`} onClick={() => setOpen(open === id ? null : id)} title={s.text.slice(0, 200)}>
        {id}
      </button>
    )
  }
  const lines = response.answer_markdown.split('\n').filter((l) => l.trim())
  const src = open ? response.sources[open] : null
  return (
    <div className="ask" data-testid="ask-answer">
      <p className="kicker">Ask{response.as_of ? ` · as of ${response.as_of}` : ''} · “{response.question}”</p>
      {response.abstained && <p className="abstain">The sources don't answer this.</p>}
      <div className="answer">
        {lines.map((l, i) =>
          /^\s*[-*•] /.test(l) ? (
            <li key={i}><Inline text={l.replace(/^\s*[-*•] /, '')} cite={cite} /></li>
          ) : (
            <p key={i}><Inline text={l} cite={cite} /></p>
          ),
        )}
      </div>
      {response.missing && <p className="small muted">Not established by the sources: {response.missing}</p>}
      {src && open && (
        <div className="source-card">
          <div className="small">[{open}] {src.kind === 'claim' ? 'graph claim' : `${src.outlet} · ${src.published_at}`}</div>
          <p>{src.text}</p>
          {src.kind === 'claim' && src.edge_id && (
            <button className="link" onClick={() => onView({ kind: 'edge', id: src.edge_id! })}>Open the evidence for this thread →</button>
          )}
          {src.kind === 'chunk' && src.article_id && (
            <button className="link" onClick={() => onView({ kind: 'reader', articleId: src.article_id!, start: src.start, end: src.end })}>
              Read in context →
            </button>
          )}
        </div>
      )}
      <p className="small muted">{response.citations.length} sources cited · the threads used are highlighted on the board</p>
    </div>
  )
}

function Markdown({ md, cite, ids }: { md: string; cite: (id: string) => ReactNode; ids?: string }) {
  const lines = md.split('\n').filter((l) => l.trim())
  return (
    <div className="answer">
      {lines.map((l, i) =>
        /^\s*[-*•] /.test(l) ? (
          <li key={i}><Inline text={l.replace(/^\s*[-*•] /, '')} cite={cite} ids={ids} /></li>
        ) : (
          <p key={i}><Inline text={l} cite={cite} ids={ids} /></p>
        ),
      )}
    </div>
  )
}

function InvestigateView({
  task,
  events,
  running,
  onView,
  edgeForClaim,
}: {
  task: string
  events: AgentEvent[]
  running: boolean
  onView: (v: View) => void
  edgeForClaim?: (claimId: string) => string | undefined
}) {
  const final = events.find((e) => e.type === 'final') as Extract<AgentEvent, { type: 'final' }> | undefined
  const cite = (id: string) => {
    const isClaim = id.startsWith('cl_')
    const open = () => {
      if (isClaim) {
        const e = edgeForClaim?.(id)
        if (e) onView({ kind: 'edge', id: e })
      } else onView({ kind: 'reader', articleId: id.replace(/_c\d{3}$/, '') })
    }
    return (
      <button className={`cite ${isClaim ? 'claim' : 'chunk'}`} onClick={open} title={id}>
        {isClaim ? 'claim' : 'src'}
      </button>
    )
  }
  return (
    <div className="investigate" data-testid="investigate-trace">
      <p className="kicker">Investigate · “{task}”</p>
      <ol className="trace">
        {events.map((e, i) => {
          switch (e.type) {
            case 'plan':
              return (
                <li key={i} className="ev plan">
                  <b>Plan</b>
                  <ul>{e.sub_questions.map((q, j) => <li key={j}>{q}</li>)}</ul>
                </li>
              )
            case 'tool_call':
              return (
                <li key={i} className="ev call">
                  <code>#{e.n} {e.name}</code> <span className="muted small">{Object.values(e.input).map(String).join(' · ')}</span>
                </li>
              )
            case 'tool_result':
              return (
                <li key={i} className="ev result small">
                  ↳ {e.summary} <span className="muted">({e.ms} ms)</span>
                </li>
              )
            case 'hypothesis':
              return (
                <li key={i} className="ev hyp">
                  <b>Hypothesis</b> ({e.confidence}): {e.hypothesis}
                </li>
              )
            case 'draft':
              return <li key={i} className="ev small muted">Draft submitted ({e.confidence} confidence)</li>
            case 'verify':
              return (
                <li key={i} className={`ev verify ${e.passed ? 'ok' : 'bad'}`}>
                  <b>Verify</b>: {e.passed ? 'every sentence supported' : `${e.dropped.length} sentence(s) unsupported`}
                  {e.dropped.map((d, j) => <div key={j} className="small muted">✗ {d.sentence.slice(0, 140)} ({d.reason})</div>)}
                </li>
              )
            case 'budget':
            case 'error':
              return <li key={i} className="ev bad">{e.type === 'budget' ? e.reason : e.message}</li>
            default:
              return null
          }
        })}
        {running && <li className="ev muted small">working…</li>}
      </ol>
      {final && (
        <div className="brief">
          <h3>Brief <span className="small muted">· {final.confidence} confidence · {final.verified ? 'verified' : `${final.dropped} unsupported sentence(s) removed`}</span></h3>
          <Markdown md={final.answer_markdown} cite={cite} ids={AGENT_ID} />
          {final.evidence.length > 0 && (
            <table className="evidence">
              <thead><tr><th>Finding</th><th>Status</th><th>Sources</th></tr></thead>
              <tbody>
                {final.evidence.map((r, j) => (
                  <tr key={j}><td>{r.finding}</td><td>{r.status}</td><td>{r.ids.map((id) => <span key={id}>{cite(id)}</span>)}</td></tr>
                ))}
              </tbody>
            </table>
          )}
          {final.open_questions.length > 0 && (
            <>
              <h4>Open questions</h4>
              <ul>{final.open_questions.map((q, j) => <li key={j}>{q}</li>)}</ul>
            </>
          )}
          <p className="small muted">
            {final.tool_calls} tool calls · {final.llm_calls} model calls · {(final.tokens / 1000).toFixed(0)}k tokens · {final.seconds} s
          </p>
        </div>
      )}
    </div>
  )
}


function GlobalView({
  response: r,
  onView,
  edgeForClaim,
}: {
  response: GlobalResponse
  onView: (v: View) => void
  edgeForClaim?: (claimId: string) => string | undefined
}) {
  const cite = (id: string) => (
    <button
      className="cite claim"
      title={id}
      onClick={() => {
        const e = edgeForClaim?.(id)
        if (e) onView({ kind: 'edge', id: e })
      }}
    >
      claim
    </button>
  )
  const v = r.verification
  return (
    <div className="global" data-testid="global-answer">
      <p className="kicker">Global · “{r.question}”</p>
      {r.abstained ? <p className="muted">The communities don't answer this question.</p> : <Markdown md={r.answer_markdown} cite={cite} ids={AGENT_ID} />}
      <p className="small muted">
        {v.passed ? 'Verified: every sentence supported by the claims it cites' : `${v.dropped.length} unsupported sentence(s) removed by the verifier`} ·
        {' '}{r.citations.length} claims cited · coverage {Math.round(r.coverage * 100)}%
      </p>
      <h4>Communities consulted (map step)</h4>
      <ul className="communities">
        {[...r.communities].sort((a, b) => b.relevance - a.relevance).map((c) => (
          <li key={c.community} className={r.used_communities.includes(c.community) ? '' : 'muted'}>
            <span className="swatch" style={{ background: COMMUNITY_COLOURS[c.community] ?? '#999' }} />
            <span className="ctitle">{c.title}</span>
            <span className="bar"><span style={{ width: `${c.relevance}%` }} /></span>
            <span className="small">{c.relevance}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}
