import { mkdirSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

import { expect, test } from '@playwright/test'

import { loginViaUi } from './fixtures'
import { seedRoleTenant } from './roleTenant'

// Phase H of the flat redesign (ADR-201): one screenshot per theme, width and key screen, plus a
// "no horizontal scroll" check at every width. Pictures go to the OS temp folder, never the repo.
// Throwaway tenant only (seedRoleTenant -> bootstrapTenant).
const OUT = process.env.SHOT_DIR ?? join(tmpdir(), 'qtesthub-shots')
const THEMES = ['light', 'dark', 'cobalt', 'sage', 'indigo'] as const
const WIDTHS = [
  { w: 375, h: 812 },
  { w: 768, h: 1024 },
  { w: 1024, h: 768 },
  { w: 1440, h: 900 },
]

test('screenshots of the main screens in every theme at 375, 768, 1024 and 1440', async ({ browser, request }) => {
  test.setTimeout(2_400_000)
  mkdirSync(OUT, { recursive: true })
  const t = await seedRoleTenant(request, 'Shots', { withData: true })
  const p = t.projectId
  const screens: Array<[string, string]> = [
    ['dashboard', '/'],
    ['projects', '/projects'],
    ['test-cases', `/projects/${p}/test-cases`],
    ['test-case', `/projects/${p}/test-cases/${t.caseId}`],
    ['defects', '/defects'],
    ['defect', `/projects/${p}/defects/${t.defectId}`],
    ['test-runs', `/projects/${p}/test-runs`],
    ['reporting', '/reporting'],
    ['repository', '/test-repository'],
    ['admin-users', '/admin/users'],
    ['settings', '/settings'],
  ]
  const overflow: string[] = []

  for (const theme of THEMES) {
    for (const { w, h } of WIDTHS) {
      const ctx = await browser.newContext({ viewport: { width: w, height: h } })
      await ctx.addInitScript((value) => {
        try {
          localStorage.setItem('qtesthub:theme', value)
        } catch {
          /* storage unavailable */
        }
      }, theme)
      const page = await ctx.newPage()
      await loginViaUi(page, t.tenantId, t.adminEmail, t.adminPassword)
      for (const [name, path] of screens) {
        await page.goto(path)
        await page.locator('main').first().waitFor()
        await page.waitForLoadState('networkidle')
        await page.waitForTimeout(700) // charts and lazy chunks
        const extra = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
        if (extra > 0) overflow.push(`${name} @${w} ${theme}: ${extra}px of horizontal scroll`)
        await page.screenshot({ path: join(OUT, `${theme}-${w}-${name}.png`), fullPage: false })
      }
      await ctx.close()
    }
  }
  // eslint-disable-next-line no-console
  console.log(`SCREENSHOTS in ${OUT}; horizontal-scroll findings: ${overflow.length}\n${overflow.join('\n')}`)
  expect(overflow).toEqual([])
})
