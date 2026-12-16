export type Call = (path:string, options?:RequestInit, signal?:AbortSignal)=>Promise<Response>
export type Activity = {type:string; time:string; tool?:string; outcome?:string; code?:string; duration_ms?:number}
export type Snapshot = {status:string; event_seq:number; calls:number; call_limit:number; result?:{status?:string;answer?:string;citations?:{id:string;evidence_id:string}[]}}

export async function watchRun(id:string,call:Call,signal:AbortSignal,onEvent:(activity:Activity)=>void):Promise<Snapshot> {
  let cursor=0
  for(let attempt=0;attempt<8;attempt++){
    if(signal.aborted) throw new DOMException('Aborted','AbortError')
    try {
      const response=await call('/runs/'+id+'/events',{headers:{'Last-Event-ID':String(cursor)}},signal)
      if(!response.body) throw Error('Event stream unavailable')
      const reader=response.body.pipeThrough(new TextDecoderStream()).getReader()
      let buffer=''
      try {
        while(true){
          const {done,value}=await reader.read()
          if(done) break
          buffer+=value
          let at=buffer.indexOf('\n\n')
          while(at>=0){
            const block=buffer.slice(0,at);buffer=buffer.slice(at+2)
            const lines=block.split('\n')
            const seq=Number(lines.find(l=>l.startsWith('id: '))?.slice(4))
            const line=lines.find(l=>l.startsWith('data: '))
            if(seq>cursor && line){onEvent(JSON.parse(line.slice(6)));cursor=seq}
            at=buffer.indexOf('\n\n')
          }
        }
      } finally {reader.releaseLock()}
    } catch(e) {if(signal.aborted) throw e}
    try {
      const row:Snapshot=await (await call('/runs/'+id,{},signal)).json()
      if(['completed','cancelled','failed'].includes(row.status) && cursor>=row.event_seq) return row
    } catch(e) {if(signal.aborted||attempt===7) throw e}
    await new Promise(resolve=>setTimeout(resolve,Math.min((attempt+1)*250,1500)))
  }
  throw Error('Connection interrupted. Reopen this conversation to recover the result.')
}
