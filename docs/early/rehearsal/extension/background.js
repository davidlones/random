const observers=new Set();
chrome.runtime.onConnect.addListener(tab=>{
 if(tab.name!=="phone-stats"||tab.sender?.id!==chrome.runtime.id||tab.sender.frameId!==0||new URL(tab.sender.url).origin!=="https://voice.google.com")return;
 observers.add(tab);
 let host=null;
 tab.onMessage.addListener(m=>{
  if(!host){
   host=chrome.runtime.connectNative("org.solearly.telemetry");
   host.onDisconnect.addListener(()=>{void chrome.runtime.lastError;host=null});
  }
  host.postMessage({...m,observers:observers.size,version:chrome.runtime.getManifest().version});
 });
 tab.onDisconnect.addListener(()=>{observers.delete(tab);host?.disconnect()});
});
