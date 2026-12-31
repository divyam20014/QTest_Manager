import { expect, test, type APIRequestContext, type Browser, type Page } from '@playwright/test'

import { API_BASE_URL, bootstrapTenant, loginViaUi } from './fixtures'

// ADR-234: the AI platform end to end. One throwaway organization: AI switched on, the
// Agents tab and its dashboard, Analytics for a manager of AI and not for a tester, a
// knowledge document approved by a second person, a report schedule paused, resumed and
// deleted, and one real status report on the local model, rated and counted in Analytics.
//
// The status report calls the model server on this computer (the runner points the worker
// at 127.0.0.1:11434). On a CPU it takes 30-120 seconds.

test.describe.configure({ mode: 'serial' })

const MODEL_RUN_TIMEOUT = 240_000

async function api(page: Page | APIRequestContext, method: 'get' | 'post' | 'patch', path: string, data?: unknown) {
  const request = 'request' in page ? page.request : page
  const response = await request[method](`${API_BASE_URL}${path}`, data === undefined ? {} : { data })
  if (!response.ok()) throw new Error(`${method.toUpperCase()} ${path} failed (${response.status()}): ${await response.text()}`)
  return (await response.json()).data
}

async function roleId(page: Page, code: string): Promise<string> {
  const roles: { id: string; code: string }[] = await api(page, 'get', '/roles')
  const role = roles.find((r) => r.code === code)
  if (!role) throw new Error(`No role ${code}`)
  return role.id
}

async function addUser(page: Page, code: string, email: string, name: string): Promise<string> {
  const user = await api(page, 'post', '/users', { email, name, role_id: await roleId(page, code), password: 'TesterPassw0rd1!' })
  return user.id
}

async function signedIn(browser: Browser, tenantId: string, email: string): Promise<Page> {
  const context = await browser.newContext()
  const page = await context.newPage()
  await loginViaUi(page, tenantId, email, 'TesterPassw0rd1!')
  return page
}

test('the AI platform: agents, analytics, knowledge approval, schedules and a real report', async ({ page, browser }) => {
  test.setTimeout(MODEL_RUN_TIMEOUT + 180_000)
  const tenant = await bootstrapTenant(page.request, 'AiPlatform')
  await loginViaUi(page, tenant.tenantId, tenant.adminEmail, tenant.adminPassword)
  await api(page, 'patch', '/settings', { ai_enabled: true })
  const project = await api(page, 'post', '/projects', {
    name: 'Apex Motor Claims',
    domain: 'Motor',
    priority: 'High',
    manager_name: 'Jane Manager',
    start_date: '2026-01-01',
    end_date: '2026-12-31',
    budget: '450000.00',
    region: 'North America',
  })
  const me = (await api(page, 'get', '/auth/me')).user_id as string
  const stamp = Date.now()
  const managerEmail = `ai-manager-${stamp}@example.com`
  const testerEmail = `ai-tester-${stamp}@example.com`
  await addUser(page, 'manager', managerEmail, 'Mia Manager')
  await addUser(page, 'tester', testerEmail, 'Toby Tester')

  // --- Agents tab and dashboard ----------------------------------------------------------
  await page.goto('/ai')
  await expect(page.getByRole('heading', { level: 1, name: 'AI' })).toBeVisible()
  await expect(page.getByTestId('ai-dashboard')).toBeVisible()
  // Four sections (ADR-240); Analytics is a view of Agents.
  await expect(page.getByRole('tablist', { name: 'AI sections' }).getByRole('tab')).toHaveText(['Agents', 'Activity', 'Knowledge', 'Insurance'])
  await page.getByRole('button', { name: 'Analytics', exact: true }).click()
  await expect(page.getByText('No AI tasks in this period')).toBeVisible()

  const tester = await signedIn(browser, tenant.tenantId, testerEmail)
  await tester.goto('/ai')
  await tester.getByRole('tab', { name: 'Activity' }).click()
  await expect(tester.getByRole('button', { name: 'Tasks', exact: true })).toBeVisible()
  await expect(tester.getByRole('button', { name: 'Analytics', exact: true })).toHaveCount(0)
  await tester.context().close()

  // --- Knowledge: uploaded by the admin, approved by someone else ------------------------
  const upload = await page.request.post(`${API_BASE_URL}/ai/knowledge/sources`, {
    multipart: {
      file: { name: 'wording.txt', mimeType: 'text/plain', buffer: Buffer.from('Section 1. Own damage cover.\nThe policy covers own damage to the vehicle.\n') },
      doc_type: 'policy_wording',
      title: 'Private car wording',
    },
  })
  expect(upload.status(), await upload.text()).toBe(201)
  const sourceId = (await upload.json()).data.id as string
  await expect
    .poll(async () => (await api(page, 'get', `/ai/knowledge/sources/${sourceId}`)).extraction_status, { timeout: 60_000 })
    .toBe('extracted')

  const manager = await signedIn(browser, tenant.tenantId, managerEmail)
  await manager.goto('/ai?tab=knowledge')
  await manager.getByTestId('ai-knowledge-table').getByRole('button', { name: 'Private car wording' }).click()
  const doc = manager.getByRole('dialog', { name: 'Private car wording' })
  await doc.getByRole('button', { name: 'Approve' }).click()
  await expect(doc.getByRole('button', { name: 'Approve' })).toHaveCount(0)
  await manager.context().close()
  expect((await api(page, 'get', `/ai/knowledge/sources/${sourceId}`)).status).toBe('approved')

  // --- Report schedule: pause, resume, delete -------------------------------------------
  await api(page, 'post', '/ai/report-schedules', {
    project_id: project.id,
    name: 'Weekly status',
    cadence: 'weekly',
    recipient_ids: [me],
  })
  await page.goto('/ai?tab=reports')
  const schedules = page.getByTestId('ai-report-schedule-list')
  const item = schedules.getByRole('listitem').filter({ hasText: 'Weekly status' })
  await expect(item).toContainText('not run yet')
  await item.getByRole('button', { name: 'Pause' }).click()
  await expect(item).toContainText('Paused')
  await item.getByRole('button', { name: 'Resume' }).click()
  await expect(item.getByRole('button', { name: 'Pause' })).toBeVisible()
  await item.getByRole('button', { name: 'Delete' }).click()
  await page.getByRole('dialog', { name: 'Delete this schedule?' }).getByRole('button', { name: 'Delete' }).click()
  await expect(page.getByText('No scheduled reports')).toBeVisible()

  // --- A real status report on the local model, rated --------------------------------------
  await page.getByRole('combobox', { name: /^Project/ }).first().click()
  await page.getByRole('option', { name: 'Apex Motor Claims' }).click()
  await page.getByRole('button', { name: 'Write report' }).click()
  const report = page.getByRole('article', { name: /Status report: Apex Motor Claims/ })
  await expect(report).toBeVisible({ timeout: MODEL_RUN_TIMEOUT })
  await expect(report.getByTestId('ai-status-figures')).toContainText('Test cases')
  await report.getByRole('button', { name: /^Helpful/ }).click()
  await expect(report.getByRole('button', { name: /^Helpful/ })).toHaveAttribute('aria-pressed', 'true')

  await page.goto('/ai?tab=analytics')
  const row = page.getByTestId('ai-analytics-table').getByRole('row', { name: /Write a status report/ })
  await expect(row).toContainText('100% helpful (1)')
})
