"""Publish a committed BEAN branch as a draft PR using a separate gh identity."""
from __future__ import annotations
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess

def publish(workspace,repo,login,title,body,base="main"):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",repo):
        raise ValueError("Repository must be owner/name")
    if not re.fullmatch(r"[A-Za-z0-9-]+",login):
        raise ValueError("Expected contributor login required")
    cwd=Path(workspace).resolve()
    gh=shutil.which("gh");git=shutil.which("git")
    if not gh or not git: raise ValueError("Install official Git and GitHub CLI")
    env=os.environ.copy()
    for key in ("GH_TOKEN","GITHUB_TOKEN","GH_ENTERPRISE_TOKEN","GITHUB_ENTERPRISE_TOKEN"):
        env.pop(key,None)
    config=Path.home()/".bean-agent"/"github"
    config.mkdir(parents=True,exist_ok=True)
    env.update(GH_CONFIG_DIR=str(config),GH_PROMPT_DISABLED="1",GIT_TERMINAL_PROMPT="0")
    def run(args):
        p=subprocess.run(args,cwd=cwd,env=env,capture_output=True,text=True,timeout=120)
        if p.returncode: raise RuntimeError("Contributor operation failed: "+args[1])
        return p.stdout.strip()
    actual=run([gh,"api","user","--jq",".login"])
    if actual.casefold()!=login.casefold(): raise ValueError("Wrong GitHub contributor identity")
    remote=run([git,"remote","get-url","origin"])
    if remote.rstrip("/") not in ("https://github.com/"+repo,"https://github.com/"+repo+".git"):
        raise ValueError("Repository origin does not match configured HTTPS target")
    current=run([git,"branch","--show-current"])
    if not re.fullmatch(r"bean/[A-Za-z0-9][A-Za-z0-9_.-]{0,90}",current):
        raise ValueError("Only a dedicated bean/ contribution branch may be published")
    if run([git,"status","--porcelain"]): raise ValueError("Commit reviewed changes first; workspace is dirty")
    # Explicit origin and isolated gh credential helper; no force push.
    run([git,"-c","credential.helper=","-c","credential.helper=!gh auth git-credential",
         "push","https://github.com/"+repo+".git","HEAD:refs/heads/"+current])
    url=run([gh,"pr","create","--repo",repo,"--head",current,"--base",base,
             "--draft","--title",title,"--body",body])
    return {"contributor":actual,"branch":current,"draft_pr":url}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("workspace","repo","login","title","body"): p.add_argument("--"+name,required=True)
    p.add_argument("--base",default="main")
    args=p.parse_args(argv)
    print(publish(**vars(args)))

if __name__=="__main__": main()
