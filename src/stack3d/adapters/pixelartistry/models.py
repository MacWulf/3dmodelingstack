"""Fetch only allowlisted model artifacts. Refuse mismatches without overwriting existing files."""
import argparse, hashlib, json, subprocess
from pathlib import Path

import runpy
_process_policy = runpy.run_path(str(Path(__file__).resolve().parents[2] / "process.py"))
hidden_run = _process_policy["hidden_run"]
INDEX=Path(__file__).resolve().parents[2]/'resources/models.json'
def sha(path):
    with path.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
def main():
    p=argparse.ArgumentParser()
    p.add_argument('model_dir',type=Path);p.add_argument('--fetch',action='store_true')
    a=p.parse_args()
    failures=[]
    for rel,item in json.loads(INDEX.read_text(encoding='utf-8-sig')).items():
        target=a.model_dir/rel
        binary_hash=item.get('sha256')
        if not target.is_file() and a.fetch:
            target.parent.mkdir(parents=True,exist_ok=True)
            partial=target.with_name(target.name+'.part')
            src=item['source']
            if src.startswith('modelscope:'):
                src='https://www.modelscope.ai/models/Yibo-Zhang/UltraTex/resolve/master/'+src.split(':',1)[1]
            hidden_run(['curl.exe','--fail','--location','--retry','3','--output',str(partial),src],check=True)
            if binary_hash and sha(partial)!=binary_hash:
                failures.append(f'download hash mismatch: {rel}');continue
            partial.replace(target)
        if not target.is_file() or not target.stat().st_size:
            failures.append(f'missing: {rel}')
        elif binary_hash and sha(target)!=binary_hash:
            failures.append(f'existing file hash mismatch: {rel}')
        else:
            print(f'OK {rel}' + ('' if binary_hash else ' (presence only; no verified digest)'))
    if failures: raise SystemExit('\n'.join(failures))
if __name__=='__main__':main()
