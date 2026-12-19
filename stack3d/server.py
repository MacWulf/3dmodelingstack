import os
from pathlib import Path
from mcp.server.fastmcp import FastMCP, Image
from .orchestrator import Orchestrator
from .character_pipeline import CharacterPipeline
from .quality_route import quality_route
from .decomposition import (IMAGES, RUN, VIEWS, infer_observations, local_input,
                            plan_breakdown, run_decomposition, select_decomposition)
from .remote import Remote
from .meshy_credits import account_projection
from .remote_download import result_links, download
from urllib.parse import urlparse

def build(root):
    orch=Orchestrator(root)
    remote=Remote()
    characters=CharacterPipeline(root)
    mcp=FastMCP("3D Asset Orchestrator",instructions=(
        "Collect asset requirements, create a draft, and obtain user approval before approve_asset. "
        "Choose a zero-cost provider, generate/process, inspect all render views and references, "
        "then submit criterion scores and evidence. Iterate with targeted notes until complete/stopped. "
        "Never invent visual scores or spend money. An unavailable provider is a blocker, not approval to pay."))
    @mcp.tool()
    def asset_quality_route(usage: str = "static", geometry: str = "unverified", color: str = "unverified",
                            clean_reference: bool = False, matched_uv: bool = False, assembled: bool = False) -> dict:
        """Read the proven workflow recipe and choose the next quality stage from observed evidence."""
        return quality_route(usage, geometry, color, clean_reference, matched_uv, assembled)

    @mcp.tool()
    def plan_asset_breakdown(brief: dict) -> dict:
        """Apply shared decomposition rules to a brief's structured observations. No generation."""
        return plan_breakdown(brief)

    @mcp.tool()
    def observe_asset_parts(description: str, usage: str, references: list[str], model: str,
                            vision_port: int = 11434) -> dict:
        """Use an explicitly configured local vision model to propose parts from imported references."""
        paths = [local_input(root, x, IMAGES) for x in references]
        return infer_observations(description, usage, paths, model, vision_port)

    @mcp.tool()
    def assemble_asset_parts(brief: dict, baseline: str, assets: dict, trials: list[str] | None = None,
                             kind: str = "prop", vram_gb: float = 0, provider: str | None = None) -> dict:
        """Evaluate split vs whole. Use imported GLBs or prepared part views with an explicit placement."""
        return run_decomposition(root, brief, baseline, assets, trials=trials, kind=kind, vram_gb=vram_gb,
                                 provider=provider, blender=os.environ.get("ASSET_BLENDER", "blender"))

    @mcp.tool()
    def get_decomposition_preview(run_id: str, variant: str, view: str) -> Image:
        """Inspect the control or candidate in one of four matching views."""
        if not RUN.fullmatch(run_id) or variant not in {"control", "candidate"} or view not in VIEWS:
            raise ValueError("Invalid run or preview view")
        return Image(path=Path(root) / "decomposition-runs" / run_id / f"{variant}-{view}.png", format="png")

    @mcp.tool()
    def review_asset_breakdown(run_id: str, review: dict) -> dict:
        """Choose the split only after inspecting paired renders and passing all quality gates."""
        return select_decomposition(root, run_id, review)

    @mcp.tool()
    def create_character_job(description: str, source: str | None = None, geometry: str | None = None,
                             references: list[str] | None = None, options: dict | None = None,
                             landmarks: dict | None = None, origin: str = "", license: str = "") -> dict:
        """Create a local zero-cost humanoid job. All input paths are relative to imports."""
        return characters.start(description, orch._input(source) if source else None,
                                orch._input(geometry) if geometry else None,
                                [orch._input(path) for path in (references or [])],
                                options, landmarks, origin, license)
    @mcp.tool()
    def run_character_job(job: str, steps: int = 1) -> dict:
        """Run or resume bounded candidate iterations, preserving earlier evidence."""
        return characters.run(job, steps)
    @mcp.tool()
    def character_job_status(job: str) -> dict:
        """Read the persistent job, evidence, budget and best/accepted candidate."""
        return characters.status(job)
    @mcp.tool()
    def get_character_preview(job: str, candidate: int, view: str) -> Image:
        """Return a static view, geometry mask, texture map or animation test frame."""
        state = characters.status(job)
        if not 1 <= candidate <= len(state["candidates"]):
            raise ValueError("Unknown character candidate")
        version = state["candidates"][candidate - 1]
        folder = Path(version["directory"])
        if view in {"front", "side", "back", "threequarter", "geometry-mask", "base-color",
                    "metallic-roughness", "normal"}:
            path = folder / (view + ".png")
        elif view in {f"{clip}-{sample}" for clip in ("idle", "walk", "run") for sample in (1, 2)}:
            path = folder / version["rig_method"] / (view + ".png")
        else:
            raise ValueError("Unknown character evidence view")
        return Image(path=path, format="png")
    @mcp.tool()
    def review_character_candidate(job: str, candidate: int, scores: dict[str, float],
                                   findings: str, evidence: list[str]) -> dict:
        """Submit visual inspection evidence. Mechanical failures prevent acceptance."""
        return characters.review(job, candidate, {"scores": scores, "findings": findings, "evidence": evidence})
    @mcp.tool()
    def create_asset(description:str, kind:str, criteria:list[str], references:list[str]=[],
                     threshold:float=80, technical_limits:dict[str,dict[str,int]]|None=None,
                     max_versions:int=5, lod_ratios:list[float]|None=None, vram_gb:float=0, target_triangles:int|None=None)->dict:
        """Create a draft. Reference paths are relative to workspace/imports."""
        return orch.create(description,kind,references,criteria,threshold,technical_limits,max_versions,lod_ratios,vram_gb,target_triangles)
    @mcp.tool()
    def approve_asset(job:str)->dict:
        """Approve the brief after explicit user approval."""
        return orch.approve(job)
    @mcp.tool()
    def asset_status(job:str)->dict:
        """Read checkpoints, decisions, technical evidence and output files."""
        return orch.status(job)
    @mcp.tool()
    def eligible_providers(job:str)->list[str]:
        """Rank eligible configured providers; import is a manual handoff."""
        return orch.providers(job)
    @mcp.tool()
    def generate_version(job:str, source:str|None=None, provider:str|None=None,
                         notes:str="", merge_distance:float=0, source_origin:str="", source_license:str="")->dict:
        """Generate via approved local adapter or import a GLB from workspace/imports; process and render."""
        return orch.generate(job,source,provider,notes,merge_distance,source_origin,source_license)
    @mcp.tool()
    def repair_asset_version(job:str, source_version:int, notes:str, options:dict)->dict:
        """Create a separate static repair candidate from existing source; inspect previews before review."""
        return orch.repair_version(job,source_version,notes,options)
    @mcp.tool()
    async def remote_provider_tools(provider:str)->list[dict]:
        """Discover authenticated Meshy/Tripo Studio MCP tools and live input schemas. No generation."""
        return await remote.list(provider)
    @mcp.tool()
    async def remote_provider_read(provider:str, tool:str, arguments:dict)->dict:
        """Invoke only allowlisted read-only account, task and asset tools. Results may contain private links; never commit them."""
        result=await remote.read(provider,tool,arguments)
        return account_projection(result) if provider=="meshy" and tool=="get_account" else result
    @mcp.tool()
    def stage_remote_operation(job:str, provider:str, tool:str, arguments:dict)->dict:
        """Stage exact remote tool arguments for local free-credit authorization, never runs the operation."""
        if orch.status(job)["status"] not in {"ready","revise"}:
            raise ValueError("Approved asset must be ready or in revision")
        return remote.stage(job,provider,tool,arguments)
    @mcp.tool()
    def remote_operation_status(operation:str)->dict:
        """Read only non-sensitive status of staged or submitted operation."""
        return remote.status(operation)
    @mcp.tool()
    async def execute_remote_operation(operation:str)->dict:
        """Submit once after local operator verified the quote or enabled a bounded Meshy free-credit allowance. Uncertain responses are never retried."""
        if orch.status(remote.status(operation)["job"])["status"] not in {"ready","revise"}:
            raise ValueError("Asset must be ready or in revision")
        return await remote.execute(operation)
    @mcp.tool()
    def remote_operation_result(operation:str)->dict:
        """Retrieve actual remote tool response for polling/export. Keep any signed links local."""
        return remote.result(operation)
    @mcp.tool()
    async def remote_asset_read(job:str, provider:str, tool:str, arguments:dict)->dict:
        """Save private provider task/asset/export evidence for the approved asset; no account data."""
        if orch.status(job)["status"] not in {"ready","revise"}:
            raise ValueError("Asset must be ready or in revision")
        return await remote.read_for_job(job,provider,tool,arguments)
    @mcp.tool()
    def remote_artifact_links(operation:str)->list[dict]:
        """List returned HTTPS link indexes and hosts without revealing signed URL tokens."""
        return [{"index":i,"host":urlparse(u).hostname} for i,u in enumerate(result_links(remote.result(operation)))]
    @mcp.tool()
    async def download_remote_version(job:str, operation:str, link_index:int, license:str, notes:str="")->dict:
        """Download a returned GLB to local imports and process it. No arbitrary URL or authorization headers."""
        meta=remote.status(operation)
        if meta["job"]!=job or meta["state"]!="submitted" or not license.strip():
            raise ValueError("Submitted operation for this asset and explicit source license required")
        if orch.status(job)["status"] not in {"ready","revise"}:
            raise ValueError("Asset must be ready or in revision")
        urls=result_links(remote.result(operation))
        if not 0<=link_index<len(urls): raise ValueError("Invalid link index")
        name=operation+"-"+str(link_index)+".glb"
        await download(meta["provider"],urls[link_index],orch.root/"imports"/name)
        return orch.generate(job,name,notes=notes,source_origin=meta["provider"]+":"+operation,source_license=license)
    @mcp.tool()
    def import_remote_version(job:str, operation:str, source:str, license:str, notes:str="")->dict:
        """After downloading the remote GLB into imports, run the Blender pipeline with provenance."""
        meta=remote.status(operation)
        if meta["job"]!=job or meta["state"]!="submitted" or not license.strip():
            raise ValueError("Submitted operation for this asset and explicit source license required")
        return orch.generate(job,source,notes=notes,source_origin=meta["provider"]+":"+operation,source_license=license)
    @mcp.tool()
    def get_preview(job:str, version:int, view:str)->Image:
        """Return a real rendered image for the AI to inspect."""
        if view not in {"front","back","side","threequarter"}:
            raise ValueError("Unknown render view")
        s=orch.status(job)
        if not 1<=version<=len(s["versions"]):
            raise ValueError("Unknown version")
        return Image(path=Path(s["versions"][version-1]["folder"])/(view+".png"),format="png")
    @mcp.tool()
    def get_reference(job:str, index:int)->Image:
        """Return a copied reference image for comparison (zero-based index)."""
        paths=orch.status(job)["references"]
        if not 0<=index<len(paths):
            raise ValueError("Unknown reference")
        path=Path(paths[index])
        fmt={".png":"png",".jpg":"jpeg",".jpeg":"jpeg",".webp":"webp"}.get(path.suffix.lower())
        if not fmt:
            raise ValueError("Unsupported reference format")
        return Image(path=path,format=fmt)
    @mcp.tool()
    def verify_godot_import(job:str, version:int)->dict:
        """Run optional native Godot import and scene instantiation; never assumes success."""
        return orch.verify_godot(job,version)
    @mcp.tool()
    def submit_review(job:str, scores:dict[str,float], findings:str)->dict:
        """Submit actual visual inspection scores, one per approved criterion, with findings."""
        return orch.review(job,scores,findings)
    @mcp.tool()
    def recover_interrupted(job:str)->dict:
        """Recover interrupted processing without blindly rerunning a generator."""
        return orch.recover(job)
    return mcp

def main():
    build(os.environ.get("ASSET_WORKSPACE","workspace")).run(transport="stdio")
if __name__=="__main__":
    main()
