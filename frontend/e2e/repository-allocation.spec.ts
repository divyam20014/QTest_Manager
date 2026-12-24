import { expect, request as pwRequest, test, type APIRequestContext } from '@playwright/test'

import { API_BASE_URL, bootstrapTenant, loginViaUi, nativeSelect } from './fixtures'

// ADR-162 to ADR-170: the test case repository, allocation to a project and testers, and
// execution of the allocated work. Everything is created in a throwaway tenant. Setup (people,
// project, approved repository cases) goes through the API; what a person does with the
// repository, the allocation wizard, My Work and the Execution Console is driven in the browser.

const PASSWORD = 'Passw0rd-E2E-1!'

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

test('a repository case is approved, allocated to a tester and executed in the workspace', async ({
  page,
  browser,
  request,
}) => {
  test.setTimeout(180_000)
  const tenant = await bootstrapTenant(request, 'Repo')
  const suffix = tenant.tenantId.slice(0, 8)
  const admin = await apiSession(tenant.tenantId, tenant.adminEmail, tenant.adminPassword)

  // People: a QA Lead (approves), a Manager (allocates), a Tester (executes).
  const roles = (await ok(await admin.get(`${API_BASE_URL}/roles`))) as { id: string; code: string }[]
  const qaRole = roles.find((r) => r.code === 'qa_lead')
  expect(qaRole).toBeTruthy()
  const people = {
    qa: { email: `qa-${suffix}@example.com`, role_id: qaRole!.id },
    manager: { email: `mgr-${suffix}@example.com`, role: 'manager' },
    tester: { email: `tester-${suffix}@example.com`, role: 'tester' },
  }
  for (const [name, p] of Object.entries(people)) {
    await ok(await admin.post(`${API_BASE_URL}/users`, { data: { ...p, name, password: PASSWORD } }))
  }
  const qa = await apiSession(tenant.tenantId, people.qa.email, PASSWORD)
  const testerApi = await apiSession(tenant.tenantId, people.tester.email, PASSWORD)
  const testerId = (await ok(await testerApi.get(`${API_BASE_URL}/auth/me`))).user_id
  const managerApi = await apiSession(tenant.tenantId, people.manager.email, PASSWORD)
  const managerId = (await ok(await managerApi.get(`${API_BASE_URL}/auth/me`))).user_id

  const project = await ok(
    await admin.post(`${API_BASE_URL}/projects`, {
      data: {
        name: 'Apex Motor',
        domain: 'Motor',
        priority: 'High',
        manager_name: 'M',
        start_date: '2026-01-01',
        end_date: '2026-12-31',
        budget: '1.00',
        region: 'NA',
      },
    }),
  )
  for (const user_id of [testerId, managerId]) {
    await ok(await admin.post(`${API_BASE_URL}/projects/${project.id}/members`, { data: { user_id } }))
  }

  // Repository cases: created by the Admin, submitted, approved by the QA Lead.
  const R = `${API_BASE_URL}/repository`
  const domain = await ok(await admin.post(`${R}/domains`, { data: { name: 'Banking' } }))
  const product = await ok(await admin.post(`${R}/products`, { data: { domain_id: domain.id, name: 'Cards' } }))
  const module = await ok(await admin.post(`${R}/modules`, { data: { product_id: product.id, name: 'Payments' } }))
  const caseIds: string[] = []
  for (const title of ['Decline an expired card', 'Accept a valid card']) {
    const c = await ok(
      await admin.post(`${R}/test-cases`, {
        data: {
          title,
          priority: 'High',
          repo_module_id: module.id,
          preconditions: 'A registered card',
          test_data: 'Card 4111',
          expected_result: 'As described',
          steps: [{ action: 'Pay with the card', expected: 'As described' }],
        },
      }),
    )
    await ok(await admin.post(`${R}/test-cases/${c.id}/submit`))
    await ok(await qa.post(`${R}/test-cases/${c.id}/approve`))
    caseIds.push(c.id)
  }

  // --- The Admin sees the repository and its overview. ---
  await loginViaUi(page, tenant.tenantId, tenant.adminEmail, tenant.adminPassword)
  await page.goto('/repository')
  await expect(page.getByRole('heading', { name: 'Test Case Repository' })).toBeVisible()
  await page.getByRole('tab', { name: 'Overview' }).click()
  await expect(page.getByText('Pending approvals')).toBeVisible()
  await expect(page.getByRole('list', { name: 'Test cases by status' })).toContainText('Approved')
  await page.getByRole('tab', { name: 'My Repository' }).click()
  await expect(page.getByText('Decline an expired card')).toBeVisible()
  await expect(page.getByText('Accept a valid card')).toBeVisible()

  // --- The Manager allocates the two cases to the project and the Tester, in the browser. ---
  const managerPage = await (await browser.newContext()).newPage()
  await loginViaUi(managerPage, tenant.tenantId, people.manager.email, PASSWORD)
  await managerPage.goto('/repository')
  await managerPage.getByRole('tab', { name: 'Plan', exact: true }).click()
  await managerPage.getByRole('tab', { name: 'Allocation' }).click()
  await managerPage.getByRole('button', { name: /New allocation/ }).click()
  // Both cases are in the Payments module; ticking it allocates its approved cases.
  await managerPage.getByRole('checkbox', { name: 'module Payments' }).check()
  await managerPage.getByRole('button', { name: 'Next' }).click()
  await nativeSelect(managerPage.getByRole('dialog'), 'Project').selectOption({ label: 'Apex Motor' })
  await managerPage.getByLabel(/Allocation name/).fill('Release 4 regression')
  await managerPage.getByRole('button', { name: 'Next' }).click()
  await managerPage.getByRole('radio', { name: /Share equally, in turn/ }).click()
  await managerPage.getByRole('checkbox', { name: /tester/ }).first().click()
  await managerPage.getByRole('button', { name: 'Review' }).click()
  const review = managerPage.getByLabel('What will happen')
  await expect(review).toContainText('2 test cases will be allocated to the project.')
  await managerPage.getByRole('button', { name: 'Allocate' }).click()
  // Allocating opens the new allocation: both cases, assigned to the tester, nothing executed yet.
  const opened = managerPage.getByRole('dialog')
  await expect(opened).toContainText('Release 4 regression')
  await expect(opened).toContainText('0/2 done')
  await expect(opened).toContainText('Decline an expired card')
  await expect(opened).toContainText('Accept a valid card')
  await opened.getByRole('button', { name: 'Close', exact: true }).last().click()

  // The allocation exists, with a run and two pending cases for the tester.
  const list = await ok(await managerApi.get(`${R}/allocations`))
  expect(list.items).toHaveLength(1)
  const detail = await ok(await managerApi.get(`${R}/allocations/${list.items[0].id}`))
  expect(detail.progress.total).toBe(2)
  expect(detail.progress.unassigned).toBe(0)

  // --- The Tester finds the work in My Work and opens it in the Execution Console. ---
  const testerPage = await (await browser.newContext()).newPage()
  await loginViaUi(testerPage, tenant.tenantId, people.tester.email, PASSWORD)
  await testerPage.goto('/my-work')
  await expect(testerPage.getByText(/Allocation: Release 4 regression/).first()).toBeVisible()
  await testerPage.getByText('Decline an expired card').first().click()
  await expect(testerPage.getByText('Release 4 regression').first()).toBeVisible()
  await expect(testerPage.getByText('Repository version')).toBeVisible()
  // The tester has no way into the repository's management screens or API.
  expect((await testerApi.patch(`${R}/test-cases/${caseIds[0]}`, { data: { title: 'X' } })).status()).toBe(403)

  // --- Execution uses the existing step verdict API; the Manager then sees the progress. ---
  const runCase = detail.items[0].run_case_id
  const steps = await ok(await testerApi.get(`${API_BASE_URL}/test-run-cases/${runCase}/steps`))
  for (const s of steps) {
    await ok(await testerApi.post(`${API_BASE_URL}/execution-steps/${s.id}/verdict`, { data: { verdict: 'pass' } }))
  }
  await managerPage.reload()
  const after = await ok(await managerApi.get(`${R}/allocations/${detail.id}`))
  expect(after.progress.passed).toBe(1)

  // The overview reflects the executed work, and the repository case itself is unchanged.
  const analytics = await ok(await admin.get(`${R}/analytics`))
  expect(analytics.allocation.cases).toBe(2)
  expect(analytics.allocation.progress.passed).toBe(1)
  expect(analytics.repository.by_status.approved).toBe(2)
})
