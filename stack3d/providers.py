"""Provider selection is independent of the model and does not purchase credits."""
from dataclasses import dataclass
import shutil
from pathlib import Path
import subprocess
import json

@dataclass(frozen=True)
class Provider:
    id: str
    kinds: tuple[str, ...]
    modes: tuple[str, ...]
    argv: tuple[str, ...] = ()
    credit_cost: int = 0
    free_credits: int = 0
    min_vram_gb: float = 0
    manual: bool = False
    license: str = "operator-supplied"
    required_paths: tuple[str, ...] = ()
    # Only trusted local adapters or manual imports are enabled by default.

def choose(providers, kind, mode, vram, usage, stats, allow_manual=False):
    candidates = []
    for p in providers:
        if kind not in p.kinds or mode not in p.modes or p.min_vram_gb > vram:
            continue
        if p.manual and not allow_manual:
            continue
        if not p.manual and (not p.argv or not shutil.which(p.argv[0]) or
                             any(not Path(path).exists() for path in p.required_paths)):
            continue
        if p.credit_cost < 0 or p.credit_cost > p.free_credits - usage.get(p.id, 0):
            continue
        s = stats.get(p.id, {})
        n = s.get("n", 0)
        quality = (s.get("score_sum", 0) + 60) / (n + 1)
        rate = (s.get("success", 0) + 1) / (s.get("attempts", 0) + 2)
        seconds = s.get("seconds", 0) / max(s.get("attempts", 0), 1)
        score = 0.7 * quality + 30 * rate - min(seconds / 120, 10) - p.credit_cost
        candidates.append((score, p.id, p))
    return [p for _, _, p in sorted(candidates, key=lambda x: (-x[0], x[1]))]

def configured(path: Path):
    kinds = ("prop", "environment", "character", "building")
    modes = ("text", "image")
    providers = [Provider("import", kinds, modes, manual=True)]
    if not path.exists():
        return providers
    for p in json.loads(path.read_text(encoding="utf-8")):
        if p.get("paid", False) or p.get("network", False):
            raise ValueError("Only operator-configured local zero-cost commands are allowed")
        if p.get("credit_cost", 0) != 0:
            raise ValueError("Local adapters may not consume paid or unverified credits")
        providers.append(Provider(id=p["id"], kinds=tuple(p["kinds"]), modes=tuple(p["modes"]),
            argv=tuple(p["argv"]), min_vram_gb=float(p.get("min_vram_gb", 0)),
            license=p.get("license", "operator-supplied"), required_paths=tuple(p.get("required_paths",[]))))
    if len({p.id for p in providers}) != len(providers):
        raise ValueError("Provider IDs must be unique")
    return providers

def run_local(provider, brief_path, output, timeout=1800):
    # Command templates come exclusively from trusted operator configuration.
    argv = [x.replace("{brief}", str(brief_path)).replace("{output}", str(output))
              .replace("{timeout}", str(max(1, int(timeout) - 25)))
            for x in provider.argv]
    subprocess.run(argv, check=True, stdin=subprocess.DEVNULL, timeout=timeout, capture_output=True)
    if not output.is_file() or output.stat().st_size < 20:
        raise RuntimeError("Provider did not produce a GLB")
