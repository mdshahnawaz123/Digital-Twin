"""Random tokens, hashing, PKCE and a small rate limiter."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
import time
from collections import defaultdict, deque


def random_token(n: int = 32) -> str:
    return secrets.token_urlsafe(n)


def sha256_hex(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def pkce_challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")


def same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


class RateLimiter:
    def __init__(self, per_min: int):
        self.per_min = per_min
        self.hits: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def allow(self, key: str) -> bool:
        if self.per_min <= 0:
            return True
        t = time.monotonic()
        with self.lock:
            if len(self.hits) > 10000:        # forget addresses that have been quiet for a minute
                for k in [k for k, v in self.hits.items() if not v or t - v[-1] > 60]:
                    del self.hits[k]
            q = self.hits[key]
            while q and t - q[0] > 60:
                q.popleft()
            if len(q) >= self.per_min:
                return False
            q.append(t)
            return True


def keyed_hash(key: str, value: str) -> str:
    """One way only, and without the key not even by trying all values (some sign-in numbers are short)."""
    return hmac.new(hashlib.sha256(("mark:" + key).encode()).digest(), value.encode(), hashlib.sha256).hexdigest()
