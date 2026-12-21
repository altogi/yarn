// Render the assembled book HTML to PDF with Chromium (the web app's Playwright), after Mermaid has
// turned every diagram into SVG. Page size matches a 10.3" Boox Note Air screen (3:4, ~157 x 209 mm).
//   node scripts/book/render.mjs <book.html> <out.pdf> [width] [height]
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const here = path.dirname(fileURLToPath(import.meta.url))
const require = createRequire(import.meta.url)
const { chromium } = require(path.join(here, '../../web/node_modules/playwright'))
const [html, out, width = '157mm', height = '209mm'] = process.argv.slice(2)

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 900, height: 1200 } })
await page.goto('file://' + path.resolve(html), { waitUntil: 'load' })
await page.addScriptTag({ path: path.join(here, 'node_modules/mermaid/dist/mermaid.min.js') })
const n = await page.evaluate(async () => {
  // e-ink: strong lines, dark text, saturated but not neon fills
  window.mermaid.initialize({
    startOnLoad: false,
    theme: 'base',
    flowchart: { htmlLabels: true, useMaxWidth: true, curve: 'basis' },
    themeVariables: {
      fontFamily: 'Avenir Next, Helvetica Neue, Arial, sans-serif',
      fontSize: '17px',
      primaryColor: '#fff7e6',
      primaryBorderColor: '#3b2f2f',
      primaryTextColor: '#111111',
      lineColor: '#3b2f2f',
      secondaryColor: '#e8f0ff',
      tertiaryColor: '#f4f4f4',
      clusterBkg: '#f7f3ea',
      clusterBorder: '#6b5d4f',
    },
  })
  // one at a time, so a bad diagram is reported instead of failing the whole book
  const errors = []
  const els = [...document.querySelectorAll('.mermaid')]
  for (const [i, el] of els.entries()) {
    try {
      const { svg } = await window.mermaid.render(`m${i}`, el.textContent)
      el.innerHTML = svg
    } catch (e) {
      errors.push(`#${i}: ${String(e?.message ?? e).slice(0, 200)} :: ${el.textContent.slice(0, 80)}`)
    }
  }
  return { ok: els.length - errors.length, errors }
})
console.log(`mermaid diagrams rendered: ${n.ok}`)
for (const e of n.errors) console.error('mermaid error ' + e)
await page.evaluate(() => document.fonts.ready)
await page.pdf({
  path: out,
  width,
  height,
  printBackground: true,
  displayHeaderFooter: true,
  headerTemplate: '<span></span>',
  footerTemplate:
    '<div style="font-family: Charter, Georgia, serif; font-size:8pt; width:100%; text-align:center; color:#333;">' +
    '<span class="pageNumber"></span> / <span class="totalPages"></span></div>',
  margin: { top: '9mm', bottom: '11mm', left: '9mm', right: '9mm' },
  outline: true,
  tagged: true,
})
await browser.close()
