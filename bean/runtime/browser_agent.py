"""Local browser/API host using the existing BEAN Core journal."""
from __future__ import annotations
import argparse
from contextlib import closing
import hmac
import re
import json
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import subprocess
import threading
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from bean.voice.desktop_memory import DesktopMemory, desktop_database_path
from bean.voice.ollama import OllamaClient
from bean.voice.chat import BeanConversation
from bean.voice.persona import system_prompt
from bean.integration.reasoning_layer import BeanReasoningLayer
from bean.memory.event_logger import EventType, Source

def select_database(explicit=None):
    configured = explicit or os.environ.get("BEAN_DB_PATH")
    if configured:
        path = Path(configured).expanduser().resolve()
        if not path.is_file():
            raise ValueError("Configured Core database does not exist; restore it first")
        return path
    candidates = [Path.home()/"bean_core_data"/"bean_memory.db",
                  Path.home()/"bean_data"/"bean_memory.db", desktop_database_path()]
    existing = list(dict.fromkeys(p.resolve() for p in candidates if p.is_file()))
    if len(existing)>1:
        raise ValueError("Multiple Core databases found; set BEAN_DB_PATH explicitly")
    return existing[0] if existing else candidates[0].resolve()

def inspect_database(path):
    if path.exists():
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as conn:
            if conn.execute("PRAGMA quick_check").fetchone()[0]!="ok":
                raise ValueError("Core database integrity check failed")
            names={row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {"identity","events","sessions"}.issubset(names):
                raise ValueError("Selected file is not a BEAN Core database")
    with BeanReasoningLayer(str(path)) as core:
        return int(core.store.fetchone("SELECT COUNT(*) AS n FROM events")["n"])

def codex_executable():
    for name in ("codex.exe","codex") if os.name=="nt" else ("codex",):
        found=shutil.which(name)
        if found and not found.lower().endswith((".cmd",".bat")): return found
    if os.name=="nt":
        roots=[Path(os.environ.get("APPDATA",""))/"npm/node_modules/@openai"]
        shim=shutil.which("codex.cmd")
        if shim: roots.append(Path(shim).parent/"node_modules/@openai")
        for root in roots:
            for package in ("codex","codex-win32-x64","codex-win32-arm64"):
                for found in (root/package).glob("**/codex.exe"):
                    if found.is_file(): return str(found)
    raise ValueError("Install official Codex CLI and run codex login in a terminal")

def local_token():
    configured=os.environ.get("BEAN_LOCAL_API_TOKEN")
    if configured: return configured
    root=Path.home()/".bean-agent"
    root.mkdir(mode=0o700,exist_ok=True)
    path=root/"api.token"
    try:
        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd,"w") as f: f.write(secrets.token_urlsafe(32))
    token=path.read_text().strip()
    if len(token)<32: raise ValueError("Invalid local API credential")
    return token

class Workspace:
    def __init__(self,db,workdir):
        self.db=Path(db).resolve()
        self.workdir=Path(workdir).resolve()
        self.workdir.mkdir(parents=True,exist_ok=True)
        if self.db.is_relative_to(self.workdir):
            raise ValueError("Development workspace must be separate from Core memory")
        self.events=inspect_database(self.db)
        self.memory=DesktopMemory(self.db)
        self.jobs={}
        self.core_lock=threading.RLock()
        self.lock=threading.Lock()
        self.conversation=None
        self.session_file=self.db.parent/"browser-agent-sessions.json"
        self.job_file=self.db.parent/"browser-agent-jobs.json"
        self.sessions=json.loads(self.session_file.read_text("utf-8")) if self.session_file.exists() else {}
        if not isinstance(self.sessions,dict): raise ValueError("Invalid saved session index")
        if self.job_file.exists():
            self.jobs=json.loads(self.job_file.read_text("utf-8"))
            for job in self.jobs.values():
                if job["state"]=="running": job.update(state="failed",error="Interrupted by previous process exit")
            self.persist_jobs()
    def persist_jobs(self):
        temp=self.job_file.with_suffix(".tmp")
        temp.write_text(json.dumps(self.jobs),encoding="utf-8")
        os.replace(temp,self.job_file)
    def status(self):
        with self.lock:
            return {"runtime":"python_bean_core","database":str(self.db),
                    "events_at_boot":self.events,"workspace":str(self.workdir),
                    "codex_available":bool(shutil.which("codex") or shutil.which("codex.exe")),
                    "sessions":list(self.sessions),"active_jobs":sum(j["state"]=="running" for j in self.jobs.values())}
    def start_task(self,prompt,session=None):
        if not isinstance(prompt,str) or not 1<=len(prompt.strip())<=16000:
            raise ValueError("Task must contain 1..16000 characters")
        executable=codex_executable()
        with self.lock:
            if any(j["state"]=="running" for j in self.jobs.values()): raise ValueError("A reasoning job is already active")
            if session is not None and session not in self.sessions: raise ValueError("Unknown session")
            key=session or uuid.uuid4().hex
            job=uuid.uuid4().hex
            self.jobs[job]={"state":"running","session":key}
            self.persist_jobs()
            existing=self.sessions.get(key)
        def worker():
            args=[executable,"exec","--json","--skip-git-repo-check"]
            args.extend(["--sandbox","workspace-write"])
            if existing: args.extend(["resume",existing,"-"])
            else: args.append("-")
            try:
                env=os.environ.copy()
                for name in ("OPENAI_API_KEY","CODEX_API_KEY","OPENAI_BASE_URL","BEAN_LOCAL_API_TOKEN","GH_TOKEN","GITHUB_TOKEN"): env.pop(name,None)
                result=subprocess.run(args,input=prompt,cwd=self.workdir,text=True,encoding="utf-8",
                    errors="replace",env=env,capture_output=True,timeout=1800,check=False)
                thread_id=existing
                answers=[]
                for line in result.stdout.splitlines():
                    try: event=json.loads(line)
                    except ValueError: continue
                    if event.get("type")=="thread.started": thread_id=event.get("thread_id")
                    item=event.get("item",{})
                    if event.get("type")=="item.completed" and item.get("type")=="agent_message": answers.append(str(item.get("text","")))
                if existing and thread_id!=existing:
                    raise RuntimeError("Codex returned a different thread; resume not confirmed")
                if result.returncode or not answers or not isinstance(thread_id,str):
                    raise RuntimeError("Codex turn failed; check login, limits and CLI availability")
                with self.lock:
                    self.sessions[key]=thread_id
                    temp=self.session_file.with_suffix(".tmp")
                    temp.write_text(json.dumps(self.sessions),encoding="utf-8")
                    os.replace(temp,self.session_file)
                    self.jobs[job].update(state="completed",answer="\n\n".join(answers)[-40000:])
                    self.persist_jobs()
            except Exception as exc:
                with self.lock:
                    self.jobs[job].update(state="failed",error=str(exc)[:500])
                    self.persist_jobs()
        threading.Thread(target=worker,daemon=True).start()
        return {"job":job,"session":key,"state":"running"}
    def task_status(self,job):
        with self.lock:
            if job not in self.jobs: raise ValueError("Unknown job")
            result=dict(self.jobs[job])
            if result["state"]!="running" and "event_id" not in result:
                with BeanReasoningLayer(str(self.db)) as core:
                    event=core.record_event("External reasoning task "+result["state"],
                        event_type=EventType.OBSERVATION,source=Source.SYSTEM,subtype="browser_agent_task_v1",
                        data={"job":job,"session":result["session"],"state":result["state"],"provider":"codex","verification":"not_performed"})
                self.jobs[job]["event_id"]=event
                result["event_id"]=event
                self.persist_jobs()
            return result
    def chat(self,data):
        if self.conversation is None:
            client=OllamaClient()
            model=client.select_model(data.get("model"))
            prompt,_=system_prompt(self.db)
            self.conversation=BeanConversation(client,model,prompt)
        message=data.get("message","")
        refs=self.memory.context_for(message) if data.get("include_memory") is True else ""
        return {"answer":self.conversation.reply(message,reference_context=refs),"provider":"local_ollama"}

PAGE="""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>BEAN Workspace</title>
<style>body{background:#111715;color:#dce9dc;font:16px system-ui;max-width:960px;margin:32px auto;padding:16px}h1{color:#a3e635;letter-spacing:.12em}button,textarea,input{font:inherit;padding:10px;color:inherit;background:#202c25;border:1px solid #52614e;border-radius:6px}textarea{width:96%;min-height:110px}button{margin:4px;cursor:pointer}pre{white-space:pre-wrap;overflow-wrap:anywhere;padding:16px;background:#1a241e}section{border-bottom:1px solid #34453a;padding:12px 0}</style>
<h1>BEAN</h1><small>Local Core | Browser workspace | Independent reasoning sessions</small>
<section><button id="status">Core status</button><button id="recall">Recall notes</button><button id="remember">Remember note</button><pre id="out">Connecting...</pre></section>
<section><textarea id="prompt" placeholder="Talk to BEAN or give an engineering task"></textarea><br><label><input type="checkbox" id="memory"> Include matching local notes in local chat</label><br><button id="local">Local model chat</button><button id="new">New ChatGPT / Codex session</button><input id="session" placeholder="BEAN session ID"><button id="resume">Resume session</button><p>Install official Codex CLI and run codex login once. These sessions are separate from the ChatGPT website sidebar.</p></section><script src="/app.js"></script></html>"""
JS=r"""const $=id=>document.getElementById(id);const key=location.hash.slice(1)||sessionStorage.getItem('beanKey')||'';sessionStorage.setItem('beanKey',key);history.replaceState(null,'',location.pathname);
async function api(path,data){let r=await fetch(path,{method:data===undefined?'GET':'POST',headers:{'Authorization':'Bearer '+key,'Content-Type':'application/json'},...(data===undefined?{}:{body:JSON.stringify(data)})});let v=await r.json();if(!r.ok)throw Error(v.error||r.status);return v;}
function show(v){$('out').textContent=typeof v==='string'?v:JSON.stringify(v,null,2);}
function action(id,fn){$(id).onclick=async()=>{try{await fn()}catch(e){show(String(e))}}}
action('status',async()=>show(await api('/api/status')));
action('recall',async()=>show(await api('/api/memory/recall',{query:$('prompt').value})));
action('remember',async()=>show(await api('/api/memory/remember',{note:$('prompt').value})));
action('local',async()=>show(await api('/api/chat',{message:$('prompt').value,include_memory:$('memory').checked})));
async function task(session){let j=await api('/api/tasks',{prompt:$('prompt').value,session:session||null});$('session').value=j.session;show(j);while(j.state==='running'){await new Promise(r=>setTimeout(r,1500));j=await api('/api/task/status',{job:j.job});}show(j);}
action('new',()=>task(null));action('resume',()=>task($('session').value.trim()));api('/api/status').then(show).catch(e=>show(String(e)));"""

def make_server(workspace,port=0,token=None):
    secret=token or secrets.token_urlsafe(32)
    class Handler(BaseHTTPRequestHandler):
        def send_data(self,status,data,kind="application/json"):
            body=json.dumps(data).encode() if kind=="application/json" else data.encode()
            self.send_response(status)
            self.send_header("Content-Type",kind+"; charset=utf-8")
            self.send_header("Content-Length",str(len(body)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Content-Security-Policy","default-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)
        def dispatch(self):
            origin="http://127.0.0.1:"+str(self.server.server_port)
            if self.headers.get("Host")!=origin[7:] or self.headers.get("Origin") not in (None,origin):
                return self.send_data(403,{"error":"Local origin required"})
            if self.command=="GET" and self.path=="/": return self.send_data(200,PAGE,"text/html")
            if self.command=="GET" and self.path=="/app.js": return self.send_data(200,JS,"application/javascript")
            if not hmac.compare_digest(self.headers.get("Authorization",""),"Bearer "+secret):
                return self.send_data(401,{"error":"Local API authorization required"})
            try:
                if self.command=="GET" and self.path=="/api/status": return self.send_data(200,workspace.status())
                if self.command!="POST": return self.send_data(404,{"error":"Unknown route"})
                count=int(self.headers.get("Content-Length","0"))
                if not 0<count<=65536: raise ValueError("Invalid request size")
                data=json.loads(self.rfile.read(count))
                if not isinstance(data,dict): raise ValueError("JSON object required")
                routes={"/api/memory/remember":lambda:workspace.memory.remember(data["note"]),
                        "/api/memory/recall":lambda:workspace.memory.recall(data["query"]),
                        "/api/chat":lambda:workspace.chat(data),
                        "/api/tasks":lambda:workspace.start_task(data["prompt"],data.get("session")),
                        "/api/task/status":lambda:workspace.task_status(data["job"])}
                if self.path not in routes: return self.send_data(404,{"error":"Unknown route"})
                with workspace.core_lock:
                    result=routes[self.path]()
                return self.send_data(200,result)
            except (ValueError,KeyError,TypeError) as e: return self.send_data(400,{"error":str(e)[:500]})
            except Exception as e:
                print("BEAN API error:",type(e).__name__,flush=True)
                return self.send_data(503,{"error":"Operation failed: "+type(e).__name__})
        do_GET=dispatch
        do_POST=dispatch
    return ThreadingHTTPServer(("127.0.0.1",port),Handler),secret

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db");p.add_argument("--workspace");p.add_argument("--port",type=int,default=8767)
    p.add_argument("--no-browser",action="store_true")
    args=p.parse_args(argv)
    db=select_database(args.db)
    ws=Workspace(db,Path(args.workspace or Path.home()/"BEAN-workspace"))
    server,token=make_server(ws,args.port,local_token())
    address="http://127.0.0.1:"+str(server.server_port)
    print("BEAN workspace:",address,"Core:",db,flush=True)
    print("Keep this terminal open. Ctrl+C stops the workspace.",flush=True)
    if not args.no_browser: webbrowser.open(address+"/#"+token)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()

if __name__=="__main__": main()
