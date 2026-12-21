"""SOL Early offline rehearsal. No network transport."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time
from core import Simulation, explicit_number, recognize

ROOT=Path(__file__).resolve().parent
HOME=Path(os.getenv("EARLY_DEMO_HOME",Path.home()/".local/state/sol-early-demo"))
VERSION="0.1.0a2"

def load():
    config=json.loads((ROOT/"examples/session.json").read_text())
    if config["provider"]!="simulation" or not isinstance(config["contacts"],dict):
        raise ValueError("simulation configuration required")
    if config["contacts"].get("river")=="reserved-example":
        config["contacts"]["river"]="+1"+"202"+"555"+"0112"
    return config

def prepare(target,immediate=False):
    number=explicit_number(target)
    source="number" if number else "contact"
    if not number:
        number=explicit_number(load()["contacts"].get(target.casefold()))
    if not number:
        raise ValueError("unknown or unsupported destination")
    return dict(masked="***"+number[-4:],source=source,intent="human_directed" if immediate else "draft",
                authorized=False,provider="simulation",dialAttempts=0)

def connect():
    HOME.mkdir(mode=0o700,parents=True,exist_ok=True)
    db=sqlite3.connect(HOME/"demo.sqlite3",timeout=3)
    db.execute("CREATE TABLE IF NOT EXISTS rehearsal(request TEXT PRIMARY KEY, revision INTEGER, body TEXT)")
    return db

def perform(action,request="example",revision=None):
    if not request.isascii() or not request.isalnum() or len(request)>40:
        raise ValueError("use a short alphanumeric rehearsal name")
    config=load()
    transport=Simulation(config["frames"])
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row=db.execute("SELECT revision,body FROM rehearsal WHERE request=?",(request,)).fetchone()
        if action=="demo" and not row:
            states=[recognize(frame)[0] for frame in transport.events()]
            data=dict(request=request,revision=1,control="assisted",states=states,transcript=config["transcript"],
                      pending=config["pending"],dialAttempts=0,simulated=True,transmissionVerified=False)
            db.execute("INSERT INTO rehearsal VALUES(?,1,?)",(request,json.dumps(data)))
            return data
        if not row:
            raise ValueError("start with demo")
        current,body=row
        data=json.loads(body)
        if action in ("demo","status"):
            return data
        if revision!=current or data["control"]=="ended":
            raise ValueError("stale or closed rehearsal")
        if not transport.control(action)["executed"]:
            raise ValueError("unsupported action")
        data.update(control={"hold":"paused","resume":"assisted","takeover":"owner","end":"ended"}[action],revision=current+1)
        db.execute("UPDATE rehearsal SET revision=?,body=? WHERE request=?",(current+1,json.dumps(data),request))
        return data

def desktop(request):
    import tkinter as tk
    from tkinter import ttk
    root=tk.Tk()
    root.title("SOL Early | Offline rehearsal")
    root.geometry("760x490")
    root.minsize(640,420)
    root.configure(bg="#f3f7f6")
    tk.Label(root,text="SOL Early     /     Rehearsal",bg="#133746",fg="white",font=("Sans",18,"bold"),anchor="w",padx=24,pady=14).pack(fill="x")
    state=tk.StringVar()
    tk.Label(root,textvariable=state,bg="#f3f7f6",fg="#146151",font=("Sans",12,"bold"),anchor="w",padx=24,pady=14).pack(fill="x")
    body=tk.Text(root,wrap="word",font=("Sans",13),height=8,padx=14,pady=12,relief="flat",spacing3=8)
    bar=ttk.Frame(root)
    bar.pack(side="bottom",pady=18)
    body.pack(fill="both",expand=True,padx=24)
    current=perform("demo",request)
    def update(action="status"):
        try:
            current.update(perform(action,request,current["revision"]))
        except ValueError as error:
            state.set(str(error)+"  •  Refresh to review")
            return
        state.set("Simulation only    /    "+current["control"].upper()+"    /    Revision "+str(current["revision"]))
        body.configure(state="normal")
        body.delete("1.0","end")
        body.insert("end","\n".join(current["transcript"])+"\n\nAwaiting your decision\n"+current["pending"])
        body.configure(state="disabled")
    for label,action in [("Refresh","status"),("Pause","hold"),("Take over","takeover"),("Resume","resume"),("End","end")]:
        button=ttk.Button(bar,text=label,command=lambda value=action:update(value))
        button.pack(side="left",padx=3)
        root.bind("<Alt-"+("u" if action=="resume" else label[0].lower())+">",lambda event,value=action:update(value))
    update()
    root.mainloop()

def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser()
    parser.add_argument("action",choices="doctor demo status prepare desktop hold resume takeover end speech service".split())
    parser.add_argument("--request",default="example")
    parser.add_argument("--revision",type=int)
    parser.add_argument("--target",default="river")
    parser.add_argument("--immediate",action="store_true")
    args=parser.parse_args()
    if args.action=="desktop":
        return desktop(args.request)
    if args.action=="prepare":
        result=prepare(args.target,args.immediate)
    elif args.action=="doctor":
        result=dict(version=VERSION,provider=load()["provider"],tools={key:bool(shutil.which(key)) for key in ["pactl","wpctl","espeak"]})
    elif args.action=="speech":
        HOME.mkdir(mode=0o700,parents=True,exist_ok=True)
        subprocess.run(["espeak","-w",str(HOME/"example.wav"),load()["transcript"][0]],check=True)
        result=dict(rendered=True,played=False)
    elif args.action=="service":
        initialized=False
        while True:
            snapshot=perform("status" if initialized else "demo",args.request)
            print(json.dumps({"revision":snapshot["revision"],"control":snapshot["control"]}),flush=True)
            initialized=True
            time.sleep(30)
    else:
        result=perform(args.action,args.request,args.revision)
    print(json.dumps(result))

if __name__=="__main__":
    try:
        main()
    except (ValueError,OSError,sqlite3.Error,subprocess.CalledProcessError) as error:
        print(json.dumps(dict(error=str(error))),file=sys.stderr)
        sys.exit(1)
