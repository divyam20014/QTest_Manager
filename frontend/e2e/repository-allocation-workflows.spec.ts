import { expect, request as pwRequest, test, type APIRequestContext, type Page } from '@playwright/test'

import { API_BASE_URL, bootstrapTenant, loginViaUi, nativeSelect } from './fixtures'

// ADR-173 to ADR-176: everyone does all (a group), no double allocation, claiming, accept and
// decline, allocation templates and completion. Everything is created in a throwaway tenant.
// Setup (people, project, approved repository cases) goes through the API; what the Manager and
// the Testers do is driven in the browser.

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

/** Plan step of the wizard: the project and the name. */
async function plan(page: Page, name: string) {
  await nativeSelect(page.getByRole('dialog'), 'Project').selectOption({ label: 'Apex Motor' })
  await page.getByLabel(/Allocation name/).fill(name)
}

test('fan-out, duplicates, claiming, accept and decline, templates and completion', async ({ page, browser, request }) => {
  test.setTimeout(420_000)
  const tenant = await bootstrapTenant(request, 'Alloc')
  const suffix = tenant.tenantId.slice(0, 8)
  const admin = await apiSession(tenant.tenantId, tenant.adminEmail, tenant.adminPassword)

  const roles = (await ok(await admin.get(`${API_BASE_URL}/roles`))) as { id: string; code: string }[]
  const qaRole = roles.find((r) => r.code === 'qa_lead')
  expect(qaRole).toBeTruthy()
  const people = {
    qa: { email: `qa-${suffix}@example.com`, role_id: qaRole!.id },
    manager: { email: `mgr-${suffix}@example.com`, role: 'manager' },
    alice: { email: `alice-${suffix}@example.com`, role: 'tester' },
    bob: { email: `bob-${suffix}@example.com`, role: 'tester' },
  }
  for (const [name, p] of Object.entries(people)) {
    await ok(await admin.post(`${API_BASE_URL}/users`, { data: { ...p, name, password: PASSWORD } }))
  }
  const qa = await apiSession(tenant.tenantId, people.qa.email, PASSWORD)
  const manager = await apiSession(tenant.tenantId, people.manager.email, PASSWORD)
  const aliceApi = await apiSession(tenant.tenantId, people.alice.email, PASSWORD)
  const bobApi = await apiSession(tenant.tenantId, people.bob.email, PASSWORD)
  const idOf = async (api: APIRequestContext) => (await ok(await api.get(`${API_BASE_URL}/auth/me`))).user_id as string
  const [managerId, aliceId, bobId] = [await idOf(manager), await idOf(aliceApi), await idOf(bobApi)]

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
  for (const user_id of [managerId, aliceId, bobId]) {
    await ok(await admin.post(`${API_BASE_URL}/projects/${project.id}/members`, { data: { user_id } }))
  }

  // Approved repository cases.
  const R = `${API_BASE_URL}/repository`
  const A = `${R}/allocations`
  const domain = await ok(await admin.post(`${R}/domains`, { data: { name: 'Banking' } }))
  const product = await ok(await admin.post(`${R}/products`, { data: { domain_id: domain.id, name: 'Cards' } }))
  const module = await ok(await admin.post(`${R}/modules`, { data: { product_id: product.id, name: 'Payments' } }))
  const caseIds: Record<string, string> = {}
  for (const title of ['Login case one', 'Login case two', 'Pool case one', 'Pool case two']) {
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
    caseIds[title] = c.id
  }

  const managerPage = await (await browser.newContext()).newPage()
  await loginViaUi(managerPage, tenant.tenantId, people.manager.email, PASSWORD)
  await managerPage.goto('/repository')
  await managerPage.getByRole('tab', { name: 'Allocation' }).click()

  // --- Everyone does all: one set, two testers, a run each, tied together as a group. ---------
  await test.step('the Manager gives the same set to both testers', async () => {
    await managerPage.getByRole('button', { name: /New allocation/ }).click()
    for (const title of ['Login case one', 'Login case two']) {
      await managerPage.getByRole('button', { name: `Add ${title}` }).click()
    }
    await managerPage.getByRole('button', { name: 'Next' }).click()
    await plan(managerPage, 'Login pack')
    await managerPage.getByRole('button', { name: 'Next' }).click()
    await managerPage.getByRole('radio', { name: /Everyone does all of them/ }).click()
    await managerPage.getByRole('checkbox', { name: /alice/ }).click()
    await managerPage.getByRole('checkbox', { name: /bob/ }).click()
    await managerPage.getByRole('button', { name: 'Review' }).click()
    const review = managerPage.getByLabel('What will happen')
    await expect(review).toContainText('given in full to each of 2 testers')
    await expect(review).toContainText('2 test runs are created')
    await managerPage.getByRole('button', { name: 'Allocate' }).click()

    // The group opens with a row for each tester.
    const group = managerPage.getByRole('dialog')
    await expect(group).toContainText('Login pack')
    const table = group.getByRole('table', { name: 'Testers in this group' })
    await expect(table).toContainText('alice')
    await expect(table).toContainText('bob')
    await group.getByRole('button', { name: 'Close dialog' }).click()

    // Each tester has the whole set, in their own run.
    for (const api of [aliceApi, bobApi]) {
      const mine = await ok(await api.get(`${API_BASE_URL}/my-work/run-cases`))
      expect(mine.items.map((i: { title: string }) => i.title).sort()).toEqual(['Login case one', 'Login case two'])
    }
  })

  // --- No double allocation. -----------------------------------------------------------------
  await test.step('a tester is not given what they already hold open', async () => {
    await managerPage.getByRole('button', { name: /New allocation/ }).click()
    await managerPage.getByRole('button', { name: 'Add Login case one' }).click()
    await managerPage.getByRole('button', { name: 'Next' }).click()
    await plan(managerPage, 'Second pass')
    await managerPage.getByRole('button', { name: 'Next' }).click()
    await managerPage.getByRole('radio', { name: /Share equally, in turn/ }).click()
    await managerPage.getByRole('checkbox', { name: /alice/ }).click()
    await managerPage.getByRole('button', { name: 'Review' }).click()
    await expect(managerPage.getByRole('alert')).toContainText('would duplicate open work')
    await managerPage.getByRole('checkbox', { name: /Leave out what a tester already has open/ }).check()
    await managerPage.getByRole('button', { name: 'Review' }).click()
    await expect(managerPage.getByLabel('What will happen')).toContainText('left out because the tester already has that test case open')
    await managerPage.getByRole('button', { name: 'Cancel' }).click()
    const list = await ok(await manager.get(A))
    expect(list.items.some((a: { name: string }) => a.name === 'Second pass')).toBe(false) // nothing was saved
  })

  // --- Accept and decline, in My Work. -------------------------------------------------------
  const alicePage = await (await browser.newContext()).newPage()
  await loginViaUi(alicePage, tenant.tenantId, people.alice.email, PASSWORD)
  await test.step('a tester accepts one test case and declines another', async () => {
    await alicePage.goto('/my-work')
    await alicePage.getByRole('button', { name: 'Accept Login case one' }).click()
    await expect(alicePage.getByText('Accepted').first()).toBeVisible()
    await alicePage.getByRole('button', { name: 'Decline Login case two' }).click()
    const dialog = alicePage.getByRole('dialog', { name: 'Decline this test case' })
    await expect(dialog.getByRole('button', { name: 'Decline' })).toBeDisabled() // a reason is needed
    await dialog.getByLabel('Reason').fill('On leave that week')
    await dialog.getByRole('button', { name: 'Decline' }).click()
    await expect(alicePage.getByText('Login case two')).toHaveCount(0)

    // The Manager sees it unassigned, with the reason in the history, and was told.
    const members = (await ok(await manager.get(A))).items as { id: string; name: string; testers: string[] }[]
    const aliceAlloc = members.find((m) => m.name === 'Login pack - alice')
    expect(aliceAlloc).toBeTruthy()
    const detail = await ok(await manager.get(`${A}/${aliceAlloc!.id}`))
    expect(detail.progress.unassigned).toBe(1)
    const history = await ok(await manager.get(`${A}/${aliceAlloc!.id}/history`))
    expect(history.some((h: { end_reason: string; reason: string }) => h.end_reason === 'declined' && h.reason === 'On leave that week')).toBe(true)
    const inbox = await ok(await manager.get(`${API_BASE_URL}/notifications`))
    const items = (Array.isArray(inbox) ? inbox : inbox.items) as { type: string; body: string }[]
    expect(items.some((n) => n.type === 'allocation_released' && n.body.includes('On leave that week'))).toBe(true)
  })

  // --- Claiming, and a template saved from the same wizard. ----------------------------------
  await test.step('the Manager opens a pool for claiming and saves it as a template', async () => {
    await managerPage.getByRole('button', { name: /New allocation/ }).click()
    for (const title of ['Pool case one', 'Pool case two']) {
      await managerPage.getByRole('button', { name: `Add ${title}` }).click()
    }
    await managerPage.getByRole('button', { name: 'Next' }).click()
    await plan(managerPage, 'Open pool')
    await managerPage.getByRole('checkbox', { name: /claim unassigned test cases themselves/ }).check()
    await managerPage.getByLabel(/Most open test cases one tester may hold/).fill('1')
    await managerPage.getByRole('button', { name: 'Next' }).click()
    await managerPage.getByRole('button', { name: 'Review' }).click()
    await expect(managerPage.getByLabel('What will happen')).toContainText('open for testers to claim')
    await managerPage.getByLabel(/Save this setup as a template/).fill('Pool template')
    await managerPage.getByRole('button', { name: 'Allocate' }).click()
    const opened = managerPage.getByRole('dialog')
    await expect(opened).toContainText('Open pool')
    await expect(opened).toContainText('Testers can claim (up to 1 each)')
    await opened.getByRole('button', { name: 'Close dialog' }).click()
  })

  await test.step('a tester claims a test case, up to the cap', async () => {
    await alicePage.goto('/my-work')
    await alicePage.getByRole('tab', { name: /Available to claim/ }).click()
    await alicePage.getByRole('button', { name: 'Claim Pool case one' }).click()
    // At the cap: nothing more is offered to alice.
    await expect(alicePage.getByRole('button', { name: /^Claim / })).toHaveCount(0)
    await alicePage.getByRole('tab', { name: /Run cases/ }).click()
    await expect(alicePage.getByText('Pool case one')).toBeVisible()

    // The other tester can still take the other one; nobody takes it twice.
    const pool = await ok(await bobApi.get(`${R}/claimable`))
    expect(pool.map((p: { title: string }) => p.title)).toEqual(['Pool case two'])
    await ok(await bobApi.post(`${R}/allocation-items/${pool[0].run_case_id}/claim`))
    expect((await aliceApi.post(`${R}/allocation-items/${pool[0].run_case_id}/claim`)).status()).toBe(409)
    expect(await ok(await bobApi.get(`${R}/claimable`))).toEqual([])
  })

  await test.step('a saved template is run again with a new name', async () => {
    await managerPage.reload()
    await managerPage.getByRole('tab', { name: 'Allocation' }).click()
    await managerPage.getByRole('button', { name: 'Templates' }).click()
    const dialog = managerPage.getByRole('dialog', { name: 'Allocation templates' })
    await expect(dialog).toContainText('Pool template')
    await dialog.getByRole('button', { name: 'Use Pool template' }).click()
    const use = managerPage.getByRole('dialog', { name: /Use “Pool template”/ })
    await use.getByLabel('Allocation name').fill('Open pool again')
    await use.getByRole('button', { name: 'Allocate' }).click()
    await expect(managerPage.getByRole('dialog').first()).toContainText('Open pool again')
    const names = ((await ok(await manager.get(A))).items as { name: string }[]).map((a) => a.name)
    expect(names).toContain('Open pool again')
  })

  // --- Completion: the allocation completes when its run finishes. --------------------------
  await test.step('an allocation is completed when its test run finishes', async () => {
    const pool = ((await ok(await manager.get(A))).items as { id: string; name: string; test_run_id: string }[]).find(
      (a) => a.name === 'Open pool',
    )
    expect(pool).toBeTruthy()
    await ok(await admin.post(`${API_BASE_URL}/test-runs/${pool!.test_run_id}/finish`))
    const done = await ok(await manager.get(`${A}/${pool!.id}`))
    expect(done.status).toBe('completed')
    expect(done.completed_at).toBeTruthy()
    await managerPage.reload()
    await managerPage.getByRole('tab', { name: 'Allocation' }).click()
    await nativeSelect(managerPage, 'Status').selectOption({ label: 'Completed' })
    await expect(managerPage.getByRole('button', { name: 'Open pool', exact: true })).toBeVisible()
    await expect(managerPage.getByRole('button', { name: 'Login pack - alice' })).toHaveCount(0)
  })
})
