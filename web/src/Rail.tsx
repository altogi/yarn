// Left rail: headlines, newest first; syndicated copies folded under their original.
import { useState } from 'react'
import { api } from './api'
import type { ArticleDetail, ArticleItem } from './types'

interface Props {
  articles: ArticleItem[]
  onOpen: (a: ArticleDetail | null) => void
  onRead: (articleId: string) => void
}

export default function Rail({ articles, onOpen, onRead }: Props) {
  const [open, setOpen] = useState<string | null>(null)
  const [detail, setDetail] = useState<ArticleDetail | null>(null)

  async function toggle(a: ArticleItem) {
    if (open === a.id) {
      setOpen(null)
      setDetail(null)
      onOpen(null)
      return
    }
    setOpen(a.id)
    const d = await api.article(a.id)
    setDetail(d)
    onOpen(d)
  }

  return (
    <aside className="rail">
      <h2>Headlines <small>{articles.length}</small></h2>
      <ul>
        {articles.map((a) => (
          <li key={a.id} className={open === a.id ? 'open' : ''}>
            <button className="headline" data-testid={`headline-${a.id}`} onClick={() => toggle(a)}>
              <span className="meta">
                {a.outlet} · {a.published_at}
                {a.n_claims > 0 && <span className="count" title="claims this article supports">{a.n_claims}</span>}
              </span>
              <span className="title">{a.title}</span>
              {a.copies.length > 0 && <span className="copies">+ {a.copies.map((c) => c.outlet).join(', ')}</span>}
            </button>
            {open === a.id && detail && (
              <div className="expand">
                {a.paywalled ? (
                  <p className="muted">Paywalled: metadata only (§5).</p>
                ) : (
                  detail.summary && <p>{detail.summary}</p>
                )}
                {detail.excerpts.map((q) => (
                  <blockquote key={q}>“{q}”</blockquote>
                ))}
                <p className="links">
                  <a href={a.url} target="_blank" rel="noreferrer">Source ↗</a>
                  {detail.text && <button className="link" onClick={() => onRead(a.id)}>Read text (local)</button>}
                </p>
              </div>
            )}
          </li>
        ))}
      </ul>
    </aside>
  )
}
