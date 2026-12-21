import { expect, test, type Page } from '@playwright/test'

// Screenshots for the book (docs/img). Not part of the normal test run:
//   BOOK=1 npx playwright test e2e/book.spec.ts
test.skip(!process.env.BOOK, 'set BOOK=1 to regenerate the book screenshots')
test.describe.configure({ mode: 'serial' })

const IMG = '../docs/img'

// Full window, plus a crop of the right drawer (readable on a small screen).
async function shot(page: Page, name: string, drawer = true) {
  await page.screenshot({ path: `${IMG}/${name}.png` })
  if (drawer) await page.screenshot({ path: `${IMG}/${name}-drawer.png`, clip: { x: 1031, y: 56, width: 409, height: 844 } })
}

async function open(page: Page, theme = 'light') {
  await page.addInitScript((t) => localStorage.setItem('yarn.ui.theme', t), theme)
  await page.goto('/')
  await page.waitForFunction(() => (window as any).__cy?.nodes().length > 50)
  await page.waitForTimeout(800)
}

async function setMode(page: Page, label: string) {
  await page.getByRole('radio', { name: label, exact: true }).click()
}

async function submit(page: Page, q: string) {
  await page.getByLabel('search').fill(q)
  await page.getByLabel('search').press('Enter')
}

test('board overview', async ({ page }) => {
  await open(page)
  await shot(page, 'board-overview', false)
})

test('board dark', async ({ page }) => {
  await open(page, 'dark')
  await shot(page, 'board-dark', false)
})

test('yarn evidence drawer', async ({ page }) => {
  await open(page)
  await page.evaluate(() => {
    const cy = (window as any).__cy
    cy.edges()
      .filter((e: any) => e.source().data('label') === 'Alice Huang' && e.data('predicate') === 'ALLEGED_INTELLIGENCE_ASSET_OF')
      .emit('tap')
  })
  await page.waitForTimeout(800)
  await shot(page, 'edge-evidence')
  await page.getByRole('button', { name: 'in context' }).first().click()
  await page.waitForTimeout(800)
  await shot(page, 'reader-quote')
})

test('entity drawer', async ({ page }) => {
  await open(page)
  await page.evaluate(() => {
    const cy = (window as any).__cy
    cy.nodes().filter((n: any) => n.data('label') === 'Shuwei Shao').emit('tap')
  })
  await page.waitForTimeout(800)
  await shot(page, 'entity-shao')
})

test('search with retrieval debug', async ({ page }) => {
  test.setTimeout(120_000)
  await open(page)
  await page.getByLabel('Retrieval debug').check()
  await submit(page, 'How is Jensen Huang connected to Sam Shao?')
  await expect(page.getByTestId('debug-panel')).toBeVisible({ timeout: 90_000 })
  await page.waitForTimeout(1000)
  await shot(page, 'search-debug')
})

test('timeline in 2025', async ({ page }) => {
  await open(page)
  await page.getByLabel('timeline').fill('1000')
  await page.waitForTimeout(1500)
  await shot(page, 'timeline-2025', false)
})

test('ask q13', async ({ page }) => {
  test.setTimeout(180_000)
  await open(page)
  await setMode(page, 'Ask')
  await submit(page, 'What links the Super Micro indictment to Alice Huang?')
  await expect(page.getByTestId('ask-answer')).toBeVisible({ timeout: 150_000 })
  await page.waitForTimeout(1200)
  await shot(page, 'ask-q13')
  await page.locator('.cite.claim').first().click()
  await page.waitForTimeout(400)
  await shot(page, 'ask-source-card')
})

test('investigate t2', async ({ page }) => {
  test.setTimeout(300_000)
  await open(page)
  await setMode(page, 'Investigate')
  await submit(page, "Build a who's-who of everyone charged in the SDNY case, with roles and statuses.")
  await expect(page.locator('.trace .ev.call').first()).toBeVisible({ timeout: 120_000 })
  await page.waitForTimeout(4000)
  await shot(page, 'investigate-running')
  await expect(page.locator('.brief')).toBeVisible({ timeout: 280_000 })
  await page.waitForTimeout(1500)
  await shot(page, 'investigate-trace')
  await page.locator('.brief').scrollIntoViewIfNeeded()
  await page.waitForTimeout(300)
  await shot(page, 'investigate-brief')
})

test('pinboard dec 8 drawer', async ({ page }) => {
  await open(page)
  await page.getByRole('button', { name: /Three Defendants Charged in Superseding Indictment/ }).click()
  await page.waitForTimeout(1500)
  await shot(page, 'pinboard-dec8', false)
})

test('global main threads', async ({ page }) => {
  test.setTimeout(240_000)
  await open(page)
  await setMode(page, 'Global')
  await submit(page, 'What are the main threads in this story?')
  await expect(page.getByTestId('global-answer')).toBeVisible({ timeout: 200_000 })
  await page.waitForTimeout(1500)
  await shot(page, 'global-threads')
  await page.locator('.communities').scrollIntoViewIfNeeded()
  await page.waitForTimeout(300)
  await shot(page, 'global-communities')
})

test('keyword search', async ({ page }) => {
  await open(page)
  await setMode(page, 'Keyword')
  await submit(page, 'Speedmatrix re-export investigation')
  await expect(page.locator('ol.results')).toBeVisible({ timeout: 60_000 })
  await page.waitForTimeout(1500)
  await shot(page, 'search-keyword')
})
