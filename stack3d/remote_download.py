"""Download only HTTPS GLB links actually returned by a provider. No auth headers."""
import ipaddress
import json
from pathlib import Path
import re
import socket
from urllib.parse import urlparse
import httpx
from .remote_auth import private_root
from .orchestrator import glb

def result_links(value):
    links=[]
    def walk(v):
        if isinstance(v,dict):
            for x in v.values(): walk(x)
        elif isinstance(v,list):
            for x in v: walk(x)
        elif isinstance(v,str):
            if v.startswith(("{","[")):
                try: walk(json.loads(v));return
                except json.JSONDecodeError: pass
            for u in re.findall(r'https://[^\s"<>]+',v):
                u=u.rstrip(".,;)]")
                if u not in links: links.append(u)
    walk(value)
    return links

def allowed_host(provider,url,allowed=None):
    p=urlparse(url);host=p.hostname
    if p.scheme!="https" or not host or p.username or p.password or p.port not in (None,443):
        return False
    suffix={"meshy":"meshy.ai","tripo":"tripo3d.ai"}[provider]
    return host==suffix or host.endswith("."+suffix) or host in (allowed or [])

def check_public(host):
    addresses=socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
        raise ValueError("Artifact host must resolve to public addresses")

async def download(provider,url,destination,max_bytes=256*1024*1024):
    path=private_root()/"download-hosts.json"
    allowed=json.loads(path.read_text(encoding="utf-8")).get(provider,[]) if path.is_file() else []
    if not allowed_host(provider,url,allowed):
        raise ValueError("Provider link host is not approved; download manually or configure its exact public CDN host locally")
    check_public(urlparse(url).hostname)
    destination=Path(destination);tmp=destination.with_suffix(".partial")
    total=0
    try:
        async with httpx.AsyncClient(follow_redirects=False,timeout=60) as client:
            async with client.stream("GET",url) as r:
                if r.status_code!=200: raise ValueError("Provider artifact download not successful (redirects are not followed)")
                size=r.headers.get("content-length")
                if size and int(size)>max_bytes: raise ValueError("Artifact exceeds size cap")
                with tmp.open("xb") as f:
                    async for chunk in r.aiter_bytes():
                        total+=len(chunk)
                        if total>max_bytes: raise ValueError("Artifact exceeds size cap")
                        f.write(chunk)
        glb(tmp)
        if destination.exists(): raise ValueError("Artifact file already exists")
        tmp.rename(destination)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise ValueError("Download failed or invalid GLB; no signed URL was logged") from None
    return destination
