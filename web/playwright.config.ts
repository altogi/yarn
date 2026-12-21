import { defineConfig } from '@playwright/test'

// One UI smoke test against the real API (which also serves web/dist). Run: npx playwright test
const PORT = Number(process.env.YARN_PORT ?? 8077)
export default defineConfig({
  testDir: './e2e',
  timeout: 60_000,
  use: { baseURL: `http://127.0.0.1:${PORT}`, viewport: { width: 1440, height: 900 } },
  webServer: {
    command: `cd .. && uv run uvicorn yarn.api.app:app --port ${PORT}`,
    url: `http://127.0.0.1:${PORT}/api/graph`,
    reuseExistingServer: true,
    timeout: 120_000,
  },
})
