// A small force simulation that runs while a node is being dragged, and for a moment after.
// Three forces, all visible here:
//   1. threads are springs: a connected pair is pulled together once it stretches past its resting length;
//   2. nodes repel when they overlap, so nothing ends up hidden under something else;
//   3. each node is weakly anchored to where it was, so the board keeps its shape.
// A node with many threads is heavy (a pull moves it less), and the node you dropped stays where you put it.
// At rest every force is zero: the resting length of a thread is its length when the drag began.
import type { Core, NodeSingular } from 'cytoscape'

const SPRING = 0.03
const ANCHOR = 0.02
const PUSH = 0.4
const DAMPING = 0.78
const GAP = 34 // room for a label between two nodes
const SETTLE_MS = 1400

interface Body {
  n: NodeSingular
  x: number
  y: number
  vx: number
  vy: number
  hx: number
  hy: number
  r: number
  mass: number
}

export class Sim {
  private bodies = new Map<string, Body>()
  private springs: { a: Body; b: Body; rest: number }[] = []
  private held: NodeSingular | null = null
  private pinned: string | null = null // the node just dropped
  private until = 0
  private raf = 0

  private cy: Core
  private onSettled: () => void

  constructor(cy: Core, onSettled: () => void) {
    this.cy = cy
    this.onSettled = onSettled
  }

  grab(node: NodeSingular) {
    this.held = node
    this.pinned = null
    if (!this.raf) this.begin()
  }

  release() {
    const b = this.held && this.bodies.get(this.held.id())
    if (b && this.held) {
      const p = this.held.position()
      Object.assign(b, { x: p.x, y: p.y, hx: p.x, hy: p.y, vx: 0, vy: 0 }) // where you drop it is its new home
    }
    this.pinned = this.held?.id() ?? null
    this.held = null
    this.until = performance.now() + SETTLE_MS
  }

  stop() {
    cancelAnimationFrame(this.raf)
    this.raf = 0
    this.held = null
  }

  private begin() {
    this.bodies.clear()
    this.cy.nodes().forEach((n) => {
      const p = n.position()
      this.bodies.set(n.id(), { n, x: p.x, y: p.y, vx: 0, vy: 0, hx: p.x, hy: p.y, r: n.width() / 2, mass: Math.max(1, Math.sqrt(n.degree(false))) })
    })
    this.springs = this.cy.edges().map((e) => {
      const a = this.bodies.get(e.source().id())!
      const b = this.bodies.get(e.target().id())!
      return { a, b, rest: Math.hypot(a.x - b.x, a.y - b.y) }
    })
    this.raf = requestAnimationFrame(this.tick)
  }

  private tick = () => {
    const held = this.held?.id()
    const bodies = [...this.bodies.values()]
    if (held) {
      const b = this.bodies.get(held)!
      const p = this.held!.position()
      b.x = p.x
      b.y = p.y
    }
    for (const s of this.springs) {
      const dx = s.b.x - s.a.x
      const dy = s.b.y - s.a.y
      const d = Math.hypot(dx, dy) || 1
      if (d <= s.rest) continue
      const f = (d - s.rest) * SPRING
      s.a.vx += ((dx / d) * f) / s.a.mass
      s.a.vy += ((dy / d) * f) / s.a.mass
      s.b.vx -= ((dx / d) * f) / s.b.mass
      s.b.vy -= ((dy / d) * f) / s.b.mass
    }
    for (let i = 0; i < bodies.length; i++) {
      const a = bodies[i]
      for (let j = i + 1; j < bodies.length; j++) {
        const b = bodies[j]
        const dx = b.x - a.x
        const dy = b.y - a.y
        const d = Math.hypot(dx, dy) || 1
        const min = a.r + b.r + GAP
        if (d >= min) continue
        const f = (min - d) * PUSH
        a.vx -= (dx / d) * f
        a.vy -= (dy / d) * f
        b.vx += (dx / d) * f
        b.vy += (dy / d) * f
      }
    }
    let energy = 0
    this.cy.batch(() => {
      for (const b of bodies) {
        if (b.n.id() === held || b.n.id() === this.pinned) continue
        b.vx = (b.vx + (b.hx - b.x) * ANCHOR) * DAMPING
        b.vy = (b.vy + (b.hy - b.y) * ANCHOR) * DAMPING
        b.x += b.vx
        b.y += b.vy
        energy += b.vx * b.vx + b.vy * b.vy
        b.n.position({ x: b.x, y: b.y })
      }
    })
    if (!held && (performance.now() > this.until || energy < 0.02)) {
      this.raf = 0
      this.onSettled()
      return
    }
    this.raf = requestAnimationFrame(this.tick)
  }
}
