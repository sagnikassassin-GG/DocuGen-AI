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
  await page.addInitScript(()=>{
    const fetchOriginal=window.fetch.bind(window)
    window.streamCursors=[]
    window.fetch=async (input,options)=>{
      const response=await fetchOriginal(input,options)
      if(!String(input).endsWith('/events'))return response
      const cursor=new Headers(options?.headers).get('Last-Event-ID')
      window.streamCursors.push(Number(cursor))
      if(window.streamCursors.length!==1)return response
      const reader=response.body.getReader()
      const chunk=await reader.read()
      await reader.cancel()
      return new Response(new ReadableStream({start(controller){
        const text=new TextDecoder().decode(chunk.value)
        const end=text.indexOf('\n\n')
        controller.enqueue(new TextEncoder().encode(end>=0?text.slice(0,end+2):text))
        controller.close()
      }}),{headers:response.headers})
    }
  })
  await page.goto('http://localhost:'+(process.env.NEXUS_UI_PORT||'15173')+'/workspace')
  await page.getByRole('button',{name:'Create an account'}).click()
  await page.getByLabel('Email',{exact:true}).fill(randomUUID()+'@example.com')
  await page.getByLabel('Password',{exact:true}).fill(randomUUID())
  await page.getByRole('button',{name:'Create account',exact:true}).click()
  await page.getByRole('button',{name:'Name chat'}).click()
  await page.getByLabel('Conversation title').fill('Alder Reach')
  await page.getByRole('button',{name:'Create conversation'}).click()
  await page.getByRole('heading',{name:'Alder Reach'}).waitFor()
  await page.getByLabel('Upload file').setInputFiles(resolve('benchmark/fixtures/S01/guide.pdf'))
  await page.getByText('Ready',{exact:true}).waitFor({timeout:90000})
  await page.getByText('Research tools',{exact:true}).click()
  await page.getByLabel('Deep research').check()
  await page.getByLabel('Allow live sources').check()
  await page.getByLabel('Public search terms').fill('Alder Reach receiving bulletin')
  await page.getByLabel('Question',{exact:true}).fill('Compare the delivery cutoffs in the guide and bulletin.')
  await page.getByRole('button',{name:'Run research'}).click()
  const cite=page.getByRole('button',{name:'Open cited passage [1]',exact:true})
  await cite.waitFor({timeout:100000})
  assert.match(await page.locator('.answer-message').last().innerText(),/-25 minutes/)
  assert.match(await page.locator('details').textContent(),/run.completed/)
  const cursors=await page.evaluate(()=>window.streamCursors)
  assert.equal(cursors[0],0)
  assert.ok(cursors[1]>0,JSON.stringify(cursors))
  await cite.click()
  await page.getByRole('button',{name:'Open source [2]'}).click()
  const panel=page.getByRole('complementary',{name:'Cited passage'})
  await panel.getByText('Alder Reach receiving bulletin',{exact:true}).waitFor()
  assert.match(await panel.innerText(),/14:35 UTC/)
  console.log('PASS Chrome mixed-source answer and citation, interrupted SSE reconnected after ID '+cursors[1]+'. Chrome '+browser.version())
} finally {await browser.close()}
