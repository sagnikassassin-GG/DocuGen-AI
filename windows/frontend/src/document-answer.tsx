import {Icon} from './design'
import {FileState} from './upload'
import type {ReactNode} from 'react'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { watchRun, type Call, type Activity } from './run-stream'

type Doc={id:string;filename:string;state:string}
type Message={id:string;role:string;content:string;run_id?:string;citations?:{id:string;claim_id?:string;evidence_id:string}[]}
type Source={kind:string;title:string;locator:Record<string,unknown>;passage:string;url?:string;freshness?:string;retrieved_at:string}
function locationText(s:Source) {
  if(s.kind==='memory')return 'Approved memory · Version '+s.locator.version
  if(s.kind==='csv') return 'Rows '+(s.locator.rows as number[]).join(', ')+' · '+s.locator.column
  if('table' in s.locator)return 'Table '+s.locator.table+', row '+s.locator.row
  for(const k of ['page','paragraph','line','row'])if(k in s.locator)return k[0].toUpperCase()+k.slice(1)+' '+s.locator[k]
  return [s.freshness,s.retrieved_at].filter(Boolean).join(' · ')
}

type Props={
  id?:string; docs:Doc[]; chosen?:Doc; choose:(id:string)=>void; messages:Message[]; call:Call; research:boolean
  reload:(id:string,signal:AbortSignal)=>Promise<void>; create:(title:string,signal:AbortSignal)=>Promise<string>
  rememberSource:(id:string,source:string)=>void; picker:ReactNode; sample:()=>void; question:string; setQuestion:(text:string)=>void; onBusy:(value:boolean)=>void; locked:boolean
}
export default function DocumentAnswer({id,docs,chosen,choose,messages,call,reload,create,research,rememberSource,picker,sample,question,setQuestion,onBusy,locked}:Props) {
  const [error,setError]=useState('')
  const [waiting,setWaiting]=useState('')
  const end=useRef<HTMLDivElement>(null)
  const first=useRef(true)
  useEffect(()=>{
    if(messages.length && (!first.current||messages.length>2))end.current?.scrollIntoView({block:'nearest'})
    first.current=false
  },[messages.length])
  const [busy,setBusy]=useState(false),[runId,setRunId]=useState(''),[source,setSource]=useState<Source|null>(null)
  const [recall,setRecall]=useState(false)
  const [advanced,setAdvanced]=useState(research),[deep,setDeep]=useState(research),[web,setWeb]=useState(false)
  const [publicQuery,setPublicQuery]=useState(''),[weather,setWeather]=useState(false)
  const [lat,setLat]=useState(''),[lon,setLon]=useState(''),[csv,setCsv]=useState(false)
  const [op,setOp]=useState('sum'),[column,setColumn]=useState(''),[rows,setRows]=useState('')
  const [activity,setActivity]=useState<Activity[]>([])
  const opener=useRef<HTMLElement|null>(null),drawer=useRef<HTMLElement|null>(null)
  useEffect(()=>{if(source)drawer.current?.focus()},[source])
  function closeSource(){setSource(null);opener.current?.focus()}
  const active=useRef<AbortController|null>(null)
  const latest=useRef({call,reload});latest.current={call,reload}
  const selection=chosen?.state==='ready'?chosen.id:''
  const eligibleCsv=selection&&chosen?.filename.toLowerCase().endsWith('.csv')
  useEffect(()=>{onBusy(busy)},[busy])
  useEffect(()=>{setCsv(false);setRows('');setColumn('')},[selection])
  const useWeb=advanced&&web, useCsv=advanced&&csv&&eligibleCsv
  async function monitor(rid:string,abort:AbortController,threadId:string) {
    setRunId(rid)
    const result=await watchRun(rid,(...args)=>latest.current.call(...args),abort.signal,
      a=>setActivity(items=>[...items,a]))
    if(result.status==='failed') throw Error('DocuGen AI couldn’t finish this question. Open Activity for details or try again.')
    if(result.status==='cancelled') setError('Run cancelled.')
    await latest.current.reload(threadId,abort.signal)
  }
  useEffect(()=>{
    const abort=new AbortController();active.current=abort
    const last=messages.at(-1)
    if(id&&last?.role==='user'&&last.run_id){
      setBusy(true)
      monitor(last.run_id,abort,id).catch(e=>{if(!abort.signal.aborted)setError(e.message)})
        .finally(()=>{if(!abort.signal.aborted)setBusy(false)})
    }
    return ()=>{abort.abort();active.current?.abort()}
  },[])
  const hasInput=Boolean(selection||recall||(useWeb&&(weather||publicQuery.trim())))
  const waitingForFile=Boolean(chosen&&!selection)
  const disabled=busy||locked||!question.trim()||!hasInput||waitingForFile
  async function ask(e:FormEvent) {
    e.preventDefault();if(disabled)return
    setWaiting(question);setError('');setSource(null);setBusy(true);setActivity([]);setRunId('')
    const abort=new AbortController();active.current=abort
    try {
      const threadId=id||await create(question,abort.signal)
      const request={text:question,document_ids:selection?[selection]:[],mode:advanced&&deep?'research':'chat',
        recall_memory:recall,allow_web:useWeb,public_query:useWeb&&publicQuery.trim()?publicQuery.trim():undefined,
        weather:useWeb&&weather?{latitude:Number(lat),longitude:Number(lon)}:undefined,
        csv:useCsv?{document_id:selection,operation:op,column:column.trim(),rows:rows.trim()?rows.split(',').map(x=>Number(x.trim())):[]}:undefined}
      const r=await call('/conversations/'+threadId+'/runs',{method:'POST',headers:{'Content-Type':'application/json','Idempotency-Key':crypto.randomUUID()},
        body:JSON.stringify(request)},abort.signal)
      rememberSource(threadId,selection)
      await monitor((await r.json()).run_id,abort,threadId);if(!abort.signal.aborted)setQuestion('')
    } catch(e){if(!abort.signal.aborted)setError((e as Error).message)}
    finally{if(!abort.signal.aborted)setBusy(false)}
  }
  async function preview(eid:string){
    opener.current=document.activeElement instanceof HTMLElement?document.activeElement:null
    setError('');setSource(null)
    try{setSource(await(await call('/evidence/'+eid)).json())}catch(e){setError((e as Error).message)}
  }
  function paragraphs(message:Message){
    const refs=message.citations||[]
    const count=new Set(refs.map(c=>c.evidence_id)).size
    return message.content.split('\n\n').map((paragraph,index)=>{
      const claim=index===count?'comparison':'C'+(index+1)
      const links=refs.filter(c=>(c.claim_id||'C'+c.id)===claim)
      return <div key={index}><p>{paragraph}</p>{links.map(c=><button key={c.evidence_id} onClick={()=>preview(c.evidence_id)}>
        {claim==='comparison'?'Comparison source':c.id==='1'?'Open cited passage':'Open source'} [{c.id}]</button>)}</div>
    })
  }
  return <div className="conversation"><div aria-live="polite">{messages.map(m=><article className={`answer-message ${m.role}`} key={m.id}><small>{m.role==='assistant'?'DocuGen AI':'You'}</small>
    {paragraphs(m)}</article>)}
    {busy&&<div className="pending">{waiting&&<p>{waiting}</p>}<span className="spinner"/> Looking for an answer…</div>}
    <div ref={end}/></div>
    {source&&<aside ref={drawer} tabIndex={-1} onKeyDown={e=>{if(e.key==='Escape')closeSource()}} className="source" aria-label="Cited passage"><strong>{source.title}</strong><small>{locationText(source)}</small>
    <blockquote>{source.passage}</blockquote>{source.url&&<small>{source.url}</small>}
    <button className="subtle" onClick={closeSource}>Close passage</button></aside>}
    <form onSubmit={ask} className="composer">
      <div className={docs.length?"source-row":"source-row first"}>
        <div className="select-file">
          <span className="fileicon"><Icon name="file" size={21}/></span>
          {!docs.length?<div className="first-file"><strong>Choose a file</strong><small>PDF, DOCX, TXT or CSV</small></div>:<label>Source document
            <select aria-label="Source document" value={chosen?.id||'none'} disabled={busy||locked} onChange={e=>choose(e.target.value)}>
              <option value="none">{docs.length?'No private document':'Upload a file to start'}</option>
              {docs.map(d=><option key={d.id} value={d.id}>{d.filename}{d.state==='ready'?'':' · '+d.state}</option>)}
            </select>
          </label>}
          {chosen&&<FileState state={chosen.state}/>}
        </div>{picker}
      </div>
      <span className="sr" role="status">{chosen?.state==='ready'?chosen.filename+' is ready.':''}</span>
      {waitingForFile&&<p role="status">{chosen?.state==='pending'?'Preparing your file. You can type your question now.':chosen?.state==='ocr_needed'?'This scan needs a copy with selectable text.':'This file couldn’t be read.'} {chosen?.state!=='pending'&&<a href="#knowledge-base">Manage files</a>}</p>}
      <div className="writing">
        <label className="sr" htmlFor="question">Question</label>
        <textarea id="question" disabled={busy} rows={3} required maxLength={1500} value={question}
          placeholder={research?'What would you like to investigate?':recall&&!selection?'Ask about a saved memory…':'Ask a question about your file…'}
          onChange={e=>setQuestion(e.target.value)}
          onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();if(!disabled)e.currentTarget.form?.requestSubmit()}}}/>
        <div className="toolbar">
          <label className="tool"><input type="checkbox" disabled={busy} checked={advanced} onChange={e=>setAdvanced(e.target.checked)}/><Icon name="Deep research" size={16}/>Research tools</label>
          <label className="tool"><input type="checkbox" disabled={busy} checked={recall} onChange={e=>setRecall(e.target.checked)}/><Icon name="Memory" size={16}/>Use memory</label>
          {busy&&runId?<button className="stop" type="button" onClick={()=>call('/runs/'+runId+'/cancel',{method:'POST'}).catch(e=>setError(e.message))}>Stop</button>:
          <button className="primary send" disabled={disabled}>{busy?'Working…':advanced?'Run research':'Ask'}<Icon name="send" size={17}/></button>}
        </div>
      </div>
      {recall&&<p className="tip">Only approved memories can be used. Enable recall in <a href="#memory">Memory</a> first.</p>}
      {advanced&&<fieldset disabled={busy}><legend>Research tools</legend>
        <p>Choose what DocuGen AI can use for this question.</p>
        <label className="toggle"><input type="checkbox" checked={deep} onChange={e=>setDeep(e.target.checked)}/>
        Deep research · up to 12 tool calls in 3 minutes</label>
        <label className="toggle"><input type="checkbox" checked={web} onChange={e=>setWeb(e.target.checked)}/>Allow live sources for this run</label>
        {web&&<><small>Search terms go to Tavily if configured. Weather coordinates go to Open-Meteo.</small>
<label>Public search terms sent to Tavily<input maxLength={250} value={publicQuery} onChange={e=>setPublicQuery(e.target.value)}/></label>
      <label className="toggle"><input type="checkbox" checked={weather} onChange={e=>setWeather(e.target.checked)}/>Get Open-Meteo temperature</label>
      {weather&&<><label>Latitude<input type="number" required min="-90" max="90" step="any" value={lat} onChange={e=>setLat(e.target.value)}/></label>
      <label>Longitude<input type="number" required min="-180" max="180" step="any" value={lon} onChange={e=>setLon(e.target.value)}/></label></>}</>}
      {eligibleCsv&&<label className="toggle"><input type="checkbox" checked={csv} onChange={e=>setCsv(e.target.checked)}/>Calculate from this CSV</label>}
      {useCsv&&<><label>Calculation<select value={op} onChange={e=>setOp(e.target.value)}>
      {['sum','min','max','difference'].map(x=><option key={x}>{x}</option>)}</select></label>
      <label>Column name<input required value={column} onChange={e=>setColumn(e.target.value)}/></label>
      <label>{op==='difference'?'Two row numbers, first minus second':'Data rows (leave blank for all)'}<input required={op==='difference'}
        value={rows} onChange={e=>setRows(e.target.value)} placeholder="1, 2"/></label></>}</fieldset>}
        </form>
    {error&&<p role="alert">{error}</p>}
    {!locked&&!busy&&!messages.length&&<div className="hints">
      {!chosen&&!recall&&!advanced?<><small>Files can be up to 20 MB.</small>
        <button className="plain example" onClick={sample}><Icon name="spark" size={16}/>Try a sample file</button></>:
        <small>{!hasInput&&!waitingForFile?'Choose a file, turn on memory or add a live source.':eligibleCsv&&!advanced?'For totals or comparisons, turn on Research tools.':'Ask for a specific detail, such as a name, date or code.'}</small>}
    </div>}
    {activity.length>0&&<details open={busy}><summary>Run activity</summary><ol>{activity.map((a,i)=><li key={i}>
      {a.type}{a.tool?' · '+a.tool:''}{a.outcome?' · '+a.outcome:''}{a.code?' · '+a.code:''}{a.duration_ms!=null?' · '+a.duration_ms+' ms':''}</li>)}</ol></details>}
    </div>
}
