"""Real Blender, stdio and detached queue. Decisions are synthetic test assertions."""
import asyncio
import json
import shutil
import struct
import subprocess
import tempfile
import time
from pathlib import Path

from queue_smoke import connect
from stack3d.platform import catalog,cli,flow
from stack3d.platform.queue import plan,store
from stack3d.storage import atomic,read,digest


async def run(root):
    cli.init(root)
    blender=shutil.which("blender")
    atomic(root/"settings.json",{"previews":False,"blender":blender})
    folder=root/"imports"
    await asyncio.to_thread(subprocess.run,[blender,"-b","--factory-startup","--python-exit-code","1","--python",
                   str(Path(__file__).parent/"native/parts_smoke.py"),"--","tangent-glasses",str(folder)],check=True,capture_output=True)
    (folder/"bad.glb").write_bytes(b"bad")
    raw=bytearray((folder/"glasses.glb").read_bytes()); length=struct.unpack_from('<I',raw,12)[0]; doc=json.loads(raw[20:20+length])
    accessor=doc["accessors"][doc["meshes"][0]["primitives"][0]["attributes"]["TANGENT"]]
    view=doc["bufferViews"][accessor["bufferView"]]; offset=length+28+view.get("byteOffset",0)+accessor.get("byteOffset",0)
    for i in range(accessor["count"]):
        addr=offset+i*view.get("byteStride",16)+12
        w=struct.unpack_from('<f',raw,addr)[0]; struct.pack_into('<f',raw,addr,-w)
    (folder/"changed-tangent.glb").write_bytes(raw)
    fit=read(catalog.BASE/"resources/templates/fit.template.json")
    placement=fit["placements"]["glasses"]
    placement["target"]=[[-.07,-.12,1.8],[.07,-.12,1.8],[0,-.12,1.828]]
    spec={"bounds":[[-1,-1,.07],[1,1,1]],"joins":[[0,0,-.16]],"tolerance":.005}
    patch=dict(spec,method="patch",remove=True,color=[.7,.2,.2])
    async with connect(root) as call:
        job=(await call("create_project",brief="Synthetic glasses repair",source_file="body.glb",source="mesh",
                        target="mesh",parts=["glasses"],max_attempts=7))["id"]
        await call("approve_project",job=job)
        q={"name":"parts"}
        await call("queue_create",**q)
        await call("queue_plan",**q,job=job,inputs={"0":{"file":"glasses.glb"},"1":{"fit":{"placements":{"glasses":placement}}}})
        task=job+":0"
        await call("queue_update",**q,task=task,changes={"repairs":[patch]})
        await call("queue_resume",**q)
        async def wait(index,state,n):
            for _ in range(90):
                status=await call("queue_status",**q)
                tasks=status["queues"]["parts"]["tasks"]
                t=tasks[index]
                if t["state"]==state and t.get("attempt")==n:
                    assert all(x["state"]=="queued" for x in tasks[index+1:])
                    print(index,state,n,flush=True)
                    return flow.load(root,job)["history"][n-1]
                if t["state"]=="failed" and state!="failed":
                    raise RuntimeError((t,Path(flow.load(root,job)["history"][-1]["log"]).read_text(errors="replace")[-1400:]))
                await call("queue_wait",**q,after=status["cursor"],timeout=1)
            raise AssertionError(tasks)
        async def review(n,decision,**kw):
            return await call("review_step",job=job,attempt=n,decision=decision,findings="Synthetic fixture",**kw)
        first=await wait(0,"review",1)
        await review(1,"revise")
        second=await wait(0,"review",2)
        assert second["repair_source"]==1
        report=read(Path(second["files"]["patch_report"]))
        assert report["unchanged_triangles"]>0 and report["sha256"]==second["digests"]["piece"]
        assert report["unchanged_raw_tangent_corners"]>0
        assert all(k in second["files"] for k in ("front","back","side","threequarter"))
        shutil.copyfile(second["files"]["piece"],folder/"edited.glb")
        await review(2,"revise")
        await wait(0,"failed",2)
        await call("queue_repair",**q,task=task,attempt=2,options=dict(spec,method="import",file="bad.glb"))
        await wait(0,"failed",3)
        # Retry the same failed scoped repair, not another generated asset.
        await call("queue_retry",**q,task=task)
        retry=await wait(0,"failed",4)
        assert retry["repair_source"]==1
        for n,file in [(4,"changed-tangent.glb"),(5,"edited.glb")] :
            await call("queue_repair",**q,task=task,attempt=n,options=dict(spec,method="import",file=file))
            row=await wait(0,"failed" if n<5 else "review",n+1)
            assert row["repair_source"]==1
            if file=="changed-tangent.glb":
                assert "Outside tangent basis changed" in Path(row["log"]).read_text(errors="replace")
        assert row["digests"]["piece"]==second["digests"]["piece"]
        assert digest(Path(first["files"]["piece"]))==first["digests"]["piece"]
        try:
            await review(6,"approve")
        except AssertionError as exc:
            assert "geometry" in str(exc)
        else:
            raise AssertionError("Approval bypass")
        findings={k:{"pass":True,"geometry":"fixture cap","texture":"fixture swatch"} for k in ("front","back","side","threequarter")}
        await call("queue_pause",**q)
        await review(6,"approve",views=dict(findings,joins="Landmark unchanged",unverified="Hidden interior"))
        await wait(0,"done",6)
        await call("queue_resume",**q)
        assembly=await wait(1,"review",7)
        assert assembly["inputs_from"]==[6]
        assert read(Path(assembly["files"]["alignment"]))["parts"]["glasses"]
        await review(7,"approve")
        await wait(2,"review",8)
        await review(8,"approve")
        for _ in range(40):
            status=await call("queue_status",**q)
            if all(t["state"]=="done" for t in status["queues"]["parts"]["tasks"]):
                break
            await asyncio.sleep(.2)
        else:
            raise AssertionError(status)
        assert (await call("export_project",job=job))["parts"]["glasses"]==row["files"]["piece"]
        print("PASS queued part patch, rejected imports, re-import, assembly and export")


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        try:
            asyncio.run(run(root))
        finally:
            if (root/"queues.sqlite3").exists():
                plan.edit(root,"parts","abort")
                for _ in range(100):
                    if not store.status(root)["scheduler_recent"]:
                        break
                    time.sleep(.1)
                time.sleep(.5)
