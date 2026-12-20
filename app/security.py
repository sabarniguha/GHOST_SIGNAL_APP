"""Optional API-key protection and lightweight per-process rate limiting.

For production, put the service behind an identity-aware gateway and use a shared
rate limiter; this module is a safe local/demo guard, not distributed security.
"""
from collections import defaultdict, deque
from hashlib import sha256
from hmac import compare_digest
from os import getenv
from time import monotonic
from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

_PUBLIC_PATHS = {"/", "/health/ready", "/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}

class SecurityMiddleware(BaseHTTPMiddleware):
    def __init__(self, app):
        super().__init__(app)
        self.api_key = getenv("GHOST_SIGNAL_API_KEY", "").strip()
        self.rate_limit = max(1, int(getenv("GHOST_SIGNAL_RATE_LIMIT", "120")))
        self.window = max(1, int(getenv("GHOST_SIGNAL_RATE_WINDOW_SECONDS", "60")))
        self.hits = defaultdict(deque)

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if self.api_key and path not in _PUBLIC_PATHS and not path.startswith("/static/"):
            supplied = request.headers.get("x-api-key", "")
            if not compare_digest(sha256(supplied.encode()).digest(), sha256(self.api_key.encode()).digest()):
                return JSONResponse({"detail": "A valid X-API-Key header is required"}, status_code=401)
        now = monotonic()
        key = request.client.host if request.client else "unknown"
        bucket = self.hits[key]
        while bucket and now - bucket[0] > self.window:
            bucket.popleft()
        if len(bucket) >= self.rate_limit:
            return JSONResponse({"detail": "Rate limit exceeded", "retry_after_seconds": self.window}, status_code=429,
                                headers={"Retry-After": str(self.window)})
        bucket.append(now)
        return await call_next(request)
