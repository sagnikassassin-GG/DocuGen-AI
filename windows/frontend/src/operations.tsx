import {FileState} from './upload'
import type {ReactNode} from 'react'
import {useEffect,useState,type FormEvent} from 'react'
import ReplayReport from './replay-report'
import type {Call} from './run-stream'

type Doc={id:string;filename:string;bytes:number;state:string}
type Preview={filename:string;locator:Record<string,unknown>;body:string;more:boolean}
export function Knowledge({docs,call,refresh,picker,open}:{picker:ReactNode;open:(id:string)=>void;docs:Doc[];call:Call;refresh:()=>Promise<void>}){
  const [preview,setPreview]=useState<Preview|null>(null),[selected,setSelected]=useState(''),[offset,setOffset]=useState(0)
  const [busy,setBusy]=useState(false),[message,setMessage]=useState('')
  async function act(fn:()=>Promise<void>){setBusy(true);setMessage('');try{await fn()}catch(e){setMessage((e as Error).message)}finally{setBusy(false)}}
  async function read(id:string,n:number){await act(async()=>{setPreview(await(await call('/documents/'+id+'/preview?offset='+n)).json());setSelected(id);setOffset(n);window.scrollTo(0,0)})}
  return <section className="library"><div className="heading"><div><h1>My files</h1><p>Upload a document, then select Ask to start a chat.</p></div>{picker}</div>
    <small>PDF, Word (.docx), TXT or CSV · Up to 20 MB</small>
    {!docs.length&&<div className="empty">Your uploaded files will appear here.</div>}
        {preview&&<aside className="source" aria-label="Document preview"><h3>{preview.filename}</h3>
      <small>{Object.entries(preview.locator).map(([k,v])=>k+' '+v).join(' · ')}</small><blockquote>{preview.body}</blockquote>
      <button disabled={!offset||busy} onClick={()=>read(selected,offset-1)}>Previous passage</button>
      <button disabled={!preview.more||busy} onClick={()=>read(selected,offset+1)}>Next passage</button>
      <button onClick={()=>setPreview(null)}>Close preview</button></aside>}
    <p role="status">{message}</p>
    <ul>{docs.map(d=><li key={d.id}><div><strong>{d.filename}</strong><small>{d.bytes.toLocaleString()} bytes</small>
    <FileState state={d.state}/>{d.state==='failed'&&<p>Couldn’t read this file. Choose More, then Reindex to try again.</p>}{d.state==='ocr_needed'&&<p>This file has no extractable text. Upload a copy with OCR text.</p>}
    <div className="actions">{d.state==='ready'&&<button className="primary" onClick={()=>open(d.id)}>Ask</button>}{d.state==='ready'&&<button aria-label={'Preview '+d.filename} disabled={busy} onClick={()=>read(d.id,0)}>Preview</button>}
    <details className="more"><summary>More</summary>
    {d.state!=='pending'&&<button disabled={busy} onClick={()=>act(async()=>{await call('/documents/'+d.id+'/reindex',{method:'POST'});setPreview(null);await refresh()})}>Reindex</button>}
    <button className="danger" disabled={busy} onClick={()=>{if(confirm('Delete '+d.filename+' and its indexed passages?'))void act(async()=>{
      await call('/documents/'+d.id,{method:'DELETE'});setPreview(null);await refresh();setMessage('Deleted '+d.filename)
    })}}>Delete file</button></details></div></div></li>)}</ul>
  </section>
}

type Run={id:string;title:string;status:string;created_at:string;finished_at?:string;calls:number;call_limit:number}
type Event={seq:number;type:string;created_at:string;details:{tool?:string;outcome?:string;duration_ms?:number;code?:string;evidence_id?:string}}
export function Activity({call}:{call:Call}){
  const [runs,setRuns]=useState<Run[]>([]),[id,setId]=useState(''),[events,setEvents]=useState<Event[]>([])
  const [passage,setPassage]=useState(''),[error,setError]=useState(''),[cycle,setCycle]=useState(0)
  useEffect(()=>{const a=new AbortController()
    async function load(){
      const list=await(await call('/activity',{},a.signal)).json();if(!a.signal.aborted)setRuns(list)
      if(id){const trace=await(await call('/activity/'+id,{},a.signal)).json();if(!a.signal.aborted)setEvents(trace)}
    }
    load().catch(e=>{if(!a.signal.aborted)setError(e.message)})
    const timer=window.setInterval(()=>setCycle(c=>c+1),3500);return()=>{a.abort();clearInterval(timer)}
  },[id,cycle])
  return <section><h1>Activity</h1><p>Select a chat to see what DocuGen AI used to answer it.</p>{!runs.length&&<p>Ask a question to see its tool activity here.</p>}
    <ul>{runs.map(r=><li key={r.id}><button onClick={()=>{setId(r.id);setEvents([]);setPassage('')}}>{r.title} · {r.status}</button>
      <small>{r.calls}/{r.call_limit} calls · {new Date(r.created_at).toLocaleTimeString()}
      {r.finished_at?' · '+((Date.parse(r.finished_at)-Date.parse(r.created_at))/1000).toFixed(1)+' s':''}</small></li>)}</ul>
    {id&&<ol aria-label="Run events">{events.map(e=><li key={e.seq}><span>{e.type} {e.details.tool} {e.details.outcome} {e.details.code}
      {e.details.duration_ms!=null?' · '+e.details.duration_ms+' ms':''}</span>{e.details.evidence_id&&<button onClick={async()=>{
        try{const source=await(await call('/evidence/'+e.details.evidence_id)).json();setPassage(source.title+' · '+source.passage)}catch(e){setPassage('');setError((e as Error).message)}
      }}>Open evidence</button>}</li>)}</ol>}
    {passage&&<blockquote>{passage}</blockquote>}{error&&<p role="alert">{error}</p>}</section>
}

type Case={id:string;outcome:string;files:string[];errors:string[]}
type Report={total:number;passed:number;failed:number;skipped:number;cases:Case[]}
type RecordRow={id:string;split:string;configuration:string;created_at:string;summary:Report}
export function Evaluation({call}:{call:Call}){
  const [view,setView]=useState('files')
  const [rows,setRows]=useState<RecordRow[]>([]),[report,setReport]=useState<Report|null>(null),[split,setSplit]=useState('dev')
  const [busy,setBusy]=useState(false),[error,setError]=useState('')
  async function refresh(){setRows(await(await call('/evaluations')).json())}
  useEffect(()=>{refresh().catch(e=>setError(e.message))},[])
  async function check(e:FormEvent){e.preventDefault();setBusy(true);setError('');try{
    setReport(await(await call('/evaluations',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({split})})).json());await refresh()
  }catch(e){setError((e as Error).message)}finally{setBusy(false)}}
  return <section><h1>Evaluation</h1><p>Check the sample files or explore saved test scores.</p>
    <div className="actions"><button aria-pressed={view==='files'} onClick={()=>setView('files')}>Case files</button>
    <button aria-pressed={view==='replay'} onClick={()=>setView('replay')}>Replay results</button></div>
    {view==='replay'?<ReplayReport call={call}/>:<><form onSubmit={check}><label>Suite<select><option>Bundled 200 cases</option></select></label>
    <label>Split<select value={split} onChange={e=>setSplit(e.target.value)}><option value="dev">Development</option><option value="holdout">Held out</option><option value="all">All cases</option></select></label>
    <label>Configuration<select><option>Fixture integrity</option></select></label><button disabled={busy}>Check case files</button></form>
    {!rows.length&&<p>No evaluation runs yet. Check the case files to create the first report.</p>}
    <ul>{rows.map(row=><li key={row.id}><button onClick={async()=>{try{setReport(await(await call('/evaluations/'+row.id)).json())}catch(e){setError((e as Error).message)}}}>{row.configuration} · {row.split} · {new Date(row.created_at).toLocaleString()}</button></li>)}</ul>
    {report&&<><p role="status">{report.total} cases · {report.passed} passed · {report.failed} failed · {report.skipped} skipped</p>
      <small>This check compares fixture files with the manifest. Open Replay results for model scores.</small>
      {report.cases.map(c=><details key={c.id}><summary>{c.id} · {c.outcome}</summary><p>{c.files.join(', ')||'No source files for this case.'}</p>{c.errors.length>0&&<p>{c.errors.join(', ')}</p>}</details>)}</>}
    {error&&<p role="alert">{error}</p>}</>}</section>
}
