"""Prepare public GitHub update files locally; does not upload anything."""
import ast
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
source = ROOT / 'main.py'
raw = source.read_bytes()
compile(raw, str(source), 'exec')
versions = [n.value.value for n in ast.parse(raw).body if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'APP_VERSION' for t in n.targets) and isinstance(n.value, ast.Constant)]
if len(versions) != 1 or not isinstance(versions[0], str) or not re.fullmatch(r'[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}', versions[0]):
    raise SystemExit('Set APP_VERSION to x.y.z in main.py first.')
version = versions[0]
folder = ROOT / 'updates'
manifest = folder / 'latest.json'
if manifest.exists():
    previous = json.loads(manifest.read_text(encoding='utf-8'))['version']
    if tuple(map(int, version.split('.'))) < tuple(map(int, previous.split('.'))):
        raise SystemExit('Cannot publish a lower version.')
target = folder / version / 'main.py'
if target.exists() and target.read_bytes() != raw:
    raise SystemExit('This version already has different content. Increase APP_VERSION.')
target.parent.mkdir(parents=True, exist_ok=True)
target.write_bytes(raw)
manifest.write_text(json.dumps({'version': version, 'sha256': hashlib.sha256(raw).hexdigest()}, indent=2)+'\n', encoding='utf-8')
print(f'Prepared updates/{version}/main.py and updates/latest.json. Upload both in one commit to branch main.')
