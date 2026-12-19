from pathlib import Path
import json
import subprocess
import math

SCRIPT = Path(__file__).with_name("blender_worker.py")

class Blender:
    def __init__(self, executable="blender", timeout=600):
        self.executable, self.timeout = executable, timeout

    def process(self, source, output_dir, options):
        output_dir.mkdir(parents=True, exist_ok=True)
        request = output_dir / "blender-request.json"
        request.write_text(json.dumps({"input":str(source), "output":str(output_dir), **options}), encoding="utf-8")
        proc = subprocess.run([self.executable, "-b", "--factory-startup", "--disable-autoexec",
            "--python-exit-code", "1", "--python", str(SCRIPT), "--", str(request)],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=self.timeout)
        (output_dir / "blender.log").write_text(proc.stdout + proc.stderr, encoding="utf-8")
        if proc.returncode:
            raise RuntimeError(f"Blender failed ({proc.returncode}); see {output_dir / 'blender.log'}")
        return json.loads((output_dir / "technical.json").read_text(encoding="utf-8"))


    def repair(self, source, output_dir, options, geometry=None, timeout=None):
        """Generate a separate static repair candidate."""
        settings={"method":"solid_remesh","target_triangles":15000,"depth":8,
                  "voxel_fraction":0.0035,"texture_size":1024,
                  "cage_fraction":0.025,"ray_fraction":0.07,
                  "smooth_iterations":0,"trim_faces":0,"fill_sides":0,"local_smooth":0,"adaptivity":0,"untangle":0,
                  "capture_diagnostics":False,"normal_map":False,"texture_padding":0,"normal_strength":1,
                  "quadriflow":False,"despeckle":False}
        if set(options)-set(settings):
            raise ValueError("Unknown repair option")
        settings.update(options)
        if settings["method"] not in {"solid_remesh","voxel_remesh","decimate","solid_voxel","rebake","cleanup"}:
            raise ValueError("Unknown repair strategy")
        for key,lo,hi in (("target_triangles",100,200000),("depth",6,9),("texture_size",256,2048),
                          ("smooth_iterations",0,6),("trim_faces",0,20),("fill_sides",0,8),
                          ("texture_padding",0,8),("local_smooth",0,6),("untangle",0,4)):
            if type(settings[key]) is not int or not lo<=settings[key]<=hi:
                raise ValueError(f"Invalid {key}")
        for key,lo,hi in (("voxel_fraction",0.001,0.03),("cage_fraction",0.001,0.1),("ray_fraction",0.005,0.2),
                          ("normal_strength",0,1),("adaptivity",0,.95)):
            if type(settings[key]) not in (int,float) or not math.isfinite(settings[key]) or not lo<=settings[key]<=hi:
                raise ValueError(f"Invalid {key}")
        if settings["ray_fraction"]<settings["cage_fraction"]:
            raise ValueError("Ray distance must be at least cage extrusion")
        for key in ("capture_diagnostics", "normal_map", "quadriflow", "despeckle"):
            if type(settings[key]) is not bool:
                raise ValueError(f"Invalid {key}")
        if settings["method"] == "rebake" and any(settings[key] for key in
                ("smooth_iterations", "trim_faces", "fill_sides", "quadriflow", "local_smooth", "adaptivity", "untangle")):
            raise ValueError("Texture-only repair cannot modify geometry")
        output_dir=Path(output_dir)
        output_dir.mkdir(parents=True,exist_ok=True)
        request=output_dir/"repair-request.json"
        request.write_text(json.dumps({"input":str(source),"geometry":str(geometry) if geometry else None,
                    "output":str(output_dir),**settings},indent=2),encoding="utf-8")
        proc=subprocess.run([self.executable,"-b","--factory-startup","--disable-autoexec",
            "--python-exit-code","1","--python",str(SCRIPT.with_name("repair_worker.py")),"--",str(request)],
            stdin=subprocess.DEVNULL,capture_output=True,text=True,
            timeout=timeout if timeout is not None else max(self.timeout,1200))
        (output_dir/"repair.log").write_text(proc.stdout+proc.stderr,encoding="utf-8")
        if proc.returncode:
            raise RuntimeError(f"Blender repair failed ({proc.returncode}); see {output_dir/'repair.log'}")
        return json.loads((output_dir/"technical.json").read_text(encoding="utf-8"))

    def character(self, stage, source, output_dir, options, timeout=None):
        """Isolated native diagnostics, reference silhouette or humanoid rigging."""
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        request = output_dir / f"{stage}-request.json"
        request.write_text(json.dumps({**options, "input": str(source), "output": str(output_dir),
                                       "stage": stage}), encoding="utf-8")
        command = [self.executable, "-b", "--factory-startup", "--disable-autoexec",
                   "--python-exit-code", "1", "--python", str(SCRIPT.with_name("character_worker.py")),
                   "--", str(request)]
        log = output_dir / f"{stage}.log"
        with log.open("w", encoding="utf-8") as output:
            result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                                    timeout=self.timeout if timeout is None else timeout)
        if result.returncode:
            raise RuntimeError(f"Blender {stage} failed ({result.returncode}); see {log}")
        return json.loads((output_dir / f"{stage}.json").read_text(encoding="utf-8"))
