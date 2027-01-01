import { createHmac } from 'node:crypto'
import { execFileSync } from 'node:child_process'
import { existsSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

import { request as pwRequest } from '@playwright/test'
import type { APIRequestContext, Locator, Page } from '@playwright/test'

import { API_BASE_URL, DB_NAME, assertIsolatedTarget } from './target'

// Checked here as well as in playwright.config.ts, so another config cannot skip it.
assertIsolatedTarget()

export { API_BASE_URL }

// Platform-admin provisioning is deliberately out-of-band (not exposed over
// HTTP, see backend/scripts/seed_platform_admin.py). scripts/run_e2e.py seeds one
// with the KNOWN test TOTP secret below, in its throwaway database only (ADR-074:
// Platform Admin sign-in is password + authenticator code; --totp-secret is refused
// in production).
export const PLATFORM_ADMIN_EMAIL = process.env.E2E_PLATFORM_ADMIN_EMAIL ?? 'owner@qtesthub.local'
export const PLATFORM_ADMIN_PASSWORD = process.env.E2E_PLATFORM_ADMIN_PASSWORD ?? 'Sup3rSecret1Pass'
export const PLATFORM_ADMIN_TOTP_SECRET =
  process.env.E2E_PLATFORM_ADMIN_TOTP_SECRET ?? 'JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP'

const PLATFORM_COOKIE = 'qth_platform_session'
const PERIOD = 30

// --- RFC 6238 TOTP (SHA-1, 6 digits, 30 s) ---------------------------------

function base32Decode(input: string): Buffer {
  const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'
  let bits = ''
  for (const ch of input.replace(/[\s=]/g, '').toUpperCase()) {
    const idx = alphabet.indexOf(ch)
    if (idx < 0) throw new Error('Invalid base32 TOTP secret')
    bits += idx.toString(2).padStart(5, '0')
  }
  const bytes: number[] = []
  for (let i = 0; i + 8 <= bits.length; i += 8) bytes.push(parseInt(bits.slice(i, i + 8), 2))
  return Buffer.from(bytes)
}

export function totpStep(atMs: number = Date.now()): number {
  return Math.floor(atMs / 1000 / PERIOD)
}

export function totpCodeForStep(secret: string, step: number): string {
  const counter = Buffer.alloc(8)
  counter.writeBigUInt64BE(BigInt(step))
  const digest = createHmac('sha1', base32Decode(secret)).update(counter).digest()
  const offset = digest[digest.length - 1] & 0x0f
  const binary = digest.readUInt32BE(offset) & 0x7fffffff
  return String(binary % 1_000_000).padStart(6, '0')
}

// The server rejects a time step that was already used (replay protection),
// so every sign-in with the shared dev admin must use a strictly newer step
// than the last one any spec used. The last used step is shared between
// Playwright worker processes through a small file in the OS temp dir.
const STATE_FILE = join(tmpdir(), `qth-e2e-platform-state-${DB_NAME}.json`)

interface SharedState {
  lastStep?: number
  token?: string
}

function readState(): SharedState {
  try {
    return existsSync(STATE_FILE)
      ? (JSON.parse(readFileSync(STATE_FILE, 'utf8')) as SharedState)
      : {}
  } catch {
    return {}
  }
}

function writeState(patch: SharedState): void {
  try {
    writeFileSync(STATE_FILE, JSON.stringify({ ...readState(), ...patch }))
  } catch {
    // best effort -- a missing cache only costs an extra sign-in
  }
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

/** A TOTP code for the shared dev admin that the server will accept now:
 * the newest step inside the +-1 tolerance window that is strictly newer than
 * any step already used. Waits for the next 30 s boundary when none is left. */
export async function freshPlatformTotpCode(
  secret: string = PLATFORM_ADMIN_TOTP_SECRET,
): Promise<string> {
  for (;;) {
    const state = readState()
    const now = totpStep()
    const lastStep = state.lastStep ?? 0
    const candidate = Math.max(now, lastStep + 1)
    if (candidate <= now + 1) {
      writeState({ lastStep: candidate })
      return totpCodeForStep(secret, candidate)
    }
    const msToNextStep = (now + 1) * PERIOD * 1000 - Date.now() + 250
    await sleep(Math.max(250, msToNextStep))
  }
}

// ADR-083: a platform session is bound to the User-Agent it signed in with, and
// Playwright's `request` fixture, `page.request` and a fresh APIRequestContext
// each send a different default one. Every fixture call therefore uses this one
// explicit agent, and specs build their cookie header with `platformAuthHeaders`.
export const FIXTURE_USER_AGENT = 'qth-e2e-platform-fixture'

export function platformAuthHeaders(token: string): Record<string, string> {
  return { Cookie: `${PLATFORM_COOKIE}=${token}`, 'User-Agent': FIXTURE_USER_AGENT }
}

function cookieHeader(token: string): Record<string, string> {
  return platformAuthHeaders(token)
}

/** ADR-083: sensitive platform actions (create/deactivate an admin, issue codes,
 * reset MFA) need a TOTP verified within the last few minutes. A cached shared
 * session can be older than that, so top it up through the REAL step-up
 * endpoint (using a code newer than any step already used). */
async function ensureStepUp(api: APIRequestContext, token: string): Promise<void> {
  const me = await api.get(`${API_BASE_URL}/platform/auth/me`, { headers: cookieHeader(token) })
  const until: string | null | undefined = (await me.json()).data?.step_up_expires_at
  if (until && new Date(until).getTime() - Date.now() > 60_000) return
  const res = await api.post(`${API_BASE_URL}/platform/auth/step-up`, {
    data: { code: await freshPlatformTotpCode() },
    headers: cookieHeader(token),
  })
  if (!res.ok()) throw new Error(`Platform step-up failed (${res.status()}): ${await res.text()}`)
}

function tokenFrom(setCookie: string | undefined): string | null {
  if (!setCookie) return null
  const match = setCookie.match(new RegExp(`${PLATFORM_COOKIE}=([^;,\\s]+)`))
  return match ? match[1] : null
}

/** Signs in as the shared dev platform admin through the REAL password +
 * TOTP flow and returns the fully authenticated session token. Reuses a
 * cached live session when there is one (the server enforces a 30 min idle
 * timeout, so a cached token is re-validated before use). */
export async function getPlatformSessionToken(forceFresh = false): Promise<string> {
  const api = await pwRequest.newContext({ userAgent: FIXTURE_USER_AGENT })
  try {
    const cached = forceFresh ? undefined : readState().token
    if (cached) {
      const me = await api.get(`${API_BASE_URL}/platform/auth/me`, {
        headers: cookieHeader(cached),
      })
      if (me.ok() && (await me.json()).data?.stage === 'mfa_verified') {
        await ensureStepUp(api, cached)
        return cached
      }
    }

    const login = await api.post(`${API_BASE_URL}/platform/auth/login`, {
      data: { email: PLATFORM_ADMIN_EMAIL, password: PLATFORM_ADMIN_PASSWORD },
    })
    const pre = tokenFrom(login.headers()['set-cookie'])
    if (!login.ok() || !pre) {
      throw new Error(
        `Platform admin sign-in failed (${login.status()}): ${await login.text()}. ` +
          'Has the platform admin been seeded? See the comment at the top of e2e/fixtures.ts.',
      )
    }
    const verify = await api.post(`${API_BASE_URL}/platform/auth/mfa/verify`, {
      data: { code: await freshPlatformTotpCode() },
      headers: cookieHeader(pre),
    })
    const full = tokenFrom(verify.headers()['set-cookie'])
    if (!verify.ok() || !full) {
      throw new Error(
        `Platform admin MFA failed (${verify.status()}): ${await verify.text()}. ` +
          'Was the admin seeded with --totp-secret matching E2E_PLATFORM_ADMIN_TOTP_SECRET?',
      )
    }
    writeState({ token: full })
    return full
  } finally {
    await api.dispose()
  }
}

export interface ThrowawayPlatformAdmin {
  id: string
  email: string
  password: string
  /** The one-time enrolment code from the creation response (ADR-080). */
  enrolmentCode: string
}

/** Creates an UN-enrolled platform admin through the API (as the shared dev
 * admin). Its first sign-in needs `enrolmentCode`. Pair with
 * `deactivateThrowawayPlatformAdmin` so throwaways do not stay active. */
export async function createThrowawayPlatformAdmin(
  request: APIRequestContext,
  prefix = 'mfa-e2e',
  password = 'PlatformMfaPass123!',
): Promise<ThrowawayPlatformAdmin> {
  const token = await getPlatformSessionToken()
  const email = `${prefix}-${Date.now()}-${Math.floor(Math.random() * 1e6)}@example.com`
  const created = await request.post(`${API_BASE_URL}/platform/admins`, {
    headers: cookieHeader(token),
    data: { email, password },
  })
  if (!created.ok()) throw new Error(`Could not create platform admin: ${await created.text()}`)
  const data = (await created.json()).data
  return { id: data.id, email, password, enrolmentCode: data.enrolment_code }
}

export interface EnrolledThrowawayPlatformAdmin extends ThrowawayPlatformAdmin {
  secret: string
  recoveryCodes: string[]
  /** An authenticator code this admin's server-side replay guard will accept
   * (newest step in the +-1 window that is newer than any step used so far;
   * waits for the next 30 s boundary when none is left). */
  nextCode: () => Promise<string>
}

/** Like `createThrowawayPlatformAdmin`, but also completes MFA enrolment through
 * the API (ADR-080 code, then the first TOTP code), so a spec can start from an
 * enrolled admin without clicking through setup. Never touches the shared dev
 * admin's password or authenticator (ADR-081 specs change passwords). */
export async function createEnrolledThrowawayPlatformAdmin(
  request: APIRequestContext,
  prefix = 'pw-e2e',
  password = 'PlatformMfaPass123!',
): Promise<EnrolledThrowawayPlatformAdmin> {
  const admin = await createThrowawayPlatformAdmin(request, prefix, password)
  const api = await pwRequest.newContext({ userAgent: FIXTURE_USER_AGENT })
  try {
    const login = await api.post(`${API_BASE_URL}/platform/auth/login`, {
      data: { email: admin.email, password },
    })
    const pre = tokenFrom(login.headers()['set-cookie'])
    if (!login.ok() || !pre) throw new Error(`Throwaway sign-in failed: ${await login.text()}`)
    const start = await api.post(`${API_BASE_URL}/platform/auth/mfa/enroll/start`, {
      data: { enrolment_code: admin.enrolmentCode },
      headers: cookieHeader(pre),
    })
    if (!start.ok()) throw new Error(`Throwaway enrolment start failed: ${await start.text()}`)
    const secret: string = (await start.json()).data.secret
    let lastStep = totpStep()
    const finish = await api.post(`${API_BASE_URL}/platform/auth/mfa/enroll/verify`, {
      data: {
        code: totpCodeForStep(secret, lastStep),
        enrolment_code: admin.enrolmentCode,
      },
      headers: cookieHeader(pre),
    })
    if (!finish.ok()) throw new Error(`Throwaway enrolment failed: ${await finish.text()}`)
    const recoveryCodes: string[] = (await finish.json()).data.recovery_codes
    const nextCode = async (): Promise<string> => {
      for (;;) {
        const now = totpStep()
        const candidate = Math.max(now, lastStep + 1)
        if (candidate <= now + 1) {
          lastStep = candidate
          return totpCodeForStep(secret, candidate)
        }
        await sleep((now + 1) * PERIOD * 1000 - Date.now() + 250)
      }
    }
    return { ...admin, secret, recoveryCodes, nextCode }
  } finally {
    await api.dispose()
  }
}

export async function deactivateThrowawayPlatformAdmin(
  request: APIRequestContext,
  id: string,
): Promise<void> {
  const token = await getPlatformSessionToken()
  await request.patch(`${API_BASE_URL}/platform/admins/${id}`, {
    headers: cookieHeader(token),
    data: { is_active: false },
  })
}

export interface SeededTenant {
  tenantId: string
  adminEmail: string
  adminPassword: string
}

let counter = 0

/** Bootstraps a fresh, uniquely-named tenant + its first Admin user via the
 * platform API, so every spec file runs against isolated data instead of
 * sharing state (and colliding on unique constraints like project names
 * or emails) with every other spec. */
export async function bootstrapTenant(
  request: APIRequestContext,
  namePrefix: string,
  /** The single sidebar is the default (ADR-241). Specs about the project tab strip ask for 'areas'. */
  opts: { layout?: 'areas' | 'lifecycle' } = {},
): Promise<SeededTenant> {
  counter += 1
  const unique = `${Date.now()}-${counter}`
  const adminEmail = `admin-${namePrefix.toLowerCase()}-${unique}@example.com`
  const adminPassword = 'AdminPassw0rd1!'
  const data = {
    tenant_name: `${namePrefix} ${unique}`,
    admin_name: 'Admin E2E',
    admin_email: adminEmail,
    admin_password: adminPassword,
  }

  let response = await request.post(`${API_BASE_URL}/platform/tenants`, {
    headers: cookieHeader(await getPlatformSessionToken()),
    data,
  })
  if (response.status() === 401) {
    // Session expired / revoked mid-run: sign in again once.
    response = await request.post(`${API_BASE_URL}/platform/tenants`, {
      headers: cookieHeader(await getPlatformSessionToken(true)),
      data,
    })
  }
  if (!response.ok()) {
    throw new Error(
      `Tenant bootstrap failed (${response.status()}): ${await response.text()}. ` +
        'Has the platform admin been seeded? See the comment at the top of e2e/fixtures.ts.',
    )
  }
  const body = await response.json()
  const seeded = { tenantId: body.data.tenant.id, adminEmail, adminPassword }
  if (opts.layout) await setSidebarLayout(seeded, opts.layout)
  return seeded
}

/** Chooses the workspace's sidebar layout as its admin, in a session of its own so the caller's cookies stay as they are. */
export async function setSidebarLayout(tenant: SeededTenant, layout: 'areas' | 'lifecycle' | 'single'): Promise<void> {
  const api = await pwRequest.newContext()
  const login = await api.post(`${API_BASE_URL}/auth/login`, {
    data: { tenant_id: tenant.tenantId, email: tenant.adminEmail, password: tenant.adminPassword },
  })
  await api.post(`${API_BASE_URL}/auth/mfa/verify`, { data: { code: (await login.json()).data.debug_code } })
  const saved = await api.put(`${API_BASE_URL}/settings/workspace`, { data: { sidebar_layout: layout } })
  if (!saved.ok()) throw new Error(`Setting the sidebar layout failed (${saved.status()}): ${await saved.text()}`)
  await api.dispose()
}

/** ADR-067: tenant-less login -- email first (resolved server-side via
 * POST /auth/identify; each e2e-seeded email is unique to exactly one
 * tenant, so this always auto-advances straight to the password step,
 * never the multi-tenant org picker), then password, then MFA. `tenantId`
 * is accepted for signature compatibility with existing call sites but is
 * no longer typed anywhere in the UI. */
/** The project form keeps everything but the name under "More details (optional)" (ADR-139).
 * Open it before filling the manager, dates, budget or region. */
export async function openProjectMoreDetails(scope: Page | Locator): Promise<void> {
  await scope.getByText('More details (optional)').click()
}

export async function loginViaUi(
  page: Page,
  _tenantId: string,
  email: string,
  password: string,
): Promise<void> {
  await page.goto('/login')
  await page.waitForSelector('text=Sign in to your organization')
  // 3.9: the email and the password are on one screen.
  await page.fill('#email', email)
  await page.fill('#password', password)
  // Tier 4 / ADR-054: this step also renders a separate "Sign in with SSO"
  // button -- scoped to the submit button specifically so this doesn't hit
  // a strict-mode ambiguity between the two.
  await page.click('button[type="submit"]:has-text("Sign in")')
  await page.waitForSelector('text=Enter your verification code')
  const bodyText = await page.textContent('body')
  const match = bodyText?.match(/Dev mode code:\s*(\d{6})/)
  if (!match) throw new Error('Dev-mode MFA code not found on verification screen')
  await page.fill('#code', match[1])
  await page.click('button:has-text("Verify")')
  await page.waitForSelector('h1:has-text("Dashboard")')
}

// ADR-083 test hooks: there is deliberately NO production switch for these, so
// the specs reach into the throwaway test database to make a session look stale.
function psqlForAdminSessions(email: string, setClause: string): void {
  if (!/^[a-z0-9@._-]+$/i.test(email)) throw new Error(`Unexpected admin email: ${email}`)
  const sql =
    `UPDATE platform_sessions SET ${setClause} ` +
    `WHERE admin_id IN (SELECT id FROM platform_admins WHERE email = '${email}')`
  execFileSync(
    'docker',
    ['compose', 'exec', '-T', 'db', 'psql', '-U', 'qtesthub', '-d', DB_NAME, '-c', sql],
    { cwd: join(process.cwd(), '..'), stdio: 'pipe' },
  )
}

/** Makes the admin's sessions look like their last step-up was 10 minutes ago. */
export function ageSessionStepUp(email: string): void {
  psqlForAdminSessions(email, "step_up_at = now() - interval '10 minutes'")
}

/** Makes the admin's sessions look idle for 25 hours (past the 24 hour idle timeout, ADR-161). */
export function expireSessionIdle(email: string): void {
  psqlForAdminSessions(email, "last_seen_at = now() - interval '25 hours'")
}

/**
 * The hidden native <select> behind a Combobox (Select). `getByLabel` alone also
 * matches the visible trigger button (same accessible name), which selectOption
 * rejects, so narrow it to the select element.
 */
export function nativeSelect(scope: Page | Locator, ...label: Parameters<Page['getByLabel']>): Locator {
  return scope.locator('select').and(scope.getByLabel(...label))
}

/**
 * Body for POST /projects/{id}/test-cases with every field the API requires on create
 * (ADR-116). Creates a module for the project when `module_id` is not given.
 */
export async function seedCaseBody(
  request: APIRequestContext,
  projectId: string,
  extra: Record<string, unknown> = {},
): Promise<Record<string, unknown>> {
  const { module_id: givenModule, ...rest } = extra
  let moduleId = givenModule as string | undefined
  if (!moduleId) {
    const res = await request.post(`${API_BASE_URL}/projects/${projectId}/modules`, {
      data: { name: `Module ${Math.random().toString(36).slice(2, 8)}` },
    })
    moduleId = (await res.json()).data.id as string
  }
  return {
    module_id: moduleId,
    priority: 'High',
    preconditions: 'The user is signed in',
    test_data: 'none',
    expected_result: 'The outcome matches the specification',
    steps: [{ action: 'Do X', expected: 'Y' }],
    ...rest,
  }
}

export interface TestCaseFormInput {
  title: string
  priority?: string
  /** Module to pick; created inline when the project has none yet. */
  module?: string
  preconditions?: string
  testData?: string
  expectedResult?: string
  steps: { action: string; expected: string }[]
}

/**
 * Fills the full Test Case form (ADR-117) that "New Test Case" opens and saves it as a
 * draft, supplying every field the API requires on create. The caller has already
 * clicked "New Test Case". Afterwards it goes back to the project's Test Cases list
 * (via the detail page's back link) so a spec can carry on from the list.
 */
export async function createTestCaseViaForm(page: Page, input: TestCaseFormInput): Promise<void> {
  await page.waitForSelector('#tc-title')
  await page.fill('#tc-title', input.title)
  const moduleName = input.module ?? 'General'
  const firstModule = page.locator('select#tc-module-0')
  if ((await firstModule.count()) > 0) {
    await firstModule.selectOption({ label: moduleName })
  } else {
    await page.fill('#tc-new-module', moduleName)
    await page.getByRole('button', { name: 'Add module' }).click()
    await page.locator('select#tc-module-0').waitFor({ state: 'attached' })
  }
  await page.selectOption('select#tc-priority', input.priority ?? 'High')
  await page.fill('#tc-preconditions', input.preconditions ?? 'The user is signed in')
  await page.fill('#tc-test-data', input.testData ?? 'policy=PX-1001')
  await page.fill('#tc-expected', input.expectedResult ?? 'The outcome matches the specification')
  for (let i = 0; i < input.steps.length; i++) {
    if (i > 0) await page.getByRole('button', { name: 'Add step' }).click()
    await page.locator('[data-field="action"]').nth(i).fill(input.steps[i].action)
    await page.locator('[data-field="expected"]').nth(i).fill(input.steps[i].expected)
  }
  await page.getByRole('button', { name: 'Save as Draft' }).click()
  await page.getByRole('heading', { name: input.title, level: 1 }).waitFor({ timeout: 15000 })
  await page.click('a:has(svg.lucide-arrow-left):has-text("Test Cases")')
}

/**
 * Body for POST /defects with every field the API requires on create (ADR-118): title,
 * description, at least one step to reproduce, expected and actual result, environment,
 * severity and priority. `projectId` may be left out when the body also carries an
 * `execution_step_id` / `test_run_case_id` (the server then derives the project).
 */
export function seedDefectBody(
  projectId: string | undefined,
  extra: Record<string, unknown> = {},
): Record<string, unknown> {
  return {
    ...(projectId ? { project_id: projectId } : {}),
    title: 'Seeded defect',
    description: 'Seeded for the test',
    repro_steps: [{ action: 'Open the page' }],
    expected_result: 'The page loads',
    actual_result: 'The page shows an error',
    environment: 'QA',
    severity: 'High',
    priority: 'High',
    ...extra,
  }
}

/**
 * Moves the defect open on the detail page to `status` through the "Change status" menu and, when the
 * move needs a resolution or a verification, its dialog (ADR-119, 3.5). `resolution` is picked when the dialog asks for one; `verify` ticks the
 * verification confirmation closing needs.
 */
export async function changeDefectStatus(
  page: Page,
  status: string,
  options: { resolution?: string; verify?: boolean; comment?: string } = {},
): Promise<void> {
  await page.getByRole('button', { name: 'Change status' }).click()
  await page.getByRole('menuitem', { name: status, exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Change status' })
  // A move that asks for nothing (3.5) is applied from the menu itself: no dialog, just the toast.
  const applied = page.getByText(new RegExp(` is now ${status}\\b`)).first()
  await Promise.race([dialog.waitFor(), applied.waitFor()])
  if (!(await dialog.isVisible())) {
    await page.waitForLoadState('networkidle')
    return
  }
  if (options.resolution) await nativeSelect(dialog, 'Resolution').selectOption(options.resolution)
  if (options.comment) await dialog.getByLabel('Comment (optional)').fill(options.comment)
  if (options.verify) await dialog.getByRole('checkbox').check()
  await dialog.getByRole('button', { name: 'Change status' }).click()
  await dialog.waitFor({ state: 'hidden' })
  // Let the page refetch the defect: a second change sent before that carries a stale version (409).
  await page.waitForLoadState('networkidle')
}

/**
 * Completes the "Report Defect" dialog the Execution Console opens when a step fails
 * (ADR-119): the dialog is prefilled from the defect draft, so only what the draft cannot know
 * is filled here (severity, a description, and the environment when the case has none).
 * Clicks "Report Defect".
 */
export async function reportDefectFromDialog(
  page: Page,
  input: { severity?: string; description?: string; environment?: string; title?: string } = {},
): Promise<void> {
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('heading', { name: 'Report Defect' }).waitFor({ timeout: 15000 })
  await dialog.locator('#defect-description').waitFor()
  if (input.title) await dialog.locator('#defect-title').fill(input.title)
  await dialog.locator('select#defect-severity').selectOption(input.severity ?? 'High')
  await dialog.locator('#defect-description').fill(input.description ?? 'The step failed during execution')
  const environment = input.environment ?? 'QA'
  const typed = dialog.locator('input#defect-environment')
  if ((await typed.count()) > 0) {
    if (!(await typed.inputValue())) await typed.fill(environment)
  } else if (!(await dialog.locator('select#defect-environment').inputValue())) {
    await dialog.locator('select#defect-environment').selectOption('__other')
    await dialog.locator('#defect-environment-text').fill(environment)
  }
  await dialog.getByRole('button', { name: 'Report Defect' }).click()
}
