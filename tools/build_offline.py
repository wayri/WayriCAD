"""Build a self-contained offline installer from a validated current PCM feed."""
import hashlib
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def build(root=ROOT):
    packages = json.loads((root / 'pcm/pkgs.json').read_bytes())['packages']
    current = {p['identifier']: p['versions'][0] for p in packages}
    inventory = sorted(root.glob('*_plugin/metadata.json'))
    if not inventory or len(inventory) != len(current):
        raise ValueError('Feed and plugin inventory differ')
    checks = {}
    files = [root / 'tools/install_suite.py', root / 'LICENSE', *inventory]
    for path in inventory:
        meta = json.loads(path.read_bytes())
        item = current.pop(meta['identifier'])
        version = meta['versions'][0]['version']
        name = 'WayriCAD-' + path.parent.name.removesuffix('_plugin').replace('_', '-') + '-' + version + '-PCM.zip'
        package = root / 'releases' / name
        if item['version'] != version or hashlib.sha256(package.read_bytes()).hexdigest() != item['download_sha256']:
            raise ValueError(f'Unverified package {name}')
        checks[name] = item['download_sha256']
        files.append(package)
    target = root / 'releases' / f'WayriCAD-offline-{version}.zip'
    with zipfile.ZipFile(target, 'w') as archive:
        for file in files:
            archive.write(file, file.relative_to(root).as_posix())
        archive.writestr('checksums.json', json.dumps(checks, indent=2))
        archive.writestr('README.txt', """WayriCAD offline plugin installer for KiCad 10
Extract this entire archive. Close KiCad. From the extracted folder, with Python 3.10+:
  python tools/install_suite.py
Review the destinations, then install:
  python tools/install_suite.py --apply
On macOS or Linux use python3. Existing plugin directories are backed up.
Restart KiCad. The installer does not change PCM's registry or repository settings.
Optional solver runtimes are separate. For individual installs use the ZIPs
inside releases/ with PCM Install from File. Do not import the outer ZIP into PCM.
""")
    return target


if __name__ == '__main__':
    print(build())
