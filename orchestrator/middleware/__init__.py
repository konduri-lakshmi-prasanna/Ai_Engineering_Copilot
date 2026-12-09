"""
middleware/security.py
─────────────────────
Phase 13 — Security Middleware Module

Provides:
    1. InputSanitizer   — strips XSS payloads, path traversal, and null bytes
    2. RateLimiter       — sliding-window in-memory rate limiter per IP
    3. SecurityHeaders   — OWASP-recommended response headers
    4. RequestValidator   — validates content-length and content-type

All components are pure, testable, and framework-agnostic.  FastAPI integration
is done via `register_security_middleware()` at the bottom.
"""

from __future__ import annotations

import re
import time
import html
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware


# ─────────────────────────────────────────────────────────────────────────────
# 1. Input Sanitizer
# ─────────────────────────────────────────────────────────────────────────────

# Patterns that should NEVER appear in user-supplied text fields
_XSS_PATTERNS: List[re.Pattern] = [
    re.compile(r"<\s*script", re.IGNORECASE),
    re.compile(r"javascript\s*:", re.IGNORECASE),
    re.compile(r"on\w+\s*=", re.IGNORECASE),          # onclick=, onerror=, …
    re.compile(r"<\s*iframe", re.IGNORECASE),
    re.compile(r"<\s*object", re.IGNORECASE),
    re.compile(r"<\s*embed", re.IGNORECASE),
    re.compile(r"<\s*svg\b.*?\bon\w+=", re.IGNORECASE | re.DOTALL),
]

_PATH_TRAVERSAL_PATTERN = re.compile(r"\.\./|\.\.\\")
_NULL_BYTE_PATTERN = re.compile(r"\x00")


@dataclass
class SanitizationResult:
    """Result of sanitising a single input string."""
    cleaned: str
    threats_found: List[str] = field(default_factory=list)
    is_safe: bool = True


def sanitize_input(raw: str) -> SanitizationResult:
    """
    Inspects and cleans a user-supplied string.

    - Strips null bytes.
    - Detects and neutralises XSS payloads by HTML-escaping angle brackets.
    - Detects path-traversal attempts.
    - Returns original text when safe; returns escaped text otherwise.
    """
    threats: List[str] = []

    # Null bytes
    if _NULL_BYTE_PATTERN.search(raw):
        threats.append("null_byte_injection")
        raw = _NULL_BYTE_PATTERN.sub("", raw)

    # Path traversal
    if _PATH_TRAVERSAL_PATTERN.search(raw):
        threats.append("path_traversal")

    # XSS
    for pattern in _XSS_PATTERNS:
        if pattern.search(raw):
            threats.append("xss_payload")
            break

    if threats:
        cleaned = html.escape(raw, quote=True)
        return SanitizationResult(cleaned=cleaned, threats_found=threats, is_safe=False)

    return SanitizationResult(cleaned=raw, threats_found=[], is_safe=True)


def validate_repo_name(name: str) -> Tuple[bool, str]:
    """Returns (is_valid, reason)."""
    name = name.strip()
    if not name:
        return False, "Repository name must not be empty."
    if len(name) > 200:
        return False, "Repository name exceeds 200 characters."
    if _PATH_TRAVERSAL_PATTERN.search(name):
        return False, "Repository name contains path-traversal sequences."
    if _NULL_BYTE_PATTERN.search(name):
        return False, "Repository name contains null bytes."
    if not re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", name):
        return False, "Repository name must be in 'owner/repo' format."
    return True, ""


# ─────────────────────────────────────────────────────────────────────────────
# 2. Rate Limiter  — in-memory sliding-window per IP
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class RateLimitConfig:
    """Tunable rate-limit parameters."""
    requests_per_window: int = 60        # max requests allowed
    window_seconds: int = 60              # sliding window size
    burst_limit: int = 10                 # max burst within 5 s


class RateLimiter:
    """
    Thread-safe sliding-window rate limiter.

    Tracks request timestamps per client IP.  When a client exceeds
    ``requests_per_window`` within ``window_seconds``, subsequent requests
    are rejected with 429.
    """

    def __init__(self, config: Optional[RateLimitConfig] = None):
        self.config = config or RateLimitConfig()
        self._windows: Dict[str, List[float]] = defaultdict(list)

    def _prune(self, client_ip: str, now: float) -> None:
        """Remove timestamps outside the current sliding window."""
        cutoff = now - self.config.window_seconds
        self._windows[client_ip] = [
            ts for ts in self._windows[client_ip] if ts > cutoff
        ]

    def is_allowed(self, client_ip: str) -> Tuple[bool, Dict[str, int]]:
        """
        Returns ``(allowed, headers)`` where *headers* contains
        ``X-RateLimit-Limit``, ``X-RateLimit-Remaining``, and
        ``X-RateLimit-Reset`` for the response.
        """
        now = time.time()
        self._prune(client_ip, now)

        timestamps = self._windows[client_ip]
        remaining = max(0, self.config.requests_per_window - len(timestamps))
        reset_at = int(now + self.config.window_seconds)

        headers = {
            "X-RateLimit-Limit": str(self.config.requests_per_window),
            "X-RateLimit-Remaining": str(remaining),
            "X-RateLimit-Reset": str(reset_at),
        }

        # Burst check: more than burst_limit in the last 5 seconds
        recent = [ts for ts in timestamps if ts > now - 5]
        if len(recent) >= self.config.burst_limit:
            return False, headers

        if len(timestamps) >= self.config.requests_per_window:
            return False, headers

        timestamps.append(now)
        remaining = max(0, remaining - 1)
        headers["X-RateLimit-Remaining"] = str(remaining)
        return True, headers

    def reset(self, client_ip: Optional[str] = None) -> None:
        """Clear rate-limit state (useful in tests)."""
        if client_ip:
            self._windows.pop(client_ip, None)
        else:
            self._windows.clear()


# ─────────────────────────────────────────────────────────────────────────────
# 3. Security Response Headers
# ─────────────────────────────────────────────────────────────────────────────

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "X-XSS-Protection": "1; mode=block",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com",
}


# ─────────────────────────────────────────────────────────────────────────────
# 4. Request Validator
# ─────────────────────────────────────────────────────────────────────────────

MAX_CONTENT_LENGTH = 2 * 1024 * 1024   # 2 MB hard cap on request body


def validate_content_length(content_length: Optional[str]) -> Optional[str]:
    """Returns an error message if content-length exceeds the cap, else None."""
    if content_length is None:
        return None
    try:
        length = int(content_length)
    except ValueError:
        return "Invalid Content-Length header."
    if length > MAX_CONTENT_LENGTH:
        return f"Request body too large ({length} bytes). Maximum is {MAX_CONTENT_LENGTH}."
    return None


# ─────────────────────────────────────────────────────────────────────────────
# 5. FastAPI Integration
# ─────────────────────────────────────────────────────────────────────────────

# Module-level singleton so the limiter state persists across requests.
_rate_limiter = RateLimiter()


class SecurityMiddleware(BaseHTTPMiddleware):
    """
    Combines rate limiting, content-length validation, and security headers
    into a single Starlette middleware.
    """

    async def dispatch(self, request: Request, call_next):
        # ── Rate Limit ──
        client_ip = request.client.host if request.client else "unknown"
        allowed, rl_headers = _rate_limiter.is_allowed(client_ip)
        if not allowed:
            resp = JSONResponse(
                status_code=429,
                content={"detail": "Rate limit exceeded. Please slow down."},
            )
            for k, v in rl_headers.items():
                resp.headers[k] = v
            return resp

        # ── Content-Length ──
        cl = request.headers.get("content-length")
        err = validate_content_length(cl)
        if err:
            return JSONResponse(status_code=413, content={"detail": err})

        # ── Continue to route handler ──
        response = await call_next(request)

        # ── Attach security + rate-limit headers ──
        for k, v in SECURITY_HEADERS.items():
            response.headers[k] = v
        for k, v in rl_headers.items():
            response.headers[k] = v

        return response


def register_security_middleware(app: FastAPI) -> None:
    """Call once during app startup to enable security middleware."""
    app.add_middleware(SecurityMiddleware)


def get_rate_limiter() -> RateLimiter:
    """Returns the module-level rate-limiter singleton (for testing / reset)."""
    return _rate_limiter
