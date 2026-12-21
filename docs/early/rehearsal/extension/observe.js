(()=>{
 let rtc=null,seen=0,port,peerCount=null,peerSeen=0;
 addEventListener('message',e=>{
  if(e.source!==window||e.origin!==location.origin)return;
  if(Number.isSafeInteger(e.data?.solEarlyPeerCount)){
   peerCount=e.data.solEarlyPeerCount;
   peerSeen=performance.now();
  }
  if(!e.data?.solEarlyStats)return;
  const {state,audioIn,audioOut,rxLevel,txLevel,bytesIn,bytesOut,statsAt}=e.data.solEarlyStats;
  if(!['new','connecting','connected','disconnected','failed','closed'].includes(state)||
     ![audioIn,audioOut,rxLevel,txLevel].every(n=>Number.isFinite(n)&&n>=0&&n<1e12))return;
  rtc={state,audioIn,audioOut,rxLevel,txLevel,bytesIn,bytesOut,statsAt};seen=performance.now();
 });
 function sample(){
  if(!chrome.runtime?.id)return;
  try{
   if(!port){port=chrome.runtime.connect({name:"phone-stats"});port.onDisconnect.addListener(()=>{port=null})}
   const shown=x=>x.getClientRects().length&&getComputedStyle(x).visibility!=='hidden';
   const buttons=Array.from(document.querySelectorAll('button,[role=button]')).filter(shown);
   const has=r=>buttons.some(x=>r.test(x.getAttribute('aria-label')||x.getAttribute('title')||''));
   const end=has(/^(end (the |current |phone |active )?call|hang ?up|disconnect call)\b/i);
   const hold=has(/^(hold|put call on hold)\b/i),mute=has(/^mute\b/i);
   let timer=null,ringing=false;
   if(end||hold||mute){
    const anchor=buttons.find(x=>/^(end .*call|hang ?up|disconnect call|hold|mute)\b/i.test(x.getAttribute('aria-label')||''));
    const root=anchor?.closest('gv-call,gv-call-view,gv-active-call,gv-call-panel,gv-dialer,gv-call-widget')||anchor?.parentElement?.parentElement?.parentElement?.parentElement;
    if(root)for(const x of root.querySelectorAll('span,div,time,[role=timer]')){
     if(x.childElementCount||!shown(x))continue;
     const s=x.textContent.trim();
     if(/^(calling|ringing|connecting)[.… ]*$/i.test(s))ringing=true;
     const match=/^([0-5]?\d):([0-5]\d)$/.exec(s);
     if(match)timer=60*Number(match[1])+Number(match[2]);
    }
   }
   // Report only a tri-state and freshness. No text or element IDs cross the port.
   let panel="indeterminate";
   if(document.visibilityState==="visible" && document.hasFocus() && /^\/u\/\d+\/(calls|voicemail)\/?$/.test(location.pathname)){
    const dialogs=[...document.querySelectorAll('[role="dialog"],dialog[open]')].filter(shown);
    const labels=x=>x.getAttribute("aria-label")||x.getAttribute("title")||"";
    if(dialogs.length===1 && /^audio settings( panel)?$/i.test(labels(dialogs[0])))panel="open";
    else if(!dialogs.length && has(/^audio settings$/i) && document.querySelector('input[aria-label="Enter a name or number"],input[placeholder="Enter a name or number"]'))panel="closed";
   }
   const visible=document.visibilityState==="visible",focused=document.hasFocus();
   const empty=!!document.querySelector('input[aria-label="Enter a name or number"]:placeholder-shown,input[placeholder="Enter a name or number"]:placeholder-shown');
   const fresh=performance.now()-seen<1800?rtc:null;
   const peers=performance.now()-peerSeen<1800?peerCount:null;
   const idle=peers===0&&panel==="closed"&&empty&&!end&&!hold&&!mute&&!ringing&&timer===null&&(!fresh||fresh.state==="closed");
   port.postMessage({peers,visible,focused,idle,byteStatsCapable:true,panel,sampledAt:Date.now(),end,hold,mute,timer,ringing,rtc:peers===1?fresh:null});
  }catch{port=null}
 }
 setInterval(sample,650);
})();
