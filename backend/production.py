"""Settings a public deployment must have. With WAJHAH_ENV=production the server refuses to start while
any of these is wrong, so a test setting cannot reach real users by mistake.

Only names and reasons are reported, never values (the key and the salt are secrets).
"""
import os

MIN_CONTRIBUTORS_IN_PRODUCTION = 3
DEV_SALTS = {'', 'wajhah-local', 'wajhah-test'}


def is_production(env=None) -> bool:
    env = os.environ if env is None else env
    return env.get('WAJHAH_ENV', '').strip().lower() == 'production'


def _on(env, name, default):
    return env.get(name, default).strip().lower() not in ('0', 'off', 'false', 'no')


def problems(env=None) -> list[str]:
    """What is wrong for a public deployment. Empty means ready."""
    env = os.environ if env is None else env
    found = []
    provider = env.get('WAJHAH_AI_PROVIDER', 'gemini').strip().lower() or 'gemini'
    if provider == 'openai_compatible':
        for name in ('WAJHAH_AI_API_KEY', 'WAJHAH_AI_MODEL'):
            if not env.get(name, '').strip():
                found.append(f'{name} is not set (WAJHAH_AI_PROVIDER=openai_compatible)')
        if not env.get('WAJHAH_AI_BASE_URL', '').strip().startswith('https://'):
            found.append('WAJHAH_AI_BASE_URL must be an https:// address')
    elif not env.get('GEMINI_API_KEY', '').strip():
        found.append('GEMINI_API_KEY is not set')
    if env.get('WAJHAH_TEST_HOSTS', '').strip():
        found.append('WAJHAH_TEST_HOSTS must be empty: test hosts get guidance only in development')
    try:
        session_key = bytes.fromhex(env.get('WAJHAH_SESSION_KEY', '').strip())
    except ValueError:
        session_key = b''
    if len(session_key) < 32:
        found.append('WAJHAH_SESSION_KEY must be 64+ hex characters (python3 -c "import secrets; print(secrets.token_hex(32))"): '
                     'without it conversations break between server instances and on every restart')
    mongo = env.get('MONGODB_URI', '').strip()
    if mongo and not env.get('SMTP_HOST', '').strip():
        found.append('SMTP_HOST is not set while accounts are on (MONGODB_URI): verification codes would be written '
                     'to the log instead of sent')
    if mongo:
        try:
            import base64
            records_key = base64.b64decode(env.get('WAJHAH_RECORDS_KEY', '').strip(), validate=True)
        except ValueError:
            records_key = b''
        if len(records_key) != 32:
            found.append('WAJHAH_RECORDS_KEY must be 32 random bytes in base64 (python3 -c "import base64, secrets; '
                         'print(base64.b64encode(secrets.token_bytes(32)).decode())"): saved complaints are encrypted with it; '
                         'keep it safe, a lost key makes them unreadable')
    if mongo and ('127.0.0.1' in mongo or 'localhost' in mongo):
        found.append('MONGODB_URI points at this machine: accounts need a hosted database')
    if not _on(env, 'WAJHAH_RATE_LIMITS', 'on'):
        found.append('WAJHAH_RATE_LIMITS must not be off')
    if env.get('VERCEL') and env.get('WAJHAH_TRUST_PROXY', '').strip().lower() not in ('1', 'true', 'yes'):
        found.append('WAJHAH_TRUST_PROXY=1 is needed on Vercel, or every user is counted as the proxy')
    if _on(env, 'WAJHAH_OBSERVATIONS', 'on'):
        try:
            contributors = int(env.get('WAJHAH_OBSERVATIONS_MIN_CONTRIBUTORS', '1'))
        except ValueError:
            contributors = 0
        if contributors < MIN_CONTRIBUTORS_IN_PRODUCTION:
            found.append(f'WAJHAH_OBSERVATIONS_MIN_CONTRIBUTORS must be at least {MIN_CONTRIBUTORS_IN_PRODUCTION}: '
                         'one install alone must not decide what everyone sees')
        if env.get('WAJHAH_OBSERVATIONS_SALT', '').strip() in DEV_SALTS:
            found.append('WAJHAH_OBSERVATIONS_SALT must be a private random value: the default lets anyone link '
                         'contributor hashes to installs')
        if env.get('VERCEL'):
            found.append('the knowledge base is SQLite on local disk, which Vercel does not keep: '
                         'set WAJHAH_OBSERVATIONS=off until a hosted store is added')
    return found


def check(env=None) -> None:
    """Raise when production settings are wrong; do nothing outside production."""
    if not is_production(env):
        return
    found = problems(env)
    if found:
        raise RuntimeError('Not starting: production settings are not safe:\n- ' + '\n- '.join(found))
