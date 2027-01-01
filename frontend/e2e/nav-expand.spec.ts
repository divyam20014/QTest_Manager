import { expect, test, type Page } from '@playwright/test'

import { axeFindings, formatFindings, settle, smallTargets } from './a11y'
import { loginViaUi } from './fixtures'
import { seedRoleTenant, type RoleTenant } from './roleTenant'

// ADR-200: sidebar groups collapse, and Reports and Admin have expandable submenus.
test.setTimeout(240_000)
test.describe.configure({ mode: 'serial' })

const SHOTS = process.env.NAV_SHOTS_DIR
const sidebar = (page: Page) => page.getByRole('complementary', { name: 'Sidebar' })
let t: RoleTenant

test.beforeAll(async ({ playwright }) => {
  const request = await playwright.request.newContext()
  t = await seedRoleTenant(request, 'NavExpand', { withData: true, layout: 'areas' })
  await request.dispose()
})

async function shot(page: Page, name: string) {
  await settle(page)
  await page.waitForTimeout(400)
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png` })
}

test('a group collapses, keeps the current page in view, and is remembered', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 })
  await loginViaUi(page, t.tenantId, t.adminEmail, t.adminPassword)
  const side = sidebar(page)
  const group = side.getByRole('button', { name: 'Test Management' })

  await page.goto('/test-runs')
  await expect(group).toHaveAttribute('aria-expanded', 'true')
  await expect(side.getByTestId('nav-test-cases')).toBeVisible()
  await group.click()
  await expect(group).toHaveAttribute('aria-expanded', 'false')
  await expect(side.getByTestId('nav-test-cases')).toBeHidden()
  await expect(side.getByTestId('nav-test-runs')).toBeVisible()
  await shot(page, 'menu-group-closed')

  await page.reload()
  await expect(side.getByTestId('nav-test-cases')).toBeHidden()
  await page.goto('/projects')
  await expect(side.getByTestId('nav-test-runs')).toBeHidden()

  // Keyboard.
  await group.focus()
  await page.keyboard.press('Enter')
  await expect(side.getByTestId('nav-test-cases')).toBeVisible()

  // The icon rail ignores closed groups.
  await group.click()
  await page.getByRole('button', { name: 'Collapse sidebar' }).click()
  await expect(side.getByTestId('nav-test-cases')).toBeVisible()
  await expect(side.getByTestId('nav-submenu-admin')).toHaveCount(0)
})

test('Reports and Admin expand into their pages', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 1100 })
  await loginViaUi(page, t.tenantId, t.adminEmail, t.adminPassword)
  const side = sidebar(page)
  const menu = side.getByRole('navigation', { name: 'Workspace' })

  await expect(side.getByRole('link', { name: 'Report builder' })).toBeHidden()
  await side.getByRole('button', { name: 'Reports submenu' }).click()
  await side.getByRole('link', { name: 'Report builder' }).click()
  await expect(page).toHaveURL(/\/reporting\/builder$/)
  await expect(menu.locator('[aria-current="page"]')).toHaveText('Report builder')
  await expect(side.getByTestId('nav-reports')).toHaveAttribute('aria-current', 'true')

  await side.getByRole('link', { name: 'Quality', exact: true }).click()
  await expect(page).toHaveURL(/\/reporting\?view=quality$/)
  await expect(menu.locator('[aria-current="page"]')).toHaveText('Quality')

  await side.getByRole('button', { name: 'Admin submenu' }).click()
  await side.getByRole('link', { name: 'Teams' }).click()
  await expect(page).toHaveURL(/\/admin\/teams$/)
  await expect(menu.locator('[aria-current="page"]')).toHaveText('Teams')
  await shot(page, 'menu-submenus-open')
  expect(formatFindings('submenus open', await axeFindings(page))).toEqual([])
  expect((await smallTargets(page, 24)).filter((s) => /submenu|Management|Overview|Administration|Analytics/.test(s.label))).toEqual([])

  await side.getByRole('button', { name: 'Admin submenu' }).click()
  await expect(side.getByRole('link', { name: 'Teams' })).toBeHidden()
  await expect(side.getByTestId('nav-admin')).toHaveAttribute('aria-current', 'page')
})

test('a role only gets the submenus it has a choice in', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 })
  await loginViaUi(page, t.tenantId, t.manager.email, t.manager.password)
  const side = sidebar(page)
  await expect(side.getByTestId('nav-admin')).toBeVisible()
  // A Manager can open one admin page, so Admin stays a plain link.
  await expect(side.getByTestId('nav-submenu-admin')).toHaveCount(0)
  await expect(side.getByTestId('nav-submenu-reports')).toBeVisible()
})
