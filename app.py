# app.py
from fastapi import FastAPI, HTTPException, Depends, Header
from pydantic import BaseModel
from typing import Any, Dict, Callable
import asyncio
import httpx
import os

app = FastAPI(title="Simple MCP Server (Python)")

# --- Simple API key auth (change before production) ---
API_KEY = os.environ.get("MCP_API_KEY", "changeme")
async def require_api_key(x_api_key: str = Header(...)):
    if x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid API key")

# --- Request/Response models ---
class InvokeRequest(BaseModel):
    tool: str
    method: str = "call"         # optional method name for multi-method tools
    params: Dict[str, Any] = {}  # arguments for the tool

class InvokeResponse(BaseModel):
    ok: bool
    result: Any = None
    error: str | None = None

# --- Tool registry ---
ToolHandler = Callable[[str, Dict[str, Any]], Any]
TOOLS: Dict[str, ToolHandler] = {}

def register_tool(name: str):
    def decorator(fn: ToolHandler):
        TOOLS[name] = fn
        return fn
    return decorator

# === Example tool: filesystem reader (reads small files) ===
@register_tool("filesystem")
async def filesystem_tool(method: str, params: Dict[str, Any]):
    """
    methods:
      - read: {path: "/path/to/file"}
      - list: {path: "/path/to/dir"}
    """
    if method == "read":
        path = params.get("path")
        if not path:
            raise ValueError("path is required")
        # simple safety: forbid absolute parent traversal (adjust for your needs)
        if ".." in path:
            raise ValueError("disallowed path")
        if not os.path.exists(path):
            raise FileNotFoundError(path)
        # limit file size reading for safety
        stat = os.stat(path)
        if stat.st_size > 200_000:  # 200 KB limit
            raise ValueError("file too large")
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()
    elif method == "list":
        path = params.get("path", ".")
        return os.listdir(path)
    else:
        raise ValueError("unknown method")

# === Example tool: http fetcher ===
@register_tool("fetch")
async def fetch_tool(method: str, params: Dict[str, Any]):
    """
    method: call (default)
    params: {url: "https://example.com", method: "GET", headers: {}, timeout: 10}
    """
    url = params.get("url")
    if not url:
        raise ValueError("url required")
    # Basic safety: forbid internal network addresses (example, you can improve)
    if url.startswith("http://127.") or url.startswith("http://localhost") or url.startswith("http://10."):
        raise ValueError("fetch to local/internal addresses disallowed")
    timeout = params.get("timeout", 10)
    method = params.get("method", "GET").upper()
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.request(method, url, headers=params.get("headers"), data=params.get("data"))
        # return lightweight object
        return {"status_code": resp.status_code, "text_snippet": resp.text[:500]}

# --- The MCP invoke endpoint ---
@app.post("/invoke", response_model=InvokeResponse, dependencies=[Depends(require_api_key)])
async def invoke(req: InvokeRequest):
    tool = req.tool
    handler = TOOLS.get(tool)
    if not handler:
        raise HTTPException(status_code=404, detail=f"Tool {tool} not found")
    try:
        result = await handler(req.method, req.params)
        return InvokeResponse(ok=True, result=result, error=None)
    except Exception as e:
        # In production, be careful not to leak sensitive traceback
        return InvokeResponse(ok=False, result=None, error=str(e))

# --- Optional: list available tools ---
@app.get("/tools", dependencies=[Depends(require_api_key)])
async def list_tools():
    return {"tools": list(TOOLS.keys())}
