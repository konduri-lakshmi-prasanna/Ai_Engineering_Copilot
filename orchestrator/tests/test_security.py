# tests/test_security.py
"""Unit tests for the security middleware components.
These tests cover sanitisation, repository name validation, rate limiting and
content‑length validation.
"""

import time
from fastapi import HTTPException

# Import the security module (the package init file provides the symbols)
from orchestrator.middleware import (
    sanitize_input,
    SanitizationResult,
    validate_repo_name,
    RateLimiter,
    get_rate_limiter,
    validate_content_length,
    SECURITY_HEADERS,
)


def test_sanitize_input_safe():
    # A benign string should be returned unchanged and marked safe
    result = sanitize_input("Hello, world!")
    assert isinstance(result, SanitizationResult)
    assert result.is_safe
    assert result.cleaned == "Hello, world!"
    assert result.threats_found == []


def test_sanitize_input_xss_and_path():
    # String containing XSS and path traversal should be escaped and flagged
    payload = "<script>alert('x');../evil"
    result = sanitize_input(payload)
    assert not result.is_safe
    # The output should be HTML‑escaped
    assert result.cleaned == "&lt;script&gt;alert('x');../evil"
    # Both threats should be reported (order not important)
    assert set(result.threats_found) == {"xss_payload", "path_traversal"}


def test_sanitize_input_null_byte():
    payload = "test\x00payload"
    result = sanitize_input(payload)
    assert not result.is_safe
    # Null byte removed and escaped (no special chars, so unchanged aside from removal)
    assert result.cleaned == "testpayload"
    assert "null_byte_injection" in result.threats_found


def test_validate_repo_name():
    # Valid repo name
    ok, msg = validate_repo_name("alice/project")
    assert ok and msg == ""
    # Empty name
    ok, msg = validate_repo_name("   ")
    assert not ok and "must not be empty" in msg
    # Too long
    long_name = "a" * 201 + "/repo"
    ok, msg = validate_repo_name(long_name)
    assert not ok and "exceeds 200" in msg
    # Path traversal
    ok, msg = validate_repo_name("../evil/repo")
    assert not ok and "path-traversal" in msg
    # Invalid format
    ok, msg = validate_repo_name("invalidformat")
    assert not ok and "'owner/repo'" in msg


def test_rate_limiter_basic_allow():
    limiter = RateLimiter()
    client_ip = "1.2.3.4"
    allowed, headers = limiter.is_allowed(client_ip)
    assert allowed
    # Headers must contain the three standard fields
    for key in ["X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Reset"]:
        assert key in headers
    # After a single request, remaining should be limit-1
    assert int(headers["X-RateLimit-Remaining"]) == limiter.config.requests_per_window - 1


def test_rate_limiter_exceeds_limit():
    limiter = RateLimiter()
    ip = "5.5.5.5"
    # Exhaust the allowed number of requests
    for _ in range(limiter.config.requests_per_window):
        allowed, _ = limiter.is_allowed(ip)
        assert allowed
    # Next request should be rejected
    allowed, hdr = limiter.is_allowed(ip)
    assert not allowed
    assert int(hdr["X-RateLimit-Remaining"]) == 0
    # Reset and allow again
    limiter.reset(ip)
    allowed, _ = limiter.is_allowed(ip)
    assert allowed


def test_rate_limiter_burst_limit():
    # Use a tiny burst window to trigger the burst check (default 5 s)
    limiter = RateLimiter()
    ip = "9.9.9.9"
    # Rapidly fire burst_limit+1 requests (default burst_limit=10)
    for i in range(limiter.config.burst_limit + 1):
        allowed, _ = limiter.is_allowed(ip)
        # First burst_limit requests should be allowed, the extra one rejected
        if i < limiter.config.burst_limit:
            assert allowed
        else:
            assert not allowed


def test_validate_content_length():
    # No header → no error
    assert validate_content_length(None) is None
    # Valid integer under limit
    assert validate_content_length(str(1024)) is None
    # Non‑integer
    err = validate_content_length("not-an-int")
    assert err == "Invalid Content-Length header."
    # Exceeds limit
    over = str(3 * 1024 * 1024)  # 3 MB > 2 MB cap
    err = validate_content_length(over)
    assert "Request body too large" in err


def test_security_headers_constant():
    # Ensure the constant includes the expected keys
    expected_keys = {
        "X-Content-Type-Options",
        "X-Frame-Options",
        "X-XSS-Protection",
        "Referrer-Policy",
        "Permissions-Policy",
        "Cache-Control",
        "Content-Security-Policy",
    }
    assert set(SECURITY_HEADERS.keys()) == expected_keys
