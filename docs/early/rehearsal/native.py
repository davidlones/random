#!/usr/bin/python3
"""Receive only bounded, numeric browser telemetry. No command channel."""
import json,struct,sys,os,time,tempfile
from pathlib import Path
os.umask(0o077)
root=Path.home()/'.local/state/sol-early-demo'
def clean(m):
 d={k:m.get(k) is True for k in ['end','hold','mute','ringing']}
 timer=m.get('timer')
 d['timer']=timer if type(timer)==int and 0<=timer<=3600 else None
 r=m.get('rtc')
 if isinstance(r,dict) and r.get('state') in ['new','connecting','connected','disconnected','failed','closed']:
  nums={k:r[k] for k in ('audioIn','audioOut','rxLevel','txLevel') if type(r.get(k)) in (int,float) and 0<=r[k]<1e12}
  if len(nums)==4:
   for k in ('statsAt','bytesIn','bytesOut'):
    if type(r.get(k))==int and 0<=r[k]<10**15:nums[k]=r[k]
   d['rtc']=dict(nums,state=r['state'],available=True)
 if m.get("version") in ("1.0.0","1.1.0","1.2.0"):d["version"]=m["version"]
 now=int(time.time()*1000)
 d['panel']='indeterminate'
 if m.get("byteStatsCapable") is True:d["byteStatsCapable"]=True
 if m.get('version') in ('1.1.0','1.2.0') and type(m.get('sampledAt'))==int and 0<=now-m['sampledAt']<1200:
  d['sampledAt']=m['sampledAt']
  if m.get('panel') in ('open','closed'):d['panel']=m['panel']
 if d.get('version')=='1.2.0':
  count=m.get('observers')
  peers=m.get('peers')
  d['peers']=peers if type(peers)==int and 0<=peers<=200 else None
  d['observers']=count if type(count)==int and 0<count<=200 else None
  d['observation']='unobservable'
  if 'sampledAt' not in d or d['observers']!=1:
   d['panel']='indeterminate'
  elif m.get('visible') is False or m.get('focused') is False:
   d.update(panel='indeterminate',observation='inactive')
  elif m.get('visible') is True and m.get('focused') is True and d['panel']!='indeterminate':
   idle=m.get('idle') is True and d['panel']=='closed' and not any(d[k] for k in ('end','hold','mute','ringing')) and d['timer'] is None and d.get('rtc',{}).get('state','closed')=='closed'
   d['observation']='idle' if idle and d['peers']==0 else 'observable'
  else:d['panel']='indeterminate'
 return dict(d,atMs=int(time.time()*1000))
if __name__=='__main__':
 root.mkdir(mode=0o700,parents=True,exist_ok=True)
 while header:=sys.stdin.buffer.read(4):
  size,=struct.unpack('=I',header)
  if size>2048:break
  msg=clean(json.loads(sys.stdin.buffer.read(size)))
  with tempfile.NamedTemporaryFile(mode='w',dir=root,delete=False) as f:json.dump(msg,f)
  os.replace(f.name,root/'telemetry.json')
