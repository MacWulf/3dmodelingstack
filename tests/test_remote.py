import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import tempfile
import unittest
import uuid
from mcp.types import Tool, ListToolsResult, CallToolResult, TextContent
from mcp.shared.auth import OAuthToken
from stack3d.remote import Remote
from stack3d.remote_auth import Storage, ENDPOINTS
from stack3d.remote_download import result_links, allowed_host

class FakeSession:
    def __init__(self):self.calls=[];self.fail=False
    async def list_tools(self,cursor=None):
        return ListToolsResult(tools=[
            Tool(name="get_balance",inputSchema={"type":"object","additionalProperties":False}),
            Tool(name="image_to_3d",inputSchema={"type":"object","properties":{"prompt":{"type":"string"}},"required":["prompt"],"additionalProperties":False}),
            Tool(name="tripo_text_to_model",inputSchema={"type":"object","properties":{"prompt":{"type":"string"}},"required":["prompt"],"additionalProperties":False}),
            Tool(name="tripo_get_model_task",inputSchema={"type":"object"}),
            Tool(name="purchase_credits",inputSchema={"type":"object"})])
    async def call_tool(self,name,args):
        self.calls.append((name,args))
        if self.fail: raise RuntimeError("Simulated uncertain network failure")
        return CallToolResult(content=[TextContent(type="text",text='{"credits":100,"url":"https://assets.meshy.ai/a.glb?signature=synthetic"}')])

class RemoteTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.session=FakeSession()
        @asynccontextmanager
        async def fake(provider):
            self.assertIn(provider,ENDPOINTS)
            yield self.session
        self.r=Remote(self.root,connector=fake);self.job=str(uuid.uuid4())
    def tearDown(self):self.tmp.cleanup()
    def stage(self,p="meshy",tool="image_to_3d",args=None):
        return self.r.stage(self.job,p,tool,args or {"prompt":"test"})["id"]
    def approve(self,op):return self.r.approve(op,5,20,"synthetic quote",True)
    async def test_list_schema_access(self):
        t={t["name"]:t for t in await self.r.list("meshy")}
        self.assertEqual(t["purchase_credits"]["access"],"denied")
        self.assertEqual(t["image_to_3d"]["access"],"approval")
        self.assertEqual(t["get_balance"]["access"],"read")
    async def test_read_only(self):
        await self.r.read("meshy","get_balance",{})
        self.assertEqual(self.session.calls,[("get_balance",{})])
        with self.assertRaises(ValueError):await self.r.read("meshy","image_to_3d",{})
    async def test_deny_purchase_and_unknown(self):
        for tool in ("purchase_credits","unknown"):
            with self.assertRaises(ValueError): self.stage(tool=tool)
    async def test_requires_credit_approval(self):
        op=self.stage()
        with self.assertRaises(ValueError):await self.r.execute(op)
        self.assertEqual(self.session.calls,[])
    async def test_insufficient_credit_or_paid(self):
        op=self.stage()
        for credits,balance,free in [(21,20,True),(1,20,False),(-1,20,True)]:
            with self.assertRaises(ValueError):self.r.approve(op,credits,balance,"quote",free)
    async def test_execute_exactly_once_and_hide_arguments(self):
        op=self.stage();self.approve(op)
        status=await self.r.execute(op)
        self.assertEqual(status["state"],"submitted")
        self.assertNotIn("arguments",status);self.assertNotIn("result",status)
        self.assertEqual(len(self.session.calls),1)
        with self.assertRaises(ValueError):await self.r.execute(op)
        self.assertEqual(len(self.session.calls),1)
        self.assertIn("content",self.r.result(op))
    async def test_tripo_submit(self):
        op=self.stage("tripo","tripo_text_to_model");self.approve(op)
        self.assertEqual((await self.r.execute(op))["state"],"submitted")
    async def test_expired_approval(self):
        op=self.stage();self.approve(op)
        s=self.r._load(op);s["expires"]=(datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat();self.r._save(s)
        with self.assertRaises(ValueError):await self.r.execute(op)
    async def test_changed_approved_arguments(self):
        op=self.stage();self.approve(op)
        s=self.r._load(op);s["arguments"]["prompt"]="changed";self.r._save(s)
        with self.assertRaises(ValueError):await self.r.execute(op)
    async def test_no_parallel_approval(self):
        a,b=self.stage(),self.stage();self.approve(a)
        with self.assertRaises(ValueError):self.approve(b)
    async def test_uncertain_blocks_replay_and_new_approval(self):
        a,b=self.stage(),self.stage();self.approve(a);self.session.fail=True
        self.assertEqual((await self.r.execute(a))["state"],"uncertain")
        with self.assertRaises(ValueError):await self.r.execute(a)
        with self.assertRaises(ValueError):self.approve(b)
        self.r.reconcile(a,"verified history")
        self.approve(b)
    async def test_schema_checked_before_call(self):
        op=self.stage(args={"not":"supported"});self.approve(op)
        self.assertEqual((await self.r.execute(op))["state"],"uncertain")
        self.assertEqual(self.session.calls,[])
    async def test_task_read_evidence(self):
        s=await self.r.read_for_job(self.job,"tripo","tripo_get_model_task",{"id":"test"})
        self.assertEqual(s["job"],self.job)
        self.assertEqual(s["state"],"submitted")
        with self.assertRaises(ValueError):await self.r.read_for_job(self.job,"meshy","get_balance",{})
    async def test_link_extraction_and_host(self):
        r=await self.r.read("meshy","get_balance",{})
        link=result_links(r)[0]
        self.assertTrue(allowed_host("meshy",link))
        self.assertFalse(allowed_host("meshy","https://meshy.ai.evil.test/a.glb"))
        self.assertFalse(allowed_host("meshy","https://user:pass@assets.meshy.ai/a.glb"))
        self.assertFalse(allowed_host("meshy","http://assets.meshy.ai/a.glb"))
        self.assertTrue(allowed_host("tripo","https://cdn.example.test/a.glb",["cdn.example.test"]))
    async def test_token_storage_local_and_restricted(self):
        path=self.root/"test-oauth.json"
        s=Storage(path)
        # Synthetic fixture, no real login data.
        await s.set_tokens(OAuthToken(access_token="synthetic-test",token_type="Bearer"))
        self.assertEqual((await s.get_tokens()).access_token,"synthetic-test")
        if os.name!="nt":self.assertEqual(path.stat().st_mode&0o777,0o600)
        self.assertFalse((Path.cwd()/"test-oauth.json").exists())
if __name__=="__main__":unittest.main()
