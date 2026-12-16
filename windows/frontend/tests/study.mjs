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
  page.setDefaultTimeout(120000)
  const b=name=>page.getByRole('button',{name,exact:true})
  const errors=[]
  page.on('pageerror',e=>errors.push(e.message))
  const file=process.env.NEXUS_SAMPLE_PAPER
  const input=file?resolve(file):{name:'Practice.txt',mimeType:'text/plain',buffer:Buffer.from('Section B\nQ.3. Answer briefly.\n(a) What is the Pole Star?\n(b) Define thermal conductivity.')}
  await page.getByLabel('Upload file').setInputFiles(input)
  await page.getByText('Ready',{exact:true}).waitFor()
  await b('Find & solve questions').click()
  await page.getByText(/Section B · Q3\(b\) · Page 2|Section B · Q3\(b\) · Line 4/).waitFor()
  if(file)await page.getByText('Showing 1–20 of 25 questions').waitFor()
  await page.setViewportSize({width:375,height:820})
  const search=page.getByRole('searchbox')
  await search.fill('3(b)')
  await b('Show questions').click()
  await page.getByText('Define thermal conductivity.',{exact:true}).waitFor()
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true)
  console.log('PASS question list, number filter, location and mobile width.')
  if(process.env.NEXUS_TEST_SOLVER==='1'){
    await b('Explain answer').click()
    await page.locator('.model-answer').waitFor()
    assert.match(await page.locator('.model-answer').innerText(),/heat|thermal energy/i)
    console.log('PASS local explanation.')
    await b('Ask AI').first().click()
    await search.fill('What is the nearest star to Earth?')

    await page.locator('form').getByRole('button',{name:'Ask AI'}).click()
    await page.locator('.model-answer').waitFor()
    assert.match(await page.locator('.model-answer').innerText(),/sun/i)
    console.log('PASS local general knowledge.')
  }
  await b('Find text').click()
  await search.fill('Pole Star')
  await b('Find').click()
  await page.locator('.study-hit').filter({hasText:'Pole Star'}).first().waitFor()
  assert.deepEqual(errors,[])
  console.log('PASS exact topic search.')
}finally{await browser.close()}
