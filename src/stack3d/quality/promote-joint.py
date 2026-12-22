"""Promote a measured candidate into a new GLB only after native Godot verification."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
from export_quality import compare_files


def promote(source, candidate, report, output, godot):
    d=json.loads(report.read_text(encoding='utf-8'))
    if d.get('schema')!=1 or d.get('status')!='eligible':
        print('Original retained; see joint report.')
        return False
    if hashlib.sha256(source.read_bytes()).hexdigest()!=d['source_sha256']:
        raise ValueError('Source no longer matches Blender measurements')
    corrected=candidate.read_bytes()
    if hashlib.sha256(corrected).hexdigest()!=d['candidate_sha256']:
        raise ValueError('Candidate no longer matches Blender measurements')
    # Verify a stable snapshot of exactly those bytes. Never edit either input.
    with tempfile.TemporaryDirectory(prefix='joint-check-') as name:
        src=Path(name)/'source.glb'
        dst=Path(name)/'candidate.glb'
        src.write_bytes(source.read_bytes())
        dst.write_bytes(corrected)
        if hashlib.sha256(src.read_bytes()).hexdigest()!=d['source_sha256']:
            raise ValueError('Source was changed during verification')
        proof=compare_files(src,dst,godot,{
            'rotation_difference_deg':.1,'position_difference':.0001,
            'scale_difference':.0001,'duration_difference_s':.001})
    if proof['status']!='passed':
        raise ValueError('Godot pose preservation failed; original retained')
    with output.open('xb') as f:
        f.write(corrected)
    print(f'Correction verified and saved: {output}')
    return True


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('source','candidate','report','output'):
        p.add_argument(n,type=Path)
    p.add_argument('--godot',default='godot')
    a=p.parse_args()
    promote(a.source,a.candidate,a.report,a.output,a.godot)
