"""Build the Chrome Web Store version of the extension, without anything that is for testing only.

    python3 extension/dev/build_release.py            # writes build/extension-release/ and build/wajhah-extension-<version>.zip

What changes from the development folder:
- manifest: test hosts (zatca.gov.sa, localhost, 127.0.0.1) are removed from host_permissions and from
  every content script; only the covered authorities and the Wajhah site stay.
- sidepanel.js: DEV_BUILD = false, so the test parameters (targetTab, watchWindow, allowAny) do nothing and
  the server address cannot be changed.
- dev/ and README.md are left out.

The build stops with an error, and writes nothing usable, if any test host or development switch is left.
"""
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'extension'
# The only hosts the store version may touch: the covered authorities and the Wajhah site.
ALLOWED_HOSTS = {'tawasul.moe.gov.sa', '937.moh.gov.sa', 'selfservice.hrsd.gov.sa', 'misa.gov.sa', 'www.misa.gov.sa',
                 'investsaudi.sa', 'www.investsaudi.sa', 'e.gmedia.gov.sa', 'wajhah-app.vercel.app'}
TEST_ONLY = re.compile(r'zatca\.gov\.sa|localhost|127\.0\.0\.1')
LEFT_OUT = {'dev', 'README.md', '.DS_Store'}


def _host(pattern: str) -> str:
    match = re.match(r'^(\*|https?)://([^/]+)/', pattern)
    return match.group(2) if match else ''


def release_manifest(manifest: dict) -> dict:
    manifest = json.loads(json.dumps(manifest))
    manifest['host_permissions'] = [p for p in manifest.get('host_permissions', []) if not TEST_ONLY.search(p)]
    scripts = []
    for entry in manifest.get('content_scripts', []):
        matches = [p for p in entry['matches'] if not TEST_ONLY.search(p)]
        if matches:
            scripts.append({**entry, 'matches': matches})
    manifest['content_scripts'] = scripts
    return manifest


def problems(folder: Path) -> list[str]:
    """Everything that must not reach the store."""
    found = []
    manifest = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
    patterns = manifest.get('host_permissions', []) + [p for e in manifest.get('content_scripts', []) for p in e['matches']]
    for pattern in patterns:
        if not pattern.startswith('https://'):
            found.append(f'manifest: not https: {pattern}')
        if _host(pattern) not in ALLOWED_HOSTS:
            found.append(f'manifest: host not covered: {pattern}')
    for path in sorted(folder.rglob('*')):
        if path.is_file() and path.suffix in ('.js', '.json', '.html', '.css'):
            text = path.read_text(encoding='utf-8')
            if TEST_ONLY.search(text):
                found.append(f'{path.relative_to(folder)}: mentions a test host')
            if 'DEV_BUILD = true' in text:
                found.append(f'{path.relative_to(folder)}: DEV_BUILD is still on')
    if 'const DEV_BUILD = false;' not in (folder / 'sidepanel.js').read_text(encoding='utf-8'):
        found.append('sidepanel.js: DEV_BUILD = false is missing')
    for left in LEFT_OUT:
        if (folder / left).exists():
            found.append(f'{left} must not be in the store version')
    return found


def build(out_dir: Path) -> Path:
    """Write the store version into out_dir and a zip next to it. Raises if anything test-only is left."""
    work = Path(tempfile.mkdtemp(prefix='wajhah-release-'))
    target = work / 'extension'
    shutil.copytree(SOURCE, target, ignore=lambda _dir, names: [n for n in names if n in LEFT_OUT or n == '__pycache__'])
    manifest = release_manifest(json.loads((SOURCE / 'manifest.json').read_text(encoding='utf-8')))
    (target / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    panel = target / 'sidepanel.js'
    text = panel.read_text(encoding='utf-8')
    if text.count('const DEV_BUILD = true;') != 1:
        raise RuntimeError('sidepanel.js: expected exactly one "const DEV_BUILD = true;"')
    panel.write_text(text.replace('const DEV_BUILD = true;', 'const DEV_BUILD = false;'), encoding='utf-8')
    found = problems(target)
    if found:
        shutil.rmtree(work, ignore_errors=True)
        raise RuntimeError('Not built, the store version would contain:\n- ' + '\n- '.join(found))
    final = out_dir / 'extension-release'
    if final.exists():
        shutil.rmtree(final)
    out_dir.mkdir(parents=True, exist_ok=True)
    shutil.move(str(target), final)
    shutil.rmtree(work, ignore_errors=True)
    archive = out_dir / f"wajhah-extension-{manifest['version']}.zip"
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as zipped:
        for path in sorted(final.rglob('*')):
            if path.is_file():
                zipped.write(path, path.relative_to(final))
    return archive


if __name__ == '__main__':
    try:
        archive = build(ROOT / 'build')
    except RuntimeError as error:
        print(error, file=sys.stderr)
        sys.exit(1)
    print(f'store version: {archive.parent / "extension-release"}\nzip: {archive}')
