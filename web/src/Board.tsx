// The pinboard: Cytoscape with the fcose layout. Positions persist in localStorage.
import cytoscape, { type Core, type ElementDefinition } from 'cytoscape'
import fcose from 'cytoscape-fcose'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { edgeWidth, iconSvg, labelPx, nodeSize, shortLabel, TYPES } from './cards'
import { EDGE, STYLE } from './cyStyle'
import { Sim } from './physics'
import type { GNode, Graph } from './types'

cytoscape.use(fcose)
const POS_KEY = 'yarn.positions.v6'

export interface Highlight {
  nodes: string[]
  edges: string[]
  thick?: string[] // edges drawn thicker (the path an answer used)
}

interface Props {
  graph: Graph | null
  highlight: Highlight | null
  pulse: string[] // element ids to pulse once
  communities?: boolean // colour cards by Leiden community (Phase 10)
  onNode: (id: string) => void
  onEdge: (id: string) => void
  onBackground: () => void
  onNeighbours: (h: Highlight) => void
}

type Tip = { x: number; y: number; title: string; sub: string; colour?: string } | null

function loadPositions(): Record<string, { x: number; y: number }> {
  try {
    return JSON.parse(localStorage.getItem(POS_KEY) ?? '{}')
  } catch {
    return {}
  }
}

function savePositions(cy: Core) {
  const pos = loadPositions()
  cy.nodes().forEach((n) => {
    pos[n.id()] = { ...n.position() }
  })
  localStorage.setItem(POS_KEY, JSON.stringify(pos))
}

function elements(g: Graph): ElementDefinition[] {
  const pos = loadPositions()
  const max = Math.max(1, ...g.nodes.map((n) => n.n_mentions))
  const nodes: ElementDefinition[] = g.nodes.map((n) => ({
    group: 'nodes',
    data: {
      ...n,
      size: nodeSize(n.n_mentions, max),
      base: nodeSize(n.n_mentions, max),
      px: labelPx(n.n_mentions, max),
      fs: 14,
      tw: 170,
      to: 2.5,
      tm: 7,
      colour: TYPES[n.type].colour,
      svg: iconSvg(n),
      caption: shortLabel(n),
    },
    position: pos[n.id] ? { ...pos[n.id] } : undefined,
  }))
  const edges: ElementDefinition[] = g.edges.map((e) => ({
    group: 'edges',
    data: {
      ...e,
      width: edgeWidth(e.n_sources),
      bw: edgeWidth(e.n_sources),
      plabel: e.predicate.replaceAll('_', ' ').toLowerCase(),
      conflict: e.disputed || e.value_conflict,
    },
  }))
  return [...nodes, ...edges]
}

// Labels are sized in screen pixels (divide by the zoom), and placed like names on a map:
// most-mentioned first, and a label is shown only if it doesn't overlap one already placed.
// Zooming in makes room, so more names appear. Hover and highlight always show a label.
const LABEL_W = 150
// Semantic zoom: a node's size on screen grows more slowly than the zoom (power 0.4 instead of 1), so
// zooming in pulls a crowded cluster apart instead of only magnifying it, and zooming out keeps the
// nodes big enough to see. `z0` is the zoom at which the whole board fits: sizes are as designed there.
const ZOOM_POWER = 0.6
function zoomScale(cy: Core) {
  const z0 = (cy.scratch('z0') as number | undefined) ?? cy.zoom()
  return Math.max(0.22, Math.min(1.5, Math.pow(cy.zoom() / z0, -ZOOM_POWER)))
}

function sizeLabels(cy: Core) {
  const z = cy.zoom()
  const k = zoomScale(cy)
  cy.batch(() => {
    cy.nodes().forEach((n) => void n.data('size', (n.data('base') as number) * k))
    cy.edges().forEach((e) => void e.data('width', (e.data('bw') as number) * k))
  })
  const placed: { x1: number; y1: number; x2: number; y2: number }[] = []
  // with a search or answer highlighted, only the highlighted nodes compete for label space
  const lit = cy.nodes('.hl')
  cy.nodes().not(lit.nonempty() ? lit : cy.nodes()).addClass('quiet')
  const nodes = (lit.nonempty() ? lit : cy.nodes()).sort((a, b) => b.data('n_mentions') - a.data('n_mentions'))
  cy.batch(() => {
    nodes.forEach((n) => {
      const px = n.data('px') as number
      n.data({ fs: px / z, tw: LABEL_W / z, to: 2.5 / z, tm: 5 / z })
      // the label's box in screen pixels, relative to the pan (which doesn't change overlaps)
      const text = n.data('caption') as string
      const perLine = Math.floor(LABEL_W / (px * 0.56))
      const lines = Math.ceil(text.length / perLine)
      const w = Math.min(LABEL_W, text.length * px * 0.56) + 10
      const p = n.position()
      const top = (p.y + n.data('size') / 2) * z + 4
      const box = { x1: p.x * z - w / 2, x2: p.x * z + w / 2, y1: top, y2: top + lines * px * 1.25 + 4 }
      // a label avoids the nodes that matter as much or more; it may cover a smaller one (it's drawn on top)
      const r = (n.data('size') / 2) * z
      placed.push({ x1: p.x * z - r, x2: p.x * z + r, y1: p.y * z - r, y2: p.y * z + r })
      const hit = placed.some((o) => box.x1 < o.x2 && box.x2 > o.x1 && box.y1 < o.y2 && box.y2 > o.y1)
      n.toggleClass('quiet', hit)
      if (!hit) placed.push(box)
    })
  })
}

// Fit everything, leaving room for the legend at the bottom.
function fitBoard(cy: Core) {
  cy.fit(undefined, 70)
  cy.panBy({ x: 0, y: -34 })
  cy.scratch('z0', cy.zoom())
}

const LAYOUT = {
  name: 'fcose',
  quality: 'proof',
  animate: true,
  animationDuration: 900,
  animationEasing: 'ease-out',
  // hubs push harder and sit further from each other; a leaf stays close to its hub
  nodeRepulsion: (n: cytoscape.NodeSingular) => 14000 + 3000 * n.degree(false),
  idealEdgeLength: (e: cytoscape.EdgeSingular) => 85 + 30 * Math.sqrt(Math.min(e.source().degree(false), e.target().degree(false))),
  edgeElasticity: () => 0.3,
  nodeSeparation: 85,
  gravity: 0.6,
  gravityRange: 2.2,
  tile: true,
  padding: 50,
}

export default function Board({ graph, highlight, pulse, communities = false, onNode, onEdge, onBackground, onNeighbours }: Props) {
  const box = useRef<HTMLDivElement>(null)
  const cyRef = useRef<Core | null>(null)
  const simRef = useRef<Sim | null>(null)
  const [focusType, setFocusType] = useState<string | null>(null)
  const handlers = useRef({ onNode, onEdge, onBackground, onNeighbours })
  useLayoutEffect(() => {
    handlers.current = { onNode, onEdge, onBackground, onNeighbours }
  })
  const [tip, setTip] = useState<Tip>(null)

  // create once
  useEffect(() => {
    const cy = cytoscape({ container: box.current, style: STYLE, wheelSensitivity: 0.25, minZoom: 0.2, maxZoom: 3.5 })
    cyRef.current = cy
    ;(window as unknown as { __cy: Core }).__cy = cy // for the Playwright smoke test
    cy.on('tap', 'node', (e) => handlers.current.onNode(e.target.id()))
    cy.on('tap', 'edge', (e) => handlers.current.onEdge(e.target.id()))
    cy.on('tap', (e) => {
      if (e.target === cy) handlers.current.onBackground()
    })
    cy.on('dbltap', 'node', (e) => {
      const hood = e.target.closedNeighborhood()
      handlers.current.onNeighbours({
        nodes: hood.nodes().map((n: cytoscape.NodeSingular) => n.id()),
        edges: hood.edges().map((x: cytoscape.EdgeSingular) => x.id()),
      })
    })
    // physics: while a card is dragged, its threads pull the neighbours along and cards push each other apart
    const sim = new Sim(cy, () => {
      savePositions(cy)
      sizeLabels(cy)
    })
    simRef.current = sim
    cy.on('grab', 'node', (e) => {
      setTip(null)
      sim.grab(e.target)
    })
    cy.on('free', 'node', () => sim.release())
    // hover: light up the neighbourhood, name its threads
    cy.on('mouseover', 'node', (e) => {
      const n = e.target as cytoscape.NodeSingular
      const d = n.data() as GNode
      const hood = n.closedNeighborhood()
      cy.batch(() => {
        cy.elements().not(hood).addClass('fade')
        if (hood.edges().length <= 6) hood.edges().addClass('show') // name the threads when there's room
        hood.nodes().addClass('focus')
      })
      if (n.grabbed()) return
      const p = n.renderedPosition()
      setTip({
        x: p.x,
        y: p.y - n.renderedHeight() / 2,
        title: d.label,
        sub: [TYPES[d.type].one, d.descriptor, `${d.n_mentions} mention${d.n_mentions === 1 ? '' : 's'} · ${n.degree(false)} thread${n.degree(false) === 1 ? '' : 's'}`].filter(Boolean).join(' · '),
        colour: TYPES[d.type].colour,
      })
    })
    cy.on('mouseout', 'node', () => {
      cy.elements().removeClass('fade show focus')
      setTip(null)
    })
    cy.on('mouseover', 'edge', (e) => {
      const d = e.target.data()
      const p = e.target.renderedMidpoint()
      const q = d.qualifiers?.length ? ` (${d.qualifiers.join(', ')})` : ''
      e.target.addClass('show')
      setTip({
        x: p.x,
        y: p.y - 10,
        title: `${e.target.source().data('label')} → ${e.target.target().data('label')}`,
        sub: `${d.plabel}${q} · ${d.status.replaceAll('_', ' ')} · ${d.n_sources} source${d.n_sources === 1 ? '' : 's'}${d.disputed ? ' · disputed' : ''}`,
      })
    })
    cy.on('mouseout', 'edge', (e) => {
      e.target.removeClass('show')
      setTip(null)
    })
    cy.on('viewport', () => setTip(null))
    let queued = 0
    cy.on('zoom', () => {
      if (!queued)
        queued = requestAnimationFrame(() => {
          queued = 0
          sizeLabels(cy)
        })
    })
    const ro = new ResizeObserver(() => cy.resize())
    if (box.current) ro.observe(box.current)
    return () => {
      ro.disconnect()
      sim.stop()
      cy.destroy()
    }
  }, [])

  // sync elements with the graph (timeline changes add/remove yarn without moving cards)
  useEffect(() => {
    const cy = cyRef.current
    if (!cy || !graph) return
    const next = elements(graph)
    const ids = new Set(next.map((e) => e.data.id as string))
    cy.batch(() => {
      cy.elements().filter((e) => !ids.has(e.id())).remove()
      for (const el of next) {
        const cur = cy.getElementById(el.data.id as string)
        if (cur.nonempty()) cur.data(el.data)
        else cy.add(el)
      }
    })
    sizeLabels(cy)
    const unplaced = cy.nodes().filter((n) => !loadPositions()[n.id()])
    if (unplaced.nonempty()) {
      const fresh = unplaced.length === cy.nodes().length
      const layout = cy.layout({
        ...LAYOUT,
        animate: false, // first paint shows the finished layout; Re-layout animates
        randomize: fresh,
        fixedNodeConstraint: fresh
          ? undefined
          : cy.nodes().difference(unplaced).nodes().map((n) => ({ nodeId: n.id(), position: n.position() })),
      } as never)
      layout.one('layoutstop', () => {
        savePositions(cy)
        sizeLabels(cy)
        cy.resize()
        fitBoard(cy)
      })
      layout.run()
    } else if (!cy.scratch('fitted')) {
      cy.resize()
      fitBoard(cy)
      cy.scratch('fitted', true)
    }
  }, [graph])

  // highlight: dim everything, undim the targets, fit to them (§11)
  useEffect(() => {
    const cy = cyRef.current
    if (!cy) return
    cy.elements().removeClass('dim hl thick')
    if (!highlight) {
      sizeLabels(cy)
      return
    }
    const edges = cy.edges().filter((e) => highlight.edges.includes(e.id()))
    const nodes = cy.nodes().filter((n) => highlight.nodes.includes(n.id())).union(edges.connectedNodes())
    if (nodes.empty()) return
    cy.elements().addClass('dim')
    nodes.union(edges).removeClass('dim')
    nodes.addClass('hl')
    cy.edges().filter((e) => (highlight.thick ?? []).includes(e.id())).addClass('thick')
    sizeLabels(cy)
    cy.animate({ fit: { eles: nodes.union(edges), padding: 90 } }, { duration: 450 })
  }, [highlight])

  // community colours (global Ask, Phase 10)
  useEffect(() => {
    const cy = cyRef.current
    if (!cy) return
    cy.nodes().toggleClass('comm', communities)
  }, [communities, graph])

  // pulse (Investigate mode, Phase 8)
  useEffect(() => {
    const cy = cyRef.current
    if (!cy || !pulse.length) return
    const els = cy.elements().filter((e) => pulse.includes(e.id()))
    els.addClass('pulse')
    const t = setTimeout(() => els.removeClass('pulse'), 1000)
    return () => clearTimeout(t)
  }, [pulse])

  function relayout() {
    const cy = cyRef.current
    if (!cy) return
    simRef.current?.stop()
    const layout = cy.layout({ ...LAYOUT, randomize: true } as never)
    layout.one('layoutstop', () => {
      savePositions(cy)
      fitBoard(cy)
      sizeLabels(cy)
    })
    layout.run()
  }

  function zoom(f: number) {
    const cy = cyRef.current
    if (!cy) return
    cy.animate({ zoom: { level: cy.zoom() * f, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } } }, { duration: 200 })
  }

  function pickType(type: string) {
    if (!graph) return
    if (focusType === type) {
      setFocusType(null)
      onBackground()
      return
    }
    setFocusType(type)
    onNeighbours({ nodes: graph.nodes.filter((n) => n.type === type).map((n) => n.id), edges: [] })
  }

  return (
    <div className="board">
      <div ref={box} className="cy" data-testid="board" />
      {tip && (
        <div className="tip" style={{ left: tip.x, top: tip.y }}>
          <b>
            {tip.colour && <i className="dot" style={{ background: tip.colour }} />}
            {tip.title}
          </b>
          <span>{tip.sub}</span>
        </div>
      )}
      <div className="controls">
        <button onClick={() => zoom(1.35)} title="Zoom in" aria-label="zoom in">+</button>
        <button onClick={() => zoom(1 / 1.35)} title="Zoom out" aria-label="zoom out">−</button>
        <button onClick={() => cyRef.current?.animate({ fit: { eles: cyRef.current.elements(), padding: 50 } }, { duration: 300 })} title="Fit the whole board">Fit</button>
        <button onClick={relayout} title="Lay the board out again">Re-layout</button>
      </div>
      <Legend graph={graph} active={highlight ? focusType : null} onType={pickType} />
    </div>
  )
}

function Legend({ graph, active, onType }: { graph: Graph | null; active: string | null; onType: (t: string) => void }) {
  const counts = new Map<string, number>()
  graph?.nodes.forEach((n) => counts.set(n.type, (counts.get(n.type) ?? 0) + 1))
  return (
    <div className="legend">
      <div className="row types">
        {Object.entries(TYPES)
          .filter(([t]) => counts.get(t))
          .map(([t, m]) => (
            <button key={t} className={active === t ? 'on' : ''} onClick={() => onType(t)} title={`Show only ${m.label.toLowerCase()}`}>
              <i className={`glyph g-${t}`} style={{ background: m.colour }} />
              {m.label} <small>{counts.get(t)}</small>
            </button>
          ))}
      </div>
      <div className="row">
        <span><i className="ln" style={{ borderColor: EDGE.strong }} /> charged, admitted or confirmed</span>
        <span><i className="ln dashed" style={{ borderColor: EDGE.alleged }} /> alleged by officials</span>
        <span><i className="ln dashed" style={{ borderColor: EDGE.reported }} /> reported</span>
        <span><i className="ln dotted" style={{ borderColor: EDGE.probe }} /> under investigation</span>
        <span><b className="badge">!</b> disputed</span>
      </div>
      <div className="row hint">Bigger node = more mentions · thicker thread = more sources · hover for detail, drag to rearrange</div>
    </div>
  )
}
