import { readFileSync } from 'node:fs'
import path from 'node:path'

import { expect, request as pwRequest, test, type APIRequestContext } from '@playwright/test'

import { API_BASE_URL, bootstrapTenant, loginViaUi } from './fixtures'

// ADR-166, ADR-171, ADR-172: importing test cases into the repository from the browser. A file
// that lacks mandatory columns is checked but cannot be imported; a workbook with several sheets,
// merged cells, shuffled columns and one test case over several rows is read, previewed and
// imported. The workbook is e2e/data/repository-import-workbook.xlsx (built with openpyxl).

async function apiSession(tenantId: string, email: string, password: string): Promise<APIRequestContext> {
  const ctx = await pwRequest.newContext()
  const login = await ctx.post(`${API_BASE_URL}/auth/login`, { data: { tenant_id: tenantId, email, password } })
  expect(login.ok(), await login.text()).toBeTruthy()
  const mfa = await ctx.post(`${API_BASE_URL}/auth/mfa/verify`, {
    data: { code: (await login.json()).data.debug_code },
  })
  expect(mfa.ok(), await mfa.text()).toBeTruthy()
  return ctx
}

async function ok(response: Awaited<ReturnType<APIRequestContext['get']>>) {
  expect(response.ok(), await response.text()).toBeTruthy()
  return (await response.json()).data
}

test('a repository import needs the mandatory columns and reads a many-sheet workbook', async ({ page, request }) => {
  test.setTimeout(180_000)
  const tenant = await bootstrapTenant(request, 'RepoImp')
  const admin = await apiSession(tenant.tenantId, tenant.adminEmail, tenant.adminPassword)

  await loginViaUi(page, tenant.tenantId, tenant.adminEmail, tenant.adminPassword)
  await page.goto('/repository')
  await expect(page.getByRole('heading', { name: 'Test Library' })).toBeVisible()
  await page.getByRole('tab', { name: 'Govern', exact: true }).click()
  await page.getByRole('tab', { name: 'Import / Export' }).click()
  await page.getByRole('button', { name: 'Import test cases' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('Eight columns are required')).toBeVisible()

  // --- A file without the mandatory columns is checked, named, and cannot be imported. ---
  const lacking = 'Title,Priority,Steps\nVerify total loss,High,1. Open | | Opens\n'
  await dialog.locator('input[type=file]').setInputFiles({
    name: 'lacking.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from(lacking),
  })
  await dialog.getByRole('button', { name: 'Check the file' }).click()
  await expect(dialog.getByRole('heading', { name: '2. Check the file' })).toBeVisible()
  const alert = dialog.getByRole('alert')
  await expect(alert).toContainText('The file lacks the required columns')
  for (const name of ['Test Case ID', 'Domain', 'Product', 'Module', 'Scenario Description', 'Expected Result']) {
    await expect(alert).toContainText(name)
  }
  await expect(dialog.getByRole('button', { name: 'Import', exact: true })).toBeDisabled()

  // --- The many-sheet workbook: shuffled columns, merged cells, a step per row. ---
  await dialog.getByRole('button', { name: 'Back' }).click()
  await dialog.getByRole('button', { name: 'Remove selected file' }).click()
  await dialog.locator('input[type=file]').setInputFiles({
    name: 'repository-import-workbook.xlsx',
    mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    buffer: readFileSync(path.join(process.cwd(), 'e2e', 'data', 'repository-import-workbook.xlsx')),
  })
  await dialog.getByRole('button', { name: 'Check the file' }).click()
  await expect(dialog.getByText('3 rows')).toBeVisible()
  await expect(dialog.getByText('3 can be imported')).toBeVisible()
  await expect(dialog.getByText(/4 rows were combined into 2 test cases/)).toBeVisible()
  await expect(dialog.getByText('Sheets: 2 read, 2 not read')).toBeVisible()
  await expect(dialog.getByRole('alert')).toHaveCount(0)
  // The shuffled columns were all matched.
  await dialog.getByText(/^Columns/).click()
  await expect(dialog.getByRole('combobox', { name: 'Field for column Expected Result' })).toContainText('Expected Result')
  await expect(dialog.getByRole('combobox', { name: 'Field for column Test Case ID' })).toContainText('Test Case ID')

  await dialog.getByRole('button', { name: 'Import', exact: true }).click()
  await expect(dialog.getByText(/3 created, 0 updated/)).toBeVisible()
  await dialog.getByRole('button', { name: 'Done' }).click()

  // --- The test cases are in the repository, in the right places, with all their steps. ---
  // 3.8: My Library is in the Library group; the page was left on Govern.
  await page.getByRole('tab', { name: 'Library', exact: true }).click()
  await page.getByRole('tab', { name: 'My Library' }).click()
  await expect(page.getByText('Raise a card limit')).toBeVisible()
  await expect(page.getByText('Lower a card limit')).toBeVisible()
  await expect(page.getByText('Pay with a card')).toBeVisible()

  const list = (await ok(await admin.get(`${API_BASE_URL}/repository/test-cases?page_size=100&sort=id`))) as {
    items: { id: string; display_id: string; title: string; module: { name: string } | null; priority: string }[]
  }
  const byId = Object.fromEntries(list.items.map((c) => [c.title, c]))
  expect(Object.keys(byId).sort()).toEqual(['Lower a card limit', 'Pay with a card', 'Raise a card limit'])
  expect(byId['Raise a card limit'].display_id).toBe('TC_000901')
  expect(byId['Raise a card limit'].module?.name).toBe('Limits')
  expect(byId['Raise a card limit'].priority).toBe('High')
  expect(byId['Lower a card limit'].priority).toBe('Low')
  expect(byId['Pay with a card'].module?.name).toBe('Payments') // a sheet without a Module column
  const detail = await ok(await admin.get(`${API_BASE_URL}/repository/test-cases/${byId['Raise a card limit'].id}`))
  expect(detail.steps.map((s: { action: string }) => s.action)).toEqual(['Open the card', 'Choose raise', 'Save'])
  expect(detail.steps.map((s: { expected: string }) => s.expected)).toEqual([
    'The card opens',
    'A form shows',
    'The limit is saved',
  ])

  // --- The import is in the history. ---
  await page.getByRole('tab', { name: 'Govern', exact: true }).click()
  await page.getByRole('tab', { name: 'Import / Export' }).click()
  await expect(page.getByText('repository-import-workbook.xlsx')).toBeVisible()
})
