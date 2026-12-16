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
  await page.getByLabel('Upload file').setInputFiles(resolve('benchmark/fixtures/S01/guide.pdf'))
  await page.getByText('Ready',{exact:true}).waitFor({timeout:90000})
  await page.getByLabel('Question',{exact:true}).fill('Which receiving code does the Alder Reach guide list?')
  await page.getByRole('button',{name:'Ask',exact:true}).click()
  const cite=page.getByRole('button',{name:'Open cited passage [1]',exact:true})
  await cite.waitFor({timeout:100000})
  assert.match(await page.locator('.answer-message').last().innerText(),/AL-170/)
  await cite.click()
  const panel=page.getByRole('complementary',{name:'Cited passage'})
  await panel.waitFor()
  assert.match(await panel.innerText(),/guide.pdf/)
  assert.match(await panel.innerText(),/Page 1/)
  assert.match(await panel.innerText(),/Receiving code: AL-170/)
  console.log('PASS browser upload → index → ask → AL-170 → guide.pdf, page 1. Chrome '+browser.version())
} finally {await browser.close()}
