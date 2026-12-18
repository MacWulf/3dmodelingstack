"""Synthetic fixture values, not copied from an actual account."""
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import tempfile
import unittest
import uuid
from mcp.types import Tool,ListToolsResult,CallToolResult
from stack3d.meshy_credits import quote,account_projection
from stack3d.remote import Remote,READ,MUTATE

def account(tier="free"):
    return {"structuredContent":{"tier":tier,"email":"synthetic@example.invalid","entitlements":{"geometry_resolutions":["standard"]}}}
def balance(amount=59,price=13):
    return {"structuredContent":{"balance":amount,"downloads":{"plan":"free","period_left":4},
            "prices":{"geometry":{"latest":price,"custom":6},"texture":{"test":{"2k":7}},
                      "text_to_3d_refine":7},"other_prices":{"check_rigging":2}}}
class QuoteTests(unittest.TestCase):
    def test_basic_and_explicit_variant(self):
        self.assertEqual(quote("text_to_3d_preview",{"prompt":"test"},account(),balance()),(13,59))
        self.assertEqual(quote("image_to_3d",{"ai_model":"custom"},account(),balance()),(13,59))
        self.assertEqual(quote("image_to_3d",{"should_texture":False},account(),balance()),(13,59))
        self.assertEqual(quote("check_rigging",{"task_id":"test"},account(),balance()),(2,59))
    def test_fail_closed(self):
        for tool,args,a,b in [
            ("text_to_3d_preview",{},account("pro"),balance()),
            ("text_to_3d_preview",{},account(),balance(1)),
            ("text_to_3d_preview",{"geometry_resolution":"4k"},account(),balance()),
            ("image_to_3d",{"unknown":"option"},account(),balance()),
            ("image_to_3d",{"ai_model":"unknown"},account(),balance()),
            ("download_model",{},account(),balance()),
            ("text_to_3d_preview",{},account(),{"structuredContent":{}}),
        ]:
            with self.subTest(tool=tool,args=args):
                with self.assertRaises(ValueError):quote(tool,args,a,b)
    def test_rig_check_is_charged(self):
        self.assertNotIn("check_rigging",READ["meshy"])
        self.assertIn("check_rigging",MUTATE["meshy"])
    def test_no_account_identifier(self):
        self.assertNotIn("email",account_projection(account()))

class LiveFake:
    def __init__(self):self.actions=[];self.amount=59;self.tier="free"
    async def list_tools(self,cursor=None):
        return ListToolsResult(tools=[Tool(name=t,inputSchema={"type":"object"}) for t in
           ("get_account","get_balance","text_to_3d_preview","check_rigging")])
    async def call_tool(self,t,args):
        if t=="get_account":return CallToolResult(content=[],structuredContent=account(self.tier)["structuredContent"])
        if t=="get_balance":return CallToolResult(content=[],structuredContent=balance(self.amount)["structuredContent"])
        self.actions.append(t)
        return CallToolResult(content=[],structuredContent={"task_id":"synthetic"})
class AutoTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.sess=LiveFake()
        @asynccontextmanager
        async def fake(provider):yield self.sess
        self.r=Remote(Path(self.tmp.name),connector=fake);self.job=str(uuid.uuid4())
    def tearDown(self):self.tmp.cleanup()
    def stage(self):
        return self.r.stage(self.job,"meshy","text_to_3d_preview",{"prompt":"test"})["id"]
    async def test_budget_and_single_submission(self):
        await self.r.enable_auto(25)
        one=self.stage()
        self.assertEqual((await self.r.execute(one))["state"],"submitted")
        self.assertEqual(self.r.status(one)["reserved_credits"],13)
        with self.assertRaises(ValueError):await self.r.execute(one)
        with self.assertRaises(ValueError):await self.r.execute(self.stage())
        self.assertEqual(self.sess.actions,["text_to_3d_preview"])
    async def test_balance_checked_live(self):
        await self.r.enable_auto(50);self.sess.amount=4
        with self.assertRaises(ValueError):await self.r.execute(self.stage())
        self.assertEqual(self.sess.actions,[])
    async def test_plan_change_blocks(self):
        await self.r.enable_auto(50);self.sess.tier="pro"
        with self.assertRaises(ValueError):await self.r.execute(self.stage())
        self.assertEqual(self.sess.actions,[])
    async def test_operator_required_and_can_revoke(self):
        with self.assertRaises(ValueError):await self.r.execute(self.stage())
        await self.r.enable_auto(50);self.r.disable_auto()
        with self.assertRaises(ValueError):await self.r.execute(self.stage())
        self.assertEqual(self.sess.actions,[])
    async def test_no_identifiers_in_policy(self):
        await self.r.enable_auto(10)
        data=self.r._auto_path().read_text()
        self.assertNotIn("email",data)
        self.assertNotIn("example.invalid",data)
if __name__=="__main__":unittest.main()
