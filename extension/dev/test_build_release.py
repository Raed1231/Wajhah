"""The store version of the extension has no test hosts and no development switches.

    python3 -m unittest discover -s extension/dev -p 'test_build_release.py'
"""
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_release  # noqa: E402


class ReleaseBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = Path(tempfile.mkdtemp())
        cls.archive = build_release.build(cls.out)
        cls.folder = cls.out / 'extension-release'
        cls.manifest = json.loads((cls.folder / 'manifest.json').read_text(encoding='utf-8'))

    def test_only_the_covered_authorities_and_the_wajhah_site(self):
        hosts = {build_release._host(p) for p in self.manifest['host_permissions']}
        self.assertEqual(hosts, build_release.ALLOWED_HOSTS)
        readers = [p for e in self.manifest['content_scripts'] if 'content.js' in e['js'] for p in e['matches']]
        self.assertNotIn('zatca.gov.sa', ' '.join(readers))
        self.assertIn('https://e.gmedia.gov.sa/*', readers)

    def test_the_site_bridge_runs_on_the_wajhah_site_only(self):
        bridge = [p for e in self.manifest['content_scripts'] if 'wajhah-bridge.js' in e['js'] for p in e['matches']]
        self.assertEqual(bridge, ['https://wajhah-app.vercel.app/*'])

    def test_development_switches_are_off(self):
        panel = (self.folder / 'sidepanel.js').read_text(encoding='utf-8')
        self.assertIn('const DEV_BUILD = false;', panel)
        self.assertNotIn('DEV_BUILD = true', panel)

    def test_nothing_test_only_is_left(self):
        self.assertEqual(build_release.problems(self.folder), [])
        self.assertFalse((self.folder / 'dev').exists())

    def test_the_development_folder_is_not_changed(self):
        source = json.loads((build_release.SOURCE / 'manifest.json').read_text(encoding='utf-8'))
        self.assertIn('https://zatca.gov.sa/*', source['host_permissions'])  # tests still need it
        self.assertIn('const DEV_BUILD = true;', (build_release.SOURCE / 'sidepanel.js').read_text(encoding='utf-8'))

    def test_the_zip_holds_the_same_files(self):
        with zipfile.ZipFile(self.archive) as zipped:
            names = set(zipped.namelist())
        self.assertIn('manifest.json', names)
        self.assertIn('sidepanel.js', names)
        self.assertFalse(any(name.startswith('dev/') for name in names))
        self.assertEqual(names, {str(p.relative_to(self.folder)) for p in self.folder.rglob('*') if p.is_file()})

    def test_a_left_over_test_host_stops_the_build(self):
        folder = Path(tempfile.mkdtemp())
        (folder / 'manifest.json').write_text(json.dumps({'host_permissions': ['http://localhost:8000/*'], 'content_scripts': []}), encoding='utf-8')
        (folder / 'sidepanel.js').write_text('const DEV_BUILD = true;\n', encoding='utf-8')
        found = ' '.join(build_release.problems(folder))
        self.assertIn('not https', found)
        self.assertIn('mentions a test host', found)
        self.assertIn('DEV_BUILD is still on', found)


if __name__ == '__main__':
    unittest.main()
