import {Icon} from './design'
export function FilePicker({onFile,busy}:{onFile:(file:File)=>void;busy:boolean}){
  return <label className={'picker'+(busy?' inactive':'')}>
    <Icon name="upload" size={17}/>Upload file
    <input aria-label="Upload file" type="file" accept=".pdf,.docx,.txt,.csv" disabled={busy} onChange={e=>{
      const file=e.currentTarget.files?.[0]
      e.currentTarget.value=''
      if(file)onFile(file)
    }}/>
  </label>
}
export function FileState({state}:{state:string}){
  const label:Record<string,string>={ready:'Ready',pending:'Preparing…',ocr_needed:'Text needed',failed:'Failed'}
  return <span className={'state '+state}>{label[state]||state.replaceAll('_',' ')}</span>
}
