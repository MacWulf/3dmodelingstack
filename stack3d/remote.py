"""Authenticated remote MCP bridge with explicit, one-use free-credit approvals.

Unknown operations are denied; no payment, subscription, top-up or developer API
is exposed. Since live plan/price schemas vary, approvals are issued by the local
operator, not by the AI tool caller. Remote results stay in private local storage.
"""
import asyncio
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
import uuid
import hashlib
from threading import RLock
import jsonschema
from .remote_auth import connect, tools_for, private_root, write_private, ENDPOINTS
from .meshy_credits import quote, account_projection

READ={
 "meshy": {"get_balance","get_account","get_task","list_tasks","list_animations"},
 "tripo": {"tripo_get_model_task","tripo_get_model_task_progress","tripo_get_model_task_by_idempotency_key",
           "tripo_get_image_task_by_idempotency_key","tripo_list_model_tasks","tripo_list_active_model_tasks",
           "tripo_list_model_assets","tripo_get_model_asset","tripo_list_image_assets","tripo_get_image_asset",
           "tripo_list_model_exports","tripo_get_model_export","tripo_list_motion_assets","tripo_get_motion_asset"},
}
MUTATE={
 "meshy": {"text_to_3d_preview","text_to_3d_refine","image_to_3d","multi_image_to_3d",
           "texture_model","remesh_model","check_rigging","rig_model","animate_model","text_to_motion","download_model"},
 "tripo": {"tripo_text_to_model","tripo_image_to_model","tripo_multiview_to_model","tripo_smart_low_poly_model",
           "tripo_segment_model","tripo_complete_model","tripo_uv_unwrap","tripo_texture_model",
           "tripo_texture_upscale","tripo_generate_pbr","tripo_rig_model","tripo_text_to_motion",
           "tripo_retarget_model","tripo_export_model","tripo_import_model","tripo_copy_model",
           "tripo_create_image_upload_grant","tripo_create_model_upload_grant"},
}

def now(): return datetime.now(timezone.utc)
def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

class Remote:
    def __init__(self, root=None, connector=connect):
        self.root=Path(root) if root is not None else private_root()/"operations"
        self.root.mkdir(mode=0o700,parents=True,exist_ok=True)
        self.connector=connector
        self.lock=RLock()
        self.auto_lock=asyncio.Lock()
    def _path(self,op): return self.root/(str(uuid.UUID(op))+".json")
    def _load(self,op): return json.loads(self._path(op).read_text(encoding="utf-8"))
    def _save(self,s): write_private(self._path(s["id"]),s)
    def status(self,op):
        # Intentionally excludes arguments, authorization details and signed result URLs.
        s=self._load(op)
        return {k:s[k] for k in ("id","job","provider","tool","state","created","reserved_credits") if k in s}
    async def list(self,provider):
        if provider not in ENDPOINTS: raise ValueError("Unknown provider")
        async with self.connector(provider) as sess:
            return [{"name":t.name,"description":t.description,"input_schema":t.inputSchema,
                     "access":"read" if t.name in READ[provider] else "approval" if t.name in MUTATE[provider] else "denied"}
                     for t in await tools_for(sess)]
    async def _invoke(self,provider,tool,args):
        async with self.connector(provider) as sess:
            discovered={t.name:t for t in await tools_for(sess)}
            if tool not in discovered: raise ValueError("Tool not present in live schema")
            jsonschema.validate(args,discovered[tool].inputSchema)
            r=await sess.call_tool(tool,args)
            if r.isError: raise RuntimeError("Remote tool returned an error; inspect provider account/task history")
            return r.model_dump(mode="json",exclude_none=True)
    async def read(self,provider,tool,args):
        if tool not in READ.get(provider,set()): raise ValueError("Not an allowlisted read tool")
        return await self._invoke(provider,tool,args)
    async def read_for_job(self,job,provider,tool,args):
        if tool in {"get_account","get_balance"}:
            raise ValueError("Account data is not stored as asset evidence")
        result=await self.read(provider,tool,args)
        s={"id":str(uuid.uuid4()),"job":str(uuid.UUID(job)),"provider":provider,"tool":tool,
           "state":"submitted","created":now().isoformat(),"result":result}
        self._save(s)
        return self.status(s["id"])
    def stage(self,job,provider,tool,args):
        if tool not in MUTATE.get(provider,set()): raise ValueError("Not an allowlisted remote operation")
        if not isinstance(args,dict): raise ValueError("Arguments must be an object")
        s={"id":str(uuid.uuid4()),"job":str(uuid.UUID(job)),"provider":provider,"tool":tool,"arguments":args,
           "digest":digest([provider,tool,args]),"state":"awaiting_approval","created":now().isoformat()}
        self._save(s)
        return self.status(s["id"])
    def approve(self,op,credits,verified_free_balance,quote_source,free_account):
        """Called only by local CLI, not an MCP-exposed agent tool."""
        with self.lock:
            s=self._load(op)
            if s["state"]!="awaiting_approval": raise ValueError("Not awaiting approval")
            if free_account is not True or type(credits)is not int or type(verified_free_balance)is not int or not 0<=credits<=verified_free_balance or not quote_source.strip():
                raise ValueError("Verified Free plan, current balance and exact credit quote required")
            # Refuse overlapping outstanding approvals for this provider: they could double-spend a snapshot.
            for path in self.root.glob("*.json"):
                other=json.loads(path.read_text(encoding="utf-8"))
                if other["id"]==s["id"] or other["provider"]!=s["provider"]: continue
                if other["state"] in {"executing","uncertain"} or (other["state"]=="approved" and datetime.fromisoformat(other["expires"])>now()):
                    raise ValueError("Another operation is approved or unresolved; reconcile first")
            s.update(state="approved",reserved_credits=credits,verified_free_balance=verified_free_balance,
                     quote_source=quote_source,expires=(now()+timedelta(minutes=15)).isoformat())
            self._save(s);return self.status(op)
    def _auto_path(self): return self.root/"policy"/"meshy-auto.json"
    def disable_auto(self): self._auto_path().unlink(missing_ok=True)
    async def enable_auto(self,limit):
        """Local operator opt-in, not exposed to the AI. No personal identifiers stored."""
        if type(limit) is not int or limit<=0:
            raise ValueError("Positive bounded credit allowance required")
        account=await self.read("meshy","get_account",{})
        balance=await self.read("meshy","get_balance",{})
        from .meshy_credits import structured,nonnegative_int
        a,b=structured(account),structured(balance)
        if a.get("tier")!="free" or b.get("downloads",{}).get("plan")!="free" or limit>nonnegative_int(b.get("balance")):
            raise ValueError("Free plan and sufficient live credits required")
        with self.lock:
            if self._auto_path().exists():
                raise ValueError("Existing allowance must be explicitly disabled first")
            write_private(self._auto_path(),{"id":str(uuid.uuid4()),"limit":limit,"created":now().isoformat()})
        return {"enabled":True,"limit":limit}

    async def auto_approve(self,op):
        # Serialize live checks and persisted reservations in this single operator server.
        async with self.auto_lock:
            s=self._load(op)
            if s["state"]!="awaiting_approval" or s["provider"]!="meshy":
                raise ValueError("Only awaiting Meshy operations can use auto policy")
            if not self._auto_path().is_file():
                raise ValueError("Fresh local credit approval or enabled Meshy allowance required")
            policy=json.loads(self._auto_path().read_text(encoding="utf-8"))
            account=await self.read("meshy","get_account",{})
            balance=await self.read("meshy","get_balance",{})
            cost,available=quote(s["tool"],s["arguments"],account,balance)
            with self.lock:
                if not self._auto_path().is_file() or json.loads(self._auto_path().read_text())!=policy:
                    raise ValueError("Local allowance changed during quote")
                spent=0
                for path in self.root.glob("*.json"):
                    item=json.loads(path.read_text(encoding="utf-8"))
                    if item.get("auto_policy")==policy["id"]:
                        spent+=item.get("reserved_credits",0)
                if cost>policy["limit"]-spent:
                    raise ValueError("Local Meshy allowance exhausted")
                self.approve(op,cost,available,"Live authenticated Meshy get_balance structured pricing",True)
                approved=self._load(op)
                approved["auto_policy"]=policy["id"]
                self._save(approved)

    async def execute(self,op):
        first=self._load(op)
        if first["state"]=="awaiting_approval" and first["provider"]=="meshy" and self._auto_path().is_file():
            await self.auto_approve(op)
        pending=self._load(op)
        if pending.get("auto_policy") and pending["state"]=="approved":
            if not self._auto_path().is_file() or json.loads(self._auto_path().read_text())["id"]!=pending["auto_policy"]:
                raise ValueError("Local auto allowance revoked")
            account=await self.read("meshy","get_account",{})
            balance=await self.read("meshy","get_balance",{})
            amount,_=quote(pending["tool"],pending["arguments"],account,balance)
            if amount!=pending["reserved_credits"]:
                raise ValueError("Live price changed after reservation; no submission")
        with self.lock:
            s=self._load(op)
            if s["state"]!="approved" or datetime.fromisoformat(s["expires"])<=now():
                raise ValueError("Fresh local credit approval required")
            if s["digest"]!=digest([s["provider"],s["tool"],s["arguments"]]):
                raise ValueError("Arguments changed after approval")
            # Mark before the outbound request. No blind retry on uncertain outcome.
            s["state"]="executing";self._save(s)
        try:
            result=await self._invoke(s["provider"],s["tool"],s["arguments"])
        except Exception:
            s["state"]="uncertain";self._save(s)
            return self.status(op)
        s.update(state="submitted",result=result);self._save(s)
        return self.status(op)
    def result(self,op):
        s=self._load(op)
        if s["state"]!="submitted": raise ValueError("No verified response")
        return s["result"]
    def reconcile(self,op,note):
        """Local operator confirms task history; never repeats the old request."""
        s=self._load(op)
        if s["state"] not in {"uncertain","executing"} or not note.strip(): raise ValueError("Reconciliation required")
        s.update(state="reconciled",reconciliation=note);self._save(s)
        return self.status(op)
