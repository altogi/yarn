// The Evaluation page: how the system was tested and what the numbers were.
// Data comes from yarn/evaluation/report.py (GET /eval, or data/eval.json on the static site).
import { useEffect, useState, type ReactNode } from 'react'
import { api } from './api'
import type { EvalReport, RetrievalConfig } from './types'

const CONFIGS: [string, string, string][] = [
  ['bm25', 'Keyword', 'BM25: exact words, rare words weigh more'],
  ['dense', 'Semantic', 'Sentence embeddings: same meaning, different words'],
  ['hybrid', 'Keyword + semantic', 'The two rankings merged (reciprocal rank fusion)'],
  ['hybrid_rerank', '+ reranker', 'Top hits re-scored by a slower, more accurate model'],
  ['graph', '+ graph boost', 'The app’s “Hybrid” mode: passages about linked entities are lifted'],
]
const TYPES: Record<string, string> = {
  exact_entity: 'Exact name',
  paraphrase: 'Paraphrase',
  multi_hop: 'Multi-hop',
  temporal: 'Temporal',
  conflict: 'Conflicting sources',
  unanswerable: 'Unanswerable',
}
const TYPE_HELP: Record<string, string> = {
  exact_entity: 'A name or term that appears in the sources: “Speedmatrix re-export investigation”.',
  paraphrase: 'The same thing asked in other words, with no names: “Which Southeast Asian trade ministry is checking…?”',
  multi_hop: 'Needs two or more facts joined: “What links the Super Micro indictment to Alice Huang?”',
  temporal: 'Depends on a date: “What was Wally Liaw’s legal status before 8 December 2026?”',
  conflict: 'Sources disagree, and the right answer says so: “How much Nvidia hardware did Megaspeed buy?”',
  unanswerable: 'No source has the answer. The right behaviour is to say so: “What sentence did Wally Liaw receive?”',
}

const f2 = (x: number | null | undefined) => (x == null ? '–' : x.toFixed(2))
const pct = (x: number | null | undefined) => (x == null ? '–' : `${Math.round(x * 100)}%`)
const ms = (x: number | null | undefined) => (x == null ? '–' : x < 10 ? `${x.toFixed(1)} ms` : x < 1000 ? `${Math.round(x)} ms` : `${(x / 1000).toFixed(1)} s`)
const frac = (s: string | undefined) => {
  const [a, b] = (s ?? '').split('/').map(Number)
  return b ? a / b : null
}

// Two bars on one 0–1 scale: the original questions and the ones added later. Values are printed, so
// the colour only says which set a bar belongs to.
function Pair({ now, before, fmt = f2 }: { now: number | null | undefined; before?: number | null; fmt?: (x: number | null | undefined) => string }) {
  return (
    <div className="pair">
      <div className="bar" title={`Original questions: ${fmt(now)}`}>
        <i className="now" style={{ width: `${Math.max(0, Math.min(1, now ?? 0)) * 100}%` }} />
        <b>{fmt(now)}</b>
      </div>
      {before !== undefined && (
        <div className="bar" title={`Added questions: ${fmt(before)}`}>
          <i className="before" style={{ width: `${Math.max(0, Math.min(1, before ?? 0)) * 100}%` }} />
          <b>{fmt(before)}</b>
        </div>
      )}
    </div>
  )
}

function Stat({ label, value, sub }: { label: string; value: ReactNode; sub?: ReactNode }) {
  return (
    <div className="stat">
      <span>{label}</span>
      <strong>{value}</strong>
      {sub && <small>{sub}</small>}
    </div>
  )
}

const Legend = ({ r }: { r: EvalReport }) => (
  <p className="evlegend">
    <span><i className="now" /> The original {r.gold.n_original} questions</span>
    <span><i className="before" /> The {r.gold.n - r.gold.n_original} added later</span>
  </p>
)

export default function Evaluation({ onClose }: { onClose: () => void }) {
  const [r, setR] = useState<EvalReport | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    api.evalReport().then(setR, (e) => setErr(String(e)))
  }, [])

  if (err) return <div className="evalpage"><article><p>Could not load the evaluation: {err}</p></article></div>
  if (!r) return <div className="evalpage"><article><p className="muted">Loading…</p></article></div>

  const now = r.retrieval.now
  const orig = r.retrieval.original
  const added = r.retrieval.added
  const before = r.retrieval.before
  const best = now ? Object.entries(now.configs).sort((a, b) => (b[1]['ndcg@10'] ?? 0) - (a[1]['ndcg@10'] ?? 0))[0] : null
  const qs = r.gold.questions.filter((q) => q.type !== 'unanswerable')
  const a = r.answers.now
  const ao = r.answers.original
  const aa = r.answers.added
  const share = (x: typeof a) => {
    const n = x ? Object.values(x.correctness_answerable).reduce((p, q) => p + q, 0) : 0
    return x && n ? x.correctness_answerable.correct / n : null
  }
  const g = r.agent.now
  const gb = r.agent.before
  const answerable = a ? Object.values(a.correctness_answerable).reduce((x, y) => x + y, 0) : 0
  const other = now?.other

  return (
    <div className="evalpage">
      <article>
        <button className="back" onClick={onClose}>← Back to the board</button>
        <p className="kicker">Evaluation</p>
        <h1>How do we know it works?</h1>
        <p className="lede">
          A system like this is easy to demo and hard to trust. So it is tested the way a search engine or an analyst would be: a fixed set of questions
          with known answers, a grade for every result, and the same test rerun after every change. This page explains the test and shows the latest results.
        </p>

        <div className="stats">
          <Stat label="Gold questions" value={r.gold.n} sub={`${r.gold.n_answerable} answerable, ${r.gold.n - r.gold.n_answerable} with no answer in the sources`} />
          <Stat label="Graded passages" value={r.gold.n_labels.toLocaleString()} sub="question–passage pairs, graded 0, 1 or 2" />
          <Stat label="Corpus" value={`${r.corpus.headlines} headlines`} sub={`${r.corpus.chunks} passages · was ${r.baseline_corpus.headlines} headlines, ${r.baseline_corpus.chunks} passages`} />
          {best && <Stat label="Best search quality" value={f2(best[1]['ndcg@10'])} sub={`nDCG@10, ${CONFIGS.find((c) => c[0] === best[0])?.[1] ?? best[0]}`} />}
        </div>

        <h2>1 · The test set</h2>
        <p>
          The <b>gold set</b> is {r.gold.n} questions about the story, each with a note on what a good answer contains. The first {r.gold.n_original} were written before the system
          was built. The other {r.gold.n - r.gold.n_original} were added later, on the larger corpus, to make the test less noisy and to cover people and events the first set does not touch.
          They come in six kinds, because each kind breaks a different part of the system:
        </p>
        <table className="ev">
          <thead><tr><th>Kind</th><th className="num">Questions</th><th>What it tests</th></tr></thead>
          <tbody>
            {Object.keys(TYPES).filter((t) => r.gold.types[t]).map((t) => (
              <tr key={t}><td><b>{TYPES[t]}</b></td><td className="num">{r.gold.types[t]}</td><td>{TYPE_HELP[t]}</td></tr>
            ))}
          </tbody>
        </table>
        <p>
          To score search, someone has to say which passages actually answer each question. Nobody can read every passage for every question, so the test uses
          <b> pooling</b>: every search method returns its top 20 for a question, the results are pooled, and each pooled passage gets a grade:
          <b> 2</b> answers the question, <b>1</b> is related, <b>0</b> is not relevant. Here the grader is a language model following written instructions
          ({r.gold.labels_by_judge.model ?? 0} grades{r.gold.labels_by_judge.human ? `, plus ${r.gold.labels_by_judge.human} set by hand` : ''}); a human can override any grade.
          Of the {r.gold.n_labels.toLocaleString()} grades, {r.gold.labels_by_grade['2'] ?? 0} are a 2, {r.gold.labels_by_grade['1'] ?? 0} a 1 and {r.gold.labels_by_grade['0'] ?? 0} a 0.
        </p>

        <h2>2 · Search</h2>
        <p>Each method answers the {r.gold.n_answerable} answerable questions and its top 10 passages are scored with three standard measures, all between 0 and 1:</p>
        <dl className="defs">
          <dt>Recall@10</dt><dd>Of all the passages graded relevant for a question, the share that made the top 10. Did it find the evidence?</dd>
          <dt>MRR</dt><dd>One divided by the position of the first relevant passage (1 if it is first, 0.5 if second). How soon does a reader hit something useful?</dd>
          <dt>nDCG@10</dt><dd>Rewards putting the best passages (grade 2) highest, compared with a perfect ordering. The main number: it uses the grades and the order.</dd>
        </dl>
        {now && (
          <>
            <Legend r={r} />
            <table className="ev">
              <thead><tr><th>Method</th><th className="num">nDCG@10</th><th>Original vs added</th><th className="num">Recall@10</th><th className="num">MRR</th><th className="num">Time per query</th></tr></thead>
              <tbody>
                {CONFIGS.filter(([id]) => now.configs[id]).map(([id, name, what]) => {
                  const c = now.configs[id]
                  const o: RetrievalConfig | undefined = orig?.configs[id]
                  const n: RetrievalConfig | undefined = added?.configs[id]
                  return (
                    <tr key={id}>
                      <td><b>{name}</b><small>{what}</small></td>
                      <td className="num"><b>{f2(c['ndcg@10'])}</b></td>
                      <td><Pair now={o?.['ndcg@10']} before={n?.['ndcg@10']} /></td>
                      <td className="num">{f2(c['recall@10'])}</td>
                      <td className="num">{f2(c.mrr)}</td>
                      <td className="num">{ms(c.p50_ms)}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
            <p className="muted small">
              Run {now.ts.slice(0, 10)} on {r.corpus.chunks} passages; the first three number columns are over all {r.gold.n_answerable} answerable questions, the bars split nDCG@10 by question set.
              {before?.configs.graph && <> On the earlier corpus of {r.baseline_corpus.headlines} headlines the original questions scored {f2(before.configs.graph['ndcg@10'])} with the full stack.</>} Each row adds one step to the row above it. Time is the median on a laptop. The public site’s Hybrid mode is the third row
              (keyword + semantic): the reranker and graph boost need a server.
            </p>

            <Pipeline />

            <h3>By kind of question (nDCG@10)</h3>
            <table className="ev heat">
              <thead><tr><th>Method</th>{Object.keys(TYPES).filter((t) => now.configs.bm25?.by_type[t] !== undefined).map((t) => <th key={t} className="num">{TYPES[t]}</th>)}</tr></thead>
              <tbody>
                {CONFIGS.filter(([id]) => now.configs[id]).map(([id, name]) => (
                  <tr key={id}>
                    <td><b>{name}</b></td>
                    {Object.keys(TYPES).filter((t) => now.configs[id].by_type[t] !== undefined).map((t) => <Cell key={t} v={now.configs[id].by_type[t]} />)}
                  </tr>
                ))}
              </tbody>
            </table>

            <details>
              <summary>Every question, every method</summary>
              <table className="ev heat">
                <thead><tr><th>Question</th>{CONFIGS.filter(([id]) => now.configs[id]).map(([id, name]) => <th key={id} className="num">{name}</th>)}</tr></thead>
                <tbody>
                  {qs.map((q) => (
                    <tr key={q.id}>
                      <td>{q.question}<small>{TYPES[q.type]}</small></td>
                      {CONFIGS.filter(([id]) => now.configs[id]).map(([id]) => <Cell key={id} v={now.configs[id].per_question?.[q.id]} />)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </details>
          </>
        )}

        <h2>3 · Answers (Ask mode)</h2>
        <p>
          All {r.gold.n} questions are put to Ask mode. A second model then checks each answer sentence by sentence against the sources that sentence cites, and the whole answer against the reference note.
          Five things are measured:
        </p>
        {a && (
          <>
            <Legend r={r} />
            <table className="ev">
              <thead><tr><th>Measure</th><th className="num">All {a.n}</th><th>Original vs added</th><th>What it means</th></tr></thead>
              <tbody>
                <tr><td><b>Citation precision</b></td><td className="num"><b>{pct(a.citation_precision)}</b></td><td><Pair now={ao?.citation_precision} before={aa?.citation_precision} fmt={pct} /></td><td>Share of cited sentences fully supported by the sources they cite.</td></tr>
                <tr><td><b>Citation coverage</b></td><td className="num"><b>{pct(a.citation_coverage)}</b></td><td><Pair now={ao?.citation_coverage} before={aa?.citation_coverage} fmt={pct} /></td><td>Share of factual sentences that carry a citation at all.</td></tr>
                <tr><td><b>Correct answers</b></td><td className="num"><b>{pct(share(a))}</b></td><td><Pair now={share(ao)} before={share(aa)} fmt={pct} /></td><td>{a.correctness_answerable.correct} of {answerable} answerable questions fully correct, {a.correctness_answerable.partial} partly, {a.correctness_answerable.incorrect} wrong{aa ? ` (all ${aa.correctness_answerable.incorrect} wrong answers are on added questions: the answer said the sources did not have a fact that they do have)` : ''}.</td></tr>
                <tr><td><b>Knows when not to answer</b></td><td className="num"><b>{pct(frac(a.abstention_accuracy))}</b></td><td><Pair now={frac(ao?.abstention_accuracy)} before={frac(aa?.abstention_accuracy)} fmt={pct} /></td><td>{a.abstention_accuracy} unanswerable questions correctly declined.</td></tr>
                <tr><td><b>Status language held</b></td><td className="num"><b>{pct(frac(a.status_ok))}</b></td><td><Pair now={frac(ao?.status_ok)} before={frac(aa?.status_ok)} fmt={pct} /></td><td>{a.status_ok} answers kept “reported”, “alleged”, “charged” and “admitted” apart and never stated a charge as a fact.</td></tr>
              </tbody>
            </table>
          </>
        )}

        <h2>4 · The investigator agent</h2>
        <p>
          The agent gets open tasks (“build a who’s-who of everyone charged”). Each task has a checklist of facts a good brief must contain. A task <b>succeeds</b> when a judge finds at least 80% of the
          checklist covered with citations, the status language held, and the run stayed within its budget of tool calls, tokens and time.
          The agent tasks are separate from the gold questions and did not change when the gold set doubled{g ? `; this is the run of ${g.ts.slice(0, 10)}` : ''}.
        </p>
        {g && (
          <>
            <div className="stats">
              <Stat label="Tasks passed" value={g.success} sub={gb ? `earlier corpus: ${gb.success}` : undefined} />
              <Stat label="Checklist covered" value={pct(g.mean_coverage)} sub={gb ? `earlier corpus: ${pct(gb.mean_coverage)}` : undefined} />
              <Stat label="Status language held" value={g.status_ok} sub={`verified first time: ${g.verified_first_time}`} />
              <Stat label="Cost of the run" value={g.cost_usd != null ? `$${g.cost_usd.toFixed(2)}` : '–'} sub={`within budget: ${g.within_budget}`} />
            </div>
            <table className="ev">
              <thead><tr><th>Task</th><th>Checklist covered</th><th className="num">Tool calls</th><th className="num">Time</th><th>Result</th></tr></thead>
              <tbody>
                {g.rows?.map((t) => (
                  <tr key={t.id}>
                    <td>{t.task}</td>
                    <td><Pair now={t.coverage} fmt={pct} /></td>
                    <td className="num">{t.tool_calls ?? '–'}</td>
                    <td className="num">{t.seconds != null ? `${Math.round(t.seconds)} s` : '–'}</td>
                    <td><span className={t.success ? 'verdict ok' : 'verdict no'}>{t.success ? '✓ passed' : '✕ below 80%'}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}

        <h2>5 · Building the graph</h2>
        <p>The graph is only as good as the claims extracted from the articles, so the pipeline checks itself as it runs:</p>
        <ul className="plain">
          <li><b>Every quote must exist.</b> A claim is kept only if its supporting quote appears word for word in the article. A claim whose status word is stronger than its quote (“charged” from a sentence that says “investigated”) is rejected.
            {other?.rejected_by_reason && <> Rejected on this corpus: {Object.entries(other.rejected_by_reason).map(([k, v]) => `${v} ${k.replaceAll('_', ' ')}`).join(', ')}.</>}</li>
          {other?.entity_resolution && <li><b>The same entity under different names is merged, and look-alikes are not.</b> {other.entity_resolution.alias_pairs_merged} known alias pairs merged; {other.entity_resolution.never_merge_kept_apart} known look-alike pairs kept apart.</li>}
          <li><b>Corroboration.</b> {r.corpus.threads_three_plus} of {r.corpus.threads} threads on the board are backed by three or more sources; {r.corpus.threads_one_source} rest on a single source.</li>
        </ul>

        <h2>How far to trust these numbers</h2>
        <ul className="plain">
          <li><b>The test is small.</b> With {r.gold.n_answerable} questions, a difference of a few hundredths between two methods can be noise. Differences of 0.05 or more that hold across question kinds are the ones to believe.</li>
          <li><b>The graders are models.</b> Relevance grades and answer checks come from a language model following written rules, not from a panel of analysts. Any grade can be overridden by hand, but most have not been checked by a person.</li>
          <li><b>Half the questions are newer.</b> The {r.gold.n - r.gold.n_original} added questions were written after the system existed, by someone who had read the sources. They score lower than the original set. The gap is widest on multi-hop questions about people and events that few articles mention: there the graph boost, which helps the original questions, makes the ranking worse.</li>
          <li><b>The corpus grew.</b> The first evaluation used {r.baseline_corpus.headlines} headlines; this one uses {r.corpus.headlines}. More passages means more relevant ones to find and more distractors, so scores from the two corpora are not a like-for-like comparison.</li>
          <li><b>One story.</b> All of this is measured on a single news story in English. It says little about other topics or languages.</li>
        </ul>
      </article>
    </div>
  )
}

// Sequential single-hue cell: darker = better, with the number always printed.
function Cell({ v }: { v: number | null | undefined }) {
  if (v == null) return <td className="num">–</td>
  return (
    <td className="num cell" style={{ background: `color-mix(in srgb, var(--series-1) ${Math.round(v * 62)}%, transparent)` }} title={`nDCG@10 ${v.toFixed(3)}`}>
      {v.toFixed(2)}
    </td>
  )
}

// What each search step receives and what it passes on. The numbers are the defaults in yarn/retrieval/search.py.
function Pipeline() {
  return (
    <>
      <h3>Which passages go where</h3>
      <p>
        The last two rows of the table do not search again. They take the passages the first three rows already found and put them in a different order.
        Follow the left lane for the passages and the right lane for what the graph adds.
      </p>
      <div className="flow" role="img" aria-label="Search pipeline: keyword and semantic search each return 50 passages, they are merged, the first 50 go to the reranker, and the graph boost is added to the reranker score.">
        <div className="fl-q"><span>Start</span><b>The question</b></div>

        <div className="fl-lane">
          <div className="fl-head">Passages</div>
          <div className="fl-two">
            <div className="fl-box"><b>Keyword search</b><small>Scores all passages by shared words</small></div>
            <div className="fl-box"><b>Semantic search</b><small>Scores all passages by closeness of meaning</small></div>
          </div>
          <div className="fl-arrow"><i>↓</i> the top 50 from each</div>
          <div className="fl-box"><b>Merge</b><small>One list of 50 to 100 passages. A passage scores higher the nearer the top it was in either list, and highest if it was in both.</small></div>
          <div className="fl-exit">Top 10 here = the “Keyword + semantic” row</div>
          <div className="fl-arrow"><i>↓</i> the first 50 of the merged list; the rest are dropped</div>
          <div className="fl-box s1"><b>Reranker</b><small>A slower model reads the question and one passage together, 50 times, and gives each passage a relevance score. Earlier scores are thrown away.</small></div>
          <div className="fl-exit">Top 10 by that score = the “+ reranker” row</div>
          <div className="fl-arrow"><i>↓</i> all 50, each with its reranker score</div>
        </div>

        <div className="fl-lane">
          <div className="fl-head">Graph</div>
          <div className="fl-box s2"><b>Find the names</b><small>Names in the question are matched to entities in the graph: “Megaspeed”, “Alice Huang”. No names, no boost.</small></div>
          <div className="fl-arrow"><i>↓</i> those entities</div>
          <div className="fl-box s2"><b>Take their neighbourhood</b><small>Every entity one link away, and the claims on those links. Links below “reported” status are left out.</small></div>
          <div className="fl-arrow"><i>↓</i> a set of entities and claims</div>
          <div className="fl-box s2"><b>Mark the passages</b><small><b>1.0</b> if the passage is the evidence for one of those claims, <b>0.5</b> if it only mentions one of those entities, <b>0</b> otherwise.</small></div>
          <div className="fl-arrow"><i>↓</i> a boost for every passage in the corpus</div>
        </div>

        <div className="fl-final">
          <b>Final score = reranker score (0 to 1) + 0.1 × boost</b>
          <small>Only the 50 candidates are scored, so the graph can move a passage up by at most 0.1 and cannot bring in one that search missed.</small>
          <div className="fl-exit">Top 10 = the “+ graph boost” row</div>
        </div>

        <div className="fl-note">
          <b>The one exception.</b> When the question names two or more entities and asks how they are connected, the graph finds the shortest chain of links between them
          and adds up to 3 evidence passages per link to the 50 candidates before the reranker runs. This is the only way a passage that search missed can reach the top 10.
        </div>
      </div>
    </>
  )
}
