import { expect, test, type Page } from '@playwright/test'

import { axeFindings, formatFindings } from './a11y'
import { API_BASE_URL, loginViaUi } from './fixtures'
import { seedRoleTenant, type RoleTenant } from './roleTenant'

// ADR-237: the "Single sidebar" layout. One menu follows the chosen project and replaces the project tabs.
test.setTimeout(180_000)
test.describe.configure({ mode: 'serial' })

const SHOTS = process.env.NAV_SHOTS_DIR
let t: RoleTenant

const sidebar = (page: Page) => page.getByRole('complementary', { name: 'Sidebar' })
const menu = (page: Page) => sidebar(page).getByRole('navigation', { name: 'Workspace' })
const lit = (page: Page) =>
  menu(page).locator('a[data-testid^="nav-"][aria-current]').evaluateAll((els) => els.map((e) => e.getAttribute('data-testid')))
async function shot(page: Page, name: string) {
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png` })
}

test.beforeAll(async ({ playwright }) => {
  const request = await playwright.request.newContext()
  t = await seedRoleTenant(request, 'OneBar', { withData: true })
  const login = await request.post(`${API_BASE_URL}/auth/login`, {
    data: { tenant_id: t.tenantId, email: t.adminEmail, password: t.adminPassword },
  })
  await request.post(`${API_BASE_URL}/auth/mfa/verify`, { data: { code: (await login.json()).data.debug_code } })
  const saved = await request.put(`${API_BASE_URL}/settings/workspace`, { data: { sidebar_layout: 'single' } })
  expect(saved.ok()).toBeTruthy()
  await request.dispose()
})

test('one menu follows the project, lights one entry per page and fits a laptop screen', async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 768 })
  await loginViaUi(page, t.tenantId, t.adminEmail, t.adminPassword)

  await expect(menu(page).getByTestId('nav-projects')).toBeVisible()
  await expect(menu(page).getByTestId('nav-project-overview')).toHaveCount(0)
  await shot(page, 'single-all')

  const base = `/projects/${t.projectId}`
  const pages: [string, string][] = [
    [base, 'nav-project-overview'],
    [`${base}/tasks`, 'nav-project-tasks'],
    [`${base}/test-cases`, 'nav-test-cases'],
    [`${base}/test-runs`, 'nav-test-runs'],
    [`/defects?projectId=${t.projectId}`, 'nav-defects'],
    [`/reporting?project=${t.projectId}`, 'nav-reports'],
    [`${base}/traceability-matrix`, 'nav-reports'],
    [`${base}/test-plans`, 'nav-project-planning'],
    [`${base}/team`, 'nav-project-team'],
  ]
  for (const [path, entry] of pages) {
    await page.goto(path)
    await expect(page.getByTestId('project-header')).toBeVisible()
    await expect.poll(() => lit(page), path).toEqual([entry])
    // The tabs are gone where the sidebar is.
    await expect(page.getByRole('navigation', { name: 'Project sections' })).toBeHidden()
    await shot(page, `single-${entry}-${path.includes('trace') ? 'trace' : 'main'}`)
  }

  // Every entry down to Admin is on screen without scrolling the menu.
  const last = (await menu(page).getByTestId('nav-admin').boundingBox())!
  const footer = (await sidebar(page).getByTestId('nav-user-guide').boundingBox())!
  expect(last.y + last.height).toBeLessThanOrEqual(footer.y)
  expect(formatFindings('single sidebar', await axeFindings(page))).toEqual([])
})

test('old Plan links open the one home of each section', async ({ page }) => {
  await loginViaUi(page, t.tenantId, t.adminEmail, t.adminPassword)
  const base = `/projects/${t.projectId}`
  const moved: [string, RegExp, string][] = [
    ['suites', /\/test-cases\?section=suites$/, 'Test Suites'],
    ['plans', /\/test-runs\?section=plans$/, 'Test Plans'],
    ['sprints', /\/tasks\?view=sprints$/, 'Work items'],
    ['requirements', /\/tasks\?view=requirements$/, 'Work items'],
  ]
  for (const [section, url, heading] of moved) {
    await page.goto(`${base}/test-plans?section=${section}`)
    await expect(page).toHaveURL(url)
    await expect(page.getByRole('heading', { level: 1, name: heading })).toBeVisible()
    await shot(page, `single-moved-${section}`)
  }
  await page.goto(`${base}/releases`)
  await expect(page.getByRole('heading', { level: 1, name: 'Releases' })).toBeVisible()
  await expect(page).toHaveTitle(/^Project Releases/)
  // The sections are reachable by hand too.
  await page.getByTestId('nav-test-cases').click()
  await page.getByRole('navigation', { name: 'Test case sections' }).getByRole('link', { name: 'Suites' }).click()
  await expect(page.getByRole('heading', { level: 1, name: 'Test Suites' })).toBeVisible()
})

test('tablet rail and phone menu offer the same pages', async ({ page }) => {
  await page.setViewportSize({ width: 820, height: 1100 })
  await loginViaUi(page, t.tenantId, t.adminEmail, t.adminPassword)
  await page.goto(`/projects/${t.projectId}/test-cases`)
  await expect(menu(page).getByTestId('nav-project-planning')).toBeVisible()
  await sidebar(page).getByTestId('sidebar-project-switcher').click()
  await page.getByRole('option', { name: 'All projects' }).click()
  await expect(page).toHaveURL(/\/test-repository$/)
  await expect(menu(page).getByTestId('nav-project-planning')).toHaveCount(0)
  await shot(page, 'single-rail')

  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`/projects/${t.projectId}/test-plans`)
  await expect(page.getByRole('navigation', { name: 'Project sections' })).toBeVisible()
  await page.getByRole('navigation', { name: 'Primary' }).getByRole('button', { name: 'More' }).click()
  const sheet = page.getByRole('dialog', { name: 'More' })
  for (const name of ['Overview', 'Work items', 'Test Cases', 'Releases', 'Team', 'Test Library']) {
    await expect(sheet.getByRole('link', { name, exact: true })).toHaveCount(1)
  }
  await shot(page, 'single-phone')
})
