import {Brand,Icon,Scenery} from './design'
import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import Workspace from './workspace'
import './style.css'

type Snapshot = { status: string; services: Record<string, string>; providers: Record<string, string> }
const descriptions: Record<string, string> = {
  PostgreSQL: 'Application records and checkpoints', Qdrant: 'Document and memory indexes',
  Worker: 'Background processing heartbeat', OpenAI: 'Cloud inference', Ollama: 'Local inference',
  Tavily: 'Live web search'
}
const labels: Record<string, string> = {
  ready: 'Ready', unavailable: 'Unavailable', unknown: 'Unknown', missing_key: 'API key missing',
  configured_unprobed: 'Configured · untested', model_unset: 'Model unset', heartbeat_missing: 'No recent heartbeat'
}
function ServiceList({title, names, values}: {title: string; names: string[]; values?: Record<string,string>}) {
  return <section><h2>{title}</h2><ul>{names.map(name => {
    const state = values?.[name] || 'unknown'
    return <li key={name}><div><strong>{name}</strong><small>{descriptions[name]}</small></div>
      <span className={'state ' + state}>{labels[state] || state}</span></li>
  })}</ul></section>
}

function Overview() {
  const [snapshot, setSnapshot] = useState<Snapshot>()
  const [busy, setBusy] = useState(true)
  const [checked, setChecked] = useState('')
  const [cycle, refresh] = useState(0)
  useEffect(() => {
    const abort = new AbortController()
    const timer = window.setTimeout(() => abort.abort(), 12000)
    let mounted = true
    setBusy(true)
    fetch('/health/ready', {signal: abort.signal, cache: 'no-store'}).then(async response => {
      if (!response.ok && response.status !== 503) throw Error('Health request failed')
      const next: Snapshot = await response.json()
      if (!next.services || !next.providers) throw Error('Invalid readiness response')
      if (mounted) setSnapshot(next)
    }).catch(() => { if (mounted) setSnapshot(undefined) }).finally(() => {
      window.clearTimeout(timer)
      if (mounted) { setChecked(new Date().toLocaleTimeString()); setBusy(false) }
    })
    return () => { mounted = false; window.clearTimeout(timer); abort.abort() }
  }, [cycle])
  const count = Object.values(snapshot?.services || {}).filter(s => s === 'ready').length
  return <div className="overview"><header><Brand/>
    <a className="footlink" href="/workspace">Workspace <Icon name="arrow" size={16}/></a></header>
    <main><div className="welcome hero"><Scenery/><div className="intro"><h1>DocuGen AI</h1><p>Ask questions about your files and check each answer against the source.</p><a className="primary" href="/workspace">Open workspace <Icon name="arrow" size={17}/></a></div></div><div className="heading"><div><h2>System overview</h2></div>
      <button onClick={() => refresh(n => n + 1)} disabled={busy}>{busy ? 'Checking…' : 'Refresh status'}</button></div>
    <div className="summary" role="status"><i className={snapshot?.status === 'ready' ? 'on' : ''}/>
      <div><b>{busy ? 'Checking connections' : !snapshot ? 'API unreachable' : snapshot.status === 'ready' ? 'Workspace ready' : 'Waiting for services'}</b>
      <small>{snapshot ? count + ' of 3 local services ready' : busy ? 'Contacting the local API' : 'Start the API and refresh to check again.'}</small></div>
      <span>{checked && 'Checked ' + checked}</span></div>
    <div className="columns"><ServiceList title="Local services" names={['PostgreSQL','Qdrant','Worker']} values={snapshot?.services}/>
    <ServiceList title="Optional providers" names={['Ollama','OpenAI','Tavily']} values={snapshot?.providers}/></div>
    </main></div>
}
createRoot(document.getElementById('root')!).render(location.pathname === '/workspace' ? <Workspace/> : <Overview/>)
