// How entities look on the board. Type is shown three ways at once (colour, shape, icon), and
// importance is shown by size. No image files and no photos of people (§3.2, §5): people get a monogram.
import type { GNode } from './types'

type T = GNode['type']

export const TYPES: Record<T, { label: string; one: string; colour: string; shape: string; icon: string }> = {
  Person: { label: 'People', one: 'Person', colour: '#fbbf24', shape: 'ellipse', icon: '' },
  Organization: {
    label: 'Companies', one: 'Company',
    colour: '#60a5fa',
    shape: 'round-rectangle',
    icon: 'M5 21V5a1 1 0 0 1 1-1h8a1 1 0 0 1 1 1v16M15 10h3a1 1 0 0 1 1 1v10M3 21h18M8 8h4M8 12h4M8 16h4',
  },
  GovernmentBody: {
    label: 'Government bodies', one: 'Government body',
    colour: '#c084fc',
    shape: 'round-hexagon',
    icon: 'M3 21h18M5 21V10M9.5 21V10M14.5 21V10M19 21V10M12 3l9 5.5H3z',
  },
  LegalCase: {
    label: 'Court cases', one: 'Court case',
    colour: '#f9a8d4',
    shape: 'round-diamond',
    icon: 'M12 4v16M8 20h8M5 8h14M5 8l-2.5 6a2.7 2.7 0 0 0 5 0zM19 8l-2.5 6a2.7 2.7 0 0 0 5 0z',
  },
  Location: {
    label: 'Places', one: 'Place',
    colour: '#34d399',
    shape: 'round-octagon',
    icon: 'M12 21s-6-5.5-6-10a6 6 0 1 1 12 0c0 4.500-6 10-6 10zM12 13a2 2 0 1 0 0-4a2 2 0 0 0 0 4z',
  },
  Product: {
    label: 'Products', one: 'Product',
    colour: '#22d3ee',
    shape: 'round-tag',
    icon: 'M8 8h8v8H8zM10 4v4M14 4v4M10 16v4M14 16v4M4 10h4M4 14h4M16 10h4M16 14h4',
  },
}

// Leiden communities (Global mode): a halo behind each node.
export const COMMUNITY_COLOURS: Record<string, string> = {
  c0: '#3b82f6',
  c1: '#ef4444',
  c2: '#a855f7',
  c3: '#14b8a6',
  c4: '#f97316',
  c5: '#84cc16',
  c6: '#94a3b8',
  c7: '#eab308',
}

const INK = '#0b1020'

export function initials(name: string): string {
  const words = name.replace(/[“”"].*?[“”"]/g, '').split(/[\s-]+/).filter(Boolean)
  return ((words[0]?.[0] ?? '') + (words.length > 1 ? words[words.length - 1][0] : '')).toUpperCase()
}

export function iconSvg(n: Pick<GNode, 'type' | 'label'>): string {
  const body =
    n.type === 'Person'
      ? `<text x="12" y="16.2" text-anchor="middle" font-family="system-ui,sans-serif" font-weight="800" font-size="11" fill="${INK}">${initials(n.label)}</text>`
      : `<path d="${TYPES[n.type].icon}" fill="none" stroke="${INK}" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/>`
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="48" height="48" viewBox="0 0 24 24">${body}</svg>`
  return `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`
}

// Importance: mentions across the corpus, on a square-root scale so area tracks the count.
export function nodeSize(mentions: number, max: number): number {
  return Math.round(36 + 84 * Math.sqrt(mentions / Math.max(1, max)))
}

// Labels keep a constant size on screen (bigger for bigger nodes), whatever the zoom.
export function labelPx(mentions: number, max: number): number {
  return Math.round((11.5 + 4.5 * Math.sqrt(mentions / Math.max(1, max))) * 10) / 10
}

// Evidence: number of distinct sources behind a thread, also square-root.
export function edgeWidth(sources: number): number {
  return Math.round((0.8 + 1.5 * Math.sqrt(sources)) * 10) / 10
}

const clip = (s: string, n: number) => (s.length > n ? s.slice(0, n - 1).trimEnd() + '…' : s)
export const shortLabel = (n: GNode) => clip(n.label, 38)
