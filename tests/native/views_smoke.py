"""Calibrated single vs multi reference experiment with a local silhouette fitter.

The adapter fits a known shape family from PNG alpha spans. No inference service,
network, prior GLB or hidden depth is supplied to the adapter.
"""
import json
import sys
from pathlib import Path


def shape(kind,dimensions,out):
    import bpy
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if kind=="organic":
        bpy.ops.mesh.primitive_uv_sphere_add(segments=24,ring_count=14)
    else:
        bpy.ops.mesh.primitive_cube_add()
    obj=bpy.context.object
    obj.dimensions=dimensions
    bpy.ops.object.transform_apply(scale=True)
    mat=bpy.data.materials.new("Ceramic")
    mat.use_nodes=True
    mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value=(.16,.52,.76,1)
    obj.data.materials.append(mat)
    bpy.ops.export_scene.gltf(filepath=str(out),export_format="GLB")


def fit(brief,out):
    import bpy
    import numpy as np
    request=json.loads(Path(brief).read_text())
    refs=request["references"]
    def spans(file):
        img=bpy.data.images.load(file)
        w,h=img.size
        rgba=np.empty(w*h*4,dtype=np.float32)
        img.pixels.foreach_get(rgba)
        y,x=np.nonzero(rgba.reshape(h,w,4)[:,:,3]>.5)
        return (np.ptp(x)+1)/w,(np.ptp(y)+1)/h
    width,height=spans(refs[0])
    depth=width
    if len(refs)>1:
        assert list(request["reference_set"]["views"])==["front","side","back","threequarter"]
        depth=spans(refs[1])[0]
    shape(request["description"],(width,depth,height),out)


def test(root):
    import shutil
    import subprocess
    from stack3d.platform import catalog,cli,flow
    from stack3d.storage import atomic,read
    cli.init(root)
    blender=shutil.which("blender")
    atomic(root/"settings.json",{"blender":blender,"previews":True})
    command=[blender,"-b","--factory-startup","--disable-autoexec","--python-exit-code","1","--python"]
    script=str(Path(__file__).resolve())
    cli.manage(root,"install-component",dict(id="silhouette",version="1",stage="generate",network=False,paid=False,
               traits=["multiview"],argv=command+[script,"--","fit","{brief}","{output}"]))
    for kind in ("organic","hard"):
        folder=root/"imports"/kind
        folder.mkdir()
        model=folder/"source.glb"
        for args in ([script,"--","shape",kind,str(model)],
                     [str(catalog.BASE/"engines/blender/render-import-cpu.py"),"--",str(model),str(folder)]):
            subprocess.run(command+args,check=True,capture_output=True)
        images={k:dict(file=f"{kind}/{k}.png",origin="observed",landmarks={"center":[.5,.5]}) for k in ("front","side","back","threequarter")}
        job=flow.create(root,kind,f"{kind}/front.png",target="mesh",overrides={"generate":"silhouette"})["id"]
        flow.approve(root,job)
        scores=[]
        for n,strategy in enumerate(("review","synthesis"),1):
            views=dict(images=images,strategy=strategy,reason="Depth hidden from front",occluded=["underside"])
            state=flow.start(root,job,{"views":views},sync=True)
            a=state["last_attempt"]
            assert state["status"]=="review",a
            report=read(Path(a["files"]["view_report"]))
            scores.append(report["comparison"]["side"]["silhouette_iou"])
            print(kind,strategy,report,flush=True)
            if n==1:
                flow.review(root,job,n,"revise","Synthetic depth mismatch")
            else:
                checks={k:dict(geometry="synthetic silhouette",texture="synthetic uniform material",**{"pass":True}) for k in images}
                flow.review(root,job,n,"approve","Fixture",views=dict(checks,joins="center",unverified="underside"))
        assert scores[1]>.95 and scores[1]>scores[0]+.2,scores
    print("PASS two shape families, single and multi-view synthesis")


if __name__=="__main__":
    if "--" in sys.argv:
        action,a,b=sys.argv[sys.argv.index("--")+1:]
        if action=="fit":
            fit(a,b)
        else:
            shape(a,(.7,.32,1.) if a=="organic" else (.8,.24,1.),b)
    else:
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            test(Path(tmp))

