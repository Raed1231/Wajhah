"""Keep every test run away from the developer's local data and settings.

Every test module imports this first (enforced by test_isolation.py), so the rules hold however the
tests are run: `unittest discover`, `pytest`, or one file directly.

- The knowledge base of observed forms goes to a fresh temporary SQLite file, never
  backend/data/observations.sqlite3 (the real one fills up as the extension is used).
- Settings in backend/.env that change behaviour under test are pinned before ai_gateway loads
  .env: python-dotenv never overrides a variable that is already set.
"""
import os
from pathlib import Path
import sys
import tempfile

BACKEND = Path(__file__).resolve().parents[1]
REAL_DB = BACKEND / 'data' / 'observations.sqlite3'
TEST_DB = Path(tempfile.mkdtemp(prefix='wajhah-obs-')) / 'observations.sqlite3'

PINNED = {
    'WAJHAH_OBSERVATIONS_DB': str(TEST_DB),
    'WAJHAH_OBSERVATIONS': 'on',
    'WAJHAH_OBSERVATIONS_MIN_CONTRIBUTORS': '1',
    'WAJHAH_OBSERVATIONS_SALT': 'wajhah-test',
    'WAJHAH_TEST_HOSTS': '',  # a local .env may list test hosts; tests opt in with patch.dict
    'WAJHAH_RATE_LIMITS': 'off',  # many quick requests from one test client; test_rate_limit.py opts in
    'WAJHAH_TRUST_PROXY': '',
}

# The test database is always this run's own; anything set from outside is replaced, not trusted.
os.environ.update(PINNED)

if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

# If something imported the store before this module ran, point it at the test database too.
if 'observations' in sys.modules:
    sys.modules['observations'].DB_PATH = TEST_DB
