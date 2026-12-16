import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { chromium } from 'playwright-core'

const executablePath = [process.env.NEXUS_BROWSER, join(process.env.ProgramFiles || '', 'Google/Chrome/Application/chrome.exe'),
  join(process.env['ProgramFiles(x86)'] || '', 'Microsoft/Edge/Application/msedge.exe')].find(path => path && existsSync(path))
if (!executablePath) throw Error('Set NEXUS_BROWSER to a Chromium executable.')
const browser = await chromium.launch({executablePath,headless:true})
const origin = 'http://localhost:' + (process.env.NEXUS_UI_PORT || '15173')
async function register(context) {
  const page = await context.newPage()
  const email = randomUUID() + '@example.com'
  await page.goto(origin + '/workspace')
  await page.getByRole('button',{name:'Create an account'}).click()
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(randomUUID())
  await page.getByRole('button',{name:'Create account', exact:true}).click()
  await page.getByText(email,{exact:true}).waitFor()
  return {page,email}
}
try {
  const a = await register(await browser.newContext())
  const title = 'Private thread ' + randomUUID()
  await a.page.getByRole('button',{name:'Name chat'}).click()
  await a.page.getByLabel('Conversation title').fill(title)
  await a.page.getByRole('button',{name:'Create conversation'}).click()
  await a.page.getByRole('heading',{name:title}).waitFor()
  await a.page.getByLabel('Upload file').setInputFiles({name:'private-guide.txt',mimeType:'text/plain',buffer:Buffer.from('Private fixture')})
  await a.page.getByLabel('Source document').locator('option:checked').filter({hasText:'private-guide.txt'}).waitFor({state:'attached'})
  await a.page.reload()
  await a.page.getByText(a.email,{exact:true}).waitFor()
  await a.page.getByRole('button',{name:title}).waitFor()
  const b = await register(await browser.newContext())
  await b.page.getByRole('button',{name:'Try a sample file'}).waitFor()
  assert.equal(await b.page.getByText(title,{exact:true}).count(),0)
  assert.equal(await b.page.getByText('private-guide.txt',{exact:true}).count(),0)
  await a.page.getByRole('button',{name:'Sign out'}).click()
  await a.page.getByRole('heading',{name:'Sign in'}).waitFor()
  await a.page.reload()
  await a.page.getByRole('heading',{name:'Sign in'}).waitFor()
  console.log('PASS registration, private conversation, private upload, session reload, second account isolation and sign-out. Chrome ' + browser.version())
} finally {
  await browser.close()
}
