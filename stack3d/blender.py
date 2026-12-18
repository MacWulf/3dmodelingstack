from pathlib import Path
import json
import subprocess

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
            capture_output=True, text=True, timeout=self.timeout)
        (output_dir / "blender.log").write_text(proc.stdout + proc.stderr, encoding="utf-8")
        if proc.returncode:
            raise RuntimeError(f"Blender failed ({proc.returncode}); see {output_dir / 'blender.log'}")
        return json.loads((output_dir / "technical.json").read_text(encoding="utf-8"))
