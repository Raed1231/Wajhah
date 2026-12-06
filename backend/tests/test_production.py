"""A public deployment cannot start with test settings; development is not affected."""
import _isolation  # noqa: F401  -- must stay the first import (see _isolation.py)
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import production

RECORDS_KEY = 'a2tr' * 10 + 'a2s='  # 32 bytes in base64

READY = {'WAJHAH_ENV': 'production', 'GEMINI_API_KEY': 'k', 'WAJHAH_TEST_HOSTS': '', 'WAJHAH_RATE_LIMITS': 'on',
         'WAJHAH_SESSION_KEY': 'ab' * 32,
         'WAJHAH_OBSERVATIONS_MIN_CONTRIBUTORS': '3', 'WAJHAH_OBSERVATIONS_SALT': 'a-private-random-value'}


class ProblemsTests(unittest.TestCase):
    def test_a_correct_production_setup_has_no_problems(self):
        self.assertEqual(production.problems(READY), [])
        production.check(READY)  # does not raise

    def test_each_unsafe_setting_is_named(self):
        cases = {
            'GEMINI_API_KEY': {'GEMINI_API_KEY': ''},
            'WAJHAH_TEST_HOSTS': {'WAJHAH_TEST_HOSTS': 'zatca.gov.sa'},
            'WAJHAH_RATE_LIMITS': {'WAJHAH_RATE_LIMITS': 'off'},
            'MIN_CONTRIBUTORS': {'WAJHAH_OBSERVATIONS_MIN_CONTRIBUTORS': '1'},
            'SALT': {'WAJHAH_OBSERVATIONS_SALT': 'wajhah-local'},
        }
        for name, change in cases.items():
            with self.subTest(name):
                found = production.problems({**READY, **change})
                self.assertEqual(len(found), 1, found)
                self.assertIn(name, found[0])

    def test_conversations_and_accounts_need_their_production_settings(self):
        for change, name in (({'WAJHAH_SESSION_KEY': ''}, 'WAJHAH_SESSION_KEY'), ({'WAJHAH_SESSION_KEY': 'not-hex'}, 'WAJHAH_SESSION_KEY'),
                             ({'WAJHAH_SESSION_KEY': 'ab' * 8}, 'WAJHAH_SESSION_KEY'),
                             ({'MONGODB_URI': 'mongodb+srv://cluster.example/db', 'WAJHAH_RECORDS_KEY': RECORDS_KEY}, 'SMTP_HOST'),
                             ({'MONGODB_URI': 'mongodb://127.0.0.1:27017', 'SMTP_HOST': 'smtp.example', 'WAJHAH_RECORDS_KEY': RECORDS_KEY}, 'MONGODB_URI'),
                             # Saved complaints are encrypted with this key (saved_complaints.py).
                             ({'MONGODB_URI': 'mongodb+srv://cluster.example/db', 'SMTP_HOST': 'smtp.example'}, 'WAJHAH_RECORDS_KEY'),
                             ({'MONGODB_URI': 'mongodb+srv://cluster.example/db', 'SMTP_HOST': 'smtp.example', 'WAJHAH_RECORDS_KEY': 'c2hvcnQ='}, 'WAJHAH_RECORDS_KEY')):
            with self.subTest(name=name, change=change):
                found = production.problems({**READY, **change})
                self.assertEqual(len(found), 1, found)
                self.assertIn(name, found[0])
        self.assertEqual(production.problems({**READY, 'MONGODB_URI': 'mongodb+srv://cluster.example/db', 'SMTP_HOST': 'smtp.example',
                                              'WAJHAH_RECORDS_KEY': RECORDS_KEY}), [])

    def test_defaults_are_not_production_ready(self):
        found = ' '.join(production.problems({'WAJHAH_ENV': 'production', 'GEMINI_API_KEY': 'k'}))
        self.assertIn('MIN_CONTRIBUTORS', found)
        self.assertIn('SALT', found)

    def test_vercel_needs_the_proxy_setting_and_no_local_knowledge_base(self):
        found = ' '.join(production.problems({**READY, 'VERCEL': '1'}))
        self.assertIn('WAJHAH_TRUST_PROXY', found)
        self.assertIn('WAJHAH_OBSERVATIONS=off', found)
        self.assertEqual(production.problems({**READY, 'VERCEL': '1', 'WAJHAH_TRUST_PROXY': '1', 'WAJHAH_OBSERVATIONS': 'off'}), [])

    def test_with_the_knowledge_base_off_its_settings_do_not_matter(self):
        self.assertEqual(production.problems({**READY, 'WAJHAH_OBSERVATIONS': 'off', 'WAJHAH_OBSERVATIONS_MIN_CONTRIBUTORS': '1',
                                              'WAJHAH_OBSERVATIONS_SALT': ''}), [])

    def test_development_is_never_blocked(self):
        production.check({'WAJHAH_TEST_HOSTS': 'zatca.gov.sa', 'WAJHAH_RATE_LIMITS': 'off'})
        production.check({'WAJHAH_ENV': 'development', 'WAJHAH_TEST_HOSTS': 'zatca.gov.sa'})

    def test_check_raises_and_names_the_problems(self):
        with self.assertRaises(RuntimeError) as raised:
            production.check({**READY, 'WAJHAH_TEST_HOSTS': 'zatca.gov.sa'})
        self.assertIn('WAJHAH_TEST_HOSTS', str(raised.exception))


class SessionKeyTests(unittest.TestCase):
    def run_python(self, code, key):
        backend = Path(__file__).resolve().parents[1]
        env = {**os.environ, 'WAJHAH_SESSION_KEY': key}
        return subprocess.run([sys.executable, '-c', code], cwd=backend, env=env, capture_output=True, text=True, timeout=60).stdout.strip()

    def test_a_configured_key_is_the_same_in_every_process(self):
        code = 'import conversation; print(conversation._SIGNING_KEY.hex())'
        self.assertEqual(self.run_python(code, 'cd' * 32), 'cd' * 32)
        self.assertEqual(self.run_python(code, 'cd' * 32), self.run_python(code, 'cd' * 32))

    def test_without_a_key_each_process_makes_its_own(self):
        code = 'import conversation; print(conversation._SIGNING_KEY.hex())'
        first, second = self.run_python(code, ''), self.run_python(code, 'too-short')
        self.assertEqual(len(first), 64)
        self.assertNotEqual(first, second)


class StartupTests(unittest.TestCase):
    def test_the_server_refuses_to_start_and_never_prints_secret_values(self):
        backend = Path(__file__).resolve().parents[1]
        secret_key, secret_salt = 'key-value-that-must-not-be-printed', 'wajhah-local'
        env = {**os.environ, 'WAJHAH_ENV': 'production', 'GEMINI_API_KEY': secret_key, 'WAJHAH_TEST_HOSTS': 'zatca.gov.sa',
               'WAJHAH_OBSERVATIONS_SALT': secret_salt, 'WAJHAH_OBSERVATIONS_DB': str(Path(tempfile.mkdtemp()) / 'kb.sqlite3')}
        result = subprocess.run([sys.executable, '-c', 'import main'], cwd=backend, env=env, capture_output=True, text=True, timeout=60)
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('WAJHAH_TEST_HOSTS', output)
        self.assertIn('Not starting', output)
        self.assertNotIn(secret_key, output)

    def test_development_starts_as_before(self):
        backend = Path(__file__).resolve().parents[1]
        env = {**os.environ, 'WAJHAH_ENV': '', 'WAJHAH_TEST_HOSTS': 'zatca.gov.sa', 'WAJHAH_OBSERVATIONS_DB': str(Path(tempfile.mkdtemp()) / 'kb.sqlite3')}
        result = subprocess.run([sys.executable, '-c', 'import main'], cwd=backend, env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr[-500:])


if __name__ == '__main__':
    unittest.main()
