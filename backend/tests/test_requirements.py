"""Every library the server imports is declared where it is installed from: requirements.txt at the project root
(Vercel) and backend/requirements.txt. A library that only arrives through another one breaks the server the day that
other one is dropped (cryptography came through google-genai; switching models would have removed it)."""
import _isolation  # noqa: F401  -- must stay the first import (see _isolation.py)
import ast
from pathlib import Path
import re
import sys
import unittest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
# The import name when it differs from the package name on PyPI.
PACKAGE = {'bson': 'pymongo', 'google': 'google-genai', 'dotenv': 'python-dotenv', 'multipart': 'python-multipart',
           'PIL': 'Pillow', 'pydantic_core': 'pydantic', 'starlette': 'fastapi', 'uvicorn': 'uvicorn'}


def declared(path):
    names = set()
    for line in path.read_text(encoding='utf-8').splitlines():
        line = line.split('#')[0].strip()
        if line:
            names.add(re.split(r'[=<>!~\[ ]', line, maxsplit=1)[0].lower())
    return names


def third_party_imports():
    local = {path.stem for path in BACKEND.glob('*.py')}
    found = {}
    for path in BACKEND.glob('*.py'):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else \
                [node.module] if isinstance(node, ast.ImportFrom) and node.module and not node.level else []
            for name in names:
                top = name.split('.')[0]
                if top not in local and top not in sys.stdlib_module_names:
                    found.setdefault(top, set()).add(path.name)
    return found


class RequirementsTests(unittest.TestCase):
    def test_every_server_import_is_declared_for_vercel_and_for_the_backend(self):
        root, backend = declared(ROOT / 'requirements.txt'), declared(BACKEND / 'requirements.txt')
        for module, files in sorted(third_party_imports().items()):
            package = PACKAGE.get(module, module).lower()
            if package == 'uvicorn':
                continue  # the local dev server only; Vercel runs the app itself
            with self.subTest(module=module, files=sorted(files)):
                self.assertIn(package, root, f'{module} (used in {sorted(files)}) is missing from requirements.txt')
                self.assertIn(package, backend, f'{module} (used in {sorted(files)}) is missing from backend/requirements.txt')

    def test_the_two_files_pin_the_same_versions(self):
        def pins(path):
            return {line.split('==')[0].lower(): line.split('==')[1].strip() for line in path.read_text(encoding='utf-8').splitlines()
                    if '==' in line and not line.lstrip().startswith('#')}
        root, backend = pins(ROOT / 'requirements.txt'), pins(BACKEND / 'requirements.txt')
        for package, version in root.items():
            with self.subTest(package=package):
                self.assertEqual(backend.get(package), version)


if __name__ == '__main__':
    unittest.main()
