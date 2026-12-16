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
  page.setDefaultTimeout(18000)
  const errors=[]
  page.on('pageerror',e=>errors.push(e.message))
  const button=name=>page.getByRole('button',{name,exact:true})
  const width=async(w,name)=>{
    await page.setViewportSize({width:w,height:835})
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true)
    if(process.env.NEXUS_UI_CAPTURE)await page.screenshot({path:join(process.env.NEXUS_UI_CAPTURE,name+'.png')})
  }
  await button('Try a sample file').waitFor()
  await width(1360,'home')
  await width(578,'mid')
  await width(375,'small')
  await button('Try a sample file').click()
  await page.getByText('Ready',{exact:true}).waitFor({timeout:70000})
  await width(375,'selected')
  await button('Ask').click()
  await button('Open cited passage [1]').waitFor({timeout:65000})
  await width(375,'answer')
  assert.match(await page.locator('.answer-message').last().innerText(),/lighthouse/i)
  await button('Open cited passage [1]').click()
  const cited=page.getByRole('complementary',{name:'Cited passage'})
  await cited.waitFor()
  await page.waitForFunction(()=>document.activeElement?.getAttribute('aria-label')==='Cited passage')
  await page.keyboard.press('Escape')
  await cited.waitFor({state:'hidden'})
  assert.ok(await button('Open cited passage [1]').evaluate(el=>el===document.activeElement))
  await button('Open menu').click()
  await page.getByRole('link',{name:'My files'}).click()
  await page.getByRole('heading',{name:'My files'}).waitFor()
  await width(375,'files')
  await button('Ask').click()
  await page.getByLabel('Question',{exact:true}).waitFor()
  await width(1280,'selected-wide')
  await page.getByLabel('Upload file').setInputFiles(resolve('benchmark/fixtures/S01/guide.pdf'))
  await page.locator('option:checked').filter({hasText:'guide.pdf'}).waitFor({state:'attached'})
  await page.getByText('Ready',{exact:true}).waitFor({timeout:60000})
  await page.getByLabel('Question',{exact:true}).fill('Which receiving code does the Alder Reach guide list?')
  await page.getByLabel('Question',{exact:true}).press('Enter')
  await button('Open cited passage [1]').waitFor({timeout:60000})
  assert.match(await page.locator('.answer-message').last().innerText(),/AL-170/i)
  assert.deepEqual(errors,[])
  console.log('PASS mobile navigation, keyboard, sample file, auto-select latest PDF, answers and citations.')
} finally {await browser.close()}
