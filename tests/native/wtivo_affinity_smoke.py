"""Verify WTiVo's real OS affinity wrapper without loading the heavy external backend."""
from pathlib import Path
import subprocess
import sys
import tempfile
import psutil


def main():
    root = Path(__file__).resolve().parents[2]
    script = root / 'src/stack3d/adapters/pixelartistry/wtivo_affinity.py'
    expected = min(8, len(psutil.Process().cpu_affinity()))
    with tempfile.TemporaryDirectory() as work:
        fixture = Path(work) / 'probe.py'
        fixture.write_text('import sys, psutil\nactual=len(psutil.Process().cpu_affinity())\nassert actual==int(sys.argv[sys.argv.index("--threads")+1])=='+str(expected)+'\nprint("PASS: actual logical CPU count",actual)\n', encoding='utf-8')
        subprocess.run([sys.executable,str(script),'8',str(fixture),'--threads','32'],check=True,timeout=30)


if __name__ == '__main__': main()
