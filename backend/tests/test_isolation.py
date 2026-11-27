"""Tests never read or write the developer's real knowledge base, and ignore test hosts set in backend/.env."""
import _isolation  # noqa: F401  -- must stay the first import (see _isolation.py)
import ast
import os
from pathlib import Path
import unittest

import observations
import page_guide

TESTS = Path(__file__).resolve().parent


class IsolationTests(unittest.TestCase):
    def test_every_test_module_imports_isolation_first(self):
        for path in sorted(TESTS.glob('test_*.py')):
            with self.subTest(module=path.name):
                tree = ast.parse(path.read_text(encoding='utf-8'))
                first = next(node for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom)))
                self.assertIsInstance(first, ast.Import)
                self.assertEqual([alias.name for alias in first.names], ['_isolation'])

    def test_knowledge_base_is_a_temporary_file(self):
        self.assertNotEqual(observations.DB_PATH.resolve(), _isolation.REAL_DB.resolve())
        self.assertEqual(observations.DB_PATH, _isolation.TEST_DB)

    def test_env_test_hosts_are_ignored(self):
        self.assertEqual(os.environ.get('WAJHAH_TEST_HOSTS'), '')
        page = {'url': 'https://zatca.gov.sa/ar/x', 'title': '', 'headings': [], 'fields': [], 'buttons': [],
                'targets': [], 'messages': []}
        with self.assertRaises(Exception):
            page_guide.PageSnapshot.model_validate(page)


if __name__ == '__main__':
    unittest.main()
