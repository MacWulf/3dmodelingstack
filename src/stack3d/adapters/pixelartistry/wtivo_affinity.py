"""Restrict the actual WTiVo Python worker before it imports CGAL or OpenMP."""
from pathlib import Path
import os
import runpy
import sys
import psutil


def main():
    requested = int(sys.argv[1])
    if not 1 <= requested <= 64:
        raise ValueError("WTiVo CPU limit must be 1..64 logical CPUs")
    script = Path(sys.argv[2]).resolve(strict=True)
    process = psutil.Process()
    cpus = process.cpu_affinity()[:requested]
    if not cpus:
        raise RuntimeError("No available logical CPUs")
    process.cpu_affinity(cpus)
    effective = len(process.cpu_affinity())
    if effective != len(cpus):
        raise RuntimeError("Failed to apply WTiVo CPU affinity")
    if sys.platform == "win32":
        process.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    for key in ('OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS'):
        os.environ[key] = str(effective)
    sys.argv = [str(script), *sys.argv[3:]]
    if '--threads' not in sys.argv:
        raise RuntimeError('Pinned WTiVo thread argument missing')
    sys.argv[sys.argv.index('--threads')+1] = str(effective)
    sys.path.insert(0,str(script.parent))
    print(f'[Stack3D WTiVo] effective logical CPUs={effective}, affinity={cpus}',flush=True)
    runpy.run_path(str(script),run_name='__main__')


if __name__ == '__main__': main()
