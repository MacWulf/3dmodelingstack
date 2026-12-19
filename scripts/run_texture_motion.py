"""Import and capture Idle, Walk and Run from a GLB in a standalone Godot project."""
import argparse
from pathlib import Path
import shutil
import subprocess


def run(executable, asset, output):
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    (output / "project.godot").write_text(
        'config_version=5\n[application]\nconfig/name="Character motion proof"\n'
        '[display]\nwindow/size/viewport_width=896\nwindow/size/viewport_height=640\n'
        '[rendering]\nrenderer/rendering_method="gl_compatibility"\n', encoding="utf-8")
    shutil.copyfile(asset, output / "character.glb")
    shutil.copyfile(Path(__file__).with_name("texture_motion.gd"), output / "motion.gd")
    for step, args in (
        ("import", ["--headless", "--editor", "--import"]),
        ("record", ["--rendering-method", "gl_compatibility", "--fixed-fps", "24",
                    "--write-movie", str(output / "Godot-motion.avi"), "--script", "res://motion.gd"])
    ):
        with (output / f"{step}.log").open("w", encoding="utf-8") as log:
            subprocess.run([executable, "--path", str(output), *args], stdin=subprocess.DEVNULL,
                           stdout=log, stderr=subprocess.STDOUT, check=True, timeout=160)
    log = (output / "record.log").read_text(encoding="utf-8", errors="replace")
    if any(f"PLAYING {clip}" not in log for clip in ("Idle", "Walk", "Run")):
        raise RuntimeError(f"Godot movie did not play all three clips, see {output / 'record.log'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--godot", default="godot")
    parser.add_argument("--asset", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.godot, args.asset, args.output)
