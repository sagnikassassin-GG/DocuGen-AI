import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { existsSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { chromium } from 'playwright-core'

const executablePath=[process.env.NEXUS_BROWSER,join(process.env.ProgramFiles||'', 'Google/Chrome/Application/chrome.exe'),
  join(process.env['ProgramFiles(x86)']||'','Microsoft/Edge/Application/msedge.exe')].find(p=>p && existsSync(p))
if (!executablePath) throw Error('Set NEXUS_BROWSER to a Chromium executable')
const browser=await chromium.launch({executablePath,headless:true})
try {
  const page=await browser.newPage()
  await page.goto('http://localhost:'+(process.env.NEXUS_UI_PORT||'15173')+'/workspace')
  await page.getByRole('button',{name:'Create an account'}).click()
  await page.getByLabel('Email',{exact:true}).fill(randomUUID()+'@example.com')
  await page.getByLabel('Password',{exact:true}).fill(randomUUID())
  await page.getByRole('button',{name:'Create account',exact:true}).click()
  await page.getByRole('button',{name:'Name chat'}).click()
  await page.getByLabel('Conversation title').fill('Alder Reach')
  await page.getByRole('button',{name:'Create conversation'}).click()
  await page.getByRole('heading',{name:'Alder Reach'}).waitFor()
  await page.getByRole('link',{name:'Memory',exact:true}).click()
  await page.getByLabel('Memory label').fill('Report format')
  await page.getByLabel('Memory type').selectOption('procedural')
  await page.getByLabel('Memory text').fill('numbered steps')
  await page.getByRole('button',{name:'Approve and save'}).click()
  await page.getByRole('button',{name:'Edit Report format'}).click()
  await page.getByLabel('Memory text').fill('short paragraph')
  await page.getByRole('button',{name:'Approve edit'}).click()
  await page.getByText('short paragraph',{exact:true}).waitFor()
  await page.reload()
  await page.getByText('short paragraph',{exact:true}).waitFor()
  await page.getByRole('button',{name:'Forget Report format'}).click()
  await page.getByText('Memory forgotten.',{exact:false}).waitFor()
  assert.equal(await page.getByRole('button',{name:'Edit Report format'}).count(),0)
  console.log('PASS Chrome explicit approval, edit, reload and forget. Chrome '+browser.version())
} finally {await browser.close()}
