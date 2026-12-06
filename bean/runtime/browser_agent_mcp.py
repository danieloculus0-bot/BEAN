"""Owner-local MCP bridge to the existing running BEAN HTTP workspace.

Run BEAN.exe --mcp or python -m bean.runtime.browser_agent_mcp in a separate
terminal. Connect ChatGPT using an authorized secure MCP tunnel to this loopback
endpoint. Never expose this local MCP endpoint to the public network.
"""
from __future__ import annotations
import json
import os
from typing import Any
from urllib.request import Request, build_opener, ProxyHandler
from mcp.server import MCPServer
from mcp.types import ToolAnnotations
from bean.runtime.browser_agent import local_token

mcp=MCPServer("bean-local-agent",version="0.2.0",
    instructions="Call the actual owner-local BEAN Core through its HTTP API. Task results are provider output, not verified learning. Keep private notes local unless the owner requests recall. No arbitrary shell endpoint.")
READ=ToolAnnotations(readOnlyHint=True,destructiveHint=False,idempotentHint=True,openWorldHint=False)
WRITE=ToolAnnotations(readOnlyHint=False,destructiveHint=False,idempotentHint=False,openWorldHint=True)

def call(path, payload=None):
    port=int(os.environ.get("BEAN_API_PORT","8767"))
    req=Request("http://127.0.0.1:"+str(port)+path,
                data=None if payload is None else json.dumps(payload).encode(),
                headers={"Authorization":"Bearer "+local_token(),"Content-Type":"application/json"})
    with build_opener(ProxyHandler({})).open(req,timeout=30) as response:
        raw=response.read(2000001)
    if len(raw)>2000000: raise ValueError("BEAN response exceeded size limit")
    return json.loads(raw)

@mcp.tool(structured_output=True,annotations=READ)
def bean_core_status() -> dict[str, Any]:
    """Report the current local Core and reasoning-session state."""
    return call("/api/status")

@mcp.tool(structured_output=True,annotations=READ)
def bean_core_recall(query:str) -> dict[str, Any]:
    """Recall matching explicit notes from the actual local BEAN journal."""
    return {"matches":call("/api/memory/recall",{"query":query})}

@mcp.tool(structured_output=True,annotations=WRITE)
def bean_core_remember(note:str) -> dict[str, Any]:
    """Save an explicit owner-requested note, with unverified provenance."""
    return call("/api/memory/remember",{"note":note})

@mcp.tool(structured_output=True,annotations=WRITE)
def bean_reasoning_task(prompt:str,session:str|None=None) -> dict[str, Any]:
    """Submit an authorized Codex reasoning/development task in BEAN's workspace."""
    return call("/api/tasks",{"prompt":prompt,"session":session})

@mcp.tool(structured_output=True,annotations=ToolAnnotations(readOnlyHint=False,destructiveHint=False,idempotentHint=True,openWorldHint=False))
def bean_reasoning_result(job:str) -> dict[str, Any]:
    """Read an actual task result; register terminal receipt in the Core journal."""
    return call("/api/task/status",{"job":job})

def main():
    port=int(os.environ.get("BEAN_AGENT_MCP_PORT","8768"))
    print("BEAN MCP bridge: http://127.0.0.1:"+str(port)+"/mcp",flush=True)
    mcp.run(transport="streamable-http",host="127.0.0.1",port=port,
        stateless_http=True,json_response=True,max_request_body_size=65536)

if __name__=="__main__": main()
