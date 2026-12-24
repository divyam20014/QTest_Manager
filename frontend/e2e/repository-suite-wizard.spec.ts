import { expect, request as pwRequest, test, type APIRequestContext } from '@playwright/test'

import { API_BASE_URL, bootstrapTenant, loginViaUi, nativeSelect } from './fixtures'

// ADR-178 / ADR-179: create a suite step by step, allocate it straight away, and allocate a whole
// domain to testers. Everything is created in a throwaway tenant; setup goes through the API and
// what the Manager does is driven in the browser.

const PASSWORD = 'Passw0rd-E2E-1!'

async function apiSession(tenantId: string, email: string, password: string): Promise<APIRequestContext> {
  const ctx = await pwRequest.newContext()
  const login = await ctx.post(`${API_BASE_URL}/auth/login`, { data: { tenant_id: tenantId, email, password } })
  expect(login.ok(), await login.text()).toBeTruthy()
  const mfa = await ctx.post(`${API_BASE_URL}/auth/mfa/verify`, { data: { code: (await login.json()).data.debug_code } })
  expect(mfa.ok(), await mfa.text()).toBeTruthy()
  return ctx
}

async function ok(response: Awaited<ReturnType<APIRequestContext['get']>>) {
  expect(response.ok(), await response.text()).toBeTruthy()
  return (await response.json()).data
}

test('a suite is created in steps and allocated, then a whole domain is allocated', async ({ browser, request }) => {
  test.setTimeout(240_000)
  const tenant = await bootstrapTenant(request, 'Suite')
  const suffix = tenant.tenantId.slice(0, 8)
  const admin = await apiSession(tenant.tenantId, tenant.adminEmail, tenant.adminPassword)

  const roles = (await ok(await admin.get(`${API_BASE_URL}/roles`))) as { id: string; code: string }[]
  const qaRole = roles.find((r) => r.code === 'qa_lead')!
  const people = {
    qa: { email: `qa-${suffix}@example.com`, role_id: qaRole.id },
    manager: { email: `mgr-${suffix}@example.com`, role: 'manager' },
    testerone: { email: `t1-${suffix}@example.com`, role: 'tester' },
    testertwo: { email: `t2-${suffix}@example.com`, role: 'tester' },
  }
  for (const [name, p] of Object.entries(people)) {
    await ok(await admin.post(`${API_BASE_URL}/users`, { data: { ...p, name, password: PASSWORD } }))
  }
  const qa = await apiSession(tenant.tenantId, people.qa.email, PASSWORD)
  const managerApi = await apiSession(tenant.tenantId, people.manager.email, PASSWORD)
  const memberIds: string[] = []
  for (const key of ['manager', 'testerone', 'testertwo'] as const) {
    const s = key === 'manager' ? managerApi : await apiSession(tenant.tenantId, people[key].email, PASSWORD)
    memberIds.push((await ok(await s.get(`${API_BASE_URL}/auth/me`))).user_id)
  }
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
  for (const user_id of memberIds) {
    await ok(await admin.post(`${API_BASE_URL}/projects/${project.id}/members`, { data: { user_id } }))
  }

  // Banking > Cards > Payments (2 approved) and Banking > Loans > Approvals (1 approved, 1 draft).
  const R = `${API_BASE_URL}/repository`
  const domain = await ok(await admin.post(`${R}/domains`, { data: { name: 'Banking' } }))
  const cards = await ok(await admin.post(`${R}/products`, { data: { domain_id: domain.id, name: 'Cards' } }))
  const payments = await ok(await admin.post(`${R}/modules`, { data: { product_id: cards.id, name: 'Payments' } }))
  const loans = await ok(await admin.post(`${R}/products`, { data: { domain_id: domain.id, name: 'Loans' } }))
  const approvals = await ok(await admin.post(`${R}/modules`, { data: { product_id: loans.id, name: 'Approvals' } }))
  const makeCase = async (title: string, moduleId: string, approve: boolean) => {
    const c = await ok(
      await admin.post(`${R}/test-cases`, {
        data: {
          title,
          priority: 'High',
          repo_module_id: moduleId,
          preconditions: 'A registered customer',
          test_data: 'Card 4111',
          expected_result: 'As described',
          steps: [{ action: 'Do the thing', expected: 'As described' }],
        },
      }),
    )
    if (approve) {
      await ok(await admin.post(`${R}/test-cases/${c.id}/submit`))
      await ok(await qa.post(`${R}/test-cases/${c.id}/approve`))
    }
    return c
  }
  await makeCase('Decline an expired card', payments.id, true)
  await makeCase('Accept a valid card', payments.id, true)
  await makeCase('Approve a small loan', approvals.id, true)
  await makeCase('Draft loan rule', approvals.id, false)

  // --- The Manager creates a suite in steps. ---
  const page = await (await browser.newContext()).newPage()
  await loginViaUi(page, tenant.tenantId, people.manager.email, PASSWORD)
  await page.goto('/repository')
  await page.getByRole('tab', { name: 'Test Suites' }).click()
  await page.getByRole('button', { name: /New suite/ }).click()
  const wizard = page.getByRole('dialog')
  await expect(wizard.getByRole('button', { name: 'Next' })).toBeDisabled() // a name is needed first
  await wizard.getByLabel('Name').fill('Card smoke pack')
  await wizard.getByLabel('Collection (optional)').fill('Packs')
  await wizard.getByRole('button', { name: 'Next' }).click()
  await wizard.getByLabel('Add repository test cases').fill('card')
  await expect(wizard.getByText('2 test cases found')).toBeVisible()
  await wizard.getByRole('button', { name: /Add all 2 shown/ }).click()
  await expect(wizard.getByText('In this suite (2)')).toBeVisible()
  await wizard.getByRole('button', { name: 'Review' }).click()
  await expect(wizard.getByLabel('Suite summary')).toContainText('2 (2 can be allocated now)')
  await wizard.getByRole('button', { name: 'Create suite' }).click()
  await expect(wizard.getByText(/was created/)).toBeVisible()

  // --- ... and allocates it straight away: the suite is already chosen. ---
  await wizard.getByRole('button', { name: 'Allocate this suite' }).click()
  const alloc = page.getByRole('dialog')
  await nativeSelect(alloc, 'Project').selectOption({ label: 'Apex Motor' })
  await alloc.getByLabel(/Allocation name/).fill('Card smoke run')
  await alloc.getByRole('button', { name: 'Next' }).click()
  await alloc.getByRole('radio', { name: /Share equally, in turn/ }).click()
  await alloc.getByRole('checkbox', { name: /testerone/ }).click()
  await alloc.getByRole('button', { name: 'Review' }).click()
  await expect(alloc.getByLabel('What will happen')).toContainText('2 test cases will be allocated to the project.')
  await alloc.getByRole('button', { name: 'Allocate' }).click()
  await expect(page.getByText(/Find it on the Allocation tab/)).toBeVisible()

  // The suite's own dialog lists that allocation.
  await page.getByRole('button', { name: 'Card smoke pack', exact: true }).click()
  await page.getByRole('button', { name: 'Allocations', exact: true }).click()
  await expect(page.getByLabel('Suite allocations')).toContainText('Card smoke run')
  await page.screenshot({ path: 'test-results/suite-allocations.png' })
  await page.getByRole('button', { name: 'Cancel', exact: true }).click()
  const bySuite = await ok(await managerApi.get(`${R}/allocations?suite_id=${(await ok(await managerApi.get(`${R}/suites`))).items[0].id}`))
  expect(bySuite.items).toHaveLength(1)

  // --- The Manager allocates the whole Banking domain to the other tester. ---
  await page.getByRole('tab', { name: 'Plan', exact: true }).click()
  await page.getByRole('tab', { name: 'Allocation' }).click()
  await page.getByRole('button', { name: /New allocation/ }).click()
  const wiz2 = page.getByRole('dialog')
  const tree = wiz2.getByLabel('Repository structure')
  await expect(tree).toContainText('Payments')
  await page.screenshot({ path: 'test-results/scope-picker.png' })
  await tree.getByRole('checkbox', { name: 'domain Banking' }).check()
  await wiz2.getByRole('button', { name: 'Next' }).click()
  await nativeSelect(wiz2, 'Project').selectOption({ label: 'Apex Motor' })
  await wiz2.getByLabel(/Allocation name/).fill('Banking sweep')
  await wiz2.getByRole('button', { name: 'Next' }).click()
  await wiz2.getByRole('radio', { name: /Share equally, in turn/ }).click()
  await wiz2.getByRole('checkbox', { name: /testertwo/ }).click()
  await wiz2.getByRole('button', { name: 'Review' }).click()
  // 3 approved cases; the draft is not part of the domain allocation.
  await expect(wiz2.getByLabel('What will happen')).toContainText('3 test cases will be allocated to the project.')
  await wiz2.getByRole('button', { name: 'Allocate' }).click()
  await expect(page.getByRole('dialog')).toContainText('0/3 done')
  await page.screenshot({ path: 'test-results/domain-allocation.png' })

  const all = await ok(await managerApi.get(`${R}/allocations`))
  const sweep = all.items.find((a: { name: string }) => a.name === 'Banking sweep')
  const detail = await ok(await managerApi.get(`${R}/allocations/${sweep.id}`))
  expect(detail.items.map((i: { title: string }) => i.title).sort()).toEqual([
    'Accept a valid card',
    'Approve a small loan',
    'Decline an expired card',
  ])
  expect(detail.progress.unassigned).toBe(0)
})
