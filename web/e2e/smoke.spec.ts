import { expect, test } from '@playwright/test'

// Phase 6 acceptance: clicking the Dec 8 indictment headline highlights Shao, Liaw, Chang,
// the case and Megaspeed on the board, and dims the rest.
test('Dec 8 indictment headline highlights the case', async ({ page }) => {
  await page.goto('/')
  const headline = page.getByRole('button', { name: /Three Defendants Charged in Superseding Indictment/ })
  await expect(headline).toBeVisible()
  await page.waitForFunction(() => (window as any).__cy?.nodes().length > 50)
  await headline.click()
  await expect(page.getByText(/A superseding indictment unsealed/)).toBeVisible()

  const lit = await page.waitForFunction(() => {
    const cy = (window as any).__cy
    const on = cy.nodes().filter((n: any) => !n.hasClass('dim')).map((n: any) => n.data('label'))
    return on.length && on.length < cy.nodes().length ? on : null
  })
  const labels: string[] = await lit.jsonValue()
  for (const name of ['Shuwei Shao', 'Yih-Shyan Liaw', 'Ruei-Tsang Chang', 'United States v. Liaw, et al.', 'Megaspeed International'])
    expect(labels).toContain(name)
  expect(labels).not.toContain('Alice Huang') // the release doesn't mention her
  await page.waitForTimeout(700) // let the fit animation finish
  await page.screenshot({ path: 'e2e/smoke.png' })
})
