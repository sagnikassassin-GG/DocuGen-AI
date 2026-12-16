import assert from 'node:assert/strict'
import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { chromium } from 'playwright-core'

const executable = [process.env.NEXUS_BROWSER, join(process.env.ProgramFiles || '', 'Google/Chrome/Application/chrome.exe'),
  join(process.env['ProgramFiles(x86)'] || '', 'Microsoft/Edge/Application/msedge.exe')].find(p => p && existsSync(p))
if (!executable) throw Error('Set NEXUS_BROWSER to an installed Chromium browser executable.')
const browser = await chromium.launch({ executablePath: executable, headless: true })
try {
  const page = await browser.newPage()
  const issues = []
  page.on('pageerror', error => issues.push(error.message))
  const origin = 'http://127.0.0.1:' + (process.env.NEXUS_UI_PORT || '5173')
  const [response] = await Promise.all([
    page.waitForResponse(r => r.url() === origin + '/health/ready'),
    page.goto(origin)
  ])
  const observed = await response.json()
  assert.ok(['ready','degraded'].includes(observed.status))
  await page.getByRole('heading', {name:'System overview'}).waitFor()
  const title = observed.status === 'ready' ? 'Workspace ready' : 'Waiting for services'
  await page.getByText(title, {exact:true}).waitFor()
  const [again] = await Promise.all([page.waitForResponse(r => r.url() === origin + '/health/ready'),
    page.getByRole('button', {name:'Refresh status'}).click()])
  assert.equal((await again.json()).status, observed.status)
  await page.setViewportSize({width: 375, height: 800})
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  assert.deepEqual(issues, [])
  console.log(JSON.stringify({browser: browser.version(), readiness: response.status(), ...observed,
    refresh: 'passed', mobile_layout: 'passed', page_errors: issues}, null, 2))
} finally {
  await browser.close()
}
