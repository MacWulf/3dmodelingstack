import os
from pathlib import Path
from mcp.server.fastmcp import FastMCP, Image
from .orchestrator import Orchestrator

def build(root):
    orch=Orchestrator(root)
    mcp=FastMCP("3D Asset Orchestrator",instructions=(
        "Collect asset requirements, create a draft, and obtain user approval before approve_asset. "
        "Choose a zero-cost provider, generate/process, inspect all render views and references, "
        "then submit criterion scores and evidence. Iterate with targeted notes until complete/stopped. "
        "Never invent visual scores or spend money. An unavailable provider is a blocker, not approval to pay."))
    @mcp.tool()
    def create_asset(description:str, kind:str, criteria:list[str], references:list[str]=[],
                     threshold:float=80, technical_limits:dict[str,dict[str,int]]|None=None,
                     max_versions:int=5, lod_ratios:list[float]|None=None, vram_gb:float=0)->dict:
        """Create a draft. Reference paths are relative to workspace/imports."""
        return orch.create(description,kind,references,criteria,threshold,technical_limits,max_versions,lod_ratios,vram_gb)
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
