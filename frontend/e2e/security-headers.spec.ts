import { expect, test, type Page } from '@playwright/test'
import { API_BASE_URL, bootstrapTenant, loginViaUi } from './fixtures'

/** Collects every Content-Security-Policy violation and console error while a page is used. */
function watch(page: Page) {
  const violations: string[] = []
  const errors: string[] = []
  page.on('console', (msg) => {
    const text = msg.text()
    if (/content security policy|violates the following/i.test(text)) violations.push(text)
    else if (msg.type() === 'error') errors.push(text)
  })
  page.on('pageerror', (err) => errors.push(err.message))
  return { violations, errors }
}

const PAGES = [
  '/',
  '/projects',
  '/my-work',
  '/repository',
  '/defects',
  '/reporting',
  '/admin/users',
  '/account',
]

test('the app runs under its CSP and masks other people\'s emails for a tester', async ({
  page,
  browser,
}) => {
  test.setTimeout(300_000)
  const seeded = await bootstrapTenant(page.request, 'Sec')
  const testerEmail = `tester-sec-${Date.now()}@example.com`

  const admin = watch(page)
  await loginViaUi(page, seeded.tenantId, seeded.adminEmail, seeded.adminPassword)

  // the headers the dev server sends
  const html = await page.request.get('/')
  expect(html.headers()['content-security-policy']).toContain("object-src 'none'")
  expect(html.headers()['x-frame-options']).toBe('DENY')

  const created = await page.request.post(`${API_BASE_URL}/users`, {
    data: { email: testerEmail, name: 'Tess Tester', role: 'tester', password: 'TesterPassw0rd1!' },
  })
  expect(created.ok(), await created.text()).toBeTruthy()

  // an admin sees full addresses
  await page.goto('/admin/users')
  await expect(page.getByText(testerEmail)).toBeVisible()
  await expect(page.getByText(seeded.adminEmail).first()).toBeVisible()
  for (const path of PAGES) {
    await page.goto(path)
    await page.waitForLoadState('domcontentloaded')
    await page.waitForTimeout(1500)
  }
  expect(admin.violations, admin.violations.join('\n')).toEqual([])

  // a tester sees their own address but not the admin's
  const context = await browser.newContext()
  const tpage = await context.newPage()
  const tester = watch(tpage)
  await loginViaUi(tpage, seeded.tenantId, testerEmail, 'TesterPassw0rd1!')
  for (const path of PAGES) {
    await tpage.goto(path)
    await tpage.waitForLoadState('domcontentloaded')
    await tpage.waitForTimeout(1500)
    const text = await tpage.textContent('body')
    expect(text ?? '', `${path} shows the admin's full address`).not.toContain(seeded.adminEmail)
  }
  expect(tester.violations, tester.violations.join('\n')).toEqual([])
  await context.close()
})
