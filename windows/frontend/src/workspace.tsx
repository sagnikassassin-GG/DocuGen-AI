import Study, {type Mode} from './study'
import {Brand,Icon,Scenery} from './design'
import {FilePicker} from './upload'
import {Knowledge,Activity,Evaluation} from './operations'
import MemoryManager from './memory-manager'
import DocumentAnswer from './document-answer'
import { useEffect, useState, useRef, type FormEvent } from 'react'

interface Session { access_token: string; email: string }
interface Conversation { id: string; title: string }
interface Message { id: string; content: string; role:string; run_id?:string }
interface Thread extends Conversation { messages: Message[] }
interface DocumentInfo { id: string; filename: string; bytes: number; state: string }
const base = '/api/v1'
function csrf(): string {
  return document.cookie.split('; ').find(item => item.startsWith('nexus_csrf='))?.slice(11) || ''
}
async function problem(response: Response) {
  const body = await response.json().catch(() => ({}))
  return new Error(body.error?.message || 'The workspace request failed.')
}
async function renew(): Promise<Session | null> {
  return await navigator.locks.request('nexus-refresh', async () => {
    const token = csrf()
    if (!token) return null
    const response = await fetch(base + '/auth/refresh', {method:'POST', headers:{'X-CSRF-Token':token}})
    if (response.status === 401) return null
    if (!response.ok) throw await problem(response)
    return response.json()
  })
}

export default function Workspace() {
  const [session, setSession] = useState<Session | null>(null)
  const [checking, setChecking] = useState(true)
  const [register, setRegister] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    let current = true
    renew().then(s => { if (current) setSession(s) })
      .catch(e => { if (current) setError(e.message) })
      .finally(() => { if (current) setChecking(false) })
    return () => { current = false }
  }, [])
  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setBusy(true); setError('')
    try {
      const response = await fetch(base + '/auth/' + (register ? 'register' : 'login'), {
        method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({email:form.get('email'),password:form.get('password')})
      })
      if (!response.ok) throw await problem(response)
      setSession(await response.json())
    } catch (e) { setError((e as Error).message) }
    finally { setBusy(false) }
  }
  useEffect(()=>{
    if(!session)document.title='DocuGen AI · '+(checking?'Workspace':register?'Create account':'Sign in')
  },[session,checking,register])
  return checking ? <main className="center" aria-live="polite">Opening workspace…</main> : session ?
    <PrivateWorkspace key={session.email} session={session} update={setSession}/> :
    <main className="login"><div className="auth">
      <div className="welcome"><Scenery/><Brand/><h1>{register ? 'Create account' : 'Sign in'}</h1></div>
      <form onSubmit={signIn}>
        <p>{register?'Create a private workspace on this computer.':'Open your documents and saved chats.'}</p>
        <label>Email<input name="email" type="email" required autoComplete="email" placeholder="you@example.com"/></label>
        <label>Password<input name="password" type="password" required minLength={8} maxLength={256}
          autoComplete={register?'new-password':'current-password'} placeholder={register?'At least 8 characters':'Your password'}/></label>
        {error && <p role="alert">{error}</p>}
        <button className="primary" disabled={busy}>{busy?'Please wait…':register?'Create account':'Sign in'}<Icon name="arrow"/></button>
        <button type="button" className="plain" onClick={()=>{setRegister(!register);setError('')}}>
          {register?'Use an existing account':'Create an account'}</button>
      </form></div><a className="footlink" href="/">System overview</a></main>
}

function PrivateWorkspace({session,update}:{session:Session; update:(s:Session|null)=>void}) {
  const screens=['Workspace','Study','Deep research','Knowledge base','Memory','Agent activity','Evaluation','Settings']
  const current=()=>screens.find(s=>s.replaceAll(' ','-').toLowerCase()===location.hash.slice(1))||'Workspace'
  const [screen,setScreen]=useState(current)
  useEffect(()=>{const change=()=>setScreen(current());window.addEventListener('hashchange',change);return()=>window.removeEventListener('hashchange',change)},[])
  const [threads,setThreads] = useState<Conversation[]>([])
  const [docs,setDocs] = useState<DocumentInfo[]>([])
  const [thread,setThread] = useState<Thread|null>(null)
  const [error,setError] = useState('')
  const [busy,setBusy] = useState(true)
  const [drawer,setDrawer]=useState(false)
  const [studyMode,setStudyMode]=useState<Mode>('find')
  function openStudy(mode:Mode){
    setStudyMode(mode)
    location.hash='study'
  }
  const [draft,setDraft]=useState(0)
  const [naming,setNaming]=useState(false)
  const [choice,choose]=useState<string|null>(null)
  const [uploading,setUploading]=useState(false)
  const [chatBusy,setChatBusy]=useState(false)
  const [question,setQuestion]=useState('')
  const [notice,setNotice]=useState('')
  const [sampleId,setSampleId]=useState('')
  const sources=useRef(new Map<string,string>())
  const menuButton=useRef<HTMLButtonElement>(null)
  const nav=useRef<HTMLElement>(null)
  const chat=screen==='Workspace'||screen==='Deep research'
  const chosen=choice===null?docs.find(d=>d.state==='ready'):docs.find(d=>d.id===choice)
  function closeMenu(){setDrawer(false);menuButton.current?.focus()}
  useEffect(()=>{
    setDrawer(false)
    setChatBusy(false)
    setError('')
    setNotice('')
    setNaming(false)
    document.title='DocuGen AI · '+screen
    window.scrollTo(0,0)
  },[screen])
  useEffect(()=>{
    if(!drawer)return
    const el=nav.current
    el?.querySelector('button')?.focus()
    const key=(e:KeyboardEvent)=>{
      if(e.key==='Escape')closeMenu()
      if(e.key==='Tab'&&el){
        const items=Array.from(el.querySelectorAll<HTMLElement>('a,button:not(:disabled)')).filter(x=>x.offsetWidth)
        const first=items[0],last=items.at(-1)
        if(e.shiftKey&&document.activeElement===first){e.preventDefault();last?.focus()}
        else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first.focus()}
      }
    }
    document.addEventListener('keydown',key)
    return()=>document.removeEventListener('keydown',key)
  },[drawer])
  async function call(path:string, options:RequestInit={}, signal?:AbortSignal) {
    const send = (token:string) => fetch(base+path,{...options,signal,headers:{...options.headers, Authorization:'Bearer '+token}})
    let response = await send(session.access_token)
    if (response.status === 401) {
      const next = await renew()
      if (signal?.aborted) throw new DOMException('Aborted','AbortError')
      update(next)
      if (!next || next.email !== session.email) throw Error('Session changed. Reopen the workspace.')
      response = await send(next.access_token)
    }
    if(path==='/study'&&response.status===404) {
      const detail=await response.clone().json().catch(()=>({}))
      if(detail.detail==='Not Found'||detail.error?.message==='Not Found')throw Error('Restart DocuGen AI once to load the study tools.')
    }
    if (!response.ok) throw await problem(response)
    return response
  }
  useEffect(() => {
    const abort = new AbortController()
    Promise.all(['/conversations','/documents'].map(p => call(p,{},abort.signal).then(r => r.json())))
      .then(([c,d]) => { if (!abort.signal.aborted) {setThreads(c);setDocs(d)} })
      .catch(e => { if (!abort.signal.aborted) setError(e.message) })
      .finally(() => { if (!abort.signal.aborted) setBusy(false) })
    return () => abort.abort()
  }, [session.email])
  useEffect(() => {
    if (!docs.some(d=>d.state==='pending')) return
    const abort = new AbortController()
    const timer = window.setTimeout(async () => {
      try { const items=await (await call('/documents',{},abort.signal)).json(); if(!abort.signal.aborted) setDocs(items) }
      catch(e) { if(!abort.signal.aborted){setError((e as Error).message);setDocs(old=>[...old])} }
    },1600)
    return () => {window.clearTimeout(timer);abort.abort()}
  },[docs,session.access_token])
  async function action(fn:()=>Promise<void>) {
    setBusy(true); setError('')
    try { await fn() } catch(e) {setError((e as Error).message)} finally {setBusy(false)}
  }
  async function create(title:string,signal?:AbortSignal) {
    const response=await call('/conversations',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({title:Array.from(title.trim()).slice(0,90).join('')||'New chat'})},signal)
    const row:Conversation=await response.json()
    if(signal?.aborted)throw new DOMException('Aborted','AbortError')
    setThreads(items=>[row,...items])
    setThread({...row,messages:[]})
    setNaming(false)
    return row.id
  }
  async function reload(id:string,signal:AbortSignal){
    const row=await(await call('/conversations/'+id,{},signal)).json()
    if(!signal.aborted)setThread(t=>t?.id===id?row:t)
  }
  function showChat(row:Thread|null=null,fileId?:string){
    setThread(row);setDraft(v=>v+1);setDrawer(false);setNaming(false);setQuestion('')
    setError('');setNotice('');setChatBusy(false)
    if(fileId!==undefined)choose(fileId)
    else if(row)choose(sources.current.get(row.id)??(docs.length===1?docs[0].id:'none'))
    location.hash='workspace'
    window.scrollTo(0,0)
  }
  async function refreshDocs(){setDocs(await(await call('/documents')).json())}
  async function upload(file:File,sample=false){
    if(uploading)return
    setError('');setUploading(true);setNotice('Uploading '+file.name+'…')
    try{
      if(!file.size||file.size>20*1024*1024)throw Error('Choose a non-empty file up to 20 MB.')
      const data=new FormData();data.append('file',file)
      const row:DocumentInfo=await(await call('/documents',{method:'POST',body:data})).json()
      setDocs(list=>[row,...list.filter(d=>d.id!==row.id)])
      choose(row.id)
      if(sample){
        setSampleId(row.id)
        setQuestion('Where does the walking tour start?')
      }
    }catch(e){setError((e as Error).message)}
    finally{setUploading(false);setNotice('')}
  }
  function sample(){
    const existing=docs.find(d=>d.id===sampleId&&d.state==='ready')
    if(existing){choose(existing.id);setQuestion('Where does the walking tour start?');return}
    void upload(new File(['Harbor walking tour\nThe walking tour starts at the lighthouse. The tour begins at 9:30 AM. Bring a water bottle.'], 'Walking tour.txt',{type:'text/plain'}),true)
  }
  const picker=<FilePicker onFile={upload} busy={uploading||busy||chatBusy}/>
  function link(name:string,label=name){
    return <a key={name} aria-current={screen===name?'page':undefined} href={'#'+name.toLowerCase().replaceAll(' ','-')} onClick={()=>setDrawer(false)}><Icon name={name}/>{label}</a>
  }
  return <div className="app">
    <header className="mobile"><button ref={menuButton} className="plain icon" aria-label="Open menu" aria-expanded={drawer} onClick={()=>setDrawer(true)}><Icon name="menu" size={23}/></button><Brand/>
      <button className="plain icon" aria-label="New chat" disabled={busy} onClick={()=>showChat()}><Icon name="plus" size={23}/></button></header>
    {drawer&&<div className="veil" onClick={closeMenu}/>}
    <aside ref={nav} className={'rail'+(drawer?' expanded':'')} aria-label="Sidebar">
      <div className="rail-brand"><Brand/><button aria-label="Close menu" className="plain icon mobile" onClick={closeMenu}><Icon name="close"/></button></div>
      <button className="new" disabled={busy} onClick={()=>showChat()}><Icon name="plus"/>New chat</button>
      <nav aria-label="Workspace navigation">
        {link('Workspace')}{link('Study','Study & explore')}{link('Knowledge base','My files')}{link('Deep research')}{link('Memory')}
      </nav>
      <div className="recent">
        <h2>Recent chats</h2>
        {!threads.length&&!busy&&<small>Your chats will appear here.</small>}
        {threads.map(item=><button key={item.id} title={item.title} className={'plain thread'+(thread?.id===item.id&&chat?' current':'')} disabled={busy}
          onClick={()=>action(async()=>showChat(await(await call('/conversations/'+item.id)).json()))}>
          <Icon name="Workspace" size={16}/><span>{item.title}</span></button>)}
      </div>
      <nav aria-label="Manage">{link('Agent activity','Activity')}{link('Evaluation','Evaluation')}{link('Settings')}</nav>
      <div className="account"><span className="avatar" aria-hidden="true">{session.email[0].toUpperCase()}</span><span title={session.email}>{session.email}</span>
        <button className="plain icon" disabled={busy} aria-label="Sign out" title="Sign out" onClick={()=>action(async()=>{
          const response=await fetch(base+'/auth/logout',{method:'POST',headers:{'X-CSRF-Token':csrf()}})
          if(!response.ok&&response.status!==401)throw await problem(response)
          update(null)
        })}><Icon name="out"/></button></div>
    </aside>
    <main className="desk">
      <div className="bar"><span><Icon name={screen}/>{screen==='Knowledge base'?'My files':screen==='Study'?'Study & explore':screen}</span>
        {chat&&!thread&&<button className="plain" disabled={busy||chatBusy} onClick={()=>setNaming(v=>!v)} aria-expanded={naming}><Icon name="edit" size={16}/>Name chat</button>}
        {chat&&thread&&<button className="plain danger" disabled={busy||chatBusy} onClick={()=>{
          if(confirm('Delete this chat and all its messages and citations?'))void action(async()=>{
            await call('/conversations/'+thread.id,{method:'DELETE'})
            setThreads(items=>items.filter(t=>t.id!==thread.id));showChat()
          })
        }}><Icon name="delete" size={16}/>Delete chat</button>}
        {screen==='Settings'&&<a href="/">System overview</a>}</div>
      <div className={'content'+(chat?' chat':'')}>
        {naming&&chat&&!thread&&<form className="nameform" onSubmit={e=>{
          e.preventDefault();const title=String(new FormData(e.currentTarget).get('title')||'')
          if(title.trim())void action(async()=>{await create(title)})
        }}><label>Conversation title<input name="title" required maxLength={90} autoFocus placeholder="Give this chat a name"/></label>
          <button className="primary" disabled={busy||chatBusy}>Create conversation</button></form>}
        {error&&<p role="alert">{error}</p>}
        {notice&&<p role="status">{notice}</p>}
        {chat&&<>
          {!thread?<div className="welcome hero"><Scenery/><div className="intro">
            <h1>{screen==='Workspace'?'Ask your documents':'Deep research'}</h1>
            <p>{screen==='Workspace'?'Upload a file, ask a question and check the answer in the original text.':'Combine a document with a web search, weather or a CSV calculation.'}</p>
          </div></div>:<h1 className={thread.messages[0]?.content===thread.title?'sr':'chatname'}>{thread.title}</h1>}
          {screen==='Workspace'&&<div className="study-links" aria-label="Study shortcuts">
            {chosen&&<>
              <button onClick={()=>openStudy('find')}>Find text</button>
              <button onClick={()=>openStudy('questions')}>Find & solve questions</button>
              <button onClick={()=>openStudy('summary')}>Summarize</button>
              <button onClick={()=>openStudy('explain')}>Explain</button>
            </>}
            <button onClick={()=>openStudy('ask')}><Icon name="spark" size={15}/>Ask AI</button>
          </div>}
          <DocumentAnswer key={draft+screen} research={screen==='Deep research'} id={thread?.id} messages={thread?.messages||[]}
            docs={docs} chosen={chosen} choose={choose} call={call} reload={reload} create={create} rememberSource={(id,source)=>sources.current.set(id,source||'none')}
            picker={picker} sample={sample} question={question} setQuestion={setQuestion} onBusy={setChatBusy} locked={busy||uploading}/>
        </>}
        {screen==='Study'&&<Study chosen={chosen} docs={docs} choose={choose} call={call} picker={picker} initial={studyMode} draft={question}/>}
        {screen==='Knowledge base'&&<Knowledge docs={docs} call={call} refresh={refreshDocs} picker={picker} open={id=>showChat(null,id)}/>}
        {(screen==='Settings'||screen==='Memory')&&<MemoryManager key={screen} preferences={screen==='Settings'} call={call} thread={thread?.id}/>}
        {screen==='Agent activity'&&<Activity call={call}/>}
        {screen==='Evaluation'&&<Evaluation call={call}/>}
      </div>
    </main>
  </div>
}
