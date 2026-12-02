import { expect, request as pwRequest, test, type APIRequestContext } from '@playwright/test'

import { API_BASE_URL, bootstrapTenant, loginViaUi } from './fixtures'

// Deleting a repository domain, product, module or sub-module also deletes what is under it.
// Setup goes through the API; the delete is driven in the browser.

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

test('deleting a sub-module and a domain takes their test cases with them', async ({ page, request }) => {
  test.setTimeout(120_000)
  const tenant = await bootstrapTenant(request, 'Cascade')
  const admin = await apiSession(tenant.tenantId, tenant.adminEmail, tenant.adminPassword)
  const R = `${API_BASE_URL}/repository`

  const domain = await ok(await admin.post(`${R}/domains`, { data: { name: 'Banking' } }))
  const product = await ok(await admin.post(`${R}/products`, { data: { domain_id: domain.id, name: 'Cards' } }))
  const module = await ok(await admin.post(`${R}/modules`, { data: { product_id: product.id, name: 'Payments' } }))
  const sub = await ok(
    await admin.post(`${R}/modules`, { data: { product_id: product.id, parent_id: module.id, name: 'Refunds' } }),
  )
  const make = (title: string, position: Record<string, string>) =>
    admin.post(`${R}/test-cases`, {
      data: {
        title,
        priority: 'High',
        expected_result: 'ok',
        steps: [{ action: 'Do it', expected: 'Done' }],
        ...position,
      },
    })
  await ok(await make('Refund a payment', { repo_product_id: product.id, repo_module_id: sub.id }))
  await ok(await make('Pay by card', { repo_product_id: product.id, repo_module_id: module.id }))

  await loginViaUi(page, tenant.tenantId, tenant.adminEmail, tenant.adminPassword)
  await page.goto('/repository')
  await page.getByRole('tab', { name: 'My Repository' }).click()
  await expect(page.getByText('Pay by card')).toBeVisible()
  await expect(page.getByText('Refund a payment')).toBeVisible()

  // Sub-module: the dialog counts its case, then it goes; its parent module's own case stays.
  await page.getByRole('button', { name: 'Delete Refunds' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('This also deletes 1 test case')
  await page.screenshot({ path: 'test-results/cascade-submodule-dialog.png' })
  await dialog.getByRole('button', { name: 'Delete' }).click()
  await expect(page.getByText('Refund a payment')).toHaveCount(0)
  await expect(page.getByText('Pay by card')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Delete Refunds' })).toHaveCount(0)

  // Domain: product, module and the remaining case all go.
  await page.getByRole('button', { name: 'Delete Banking' }).click()
  await expect(page.getByRole('dialog')).toContainText('This also deletes 2 items under it and 1 test case')
  await page.screenshot({ path: 'test-results/cascade-domain-dialog.png' })
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click()
  await expect(page.getByText('Pay by card')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Delete Banking' })).toHaveCount(0)

  const tree = await ok(await admin.get(`${R}/hierarchy`))
  expect(tree.domains).toHaveLength(0)
  expect(tree.products).toHaveLength(0)
  expect(tree.modules).toHaveLength(0)
})
