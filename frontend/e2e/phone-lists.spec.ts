import { expect, test, type Page } from '@playwright/test'

import { smallTargets } from './a11y'
import { API_BASE_URL, loginViaUi, seedCaseBody, seedDefectBody } from './fixtures'
import { seedRoleTenant, type RoleTenant } from './roleTenant'

// ADR-239: phone lists are compact. 37 defects took 17 phone screens; they must take about 6.
test.use({ viewport: { width: 390, height: 844 } })
test.setTimeout(240_000)

const SHOTS = process.env.NAV_SHOTS_DIR
const TITLES = [
  'Premium is not recalculated after changing the add-on',
  'Settlement letter shows the previous policyholder',
  'FNOL form allows a future-dated incident date',
  'Endorsement summary omits a driver removed on the same day as the renewal',
  'Login fails on Safari',
]
const title = (i: number) => `${TITLES[i % TITLES.length]} (${i + 1})`
let t: RoleTenant

test.beforeAll(async ({ playwright }) => {
  const request = await playwright.request.newContext()
  t = await seedRoleTenant(request, 'Phone', { withData: true })
  const login = await request.post(`${API_BASE_URL}/auth/login`, {
    data: { tenant_id: t.tenantId, email: t.adminEmail, password: t.adminPassword },
  })
  await request.post(`${API_BASE_URL}/auth/mfa/verify`, { data: { code: (await login.json()).data.debug_code } })
  const post = async (path: string, data: unknown) => {
    const res = await request.post(`${API_BASE_URL}${path}`, { data })
    expect(res.ok(), `${path}: ${await res.text()}`).toBeTruthy()
  }
  const existing = (await (await request.get(`${API_BASE_URL}/defects?project_id=${t.projectId}&page_size=1`)).json()).data.total
  const body = await seedCaseBody(request, t.projectId!, {})
  for (let i = existing; i < 37; i += 1) await post('/defects', seedDefectBody(t.projectId, { title: title(i) }))
  for (let i = 0; i < 8; i += 1) {
    await post(`/projects/${t.projectId}/test-cases`, { ...body, title: title(i) })
    await post(`/projects/${t.projectId}/test-runs`, { name: title(i), run_type: 'Regression', test_case_ids: [t.caseId] })
    await post(`/projects/${t.projectId}/tasks`, { title: title(i) })
  }
  await request.dispose()
})

/** Height of the scrolled page in phone screens, and where the first card starts. */
const measure = (page: Page, list: string) =>
  page.getByRole('list', { name: list, exact: true }).evaluate((ul) => {
    const root = document.scrollingElement!
    const main = document.querySelector('main')!
    const height = Math.max(root.scrollHeight, main.scrollHeight)
    const cards = [...ul.children].map((c) => c.getBoundingClientRect().height)
    return {
      cards: cards.length,
      screens: +(height / window.innerHeight).toFixed(1),
      firstCardTop: Math.round(ul.getBoundingClientRect().top),
      cardHeight: Math.round(cards.reduce((a, b) => a + b, 0) / cards.length),
    }
  })

test('phone lists: 37 defects fit in about 6 screens, and no list pushes its first card off the screen', async ({ page }) => {
  await loginViaUi(page, t.tenantId, t.adminEmail, t.adminPassword)
  const seen: Record<string, Awaited<ReturnType<typeof measure>>> = {}
  for (const [name, path, list] of [
    ['defects', `/defects?projectId=${t.projectId}`, 'Defects'],
    ['test-cases', `/projects/${t.projectId}/test-cases`, 'Test cases'],
    ['test-runs', `/projects/${t.projectId}/test-runs`, 'Test runs'],
    ['tasks', `/projects/${t.projectId}/tasks`, 'Work items'],
  ]) {
    await page.goto(path)
    await expect(page.getByRole('list', { name: list, exact: true }).getByRole('listitem').nth(7)).toBeAttached()
    await page.evaluate(() => document.fonts.ready)
    seen[name] = await measure(page, list)
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/phone-${name}.png` })
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), name).toBeLessThanOrEqual(0)
    expect(await smallTargets(page, 44), `${name}: 44px targets`).toEqual([])
  }
  console.log(JSON.stringify(seen))
  expect(seen.defects.cards).toBe(37)
  expect(seen.defects.screens).toBeLessThanOrEqual(6.5)
  for (const [name, m] of Object.entries(seen)) expect(m.firstCardTop, `${name}: first card`).toBeLessThan(600)
})
