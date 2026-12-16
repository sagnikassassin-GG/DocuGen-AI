import {useEffect,useState} from 'react'
import type {Call} from './run-stream'

const labels={
  V6:'V6 · Contextual reader and memory',
  V5:'V5 · Agent with replay',
  V4:'V4 · Hybrid and reader reranking',
  V3:'V3 · Hybrid search',
  V2:'V2 · Dense search'
}
const fields=[
  ['answer_correctness','Answer correctness','90%'],
  ['tool_selection','Assisted tool selection','90%'],
  ['memory_accuracy','Memory accuracy','95%'],
  ['citation_accuracy','Citation accuracy','95%'],
  ['recall_at_5','Recall at five','90%'],
  ['answer_coverage','Answer coverage','—']
] as const
type Ratio={numerator:number;denominator:number;percent:number|null}
type Result={id:string;question?:string;answer?:string;outcome:string;citation_hits?:number;citation_required?:number;status?:string;ms?:number;tools?:string[];error?:string}
type Summary=Record<typeof fields[number][0],Ratio>&{
  total:number;passed:number;failed:number;skipped:number;cases:Result[];p50_ms:number;p95_ms:number
  foreign_tests:number;leaks:number;reader_input_tokens:number;tool_calls:number
}
type Snapshot={revision:string;model:string;recorded:string;configuration:string;split:string;metrics:Summary}

export default function ReplayReport({call}:{call:Call}){
  const [config,setConfig]=useState('followup'),[split,setSplit]=useState('holdout')
  const [snapshot,setSnapshot]=useState<Snapshot|null>(null),[error,setError]=useState('')
  const [filter,setFilter]=useState('all')
  useEffect(()=>{
    const controller=new AbortController()
    setError('');setSnapshot(null)
    const variant=['context','followup'].includes(config)?'V6?run='+config:config
    call('/evaluations/replay/'+split+'/'+variant,{},controller.signal)
      .then(r=>r.json()).then(s=>{if(!controller.signal.aborted)setSnapshot(s)})
      .catch(e=>{if(!controller.signal.aborted)setError(e.message)})
    return()=>controller.abort()
  },[config,split])
  const m=snapshot?.metrics
  return <div className="replay">
    <div className="columns"><label>Replay split<select value={split} onChange={e=>setSplit(e.target.value)}>
      <option value="holdout">Held out</option><option value="dev">Development</option>
    </select></label>
    <label>Replay configuration<select value={config} onChange={e=>setConfig(e.target.value)}>
      <option value="followup">V6 · Quote position (earlier run)</option>
        <option value="context">V6 · Context experiment</option>
        {Object.entries(labels).map(([key,label])=><option value={key} key={key}>{label}</option>)}
    </select></label></div>
    {error&&<p role="alert">{error}</p>}
    {snapshot&&m&&<>
      <p role="status">{m.total} cases · {m.passed} passed · {m.failed} failed · {m.skipped} skipped</p>
      {['context','followup'].includes(config)&&<p>The reader tracks repeated words by position. {config==='context'?'It also compares surrounding terms. ':''}This retest used the same questions after reviewing citation errors. Choose the original V6 run for paired comparisons.</p>}
      <small>Recorded {new Date(snapshot.recorded).toLocaleDateString()} · {snapshot.revision} · Synthetic replay · {snapshot.model}</small>
      <div className="metrics"><table><thead><tr><th>Metric</th><th>Count</th><th>Measured</th><th>Holdout target</th></tr></thead>
      <tbody>{fields.map(([key,label,target])=><tr key={key}><th>{label}</th>
        <td>{m[key].numerator} / {m[key].denominator}</td><td>{m[key].percent==null?'N/A':m[key].percent+'%'}</td><td>{target}</td></tr>)}</tbody></table></div>
      <p>Median {m.p50_ms} ms · 95th percentile {m.p95_ms} ms · {m.tool_calls} tool calls · {m.reader_input_tokens?.toLocaleString()} reader tokens</p>
      {m.foreign_tests>0&&<p>{m.leaks} observed leaks across {m.foreign_tests} foreign-account checks.</p>}
      <small>Cases with no applicable metric show N/A. V1 needs a standalone text generator and was not run. The replay supplies source selections. Claim support still needs human review.</small>
      <label>Case outcomes<select value={filter} onChange={e=>setFilter(e.target.value)}>
        {['all','failed','passed','skipped'].map(key=><option key={key}>{key}</option>)}
      </select></label>
      {m.cases.filter(c=>filter==='all'||c.outcome===filter).map(c=><details key={c.id}>
        <summary>{c.id} · {c.outcome}</summary><p>{c.question}</p><p>{c.answer||c.error||c.status||'Outside the selected configuration'}</p>
        {Boolean(c.citation_required)&&<p>Citation checks passed {c.citation_hits} / {c.citation_required}</p>}
        {c.tools&&<small>{c.tools.join(', ')} · {c.ms} ms</small>}
      </details>)}
    </>}
  </div>
}
