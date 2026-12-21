// Search that runs in the browser, for the static snapshot (no server, no LLM).
//
//   keyword  = BM25 over the exported inverted index: the same formula and tokeniser as
//              yarn/retrieval/bm25.py and tokenize.py, so the scores match the Python ones.
//   semantic = the query is embedded here with bge-small-en-v1.5 (the model the pipeline used for the
//              passages, run with transformers.js) and compared by cosine with the exported vectors.
//   hybrid   = reciprocal rank fusion of the two lists (yarn/retrieval/fuse.py). The local app then
//              reranks with a cross-encoder and adds a graph boost; those two steps are not run here.
import type { SearchResponse, SearchResult } from './types'

const base = () => `${import.meta.env.BASE_URL}data/search/`
const POOL = 50 // candidates per retriever before fusion, as in search.py
const RRF_K = 60
const DIM = 384
const MODEL = 'Xenova/bge-small-en-v1.5'
const INSTRUCTION = 'Represent this sentence for searching relevant passages: '

const STOPWORDS = new Set(
  `a an and are as at be been but by for from has have he her his i in into is it its
  of on or our she so than that the their them then there these they this to was we were
  what when where which who whom why will with would you your`.split(/\s+/),
)
export const tokenize = (text: string) => (text.toLowerCase().match(/[a-z0-9]+/g) ?? []).filter((t) => !STOPWORDS.has(t))

type Chunk = Omit<SearchResult, 'rank' | 'score' | 'debug'>
interface Bm25 { k1: number; b: number; avgdl: number; doc_len: number[]; postings: Record<string, [number[], number[]]> }
type Ranked = { i: number; score: number }[]

let chunksP: Promise<Chunk[]> | null = null
let bm25P: Promise<Bm25> | null = null
let vecsP: Promise<Float32Array> | null = null
const json = <T,>(name: string) => fetch(base() + name).then((r) => r.json() as Promise<T>)
const chunks = () => (chunksP ??= json<Chunk[]>('chunks.json'))
const bm25Index = () => (bm25P ??= json<Bm25>('bm25.json'))
const vectors = () => (vecsP ??= fetch(base() + 'embeddings.bin').then(async (r) => new Float32Array(await r.arrayBuffer())))

function top(scores: Float64Array | Float32Array, k: number, keepZero = false): Ranked {
  const idx: number[] = []
  for (let i = 0; i < scores.length; i++) if (keepZero || scores[i] > 0) idx.push(i)
  idx.sort((a, b) => scores[b] - scores[a] || a - b) // ties: document order, as in Python
  return idx.slice(0, k).map((i) => ({ i, score: scores[i] }))
}

async function keyword(query: string, k: number): Promise<Ranked> {
  const ix = await bm25Index()
  const n = ix.doc_len.length
  const s = new Float64Array(n)
  for (const term of new Set(tokenize(query))) {
    const post = ix.postings[term]
    if (!post) continue
    const [docs, tfs] = post
    const idf = Math.log(1 + (n - docs.length + 0.5) / (docs.length + 0.5))
    for (let j = 0; j < docs.length; j++) {
      const d = docs[j]
      const norm = ix.k1 * (1 - ix.b + (ix.b * ix.doc_len[d]) / ix.avgdl)
      s[d] += (idf * tfs[j] * (ix.k1 + 1)) / (tfs[j] + norm)
    }
  }
  return top(s, k)
}

// The model (about 34 MB, quantised) is downloaded from the Hugging Face hub on first use and cached
// by the browser. The query never leaves the page.
let embedder: Promise<(text: string) => Promise<Float32Array>> | null = null
function loadEmbedder() {
  return (embedder ??= (async () => {
    const { pipeline } = await import('@huggingface/transformers')
    const extract = await pipeline('feature-extraction', MODEL, { dtype: 'q8' })
    return async (text: string) => (await extract(text, { pooling: 'cls', normalize: true })).data as Float32Array
  })())
}

async function semantic(query: string, k: number): Promise<Ranked> {
  const [embed, vecs] = await Promise.all([loadEmbedder(), vectors()])
  const q = await embed(INSTRUCTION + query)
  const n = vecs.length / DIM
  const s = new Float32Array(n)
  for (let i = 0; i < n; i++) {
    let dot = 0
    for (let j = 0; j < DIM; j++) dot += q[j] * vecs[i * DIM + j] // both are unit vectors: dot = cosine
    s[i] = dot
  }
  return top(s, k, true)
}

export async function localSearch(query: string, mode: string): Promise<SearchResponse> {
  const all = await chunks()
  const k = 10
  const kw = mode === 'dense' ? [] : await keyword(query, mode === 'bm25' ? k : POOL)
  const de = mode === 'bm25' ? [] : await semantic(query, mode === 'dense' ? k : POOL)
  const kwRank = new Map(kw.map((h, r) => [h.i, { rank: r + 1, score: h.score }]))
  const deRank = new Map(de.map((h, r) => [h.i, { rank: r + 1, score: h.score }]))

  let final: Ranked
  const rrf = new Map<number, number>()
  if (mode === 'bm25') final = kw
  else if (mode === 'dense') final = de
  else {
    for (const list of [kw, de]) list.forEach((h, r) => rrf.set(h.i, (rrf.get(h.i) ?? 0) + 1 / (RRF_K + r + 1)))
    final = [...rrf].sort((a, b) => b[1] - a[1] || a[0] - b[0]).slice(0, k).map(([i, score]) => ({ i, score }))
  }
  const round = (x: number | undefined) => (x === undefined ? null : Math.round(x * 10000) / 10000)
  return {
    query,
    mode,
    results: final.map((h, r) => ({
      ...all[h.i],
      rank: r + 1,
      score: h.score,
      debug: {
        bm25_rank: kwRank.get(h.i)?.rank ?? null,
        bm25_score: round(kwRank.get(h.i)?.score),
        dense_rank: deRank.get(h.i)?.rank ?? null,
        dense_score: round(deRank.get(h.i)?.score),
        rrf: round(rrf.get(h.i)),
        final_rank: r + 1,
        final_score: round(h.score) ?? 0,
      },
    })),
  }
}
