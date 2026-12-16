import { useEffect, useState, type FormEvent } from 'react'
import type { Call } from './run-stream'

type Item={id:string;version:number;label:string;kind:string;value:string;approved_at:string;updated_at:string;conversation_id:string|null}
type Settings={web_enabled:boolean;memory_enabled:boolean;provider:string;private_cloud_consent:boolean}
const json=(method:string,body:object):RequestInit=>({method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})

export default function MemoryManager({call,thread,preferences}:{call:Call;thread:string|undefined;preferences:boolean}) {
  const [items,setItems]=useState<Item[]>([]),[settings,setSettings]=useState<Settings|null>(null)
  const [models,setModels]=useState<Record<string,{model:string;status:string}>>({})
  const [editing,setEditing]=useState<Item|null>(null),[notice,setNotice]=useState(''),[busy,setBusy]=useState(false)
  async function load(){
    const [list,policy]=await Promise.all(['/memories','/settings'].map(async p=>(await call(p)).json()))
    setItems(list);setSettings(policy)
    if(preferences)setModels((await(await call('/capabilities')).json()).providers)
  }
  useEffect(()=>{load().catch(e=>setNotice(e.message))},[])
  async function act(fn:()=>Promise<void>){
    setBusy(true);setNotice('')
    try{await fn();await load()}catch(e){setNotice((e as Error).message);await load().catch(()=>{})}finally{setBusy(false)}
  }
  async function save(event:FormEvent<HTMLFormElement>){
    event.preventDefault()
    const form=event.currentTarget,fields=new FormData(form)
    await act(async()=>{
      const value=fields.get('value')
      if(editing)await call('/memories/'+editing.id,json('PATCH',{approved:true,value,version:editing.version}))
      else await call('/memories',json('POST',{approved:true,label:fields.get('label'),kind:fields.get('kind'),value,conversation_id:thread}))
      setEditing(null);form.reset();setNotice('Approved memory saved.')
    })
  }
  function preference(change:Partial<Settings>){
    const prior=settings
    setSettings(old=>old?{...old,...change}:old)
    return act(async()=>{try{
      const persisted=await(await call('/settings',json('PATCH',change))).json()
      setSettings(persisted);setNotice('Settings saved.')
    }catch(e){setSettings(prior);throw e}})
  }
  return <section><h1>{preferences?'Settings':'Memory'}</h1>
    <p>{preferences?'Choose what DocuGen AI can access. Changes save automatically.':'Save details you want DocuGen AI to remember. Enable recall here and select Use memory in a chat.'}</p>
    {settings&&<><label className="toggle"><input type="checkbox" checked={settings.memory_enabled} disabled={busy}
      onChange={e=>preference({memory_enabled:e.target.checked})}/>Recall approved memories</label>
    {!preferences&&<><form key={editing?.id||'create'} onSubmit={save}><label>Memory label<input name="label" placeholder="For example, Report format" required maxLength={120} defaultValue={editing?.label} disabled={!!editing}/></label>
    <label>Memory type<select name="kind" defaultValue={editing?.kind||'semantic'} disabled={!!editing}>
    <option value="semantic">Fact</option><option value="episodic" disabled={!thread}>Conversation summary</option><option value="procedural">Workflow preference</option></select></label>
    <label>Memory text<input name="value" placeholder="For example, Use numbered steps" required maxLength={1500} defaultValue={editing?.value}/></label>
    <button disabled={busy}>{editing?'Approve edit':'Approve and save'}</button>
    {editing&&<button type="button" onClick={()=>setEditing(null)}>Cancel edit</button>}</form>
    <ul>{items.map(item=><li key={item.id}><div><strong>{item.label}</strong><p>{item.value}</p>
    <small>{item.kind} · Version {item.version} · Approved {new Date(item.approved_at).toLocaleDateString()} · Updated {new Date(item.updated_at).toLocaleDateString()} · {item.conversation_id?'Saved from a conversation':'Added in memory manager'}</small>
    <button disabled={busy} onClick={()=>setEditing(item)}>Edit {item.label}</button>
    <button disabled={busy} onClick={()=>act(async()=>{await call('/memories/'+item.id+'?version='+item.version,{method:'DELETE'});setEditing(null);setNotice('Memory forgotten. Past messages may still quote it.')})}>Forget {item.label}</button></div></li>)}</ul></>}
    {preferences&&<><label className="toggle"><input type="checkbox" checked={settings.web_enabled} disabled={busy}
      onChange={e=>preference({web_enabled:e.target.checked})}/>Permit web tools when selected for a run</label>
    <small>Web searches share the search terms you enter. Weather requests share the coordinates you enter.</small><h3>Document answer model</h3>
    <label>Provider<select value={settings.provider} disabled={busy} onChange={e=>preference({provider:e.target.value})}>
    <option value="builtin">Built-in local reader</option><option value="ollama">Local Ollama</option><option value="openai">OpenAI</option></select></label>
    {models[settings.provider]&&<small>{models[settings.provider].model||'Model unset'} · {models[settings.provider].status.replaceAll('_',' ')}</small>}
    <label className="toggle"><input type="checkbox" checked={settings.private_cloud_consent} disabled={busy}
      onChange={e=>preference({private_cloud_consent:e.target.checked})}/>Allow OpenAI to process my question and selected private passages</label>
    <button disabled={busy} onClick={()=>act(async()=>{const r=await(await call('/capabilities/probe',{method:'POST'})).json();
      setNotice(r.provider+' · '+r.status+' · tool calling '+r.tool_calling)})}>Test selected model</button></>}</>}
    <p role="status">{notice}</p></section>
}
