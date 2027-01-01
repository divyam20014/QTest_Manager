import { expect, test } from '@playwright/test'

import { axeFindings, formatFindings } from './a11y'
import { API_BASE_URL, loginViaUi, nativeSelect } from './fixtures'
import { seedRoleTenant, type RoleTenant } from './roleTenant'

// Step 6 Reports: tab strip, one Export menu, the shared filter toolbar with chips,
// and chart cards with "View as table" and a "..." menu (Download CSV / PNG).

let t: RoleTenant

test.beforeAll(async ({ request }) => {
  t = await seedRoleTenant(request, 'reports', { withData: true })
  await request.post(`${API_BASE_URL}/auth/logout`)
})

test('tabs, Export menu, filter chips and chart card actions', async ({ page }) => {
  test.setTimeout(120_000)
  await page.setViewportSize({ width: 1280, height: 900 })
  await loginViaUi(page, t.tenantId, t.adminEmail, t.adminPassword)
  await page.goto('/reporting')
  await expect(page.getByRole('heading', { name: 'Reports', level: 1 })).toBeVisible()

  // Tabs: Execution | Defects | Quality | Metrics | Compliance | Report builder (2.2 added Metrics).
  const tabs = page.getByRole('navigation', { name: 'Report sections' })
  await expect(tabs.getByRole('link')).toHaveText(['Execution', 'Defects', 'Quality', 'Metrics', 'Compliance', 'Report builder'])
  await expect(tabs.getByRole('link', { name: 'Execution' })).toHaveAttribute('aria-current', 'page')

  // One Export dropdown: PDF, CSV, Excel, Print.
  await page.getByRole('button', { name: 'Export', exact: true }).click()
  await expect(page.getByRole('menuitem')).toHaveText(['PDF', 'CSV', 'Excel', 'Print'])
  await page.keyboard.press('Escape')
  await expect(page.getByRole('link', { name: /Download Compliance/ })).toHaveCount(0)

  // Filters popover -> chip -> remove / Clear all.
  const filtersButton = page.getByRole('button', { name: /^Filters/ })
  await filtersButton.click()
  const panel = page.getByRole('dialog', { name: 'Filters' })
  await panel.getByRole('button', { name: 'Last 30 days' }).click()
  // Only the filters these views use; the rest belong to the Report builder's charts.
  await expect(panel.getByText('Domain', { exact: true })).toHaveCount(0)
  await nativeSelect(panel, 'Project').selectOption({ index: 1 })
  const chips = page.getByRole('list', { name: 'Active filters' })
  await expect(chips.getByText(/^Project:/)).toBeVisible()
  await expect(chips.getByText(/^Dates:/)).toBeVisible()
  await expect(filtersButton.getByLabel('2 active')).toBeVisible()
  await page.keyboard.press('Escape')
  await chips.getByRole('button', { name: 'Remove Project filter' }).click()
  await expect(chips.getByText(/^Project:/)).toHaveCount(0)
  await chips.getByRole('button', { name: 'Clear all' }).click()
  await expect(chips).toHaveCount(0)

  // Chart card: View as table (aria-pressed) and the "..." menu.
  const toggle = page.getByRole('button', { name: 'View as table' }).first()
  await expect(toggle).toBeVisible({ timeout: 30_000 })
  await expect(toggle).toHaveAttribute('aria-pressed', 'false')
  await toggle.click()
  await expect(page.getByRole('button', { name: 'View as chart' }).first()).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('table').first()).toBeVisible()

  const more = page.getByRole('button', { name: "Chart actions" }).first()
  await more.click()
  await expect(page.getByRole('menuitem', { name: 'Download CSV' })).toBeVisible()
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('menuitem', { name: 'Download CSV' }).click(),
  ])
  expect(download.suggestedFilename()).toMatch(/^[a-z0-9-]+-\d{4}-\d{2}-\d{2}\.csv$/)
})

test('the Aggregate view is the Report builder Chart mode', async ({ page }) => {
  test.setTimeout(120_000)
  await page.setViewportSize({ width: 1280, height: 900 })
  await loginViaUi(page, t.tenantId, t.adminEmail, t.adminPassword)

  // An old bookmark lands on the charts, with every control it used to have.
  await page.goto('/reporting?view=aggregate')
  await expect(page).toHaveURL(/\/reporting\/builder\?mode=chart$/)
  for (const name of ['Metric', 'Group by', 'Chart type']) {
    await expect(page.getByRole('combobox', { name, exact: true }).or(page.getByLabel(name, { exact: true })).first()).toBeVisible({ timeout: 30_000 })
  }
  await page.getByRole('button', { name: /^Filters/ }).click()
  const panel = page.getByRole('dialog', { name: 'Filters' })
  await nativeSelect(panel, 'Domain').selectOption('Motor')
  const chips = page.getByRole('list', { name: 'Active filters' })
  await expect(chips.getByText('Domain: Motor')).toBeVisible()
  await page.keyboard.press('Escape')

  const mode = page.getByRole('group', { name: 'Report type' })
  await mode.getByRole('button', { name: 'Table' }).click()
  await expect(page).toHaveURL(/\/reporting\/builder$/)
  // Exact: the search box ("runs…") and the "Run summary" card also contain the word.
  await expect(page.getByRole('button', { name: 'Run', exact: true })).toBeVisible()
  const findings = await axeFindings(page)
  expect(findings, formatFindings('builder table', findings).join('\n')).toEqual([])
  await mode.getByRole('button', { name: 'Chart' }).click()
  await expect(page.getByRole('button', { name: /^Export Excel/ })).toBeVisible()
  const chartFindings = await axeFindings(page)
  expect(chartFindings, formatFindings('builder chart', chartFindings).join('\n')).toEqual([])
})
