#!/usr/bin/env bash
# No imported character, model downloads, GPU, or recorded assets required.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
godot="${GODOT:-godot}"
work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT
export XDG_DATA_HOME="$work/data" XDG_CACHE_HOME="$work/cache"
cp "$root/src/stack3d/engines/godot/secondary_motion.gd" "$root/tests/native/make_secondary_fixture.gd" "$work/"
cat > "$work/project.godot" <<'GODOT'
config_version=5
[application]
config/name="Secondary motion synthetic fixture"
[physics]
3d/physics_engine="Jolt Physics"
GODOT
"$godot" --headless --path "$work" --script make_secondary_fixture.gd > "$work/create.log" 2>&1
probe() {
  "$godot" --headless --fixed-fps "$1" --path "$work" --script "$root/src/stack3d/engines/godot/check_secondary_motion.gd" -- res://fixture.tscn "$work/$2.json" "$1"
}
for hz in 60 120; do
  probe "$hz" "$hz" > "$work/$hz.log" 2>&1
done
"$godot" --headless --path "$work" --script make_secondary_fixture.gd -- scaled > "$work/scaled-create.log" 2>&1
probe 60 scaled > "$work/scaled.log" 2>&1
"$godot" --headless --path "$work" --script make_secondary_fixture.gd -- gravity > "$work/gravity-create.log" 2>&1
probe 60 gravity > "$work/gravity.log" 2>&1
if grep -E 'SCRIPT ERROR|^ERROR:' "$work"/{create,60,120,scaled-create,scaled,gravity-create,gravity}.log; then
  exit 1
fi
python3 - "$work" <<'PY'
import json
import sys
from pathlib import Path
w = Path(sys.argv[1])
for rate in (60, 120):
    a = json.loads((w / f'{rate}.json').read_text())
    assert a['status'] == 'review' and a['simulation_hz'] == rate
    assert a['samples_per_trial'] == round(3.3 * rate) + 1
    control, enabled = a['control'], a['enabled']
    assert control['frames_over_threshold'] > 0
    assert enabled['frames_over_threshold'] < control['frames_over_threshold']
    assert enabled['peak_penetration_m'] < 0.035
    assert enabled['peak_pin_error_m'] < 0.001 and control['peak_pin_error_m'] < 0.001
    assert enabled['first_pose_pin_shift_m'] < 0.001 and control['first_pose_pin_shift_m'] < 0.001
    assert enabled['hem_speed_samples'] > 0
    assert max(a['spring_tip_peak_delta_m']) > .01
    assert max(a['spring_tip_late_delta_m']) < max(a['spring_tip_peak_delta_m']) * .20
    print(rate, control['frames_over_threshold'], '->', enabled['frames_over_threshold'],
          'frames >5mm;', 'peak', round(enabled['peak_penetration_m']*1000, 2), 'mm')
scaled = json.loads((w / 'scaled.json').read_text())['spring_tip_peak_delta_m'][0]
assert scaled > .001
assert 'Scaled skeleton authored tip sampled in world meters' in (w / 'scaled-create.log').read_text()
print('Scaled skeleton tip sampled in world meters')
field = json.loads((w / 'gravity.json').read_text())
for take in ('control','enabled'):
    assert field[take]['frames_over_threshold'] == 0
    assert field[take]['hem_peak_travel_m'] < .005, (take, field[take])
print('Control and candidate both retain the zero-gravity Area3D override')
PY
if probe 60 60 > "$work/existing.log" 2>&1; then
  echo 'Overwriting an existing report must fail' >&2
  exit 1
fi
cp "$work/spec.json" "$work/spec-original.json"
# An invalid profile must not yield an apparently successful empty report.
python3 - "$work" <<'PY'
import json, sys
from pathlib import Path
p = Path(sys.argv[1], 'spec.json')
d = json.loads(p.read_text())
d['cloth']['pins'][0]['vertices'].append(d['cloth']['pins'][0]['vertices'][0])
p.write_text(json.dumps(d))
PY
if probe 60 invalid > "$work/invalid.log" 2>&1 || [ -e "$work/invalid.json" ]; then
  echo 'A duplicate pin must fail without writing a report' >&2
  exit 1
fi
grep -q 'Pin indices must be valid and unique' "$work/invalid.log"
