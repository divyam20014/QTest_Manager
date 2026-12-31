import { expect, test, type Page } from '@playwright/test'

import { API_BASE_URL, loginViaUi, seedCaseBody, seedDefectBody } from './fixtures'
import { seedRoleTenant, type RoleTenant } from './roleTenant'

// ADR-238: on a 1366x768 laptop a project's lists show at least 7 whole rows without scrolling.
test.setTimeout(240_000)

const SHOTS = process.env.NAV_SHOTS_DIR
const TITLES = [
  'Settlement letter shows the previous policyholder after a transfer of ownership',
  'FNOL form allows a future-dated incident date when the claim is saved as a draft',
  'Endorsement summary omits a driver removed on the same day as the renewal',
  'Back-dated bind bypasses the underwriter override for high-risk postcodes',
]
const title = (i: number) => `${TITLES[i % TITLES.length]} (${i + 1})`
let t: RoleTenant

test.beforeAll(async ({ playwright }) => {
  const request = await playwright.request.newContext()
  t = await seedRoleTenant(request, 'Room', { withData: true })
  const login = await request.post(`${API_BASE_URL}/auth/login`, {
    data: { tenant_id: t.tenantId, email: t.adminEmail, password: t.adminPassword },
  })
  await request.post(`${API_BASE_URL}/auth/mfa/verify`, { data: { code: (await login.json()).data.debug_code } })
  const post = async (path: string, data: unknown) => {
    const res = await request.post(`${API_BASE_URL}${path}`, { data })
    expect(res.ok(), `${path}: ${await res.text()}`).toBeTruthy()
    return (await res.json()).data
  }
  const body = await seedCaseBody(request, t.projectId!, {})
  for (let i = 0; i < 11; i += 1) {
    await post(`/projects/${t.projectId}/test-cases`, { ...body, title: title(i) })
    await post('/defects', seedDefectBody(t.projectId, { title: title(i) }))
    await post(`/projects/${t.projectId}/test-runs`, { name: title(i), run_type: 'Regression', test_case_ids: [t.caseId] })
    await post(`/projects/${t.projectId}/tasks`, { title: title(i) })
  }
  await request.dispose()
})

/** Rows whose bottom edge is on the screen. */
const wholeRows = (page: Page) =>
  page.locator('main table tbody tr').evaluateAll((rows) => rows.filter((r) => r.getBoundingClientRect().bottom <= window.innerHeight).length)

for (const layout of ['areas', 'single'] as const) {
  test(`at least 7 rows of each project list fit a laptop screen (${layout})`, async ({ page }) => {
    await page.setViewportSize({ width: 1366, height: 768 })
    await loginViaUi(page, t.tenantId, t.adminEmail, t.adminPassword)
    const saved = await page.request.put(`${API_BASE_URL}/settings/workspace`, { data: { sidebar_layout: layout } })
    expect(saved.ok()).toBeTruthy()
    const seen: Record<string, number> = {}
    for (const [name, path] of [
      ['test-cases', `/projects/${t.projectId}/test-cases`],
      ['test-runs', `/projects/${t.projectId}/test-runs`],
      ['defects', `/defects?projectId=${t.projectId}`],
      ['tasks', `/projects/${t.projectId}/tasks`],
    ]) {
      await page.goto(path)
      await expect(page.locator('main table').getByText(title(10)).first()).toBeVisible()
      await expect(page.getByTestId('project-progress')).toContainText('%')
      expect((await page.getByTestId('project-header').boundingBox())!.height, `${name}: one-line header`).toBeLessThanOrEqual(40)
      seen[name] = await wholeRows(page)
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/room-${layout}-${name}.png` })
    }
    console.log(layout, JSON.stringify(seen))
    for (const [name, rows] of Object.entries(seen)) expect(rows, name).toBeGreaterThanOrEqual(7)
  })
}
