"""Local operator interface for OAuth and free-credit confirmation."""
import argparse
import asyncio
import json
from .remote_auth import connect, tools_for, private_root
from .remote import Remote, ENDPOINTS
from .meshy_credits import account_projection, structured, quote

async def login(provider):
    async with connect(provider,interactive=True) as session:
        tools=await tools_for(session)
        print(f"Connected to {provider}: {len(tools)} tools")
        for t in tools: print(t.name)

def main():
    parser=argparse.ArgumentParser(description="Local-only remote MCP authorization and credit approval")
    sub=parser.add_subparsers(dest="cmd",required=True)
    for name in ("login","logout","tools","account"):
        p=sub.add_parser(name);p.add_argument("provider",choices=ENDPOINTS)
    p=sub.add_parser("inspect");p.add_argument("operation")
    p=sub.add_parser("approve");p.add_argument("operation")
    p=sub.add_parser("reconcile");p.add_argument("operation")
    p=sub.add_parser("enable-meshy-auto");p.add_argument("credits",type=int)
    sub.add_parser("disable-meshy-auto")
    sub.add_parser("verify-meshy")
    a=parser.parse_args()
    remote=Remote()
    if a.cmd=="login":
        if a.provider=="meshy":remote.disable_auto()
        asyncio.run(login(a.provider))
    elif a.cmd=="logout":
        if a.provider=="meshy":remote.disable_auto()
        (private_root()/f"{a.provider}-oauth.json").unlink(missing_ok=True)
        print("Local credentials removed; revoke the authorized app on the provider website if desired.")
    elif a.cmd=="tools":
        print(json.dumps(asyncio.run(remote.list(a.provider)),indent=2))
    elif a.cmd=="account":
        if a.provider=="meshy":
            print(json.dumps(account_projection(asyncio.run(remote.read(a.provider,"get_account",{}))),indent=2))
            b=structured(asyncio.run(remote.read(a.provider,"get_balance",{})))
            print(json.dumps({k:b[k] for k in ("balance","downloads","prices","other_prices") if k in b},indent=2))
        else:
            print("Check Free plan and live remaining Studio credits at https://studio.tripo3d.ai/ (Membership / Usage History).")
    elif a.cmd=="verify-meshy":
        async def verify():
            account=await remote.read("meshy","get_account",{})
            balance=await remote.read("meshy","get_balance",{})
            live={t["name"] for t in await remote.list("meshy")}
            checks={}
            for tool,args in (("text_to_3d_preview",{"prompt":"verification only"}),
                              ("image_to_3d",{"should_texture":True}),
                              ("check_rigging",{"task_id":"verification only"})):
                if tool in live:
                    try:checks[tool]=quote(tool,args,account,balance)[0]
                    except ValueError:checks[tool]="blocked"
            return {"tier":account_projection(account).get("tier"),"live_tools":len(live),
                    "balance":structured(balance).get("balance"),"quotes":checks,
                    "credit_consuming_calls":0}
        print(json.dumps(asyncio.run(verify()),indent=2))
    elif a.cmd=="enable-meshy-auto":
        confirm=input("Authorize a bounded free-credit allowance only (type FREE): ")
        if confirm!="FREE":raise SystemExit("Not approved.")
        print(asyncio.run(remote.enable_auto(a.credits)))
    elif a.cmd=="disable-meshy-auto":
        remote.disable_auto();print("Automatic free-credit allowance disabled.")
    elif a.cmd=="inspect":
        s=remote._load(a.operation)
        print(json.dumps({k:s[k] for k in ("provider","tool","arguments","state","digest")},indent=2))
    elif a.cmd=="approve":
        s=remote._load(a.operation)
        print("Exact operation (never approve an unknown price):")
        print(json.dumps({k:s[k] for k in ("provider","tool","arguments","digest")},indent=2))
        confirm=input("Confirm this is a Free account, no paid billing, and you checked current plan/price (type FREE): ")
        if confirm!="FREE": raise SystemExit("Not approved.")
        balance=int(input("Current verified free credit balance: "))
        cost=int(input("Maximum exact credits for these arguments, from the official quote: "))
        source=input("Quote evidence/source: ")
        print(remote.approve(a.operation,cost,balance,source,True))
    elif a.cmd=="reconcile":
        note=input("Verified task history / credit reconciliation: ")
        print(remote.reconcile(a.operation,note))

if __name__=="__main__":main()
