import {useEffect,useRef,useState,type ReactNode} from 'react'
import {Icon} from './design'
import type {Call} from './run-stream'
import './study.css'

const modes={
  find:['Find text','Search the original text for a topic or phrase.','Enter a word or phrase','Find'],
  questions:['Questions','Browse questions or narrow the list by number or topic.','Try 3(b), Pole Star or leave blank','Show questions'],
  summary:['Summarize','Get the main points. Long files use selected excerpts.','','Summarize file'],
  explain:['Explain','Ask for a simpler explanation using passages from this file.','What would you like explained?','Explain'],
  ask:['Ask AI','Ask a general question using the local AI model. No file is shared with this mode.','Ask about any topic…','Ask AI']
} as const
export type Mode=keyof typeof modes
type Doc={id:string;filename:string;state:string}
type Hit={location:string;text:string;context?:string;section?:string;label?:string;item?:number}
type Result={sources:Hit[];total?:number;answer?:string;sampled?:boolean;version?:number}
type Props={chosen?:Doc;docs:Doc[];choose:(id:string)=>void;call:Call;picker:ReactNode;initial:Mode;draft:string}
export default function Study({chosen,docs,choose,call,picker,initial,draft}:Props){
  const [mode,setMode]=useState<Mode>(initial)
  const [query,setQuery]=useState(draft)
  const [result,setResult]=useState<Result|null>(null)
  const [offset,setOffset]=useState(0)
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const [solution,setSolution]=useState<{item:number;text:string}|null>(null)
  const [failedItem,setFailedItem]=useState<number>()
  const [working,setWorking]=useState<number>()
  const pending=useRef<AbortController|null>(null)
  const [label,hint,placeholder,action]=modes[mode]
  const ready=chosen?.state==='ready'
  const needsFile=mode!=='ask'
  const canSubmit=(!needsFile||ready)&&(mode==='summary'||mode==='questions'||Boolean(query.trim()))
  function clear(){
    pending.current?.abort()
    setResult(null);setSolution(null);setBusy(false);setError('');setWorking(undefined);setOffset(0)
  }
  async function run(start=0,item?:number,detail='steps'){
    if(!canSubmit)return
    pending.current?.abort()
    const ctrl=new AbortController()
    pending.current=ctrl
    setBusy(true);setError('');setFailedItem(undefined);setSolution(null);setWorking(item)
    if(item===undefined)setResult(null)
    try{
      const res=await call('/study',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({
        mode:item===undefined?mode:'solve',query:mode==='summary'?'':query,document_id:needsFile?chosen?.id:undefined,
        offset:start,item,detail,version:result?.version
      })},ctrl.signal)
      const data:Result=await res.json()
      if(ctrl.signal.aborted)return
      if(item!==undefined)setSolution({item,text:data.answer||''})
      else {setResult(data);setOffset(start)}
    }catch(e){
      if(!ctrl.signal.aborted){setFailedItem(item);setError((e as Error).message)}
    }finally{if(!ctrl.signal.aborted){setBusy(false);setWorking(undefined)}}
  }
  useEffect(()=>{
    clear()
    if(mode==='questions'&&ready)void run()
    return ()=>pending.current?.abort()
  },[chosen?.id,chosen?.state,mode])
  function switchMode(m:Mode){
    if(m===mode)return
    clear();setMode(m);setQuery('')
  }
  function reply(answer:string,knowledge:boolean){
    return <div className="model-answer" aria-live="polite"><strong><Icon name="spark" size={17}/>{knowledge?'AI general knowledge':'AI reading of your file'}</strong>
      <p>{answer}</p><small>Local Qwen3 · Check important details. AI answers can be wrong.</small></div>
  }
  return <section className="study">
    <h1>Study & explore</h1><p>Find the original text, work through a paper or ask a new question.</p>
    <div className="mode-list" aria-label="Choose an activity">{(Object.keys(modes) as Mode[]).map(m=>
      <button key={m} aria-pressed={m===mode} onClick={()=>switchMode(m)}>{modes[m][0]}</button>)}</div>
    <form onSubmit={e=>{e.preventDefault();void run()}}>
      {needsFile&&<div className="study-file"><label>File<select value={chosen?.id||''} onChange={e=>choose(e.target.value)}>
        <option value="">Choose a file</option>{docs.map(d=><option key={d.id} value={d.id}>{d.filename}{d.state==='ready'?'':' · '+d.state}</option>)}
      </select></label>{picker}</div>}
      {needsFile&&!ready&&<small role="status">{!chosen?'Choose a file or upload a PDF, DOCX, TXT or CSV.':chosen.state==='pending'?'Preparing your file…':'This file needs attention. Open My files to check its status.'}</small>}
      <div><h2>{label}</h2><p>{hint}</p></div>
      {mode!=='summary'&&<label className="study-query"><span className="sr">{label} query</span>
        <input type="search" maxLength={1500} placeholder={placeholder} value={query} onChange={e=>{clear();setQuery(e.target.value)}}/></label>}
      <button className="primary" disabled={busy||!canSubmit}>{busy&&working===undefined?'Working…':action}<Icon name="arrow" size={16}/></button>
    </form>
    {busy&&working===undefined&&<p role="status">Working on this PC…</p>}
    {error&&failedItem===undefined&&<p role="alert">{error}</p>}
    {result&&<>
      {result.answer&&reply(result.answer,mode==='ask')}
      {result.sampled&&<p>Based on a sample from across this file. Some details may be missing.</p>}
      {result.total===0&&<p role="status">{mode==='questions'?'No matching questions detected. Try Find text for unusual layouts.':'No matches. Try a shorter phrase.'}</p>}
      {Boolean(result.total)&&<p aria-live="polite">Showing {offset+1}–{offset+result.sources.length} of {result.total} {mode==='questions'?'questions':'passages'}</p>}
      {result.answer&&result.sources.length>0&&<h3>Passages used</h3>}
      {result.sources.map((s,i)=><div className="study-hit" key={offset+i}>
        <strong>{[s.section&&'Section '+s.section,s.label,s.location].filter(Boolean).join(' · ')}</strong>
        {s.context&&<details><summary>Show instructions or background</summary><p>{s.context}</p></details>}
        {result.answer?<details><summary>Read passage</summary><p>{s.text}</p></details>:<p>{s.text}</p>}
        {s.item!==undefined&&<div className="actions">
          <button disabled={busy} onClick={()=>run(offset,s.item,'brief')}>Solve</button>
          <button disabled={busy} onClick={()=>run(offset,s.item)}>Explain answer</button>
        </div>}
        {busy&&working!==undefined&&working===s.item&&<small role="status">Solving on this PC…</small>}
        {error&&failedItem!==undefined&&failedItem===s.item&&<p role="alert">{error}</p>}
        {solution&&solution.item===s.item&&reply(solution.text,true)}
      </div>)}
      {(offset>0||(result.total||0)>20)&&<div className="actions">
        <button disabled={!offset||busy} onClick={()=>{window.scrollTo(0,0);void run(offset-20)}}>Previous</button>
        <button disabled={offset+20>=(result.total||0)||busy} onClick={()=>{window.scrollTo(0,0);void run(offset+20)}}>Next</button>
      </div>}
    </>}
    <small className="study-note">Runs on this PC. Results here are temporary. For saved chats with exact quotations, use <a href="#workspace">Workspace</a>.</small>
  </section>
}
