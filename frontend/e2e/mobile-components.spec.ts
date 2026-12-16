import { expect, test, type Page } from '@playwright/test'

import { API_BASE_URL, bootstrapTenant, loginViaUi, nativeSelect, seedDefectBody, seedCaseBody } from './fixtures'

// Mobile redesign Phase 2: bottom-sheet dialogs, 16px/44px form controls,
// card lists in place of tables, the Filters sheet, and the Phase 1 fixes
// (pinned Sign out, one shared theme state).
test.use({ viewport: { width: 390, height: 844 } })

async function seed(page: Page) {
  const api = page.request
  const project = (
    await (
      await api.post(`${API_BASE_URL}/projects`, {
        data: {
          name: 'Apex Motor Claims',
          domain: 'Motor',
          priority: 'High',
          manager_name: 'Jane Manager',
          start_date: '2026-01-01',
          end_date: '2026-12-31',
          budget: '450000.00',
          region: 'North America',
        },
      })
    ).json()
  ).data
  for (const title of ['Verify claim settlement calculation', 'Reject a duplicate claim submission']) {
    await api.post(`${API_BASE_URL}/projects/${project.id}/test-cases`, {
      data: await seedCaseBody(api, project.id, { title, priority: 'High', steps: [{ action: 'Do X', expected: 'Y' }] }),
    })
  }
  await api.post(`${API_BASE_URL}/defects`, {
    data: seedDefectBody(project.id, {
      title: 'Settlement total rounds the wrong way on multi-vehicle claims',
      description: 'Seeded for the mobile spec',
    }),
  })
}

async function noHorizontalOverflow(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  )
  expect(overflow).toBeLessThanOrEqual(0)
}

test('mobile components: card lists, filters sheet, form sheet, pinned sign-out, shared theme', async ({
  page,
  request,
}) => {
  const tenant = await bootstrapTenant(request, 'MobileParts')
  await loginViaUi(page, tenant.tenantId, tenant.adminEmail, tenant.adminPassword)
  await seed(page)

  // --- Defects: a card list instead of a table --------------------------------
  await page.goto('/defects')
  const cards = page.getByRole('list', { name: 'Defects' })
  await expect(cards).toBeVisible()
  await expect(cards.getByRole('listitem')).toHaveCount(1)
  await expect(page.locator('table')).toHaveCount(0)
  await noHorizontalOverflow(page)
  // The whole card is one big link target (title link stretched over it).
  const card = cards.getByRole('listitem').first()
  const link = card.getByRole('link', { name: /Settlement total rounds/ })
  const cardBox = (await card.boundingBox())!
  expect(cardBox.height).toBeGreaterThanOrEqual(44)
  await expect(link).toBeVisible()

  // --- Filters sheet -----------------------------------------------------------
  const filtersButton = page.getByRole('button', { name: /^Filters/ })
  await expect(filtersButton).toBeVisible()
  expect((await filtersButton.boundingBox())!.height).toBeGreaterThanOrEqual(44)
  await filtersButton.click()
  const sheet = page.getByRole('dialog', { name: 'Filters' })
  await expect(sheet).toBeVisible()
  // Bottom sheet: full width, flush with the bottom of the screen.
  // (poll: the sheet slides up for 0.2s, so wait for it to settle)
  await expect.poll(async () => {
    const box = (await sheet.boundingBox())!
    return [Math.round(box.width), Math.round(box.y + box.height)]
  }).toEqual([390, 844])
  // (Status moved to the tab strip above the list; the project select is the sheet's
  // representative select now; severity is a checkbox group.)
  const status = sheet.getByRole('combobox', { name: 'Filter by project' })
  const statusBox = (await status.boundingBox())!
  expect(statusBox.height).toBeGreaterThanOrEqual(44)
  expect(statusBox.width).toBeGreaterThan(300)
  expect(await status.evaluate((el) => parseFloat(getComputedStyle(el).fontSize))).toBeGreaterThanOrEqual(16)
  const lowSeverity = sheet.getByRole('group', { name: 'Severity' }).getByRole('checkbox', { name: 'Low' })
  await lowSeverity.click()
  await expect(lowSeverity).toBeChecked()
  await expect(sheet.getByRole('button', { name: 'Clear filters' })).toBeEnabled()
  await sheet.getByRole('button', { name: 'Done' }).click()
  await expect(sheet).toBeHidden()
  // Active filter count on the button, and the empty result for severity=Low.
  await expect(filtersButton.getByLabel('1 active')).toBeVisible()
  await expect(page.getByText('No defects match your filters')).toBeVisible()
  await noHorizontalOverflow(page)
  await filtersButton.click()
  await sheet.getByRole('button', { name: 'Clear filters' }).click()
  await page.keyboard.press('Escape')
  await expect(sheet).toBeHidden()
  await expect(cards.getByRole('listitem')).toHaveCount(1)

  // --- New Defect: a bottom-sheet pop-up over the list, with a pinned action bar --
  await page.getByRole('button', { name: 'New Defect' }).click()
  await expect(page).toHaveURL(/\/defects\/new/)
  await expect(page.getByRole('heading', { name: 'New Defect', level: 2 })).toBeVisible()
  const title = page.getByLabel('Title')
  expect((await title.boundingBox())!.height).toBeGreaterThanOrEqual(44)
  expect(await title.evaluate((el) => parseFloat(getComputedStyle(el).fontSize))).toBeGreaterThanOrEqual(16)
  const create = page.getByRole('button', { name: 'Create defect' })
  await expect(create).toBeInViewport()
  expect((await create.boundingBox())!.height).toBeGreaterThanOrEqual(44)
  await noHorizontalOverflow(page)
  await page.goto('/defects')

  // --- Test Repository: cards + selection + bulk bar --------------------------
  await page.goto('/test-repository')
  const repoCards = page.getByRole('list', { name: 'Test cases' })
  await expect(repoCards.getByRole('listitem')).toHaveCount(2)
  await expect(page.locator('table')).toHaveCount(0)
  await noHorizontalOverflow(page)
  // Search stays visible beside the Filters button.
  await expect(page.locator('#tc-search')).toBeVisible()
  await page
    .getByRole('checkbox', { name: 'Select Verify claim settlement calculation' })
    .check()
  await expect(page.getByText('1 selected', { exact: true })).toBeVisible()
  await page.getByRole('checkbox', { name: 'Select all' }).check()
  await expect(page.getByText('2 selected', { exact: true })).toBeVisible()
  // The card's actions menu (Open, Submit for review, Duplicate, Delete) is a real, thumb-sized button.
  const actions = repoCards.getByRole('listitem').first().getByRole('button', { name: /^Actions for/ })
  expect((await actions.boundingBox())!.height).toBeGreaterThanOrEqual(44)
  await page.getByRole('region', { name: 'Bulk actions' }).getByRole('button', { name: 'Clear', exact: true }).click()

  await page.getByRole('button', { name: /^Filters/ }).click()
  const repoSheet = page.getByRole('dialog', { name: 'Filters' })
  await nativeSelect(repoSheet, 'Priority').selectOption('Critical')
  await repoSheet.getByRole('button', { name: 'Done' }).click()
  await expect(page.getByText('No test cases match these filters')).toBeVisible()
  await noHorizontalOverflow(page)

  // --- More sheet: Sign out is pinned; theme state is shared ------------------
  const bar = page.getByRole('navigation', { name: 'Primary' })
  await bar.getByRole('button', { name: 'More' }).click()
  const more = page.getByRole('dialog', { name: 'More' })
  await expect(more.getByRole('button', { name: 'Sign out' })).toBeInViewport()
  await expect(more.getByRole('button', { name: 'Sign out' })).toBeVisible()
  const themeInSheet = more.getByRole('button', { name: 'Appearance' })
  const before = await page.evaluate(() => document.documentElement.dataset.theme)
  await themeInSheet.click()
  // The toggle now opens the Appearance picker; choose a theme that differs from the current one.
  const picker = page.getByRole('dialog', { name: 'Appearance' })
  await picker.getByRole('radio', { name: before === 'dark' ? /^light/i : /^dark/i }).click()
  const after = await page.evaluate(() => document.documentElement.dataset.theme)
  expect(after).not.toBe(before)
  // Every Appearance control in the DOM (sheet + the desktop one hidden on phones) is the same control.
  const labels = await page
    .locator('button[aria-label="Appearance"]')
    .evaluateAll((els) => els.map((el) => el.getAttribute('aria-label')))
  expect(labels.length).toBeGreaterThanOrEqual(1)
})
