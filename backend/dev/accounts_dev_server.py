"""Development only: the real Wajhah API with accounts on an in-memory database, for trying accounts, password
management and saved complaints in the browser on a machine without MongoDB.

Everything is the real code (routes, checks, hashing, encryption, sessions); only the database engine is mongomock,
and it is emptied when the server stops. Without SMTP_HOST, e-mail codes are written to this server's log
(«dev_verification_code» and «dev_password_reset_code»). Never use this for real users.

    cd backend && .venv/bin/python dev/accounts_dev_server.py            # port 8000, where the site's /api goes
"""
import os
from pathlib import Path
import sys

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.chdir(BACKEND)
if os.getenv('WAJHAH_ENV') == 'production':
    raise SystemExit('accounts_dev_server.py is for development only')

import mongomock  # noqa: E402
import uvicorn  # noqa: E402

import accounts  # noqa: E402


class _Cursor:
    def __init__(self, cursor):
        self.cursor = cursor

    def sort(self, *args, **kwargs):
        self.cursor = self.cursor.sort(*args, **kwargs)
        return self

    async def to_list(self, length=None):
        return list(self.cursor)[:length]


class _Collection:
    def __init__(self, collection):
        self.collection = collection

    def find(self, *args, **kwargs):
        return _Cursor(self.collection.find(*args, **kwargs))

    def __getattr__(self, name):
        method = getattr(self.collection, name)

        async def call(*args, **kwargs):
            return method(*args, **kwargs)
        return call


class _Database:
    def __init__(self):
        self.db = mongomock.MongoClient().wajhah

    def __getattr__(self, name):
        return _Collection(self.db[name])


if __name__ == '__main__':
    os.environ.pop('SMTP_HOST', None)  # codes go to the log, never to a real inbox
    accounts.use_database(_Database())
    from main import app  # noqa: E402
    uvicorn.run(app, host='127.0.0.1', port=int(os.getenv('PORT', '8000')))
