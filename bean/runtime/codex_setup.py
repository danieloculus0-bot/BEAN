"""Interactive setup of official Codex CLI. Authentication stays in Codex."""
from __future__ import annotations
import os
import shutil
import subprocess
from bean.runtime.browser_agent import codex_executable

def main():
    try:
        executable=codex_executable()
    except ValueError:
        if os.name=="nt":
            npm=shutil.which("npm.cmd")
            if not npm:
                raise RuntimeError("Install Node.js LTS first, then rerun BEAN.exe --setup-codex")
            # No interpolated arguments from the browser or model.
            subprocess.run(["cmd.exe","/d","/c",npm,"install","-g","@openai/codex"],check=True)
        else:
            npm=shutil.which("npm")
            if not npm: raise RuntimeError("Install Node.js LTS and npm first")
            subprocess.run([npm,"install","-g","@openai/codex"],check=True)
        executable=codex_executable()
    env=os.environ.copy()
    for key in ("OPENAI_API_KEY","CODEX_API_KEY","OPENAI_BASE_URL"):
        env.pop(key,None)
    subprocess.run([executable,"login"],env=env,check=True)
    subprocess.run([executable,"login","status"],env=env,check=True)
    print("Codex authentication setup complete. Start BEAN and submit a test reasoning session.")

if __name__=="__main__": main()
