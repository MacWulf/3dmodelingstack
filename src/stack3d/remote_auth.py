"""Provider-owned OAuth using the MCP SDK; credentials never live in the workspace/repo."""
import asyncio
from contextlib import asynccontextmanager
from datetime import timedelta
import json
import os
from pathlib import Path
import tempfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs
import webbrowser
import httpx
from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import OAuthClientMetadata, OAuthClientInformationFull, OAuthToken

ENDPOINTS = {"meshy":"https://mcp.meshy.ai/mcp", "tripo":"https://msapi.tripo3d.ai/mcp"}

def private_root():
    # Intentionally not configurable by the MCP caller or pointing inside the project.
    home = Path.home()
    base = Path(os.environ.get("LOCALAPPDATA", home/"AppData"/"Local")) if os.name=="nt" else home/".local"/"share"
    root = base/"3d-asset-orchestrator"
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    if os.name!="nt":
        root.chmod(0o700)
    return root

def write_private(path, data):
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix=".private-")
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            json.dump(data,f,allow_nan=False)
        if os.name!="nt":
            os.chmod(tmp,0o600)
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

class Storage:
    def __init__(self, path): self.path=path
    def _read(self):
        return json.loads(self.path.read_text(encoding="utf-8")) if self.path.is_file() else {}
    def _put(self,key,value):
        data=self._read();data[key]=value.model_dump(mode="json")
        write_private(self.path,data)
    async def get_tokens(self):
        value=self._read().get("tokens")
        return OAuthToken.model_validate(value) if value else None
    async def set_tokens(self,tokens): self._put("tokens",tokens)
    async def get_client_info(self):
        value=self._read().get("client")
        return OAuthClientInformationFull.model_validate(value) if value else None
    async def set_client_info(self,client): self._put("client",client)

class Callback:
    """Loopback-only callback. SDK validates OAuth state and performs PKCE exchange."""
    def __init__(self):
        owner=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args): pass # never log auth code or state
            def do_GET(self):
                parsed=urlparse(self.path)
                if parsed.path!="/oauth/callback":
                    self.send_error(404);return
                q=parse_qs(parsed.query)
                if "code" not in q or "state" not in q:
                    self.send_error(400,"OAuth callback missing code or state");return
                owner.result=(q["code"][0],q["state"][0])
                self.send_response(200);self.send_header("Content-Type","text/plain");self.end_headers()
                self.wfile.write(b"Authorization received. Return to your terminal.")
        self.result=None
        self.server=HTTPServer(("127.0.0.1",0),Handler)
        self.server.timeout=1
        self.uri=f"http://127.0.0.1:{self.server.server_port}/oauth/callback"
    async def redirect(self,url):
        # URL is shown only in the local terminal, never saved to work logs.
        print("Open this provider authorization URL if the browser did not open:",url,flush=True)
        webbrowser.open(url)
    async def wait(self):
        import time
        deadline=time.monotonic()+300
        while self.result is None and time.monotonic()<deadline:
            await asyncio.to_thread(self.server.handle_request)
        if self.result is None: raise TimeoutError("OAuth login timed out")
        return self.result
    def close(self): self.server.server_close()

@asynccontextmanager
async def connect(provider, interactive=False):
    if provider not in ENDPOINTS: raise ValueError("Unknown provider")
    store=Storage(private_root()/f"{provider}-oauth.json")
    callback=Callback() if interactive else None
    try:
        # Reuse the originally registered redirect URI for noninteractive sessions.
        existing=await store.get_client_info()
        if not interactive and not await store.get_tokens():
            raise RuntimeError(f"Login locally first: python -m stack3d.remote_cli login {provider}")
        if interactive:
            # Fresh dynamic registration and callback port, without exposing old tokens.
            if store.path.exists(): store.path.unlink()
            existing=None
        redirect_uris=[callback.uri] if callback else list(existing.redirect_uris or []) if existing else []
        if not redirect_uris:
            raise RuntimeError("OAuth registration missing; log in again locally")
        async def blocked_redirect(_url):
            raise RuntimeError("Interactive authorization required; run remote_cli login locally")
        async def blocked_callback():
            raise RuntimeError("Interactive authorization required")
        auth=OAuthClientProvider(ENDPOINTS[provider],
            OAuthClientMetadata(client_name="3D Asset Orchestrator", redirect_uris=redirect_uris,
                                token_endpoint_auth_method="none"),
            store,callback.redirect if callback else blocked_redirect,
            callback.wait if callback else blocked_callback)
        async with httpx.AsyncClient(auth=auth,timeout=httpx.Timeout(30,read=300),follow_redirects=False) as client:
            async with streamable_http_client(ENDPOINTS[provider],http_client=client) as (r,w,_):
                async with ClientSession(r,w,read_timeout_seconds=timedelta(seconds=300)) as session:
                    await session.initialize()
                    yield session
    finally:
        if callback: callback.close()

async def tools_for(session):
    tools=[]
    cursor=None
    while True:
        response=await session.list_tools(cursor=cursor)
        tools.extend(response.tools)
        cursor=response.nextCursor
        if not cursor: return tools
