"""Real MCP handshake and round trip against an isolated Core database."""
import asyncio
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from bean.runtime.browser_agent import Workspace, make_server

async def exercise(port):
    async with streamable_http_client(f"http://127.0.0.1:{port}/mcp") as (read,write):
        async with ClientSession(read,write) as client:
            await client.initialize()
            available=await client.list_tools()
            assert "bean_core_status" in {x.name for x in available.tools}
            status=await client.call_tool("bean_core_status",{})
            assert not status.is_error and status.structured_content["runtime"]=="python_bean_core"
            note=await client.call_tool("bean_core_remember",{"note":"MCP fixture tungsten 9281"})
            assert not note.is_error,note.content
            recall=await client.call_tool("bean_core_recall",{"query":"tungsten"})
            assert not recall.is_error and recall.structured_content["matches"][0]["id"]==note.structured_content["id"]

def main():
    with tempfile.TemporaryDirectory() as directory:
        root=Path(directory)
        ws=Workspace(root/"data"/"memory.db",root/"work")
        server,token=make_server(ws)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        env=os.environ.copy()
        env.update(BEAN_LOCAL_API_TOKEN=token,BEAN_API_PORT=str(server.server_port),BEAN_AGENT_MCP_PORT=str(port))
        exe=os.environ.get("BEAN_INSTALLED_EXE")
        command=[exe,"--mcp"] if exe else [sys.executable,"-m","bean.runtime.browser_agent_mcp"]
        proc=subprocess.Popen(command,env=env)
        try:
            for _ in range(120):
                if proc.poll() is not None: raise RuntimeError("MCP process exited")
                try:
                    with socket.create_connection(("127.0.0.1",port),timeout=0.3): break
                except OSError: time.sleep(.25)
            else: raise TimeoutError("MCP endpoint unavailable")
            asyncio.run(exercise(port))
            print("PASS live MCP-to-local-Core round trip")
        finally:
            if proc.poll() is None: proc.terminate()
            proc.wait(timeout=10)
            server.shutdown();server.server_close();thread.join()
if __name__=="__main__": main()
