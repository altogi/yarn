import '@fontsource-variable/manrope'
import { Fragment, useEffect, useMemo, useState } from 'react'
import { api, examples, STATIC, type Examples } from './api'
import Board, { type Highlight } from './Board'
import Evaluation from './Evaluation'
import Drawer, { type View } from './Drawer'
import Rail from './Rail'
import Timeline from './Timeline'
import type { ArticleDetail, ArticleItem, Graph } from './types'

const MODES = [
  { id: 'bm25', label: 'Keyword' },
  { id: 'dense', label: 'Semantic' },
  { id: 'graph', label: 'Hybrid', title: 'BM25 + dense (RRF), reranked, graph-boosted' },
  { id: 'ask', label: 'Ask', disabled: false, title: 'A cited answer from the sources' },
  { id: 'global', label: 'Global', disabled: false, title: 'Story-wide questions, answered from community summaries (map-reduce)' },
  { id: 'investigate', label: 'Investigate', disabled: false, title: 'An agent that plans, gathers, checks for denials and verifies its brief' },
]

// The (i) next to the modes: what each one does, in one line, and when to use it.
const HELP: [string, string, string][] = [
  ['Keyword', 'Finds passages that contain your exact words (BM25), weighting rare words more.', 'Best for names and terms: “Speedmatrix”, “Operation Gatekeeper”.'],
  ['Semantic', 'Finds passages that mean the same thing, even with different words (sentence embeddings).', 'Best for paraphrases: “who helped move the servers?”'],
  ['Hybrid', 'Runs both, merges the two rankings, re-scores the top hits with a slower, more accurate model, and lifts passages about entities the graph links to your query.', 'The default: the most accurate of the three in the evaluation.'],
  ['Ask', 'Writes a short answer from the retrieved passages and graph claims. Every sentence carries a citation and keeps the status word of its source (charged is not convicted).', 'For a specific question: “What links the Super Micro indictment to Alice Huang?”'],
  ['Global', 'Answers from summaries of the graph’s communities (clusters of closely linked entities) instead of single passages.', 'For whole-story questions: “What are the main threads?”'],
  ['Investigate', 'An agent plans sub-questions, calls the search and graph tools over several steps, looks for denials, and has its brief checked sentence by sentence before showing it.', 'For open tasks: “Build a who’s-who of everyone charged.”'],
]

const PLACEHOLDER: Record<string, string> = {
  bm25: 'Search by keyword, e.g. Speedmatrix re-export',
  dense: 'Search by meaning, e.g. who helped move the servers?',
  graph: 'Search the story…',
  ask: 'Ask a question, e.g. What links the Super Micro indictment to Alice Huang?',
  global: 'Ask about the whole story, e.g. What are the main threads?',
  investigate: 'Give the investigator a task…',
}
const SEARCH = ['bm25', 'dense', 'graph']
const SUBMIT: Record<string, string> = { ask: 'Ask', global: 'Ask', investigate: 'Investigate' }

let modelReady = false // the in-browser embedding model, once fetched

export default function App() {
  const [theme, setTheme] = useState(() => localStorage.getItem('yarn.ui.theme') ?? 'dark')
  const [graph, setGraph] = useState<Graph | null>(null)
  const [asOf, setAsOf] = useState<string | null>(null)
  const [articles, setArticles] = useState<ArticleItem[]>([])
  const [view, setView] = useState<View>(null)
  const [highlight, setHighlight] = useState<Highlight | null>(null)
  const [pulse, setPulse] = useState<string[]>([])
  const [mode, setMode] = useState('graph')
  const [query, setQuery] = useState('')
  const [debug, setDebug] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [recorded, setRecorded] = useState<Examples>({})
  const [picking, setPicking] = useState(false)
  const [help, setHelp] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [page, setPage] = useState(() => (location.hash === '#evaluation' ? 'evaluation' : 'board'))

  useEffect(() => {
    const onHash = () => setPage(location.hash === '#evaluation' ? 'evaluation' : 'board')
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])

  useEffect(() => {
    examples().then(setRecorded, () => {})
  }, [])

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    localStorage.setItem('yarn.ui.theme', theme)
  }, [theme])

  useEffect(() => {
    api.articles().then(setArticles, (e) => setError(String(e)))
  }, [])

  useEffect(() => {
    api.graph(asOf).then(setGraph, (e) => setError(String(e)))
  }, [asOf])

  const edgesByClaim = useMemo(() => {
    const m = new Map<string, string>()
    graph?.edges.forEach((e) => e.claim_ids.forEach((c) => m.set(c, e.id)))
    return m
  }, [graph])

  function openArticle(a: ArticleDetail | null) {
    setHighlight(a ? { nodes: a.entity_ids, edges: a.edge_ids } : null)
  }

  async function runSearch(q = query) {
    const query = q
    setPicking(false)
    if (!query.trim()) return
    setBusy(true)
    setError(null)
    try {
      if (mode === 'investigate') {
        const task = query
        let events: import('./types').AgentEvent[] = []
        const seenNodes = new Set<string>()
        const seenEdges = new Set<string>()
        setView({ kind: 'investigate', task, events, running: true })
        await api.investigate(task, (ev) => {
          events = [...events, ev]
          setView({ kind: 'investigate', task, events, running: ev.type !== 'final' })
          if (ev.type === 'tool_result') {
            const edges = ev.claim_ids.map((c) => edgesByClaim.get(c)).filter(Boolean) as string[]
            ev.entity_ids.forEach((n) => seenNodes.add(n))
            edges.forEach((e) => seenEdges.add(e))
            setPulse([...ev.entity_ids, ...edges])
            setHighlight({ nodes: [...seenNodes], edges: [...seenEdges] })
          }
          if (ev.type === 'final') {
            const edges = ev.claim_ids.map((c) => edgesByClaim.get(c)).filter(Boolean) as string[]
            setHighlight({ nodes: [], edges })
            setPulse(edges)
          }
        })
        setView({ kind: 'investigate', task, events, running: false })
        return
      }
      if (mode === 'global') {
        const r = await api.askGlobal(query)
        setView({ kind: 'global', response: r })
        setHighlight({ nodes: r.subgraph.node_ids, edges: r.subgraph.edge_ids })
        setPulse(r.subgraph.edge_ids)
        return
      }
      if (mode === 'ask') {
        const r = await api.ask(query, asOf)
        setView({ kind: 'ask', response: r })
        const edges = r.path.length ? r.path : r.used_claim_ids.map((c) => edgesByClaim.get(c)).filter(Boolean) as string[]
        const nodes = [...new Set([...Object.keys(r.linked), ...r.subgraph.node_ids])]
        setHighlight({ nodes, edges })
        setPulse(edges)
        return
      }
      if (STATIC && mode !== 'bm25' && !modelReady) setNotice('Loading the embedding model into your browser (about 34 MB, first time only)…')
      const r = await api.search(query, mode, debug)
      if (STATIC && mode !== 'bm25') modelReady = true
      setView({ kind: 'search', response: r, debug })
      const nodes = [...new Set(r.results.flatMap((x) => x.entity_ids))]
      const edges = [...new Set(r.results.flatMap((x) => x.claim_ids).map((c) => edgesByClaim.get(c)).filter(Boolean))] as string[]
      setHighlight({ nodes, edges })
    } catch (e) {
      setError(String(e))
    } finally {
      setNotice(null)
      setBusy(false)
    }
  }

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <circle cx="5" cy="6" r="3" />
            <circle cx="19" cy="9" r="3" />
            <circle cx="10" cy="19" r="3" />
            <path d="M7.6 7.2 16.200 8.400M17.400 11.600 11.800 16.800M6.200 8.800 9 16.200" />
          </svg>
          <h1>Project Yarn</h1>
        </div>
        <form
          className="search"
          onSubmit={(e) => {
            e.preventDefault()
            runSearch()
          }}
        >
          <div className="modes" role="radiogroup">
            {MODES.map((m) => (
              <button
                type="button"
                key={m.id}
                role="radio"
                aria-checked={mode === m.id}
                className={mode === m.id ? 'on' : ''}
                disabled={m.disabled}
                title={m.title}
                aria-label={m.label}
                onClick={() => setMode(m.id)}
              >
                {m.label}
              </button>
            ))}
          </div>
          <button type="button" className={help ? 'info on' : 'info'} aria-label="what the modes do" aria-expanded={help} title="What do these modes do?" onClick={() => setHelp(!help)}>
            i
          </button>
          <div className="field">
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <circle cx="11" cy="11" r="6.5" />
              <path d="m16 16 4.500 4.500" />
            </svg>
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onFocus={() => setPicking(true)}
              onBlur={() => setTimeout(() => setPicking(false), 150)}
              placeholder={STATIC && !SEARCH.includes(mode) ? 'Pick a recorded example…' : (PLACEHOLDER[mode] ?? 'Search the story…')}
              aria-label="search"
            />
            <button type="submit" disabled={busy || !query.trim()}>
              {busy ? <i className="spin" /> : (SUBMIT[mode] ?? 'Search')}
            </button>
            {STATIC && picking && !busy && (recorded[mode]?.length ?? 0) > 0 && (
              <ul className="examples" role="listbox">
                <li className="head">{SEARCH.includes(mode) ? 'Examples · or type your own' : 'Recorded examples · this snapshot has no live model'}</li>
                {recorded[mode].map((q) => (
                  <li key={q} role="option" aria-selected={q === query}>
                    <button
                      type="button"
                      onMouseDown={(e) => {
                        e.preventDefault()
                        setQuery(q)
                        runSearch(q)
                      }}
                    >
                      {q}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
          {SEARCH.includes(mode) && (
            <label className="toggle" title="Show how each result was scored">
              <input type="checkbox" checked={debug} onChange={(e) => setDebug(e.target.checked)} /> Retrieval debug
            </label>
          )}
        </form>
        <a className={page === 'evaluation' ? 'navlink on' : 'navlink'} href={page === 'evaluation' ? '#' : '#evaluation'} title="How the system was tested, and the results">
          Evaluation
        </a>
        <button className="theme" onClick={() => setTheme(theme === 'light' ? 'dark' : 'light')} aria-label="toggle theme">
          {theme === 'light' ? '☾' : '☀'}
        </button>
      </header>
      {help && (
        <div className="modehelp" role="dialog" aria-label="search modes" onClick={() => setHelp(false)}>
          <h3>Six ways to query the story</h3>
          <dl>
            {HELP.map(([name, what, when]) => (
              <Fragment key={name}>
                <dt>{name}</dt>
                <dd>{what} <em>{when}</em></dd>
              </Fragment>
            ))}
          </dl>
          <p>The first three return passages; the last three write text, always with citations you can open.{STATIC && ' In this public snapshot the three search modes run in your browser on any query (Semantic and Hybrid download a 34 MB embedding model the first time; Hybrid here skips the reranker and graph boost). Ask, Global and Investigate replay recorded examples: no language model is called.'}</p>
        </div>
      )}
      {page === 'evaluation' && <Evaluation onClose={() => (location.hash = '')} />}
      {notice && <div className="error notice">{notice}</div>}
      {error && <div className="error" onClick={() => setError(null)}>{error}</div>}
      <Rail articles={articles} onOpen={openArticle} onRead={(id) => setView({ kind: 'reader', articleId: id })} />
      <main className="centre">
        <Board
          graph={graph}
          highlight={highlight}
          pulse={pulse}
          communities={view?.kind === 'global'}
          onNode={(id) => setView({ kind: 'entity', id })}
          onEdge={(id) => setView({ kind: 'edge', id })}
          onBackground={() => setHighlight(null)}
          onNeighbours={setHighlight}
        />
        <Timeline value={asOf} onChange={setAsOf} edges={graph?.edges.length ?? 0} />
      </main>
      <Drawer view={view} onView={setView} onClose={() => setView(null)} edgeForClaim={(c) => edgesByClaim.get(c)} />
    </div>
  )
}
