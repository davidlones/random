(()=>{
 const Peer=window.RTCPeerConnection;
 if(!Peer)return;
 const peers=new Set();
 window.RTCPeerConnection=new Proxy(Peer,{construct(target,args,newTarget){
  const p=Reflect.construct(target,args,newTarget);
  peers.add(p);
  p.addEventListener("connectionstatechange",()=>{if(p.connectionState==="closed"||p.connectionState==="failed")peers.delete(p)});
  return p;
 }});
 let busy=false;
 setInterval(async()=>{
  window.postMessage({solEarlyPeerCount:peers.size},location.origin);
  if(busy||peers.size!==1)return;
  busy=true;
  try{
   const pc=peers.values().next().value;
   const stats=await pc.getStats();
   const msg={statsAt:Date.now(),state:pc.connectionState,audioIn:0,audioOut:0,txLevel:0,rxLevel:0};
   stats.forEach(r=>{
    if(r.kind!=="audio"&&r.mediaType!=="audio")return;
    if(r.type==="inbound-rtp"){
     msg.audioIn+=r.packetsReceived||0;msg.rxLevel=Math.max(msg.rxLevel,r.audioLevel||0);
     if(Number.isSafeInteger(r.bytesReceived))msg.bytesIn=(msg.bytesIn??0)+r.bytesReceived;
    }
    if(r.type==="outbound-rtp"){
     msg.audioOut+=r.packetsSent||0;
     if(Number.isSafeInteger(r.bytesSent))msg.bytesOut=(msg.bytesOut??0)+r.bytesSent;
    }
    if(r.type==="media-source")msg.txLevel=Math.max(msg.txLevel,r.audioLevel||0);
   });
   window.postMessage({solEarlyStats:msg},location.origin);
  }catch{}finally{busy=false}
 },450);
})();
