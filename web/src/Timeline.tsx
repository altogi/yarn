// Bottom timeline: replay the story. The board shows only claims first reported on or before the date.
import { useEffect, useState } from 'react'

const START = Date.UTC(2023, 0, 1)
const DAY = 86_400_000
const today = () => new Date().toISOString().slice(0, 10)
const toDay = (iso: string) => Math.round((Date.parse(iso) - START) / DAY)
const toIso = (d: number) => new Date(START + d * DAY).toISOString().slice(0, 10)

export default function Timeline({ value, onChange, edges }: { value: string | null; onChange: (d: string | null) => void; edges: number }) {
  const max = toDay(today())
  const [pos, setPos] = useState(value ? toDay(value) : max)

  useEffect(() => {
    const t = setTimeout(() => onChange(pos >= max ? null : toIso(pos)), 250) // debounce refetches
    return () => clearTimeout(t)
  }, [pos, max, onChange])

  return (
    <div className="timeline">
      <span className="small">2023</span>
      <input type="range" min={0} max={max} value={pos} onChange={(e) => setPos(Number(e.target.value))} aria-label="timeline" />
      <span className="date">{pos >= max ? 'today' : toIso(pos)}</span>
      <span className="small">{edges} threads</span>
      {pos < max && <button className="link" onClick={() => setPos(max)}>now</button>}
    </div>
  )
}
