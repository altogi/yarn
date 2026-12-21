// Cytoscape stylesheet. Nodes: colour + shape + icon = type, size = mentions.
// Threads: width = number of sources, line style and colour = strongest status.
import type { StylesheetJson } from 'cytoscape'
import { COMMUNITY_COLOURS, TYPES } from './cards'

const STRONG = ['charged', 'confirmed_by_party', 'admitted', 'pleaded_guilty', 'convicted']
export const FONT = '"Manrope Variable", system-ui, -apple-system, "Segoe UI", sans-serif'
export const EDGE = { strong: '#ff4d5e', alleged: '#ffb020', reported: '#9aa6c4', probe: '#38bdf8' }
const BG = '#0a0e1a'

export const STYLE: StylesheetJson = [
  {
    selector: 'node',
    style: {
      width: 'data(size)',
      height: 'data(size)',
      'background-color': 'data(colour)',
      'background-image': 'data(svg)',
      'background-width': '62%',
      'background-height': '62%',
      'border-width': 2,
      'border-color': BG,
      'underlay-color': 'data(colour)',
      'underlay-opacity': 0.16,
      'underlay-padding': 7,
      'underlay-shape': 'ellipse',
      label: 'data(caption)',
      'font-family': FONT,
      'font-size': 'data(fs)',
      'font-weight': 600,
      color: '#eef2fb',
      'text-outline-color': BG,
      'text-outline-width': 'data(to)',
      'text-outline-opacity': 0.9,
      'text-wrap': 'wrap',
      'text-max-width': 'data(tw)',
      'text-valign': 'bottom',
      'text-halign': 'center',
      'text-margin-y': 'data(tm)',
      'z-index': 'data(n_mentions)', // bigger nodes, and their labels, are drawn over smaller ones
      'transition-property': 'opacity, underlay-opacity, border-color, border-width',
      'transition-duration': 180,
    } as never,
  },
  ...Object.entries(TYPES).map(([type, t]) => ({ selector: `node[type="${type}"]`, style: { shape: t.shape } as never })),
  { selector: 'node[?placeholder]', style: { 'border-style': 'dashed', 'border-color': '#eef2fb', 'background-opacity': 0.55 } },
  {
    selector: 'edge',
    style: {
      'curve-style': 'bezier',
      width: 'data(width)',
      'line-color': EDGE.reported,
      'target-arrow-color': EDGE.reported,
      'target-arrow-shape': 'triangle',
      'arrow-scale': 0.75,
      'line-style': 'dashed',
      'line-dash-pattern': [7, 5],
      'line-cap': 'round',
      opacity: 'mapData(n_sources, 1, 8, 0.5, 0.95)',
      'transition-property': 'opacity, line-color',
      'transition-duration': 180,
    } as never,
  },
  {
    selector: 'edge[status="alleged_by_officials"]',
    style: { 'line-color': EDGE.alleged, 'target-arrow-color': EDGE.alleged },
  },
  {
    selector: STRONG.map((s) => `edge[status="${s}"]`).join(', '),
    style: { 'line-style': 'solid', 'line-color': EDGE.strong, 'target-arrow-color': EDGE.strong },
  },
  {
    selector: 'edge[predicate="INVESTIGATED_BY"]',
    style: { 'line-color': EDGE.probe, 'target-arrow-color': EDGE.probe, 'line-style': 'dotted' } as never,
  },
  {
    // disputed or conflicting values: a badge at the midpoint
    selector: 'edge[?conflict]',
    style: {
      label: '!',
      color: BG,
      'font-family': FONT,
      'font-size': 11,
      'font-weight': 800,
      'text-background-color': '#fde047',
      'text-background-opacity': 1,
      'text-background-shape': 'round-rectangle',
      'text-background-padding': '3px',
      'min-zoomed-font-size': 7,
    } as never,
  },
  ...Object.entries(COMMUNITY_COLOURS).map(([k, col]) => ({
    selector: `node.comm[community="${k}"]`,
    // Global mode: colour is the community; shape and icon still say the type
    style: { 'background-color': col, 'underlay-color': col, 'underlay-opacity': 0.35, 'underlay-padding': 12 } as never,
  })),
  // labels of small nodes appear as you zoom in (Board.tsx sets the class); hover and highlight always show them
  { selector: 'node.quiet', style: { 'text-opacity': 0 } },
  // hover: the neighbourhood stays lit and its threads say what they claim
  { selector: '.fade', style: { opacity: 0.12 } },
  {
    selector: 'edge.show',
    style: {
      label: 'data(plabel)',
      color: '#eef2fb',
      'font-family': FONT,
      'font-size': 10,
      'font-weight': 600,
      'text-rotation': 'autorotate',
      'text-background-color': BG,
      'text-background-opacity': 0.9,
      'text-background-shape': 'round-rectangle',
      'text-background-padding': '3px',
      'min-zoomed-font-size': 0,
      opacity: 1,
      'z-index': 20,
    } as never,
  },
  { selector: 'node.focus', style: { 'underlay-opacity': 0.45, 'underlay-padding': 12 } as never },
  // search / answer highlight
  { selector: '.dim', style: { opacity: 0.1 } },
  { selector: 'node.hl', style: { 'border-color': '#ffffff', 'border-width': 3, 'underlay-opacity': 0.4 } as never },
  { selector: 'edge.thick', style: { width: 8, opacity: 1 } },
  { selector: '.pulse', style: { 'overlay-color': '#fde047', 'overlay-opacity': 0.4, 'overlay-padding': 8 } },
  { selector: 'node:selected', style: { 'border-color': '#ffffff', 'border-width': 4, 'underlay-opacity': 0.5 } },
  { selector: 'edge:selected', style: { 'line-color': '#ffffff', 'target-arrow-color': '#ffffff', opacity: 1 } },
]
