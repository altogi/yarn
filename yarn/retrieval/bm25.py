"""BM25 written from scratch (Lucene's IDF), with a persisted inverted index.

score(D, Q) = sum over q in Q of IDF(q) * f(q,D)*(k1+1) / (f(q,D) + k1*(1 - b + b*|D|/avgdl))
IDF(q)      = ln(1 + (N - n(q) + 0.5) / (n(q) + 0.5))
"""

from __future__ import annotations

import json
import math
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from yarn.config import PROCESSED
from yarn.retrieval.tokenize import tokenize

INDEX_DIR = PROCESSED / "bm25"


@dataclass
class Hit:
    doc_id: str
    score: float
    rank: int


class BM25:
    def __init__(self, k1: float = 1.2, b: float = 0.75, stem: bool = False):
        self.k1, self.b, self.stem = k1, b, stem
        self.doc_ids: list[str] = []
        self.doc_len = np.zeros(0)
        self.avgdl = 0.0
        # Inverted index: term -> (array of doc indices, array of term frequencies)
        self.postings: dict[str, tuple[np.ndarray, np.ndarray]] = {}

    @property
    def name(self) -> str:
        return "bm25_stem" if self.stem else "bm25"

    @property
    def N(self) -> int:
        return len(self.doc_ids)

    # -- building -------------------------------------------------------------
    def fit(self, doc_ids: list[str], texts: list[str]) -> BM25:
        self.doc_ids = list(doc_ids)
        lens, post = [], {}
        for i, text in enumerate(texts):
            toks = tokenize(text, self.stem)
            lens.append(len(toks))
            for term, tf in Counter(toks).items():
                post.setdefault(term, ([], []))
                post[term][0].append(i)
                post[term][1].append(tf)
        self.doc_len = np.array(lens, dtype=np.float64)
        self.avgdl = float(self.doc_len.mean()) if lens else 0.0
        self.postings = {
            t: (np.array(d, dtype=np.int32), np.array(f, dtype=np.float64)) for t, (d, f) in post.items()
        }
        return self

    # -- scoring ----------------------------------------------------------------
    def idf(self, term: str) -> float:
        n = len(self.postings[term][0]) if term in self.postings else 0
        return math.log(1 + (self.N - n + 0.5) / (n + 0.5))

    def query_terms(self, query: str) -> list[str]:
        """Unique query terms, in order. A repeated query word counts once."""
        return list(dict.fromkeys(tokenize(query, self.stem)))

    def scores(self, query: str) -> np.ndarray:
        s = np.zeros(self.N)
        norm = self.k1 * (1 - self.b + self.b * self.doc_len / self.avgdl)
        for term in self.query_terms(query):
            if term not in self.postings:
                continue
            docs, tf = self.postings[term]
            s[docs] += self.idf(term) * tf * (self.k1 + 1) / (tf + norm[docs])
        return s

    def search(self, query: str, k: int = 10) -> list[Hit]:
        s = self.scores(query)
        nz = np.flatnonzero(s)
        # Highest score first; ties broken by document order so results are deterministic.
        order = nz[np.lexsort((nz, -s[nz]))][:k]
        return [Hit(self.doc_ids[i], float(s[i]), r + 1) for r, i in enumerate(order)]

    def explain(self, query: str, doc_id: str) -> dict:
        """Break one document's score into per-term IDF, TF and length-normalisation parts."""
        i = self.doc_ids.index(doc_id)
        dl = float(self.doc_len[i])
        length_norm = 1 - self.b + self.b * dl / self.avgdl
        terms, total = [], 0.0
        for term in self.query_terms(query):
            n = len(self.postings[term][0]) if term in self.postings else 0
            tf = 0.0
            if n:
                docs, tfs = self.postings[term]
                hit = np.flatnonzero(docs == i)
                tf = float(tfs[hit[0]]) if len(hit) else 0.0
            idf = self.idf(term)
            tf_part = tf * (self.k1 + 1) / (tf + self.k1 * length_norm) if tf else 0.0
            total += idf * tf_part
            terms.append(
                {
                    "term": term,
                    "n": n,
                    "idf": idf,
                    "tf": tf,
                    "tf_part": tf_part,
                    "contribution": idf * tf_part,
                }
            )
        return {
            "doc_id": doc_id,
            "N": self.N,
            "avgdl": self.avgdl,
            "dl": dl,
            "k1": self.k1,
            "b": self.b,
            "length_norm": length_norm,
            "terms": terms,
            "score": total,
        }

    # -- persistence --------------------------------------------------------------
    def save(self, root: Path = INDEX_DIR) -> Path:
        d = root / self.name
        d.mkdir(parents=True, exist_ok=True)
        terms = sorted(self.postings)
        offsets = np.cumsum([0] + [len(self.postings[t][0]) for t in terms])
        np.savez_compressed(
            d / "index.npz",
            doc_len=self.doc_len,
            offsets=offsets,
            docs=np.concatenate([self.postings[t][0] for t in terms]) if terms else np.zeros(0),
            tfs=np.concatenate([self.postings[t][1] for t in terms]) if terms else np.zeros(0),
        )
        (d / "meta.json").write_text(
            json.dumps(
                {"k1": self.k1, "b": self.b, "stem": self.stem, "doc_ids": self.doc_ids, "terms": terms}
            )
        )
        return d

    @classmethod
    def load(cls, stem: bool = False, root: Path = INDEX_DIR) -> BM25:
        d = root / ("bm25_stem" if stem else "bm25")
        meta = json.loads((d / "meta.json").read_text())
        z = np.load(d / "index.npz")
        m = cls(meta["k1"], meta["b"], meta["stem"])
        m.doc_ids, m.doc_len = meta["doc_ids"], z["doc_len"]
        m.avgdl = float(m.doc_len.mean())
        off = z["offsets"]
        m.postings = {
            t: (z["docs"][off[j] : off[j + 1]].astype(np.int32), z["tfs"][off[j] : off[j + 1]])
            for j, t in enumerate(meta["terms"])
        }
        return m


def build_from_chunks(chunks: list[dict], **kw) -> BM25:
    return BM25(**kw).fit([c["id"] for c in chunks], [c["text"] for c in chunks])
