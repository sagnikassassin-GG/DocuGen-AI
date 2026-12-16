const paths:Record<string,string>={
  Study:"M12 6Q8 3 2 4v15q6-1 10 2 4-3 10-2V4q-6-1-10 2v15",
  Workspace:"M3 5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H9l-6 4zM8 9h8M8 13h5",
  'Knowledge base':"M3 7V5a2 2 0 0 1 2-2h5l3 3h6a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM3 10h18",
  'Deep research':"M20 11a9 9 0 1 1-9-9M21 2l-5 11-6 2 2-6z",
  Memory:"M12 2 2 7l10 5 10-5zM2 12l10 5 10-5M2 17l10 5 10-5",
  'Agent activity':"M2 12h5l3-9 4 18 3-9h5",
  Evaluation:"M4 20V10M11 20V4M18 20v-7",
  Settings:"M4 6h4m4 0h8M4 18h9m4 0h3M4 12h11m4 0h1M12 6a2 2 0 1 1-4 0 2 2 0 1 1 4 0M19 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0M17 18a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
  plus:"M5 12h14M12 5v14",menu:"M3 6h18M3 12h18M3 18h18",close:"M5 5l14 14M19 5 5 19",
  upload:"M12 16V3m-5 5 5-5 5 5M4 14v5a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5",
  file:"M6 2h8l5 5v15H5V2h1M13 2v6h6M9 12h6M9 16h4",
  send:"M12 20V4m-7 7 7-7 7 7", arrow:"M4 12h16m-6-6 6 6-6 6",
  delete:"M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7M14 10v7",
  out:"M10 4H4v16h6M9 12h12m-5-5 5 5-5 5",check:"m4 13 5 5L20 6",
  spark:"M11 3Q10 11 3 12q7 1 8 9 1-8 8-9-7-1-8-9ZM19 2v6m-3-3h6",
  down:"m6 9 6 6 6-6",edit:"m4 16 13-13 4 4-13 13-5 1zM14 6l4 4",
  lock:"M6 10h12a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2M8 10V7a4 4 0 1 1 8 0v3m-4 4v3"
}
export function Icon({name,size=19}:{name:string;size?:number}){
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name]}/></svg>
}
export function Brand(){
  return <a className="brand" href="/workspace"><img width="33" height="33" src="/docugen.svg" alt=""/>DocuGen AI</a>
}
export function Scenery(){
  const random=(x:number)=>Math.abs(Math.sin(x*123.321+24)*3276)%1
  return <svg aria-hidden="true" className="landscape" viewBox="0 0 1000 280" preserveAspectRatio="xMaxYMid slice">
    <defs>
      <linearGradient id="sky" x2="0" y2="1"><stop stopColor="#373369"/><stop offset=".44" stopColor="#947bc1"/><stop offset=".75" stopColor="#ffc2a0"/><stop offset="1" stopColor="#6e69a7"/></linearGradient>
      <radialGradient id="light"><stop stopColor="#ffb898" stopOpacity=".88"/><stop offset="1" stopColor="#ffbbac" stopOpacity="0"/></radialGradient>
      <linearGradient id="fade"><stop stopColor="#232136"/><stop offset=".29" stopColor="#242138" stopOpacity=".96"/><stop offset=".74" stopColor="#262139" stopOpacity="0"/></linearGradient>
      <linearGradient id="sun" x2="0" y2="1"><stop stopColor="#fff5db"/><stop offset="1" stopColor="#ffbb94"/></linearGradient>
      <path id="fir" d="M0 0 -3 12 -1 11 -6 19 -3 18 -8 26 -4 25 -10 34 -2 32 -2 38 2 38 2 32 10 34 5 25 8 26 3 18 6 19 2 11 4 12Z"/>
    </defs>
    <path fill="url(#sky)" d="M0 0h1000v280H0z"/>
    <ellipse cx="773" cy="137" rx="235" ry="175" fill="url(#light)"/>
    {Array.from({length:62},(_,i)=><circle key={i} cx={380+random(i)*620} cy={random(i+79)*100} r={random(i+53)*1.2} fill="#fff" opacity={.3+random(i+6)*.55}/>)}
    <circle cx="773" cy="135" r="50" fill="url(#sun)"/>
    <path fill="#ffdecc" opacity=".33" d="M520 114q55-8 95-4l123 6zm319-23 68-6 75 2-30 3zm-154 49 56-3 84 4-88 1z"/>
    <path fill="#9478a8" d="m0 150 479-34 65 31 34-9 64 24 54-20 51 35 27-7 21 5 67-44 30 8 38-27 70 26v142H0Z"/>
    <path fill="#68578e" d="m0 165 450-38 33-18 37 10 56-31 41 35 27 8 31 25 36 8 49 26 54-13 44-9 59-45 33 3 50-31v185H0Z"/>
    <path fill="#b6a0cf" opacity=".62" d="m576 88 41 35 27 8 31 25-44-19-20-2-13-15-4 4-18-24-29 16z"/>
    <path fill="#4a4277" d="m0 152 490-15 78 11 48 19 92 27 72 11 36-15 41-3 42-31 33-11 68-41v176H0Z"/>
    <path fill="#a797cf" d="m593 196 265-4-30 88H504z"/>
    <path fill="#f6c6ba" opacity=".87" d="m731 197 86-1-40 4 23 3-106 5 64 4-80 5 30 4-62 5 87-3-11-4 57-4-31-5 64-6-18-3z"/>
    <path fill="#36325e" d="M0 98q293-3 500 60l98 18 47 20 87 12-98 3-75 69H0ZM1000 128l-99 42-33 21-91 24 83 6 140 59z"/>
    {[0,1].map(l=><g key={l} fill={l?'#171a32':'#27264b'}>
      <path d={l?'M0 179 420 194 561 247 725 280H0ZM1000 183 924 216 843 253 720 280h280Z':'M0 145 463 169 589 213 699 239 543 280H0ZM1000 145 907 201 795 227 725 236 886 280h114Z'}/>
      {Array.from({length:145},(_,i)=>{
        const right=i%2===0,x=right?760+random(i+l*81)*252:380+random(i+l*81)*285
        const y=(right?238-(x-760)*.35:155+(x-380)*.31)+l*45
        const scale=(.12+random(i+46)*.95)*(right?(x-750)/120:(675-x)/140)
        return <use key={i} href="#fir" transform={'translate('+x+' '+(y-scale*32)+') scale('+scale+')'}/>
      })}
    </g>)}
    <g fill="none" stroke="#423463" strokeWidth="2.3" strokeLinecap="round"><path d="M676 83q8 0 11 6 3-7 10-9m-42-9q6 0 8 4 2-5 7-6m31-12q5 0 7 4 2-5 7-6"/></g>
    <path fill="url(#fade)" d="M0 0h1000v280H0z"/>
  </svg>
}
