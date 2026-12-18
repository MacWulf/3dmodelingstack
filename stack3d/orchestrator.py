"""Single-operator, persistent state machine. AI decisions enter as explicit tool calls."""
from pathlib import Path
from threading import RLock
import json
import math
import os
import shutil
import subprocess
import time
import uuid

from .providers import configured, choose, run_local
from .blender import Blender
from .godot import verify

KINDS = {"prop", "environment", "character", "building"}
METRICS = {"triangles", "vertices", "degenerate_triangles", "nonfinite_vertices",
           "meshes_without_uv", "armatures", "bones", "materials", "meshes"}
TERMINAL = {"complete", "stopped"}

def atomic(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=2, allow_nan=False), encoding="utf-8")
    os.replace(tmp, path)

def glb(path):
    with path.open("rb") as f:
        header = f.read(12)
    if len(header) != 12 or header[:4] != b"glTF" or int.from_bytes(header[4:8], "little") != 2 or int.from_bytes(header[8:12], "little") != path.stat().st_size:
        raise ValueError("Invalid GLB v2 header or length")
    return path

class Orchestrator:
    def __init__(self, root, blender=None):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        for folder in ("jobs", "imports"):
            (self.root/folder).mkdir(exist_ok=True)
        self.blender = blender or Blender()
        self.lock = RLock()
        self.ledger_path = self.root/"ledger.json"
        if not self.ledger_path.exists():
            atomic(self.ledger_path, {"usage":{}, "stats":{}})

    def _dir(self, job):
        return self.root/"jobs"/str(uuid.UUID(job))
    def _load(self, job):
        return json.loads((self._dir(job)/"state.json").read_text(encoding="utf-8"))
    def _save(self, state):
        atomic(self._dir(state["id"])/"state.json", state)
        return state
    def _ledger(self):
        return json.loads(self.ledger_path.read_text(encoding="utf-8"))
    def _input(self, name):
        base = self.root/"imports"
        path = (base/name).resolve(strict=True)
        if not path.is_relative_to(base) or not path.is_file():
            raise ValueError("Input must be a file inside workspace/imports")
        return path
    def status(self, job):
        with self.lock:
            return self._load(job)

    def create(self, description, kind, references, criteria, threshold=80,
               technical_limits=None, max_versions=5, lod_ratios=None, vram_gb=0, target_triangles=None):
        with self.lock:
            if kind not in KINDS or not description.strip() or not criteria or not all(isinstance(c,str) and c.strip() for c in criteria) or len(set(criteria)) != len(criteria):
                raise ValueError("Description, model kind and distinct visual criteria required")
            if not 0 <= threshold <= 100 or not 1 <= max_versions <= 30 or not math.isfinite(vram_gb) or vram_gb < 0:
                raise ValueError("Invalid threshold, budget or VRAM")
            if target_triangles is not None and (type(target_triangles) is not int or not (target_triangles == 0 or 100 <= target_triangles <= 200000)):
                raise ValueError("target_triangles must be 0 (no decimation) or between 100 and 200000")
            limits = technical_limits or {}
            for k, v in limits.items():
                if k not in METRICS or set(v)-{"min","max"} or not v or any(not isinstance(n,int) or n<0 for n in v.values()) or v.get("min",0)>v.get("max",float("inf")):
                    raise ValueError("Invalid technical limit")
            ratios = lod_ratios or []
            if any(not 0 < r < 1 for r in ratios) or ratios != sorted(set(ratios), reverse=True):
                raise ValueError("LOD ratios must be unique and descending between zero and one")
            paths = [self._input(r) for r in references]
            job = str(uuid.uuid4())
            folder = self._dir(job)
            folder.mkdir()
            (folder/"references").mkdir()
            refs = []
            for i, path in enumerate(paths):
                copied = folder/"references"/f"{i}-{path.name}"
                shutil.copyfile(path,copied)
                refs.append(str(copied))
            return self._save({"id":job, "status":"draft", "description":description, "kind":kind,
                "references":refs, "criteria":criteria, "threshold":threshold, "limits":limits,
                "max_versions":max_versions, "lod_ratios":ratios, "vram_gb":vram_gb, "target_triangles":target_triangles, "versions":[],
                "best":None, "no_progress":0, "events":[], "accepted":None})
    def approve(self, job):
        with self.lock:
            s = self._load(job)
            if s["status"] != "draft":
                raise ValueError("Only a draft can be approved")
            s["status"] = "ready"
            s["events"].append("Requirements approved")
            return self._save(s)
    def providers(self, job):
        with self.lock:
            s = self._load(job); l = self._ledger()
            return [p.id for p in choose(configured(self.root/"providers.json"),s["kind"],
                "image" if s["references"] else "text",s["vram_gb"],l["usage"],l["stats"],True)]
    def _stats(self, provider, success, elapsed, score=None):
        l = self._ledger()
        x = l["stats"].setdefault(provider, {"attempts":0,"success":0,"seconds":0,"n":0,"score_sum":0})
        if score is not None:
            x["n"] += 1; x["score_sum"] += score
        else:
            x["attempts"] += 1; x["success"] += int(success); x["seconds"] += elapsed
        atomic(self.ledger_path,l)

    def generate(self, job, source=None, provider=None, notes="", merge_distance=0, source_origin="", source_license=""):
        with self.lock:
            s = self._load(job)
            if s["status"] not in {"ready","revise"}:
                raise ValueError("Job is not ready to generate")
            if len(s["versions"]) >= s["max_versions"]:
                raise ValueError("Version budget exhausted")
            if not math.isfinite(merge_distance) or not 0 <= merge_distance <= 0.01:
                raise ValueError("Invalid merge distance")
            if s["status"] == "revise" and not notes.strip():
                raise ValueError("Revision requires targeted correction notes")
            options = {"merge_distance":merge_distance, "lod_ratios":s["lod_ratios"]}
            l = self._ledger()
            candidates = choose(configured(self.root/"providers.json"),s["kind"],
                "image" if s["references"] else "text",s["vram_gb"],l["usage"],l["stats"],source is not None)
            if source is not None:
                input_file = glb(self._input(source))
                if provider not in (None,"import"):
                    raise ValueError("Imported files must use import provider")
                p = next(p for p in candidates if p.id=="import")
            else:
                input_file = None
                p = next((p for p in candidates if not p.manual and (provider is None or p.id==provider)),None)
                if p is None:
                    return {"status":s["status"],"blocked":"No eligible zero-cost local generator; provide GLB in imports or configure a local provider."}
            n = len(s["versions"])+1
            folder = self._dir(job)/f"v{n:03}"
            folder.mkdir(exist_ok=True)
            v = {"number":n,"provider":p.id,"license":p.license,"notes":notes,"folder":str(folder),
                 "status":"generating","score":None, "source_origin":source_origin or p.id,
                 "source_license":source_license or p.license}
            s["versions"].append(v); s["status"]="processing"; self._save(s)
            start = time.monotonic()
            try:
                # The brief includes prior findings and best version for targeted revisions.
                atomic(folder/"brief.json", {"description":s["description"],"kind":s["kind"],
                    "references":s["references"],"criteria":s["criteria"],"notes":notes,
                    "target_triangles":s.get("target_triangles"),
                    "best_version":s["best"], "previous_versions":s["versions"][:-1]})
                raw = folder/"source.glb"
                if input_file:
                    shutil.copyfile(input_file,raw)
                else:
                    l["usage"][p.id] = l["usage"].get(p.id,0)+p.credit_cost
                    atomic(self.ledger_path,l)
                    run_local(p,folder/"brief.json",raw)
                glb(raw)
                technical = self.blender.process(raw,folder,options)
                metrics = technical["roundtrip"]
                checks = {"nonempty_mesh":metrics["meshes"]>0 and metrics["triangles"]>0,
                          "finite_vertices":metrics["nonfinite_vertices"]==0}
                for key, limit in s["limits"].items():
                    val = metrics[key]
                    checks[key] = limit.get("min",0)<=val<=limit.get("max",float("inf"))
                v.update(status="review", technical=technical, checks=checks)
                s["status"]="review"
                self._stats(p.id,True,time.monotonic()-start)
            except Exception as e:
                v.update(status="failed",error=str(e))
                s["status"]="revise" if n<s["max_versions"] else "stopped"
                self._stats(p.id,False,time.monotonic()-start)
            return self._save(s)

    def repair_version(self, job, source_version, notes, options):
        """Create a repair candidate using an existing high-resolution source without regeneration."""
        with self.lock:
            s=self._load(job)
            if s["status"]!="revise" or not notes.strip():
                raise ValueError("Repair requires a reviewed job in revision and targeted notes")
            if len(s["versions"])>=s["max_versions"]:
                raise ValueError("Version budget exhausted")
            if type(source_version) is not int or not 1<=source_version<=len(s["versions"]):
                raise ValueError("Unknown source version")
            parent=s["versions"][source_version-1]
            original_number=parent.get("original_version",source_version)
            original=s["versions"][original_number-1]
            source_folder=Path(original["folder"])
            source=glb(source_folder/"source.glb")
            raw=next((source_folder/name for name in ("raw_shape-512.glb","raw_shape-1024.glb")
                      if (source_folder/name).is_file()),None)
            if raw is not None:
                glb(raw)
            n=len(s["versions"])+1
            folder=self._dir(job)/f"v{n:03}"
            folder.mkdir(exist_ok=True)
            v={"number":n,"provider":"blender-repair","license":original["license"],
               "source_origin":original["source_origin"],"source_license":original["source_license"],
               "notes":notes,"folder":str(folder),"status":"generating","score":None,
               "parent_version":source_version,"original_version":original_number,"repair_options":options}
            s["versions"].append(v);s["status"]="processing";self._save(s)
            start=time.monotonic()
            try:
                technical=self.blender.repair(source,folder,options,geometry=raw)
                glb(folder/"asset.glb")
                metrics=technical["roundtrip"]
                checks={"nonempty_mesh":metrics["meshes"]>0 and metrics["triangles"]>0,
                        "finite_vertices":metrics["nonfinite_vertices"]==0}
                for key,limit in s["limits"].items():
                    val=metrics[key]
                    checks[key]=limit.get("min",0)<=val<=limit.get("max",float("inf"))
                v.update(status="review",technical=technical,checks=checks)
                s["status"]="review"
                self._stats("blender-repair",True,time.monotonic()-start)
            except Exception as e:
                v.update(status="failed",error=str(e))
                s["status"]="revise" if n<s["max_versions"] else "stopped"
                self._stats("blender-repair",False,time.monotonic()-start)
            return self._save(s)

    def recover(self, job):
        """Interrupted external work is never replayed automatically."""
        with self.lock:
            s=self._load(job)
            if s["status"] != "processing":
                return s
            s["versions"][-1].update(status="interrupted",error="Process interrupted; inspect artifacts before retrying.")
            s["status"]="revise" if len(s["versions"])<s["max_versions"] else "stopped"
            return self._save(s)

    def verify_godot(self, job, version):
        with self.lock:
            s=self._load(job)
            if type(version) is not int or not 1<=version<=len(s["versions"]):
                raise ValueError("Invalid version")
            folder=Path(s["versions"][version-1]["folder"])
            try:
                log=verify(folder/"asset.glb")
                result={"status":"pass","log":log}
            except (OSError,RuntimeError,subprocess.TimeoutExpired) as e:
                result={"status":"blocked" if isinstance(e,OSError) else "fail","log":str(e)}
            atomic(folder/"godot.json",result)
            return result

    def review(self, job, scores, findings):
        with self.lock:
            s = self._load(job)
            if s["status"] != "review":
                raise ValueError("Job has no pending visual review")
            if set(scores)!=set(s["criteria"]) or any(not isinstance(x,(int,float)) or not math.isfinite(x) or not 0<=x<=100 for x in scores.values()) or not findings.strip():
                raise ValueError("Score every approved visual criterion and document findings")
            v=s["versions"][-1]; score=min(scores.values())
            tech_pass=all(v["checks"].values())
            v.update(score=score,scores=scores,findings=findings,status="reviewed")
            self._stats(v["provider"],True,0,score if tech_pass else 0)
            previous=s["best"]
            # Prefer technically valid versions; never promote on visual score alone.
            rank=(int(tech_pass),score)
            previous_rank=(-1,-1) if previous is None else (
                int(all(s["versions"][previous-1]["checks"].values())),s["versions"][previous-1]["score"])
            if rank>previous_rank:
                s["best"]=v["number"]
                s["no_progress"]=0
            else:
                s["no_progress"]+=1
            if tech_pass and score>=s["threshold"]:
                v["status"]="accepted"; s["accepted"]=v["number"]; s["status"]="complete"
            elif len(s["versions"])>=s["max_versions"] or s["no_progress"]>=2:
                s["status"]="stopped"
            else:
                s["status"]="revise"
            return self._save(s)
