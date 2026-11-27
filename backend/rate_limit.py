"""Per-client request limits, so one client cannot use up the AI provider's quota or flood sign-up e-mails.

Sliding windows kept in memory. That is enough for one server process. On serverless hosting (Vercel) each
instance keeps its own counts, so a shared store (for example Redis) is needed there before relying on it.

Settings (environment):
- WAJHAH_RATE_LIMITS=off                 switch everything off (tests and the e2e stand-in server do this)
- WAJHAH_RATE_AI_PER_MINUTE / _PER_HOUR  per client, on the endpoints that call the AI (default 20 / 200)
- WAJHAH_RATE_AI_GLOBAL_PER_MINUTE       all clients together; 0 = off (set it below the provider's quota)
- WAJHAH_RATE_AUTH_PER_10_MINUTES        per client, sign-up / sign-in / new code (default 10)
- WAJHAH_TRUST_PROXY=1                   behind a proxy that sets X-Real-IP / X-Forwarded-For (Vercel);
                                         otherwise those headers are ignored, because a client can forge them.
"""
from collections import OrderedDict, deque
import math
import os
import threading
import time

# Paths whose requests call the AI provider, and the account paths that send e-mail or check passwords.
AI_PATHS = frozenset({'/route', '/route-with-attachment', '/follow-up', '/analyze-attachment', '/page-guide'})
AUTH_PATHS = frozenset({'/auth/register', '/auth/login', '/auth/resend-code', '/auth/verify'})
MAX_CLIENTS = 50_000  # memory bound: the least recently seen clients are forgotten first


def _int(name, default):
    try:
        return max(0, int(os.getenv(name, default)))
    except ValueError:
        return default


def enabled() -> bool:
    return os.getenv('WAJHAH_RATE_LIMITS', 'on').lower() not in ('0', 'off', 'false', 'no')


def limits_for(path: str) -> list[tuple[str, int, int]]:
    """(name, allowed requests, window in seconds) for this path; read each time so settings can change."""
    if path in AI_PATHS:
        rules = [('ai-minute', _int('WAJHAH_RATE_AI_PER_MINUTE', 20), 60),
                 ('ai-hour', _int('WAJHAH_RATE_AI_PER_HOUR', 200), 3600)]
        return [rule for rule in rules if rule[1]]
    if path in AUTH_PATHS:
        allowed = _int('WAJHAH_RATE_AUTH_PER_10_MINUTES', 10)
        return [('auth', allowed, 600)] if allowed else []
    return []


def global_limit_for(path: str) -> int:
    return _int('WAJHAH_RATE_AI_GLOBAL_PER_MINUTE', 0) if path in AI_PATHS else 0


class Limiter:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.hits: OrderedDict[tuple, deque] = OrderedDict()
        self.lock = threading.Lock()

    def _wait(self, key, allowed, window, now):
        """Seconds to wait if this request would go over the limit, else 0 (and the request is counted)."""
        hits = self.hits.get(key)
        if hits is None:
            hits = self.hits[key] = deque()
        self.hits.move_to_end(key)
        while hits and hits[0] <= now - window:
            hits.popleft()
        if len(hits) >= allowed:
            return max(1, math.ceil(hits[0] + window - now))
        return 0

    def check(self, client: str, path: str) -> int:
        """0 if the request may go ahead (and it is counted), else the seconds until it may."""
        rules = [(('client', name, client), allowed, window) for name, allowed, window in limits_for(path)]
        overall = global_limit_for(path)
        if overall:
            rules.append((('all', 'ai-minute'), overall, 60))
        if not rules:
            return 0
        now = self.clock()
        with self.lock:
            waits = [self._wait(key, allowed, window, now) for key, allowed, window in rules]
            if any(waits):
                return max(waits)
            for key, _allowed, _window in rules:
                self.hits[key].append(now)
            while len(self.hits) > MAX_CLIENTS:
                self.hits.popitem(last=False)
        return 0

    def reset(self):
        with self.lock:
            self.hits.clear()


limiter = Limiter()


def client_key(headers, peer: str | None) -> str:
    if os.getenv('WAJHAH_TRUST_PROXY', '').lower() in ('1', 'true', 'yes'):
        real = (headers.get('x-real-ip') or '').strip()
        forwarded = (headers.get('x-forwarded-for') or '').split(',')[0].strip()
        if real or forwarded:
            return real or forwarded
    return peer or 'unknown'
