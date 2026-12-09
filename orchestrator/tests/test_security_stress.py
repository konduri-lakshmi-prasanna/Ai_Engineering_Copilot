# tests/test_security_stress.py
"""Stress‑test for the security middleware rate‑limiter.
The test spins up the FastAPI app (via TestClient) and issues a burst of
requests to a simple endpoint. After the configured request limit is reached,
the response should be HTTP 429.
"""

import asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient

# Import the registration helper and the singleton rate‑limiter so we can reset it
from orchestrator.middleware import register_security_middleware, get_rate_limiter

# Create a minimal FastAPI app with a dummy route
app = FastAPI()

@app.get("/ping")
async def ping():
    return {"msg": "pong"}

# Register the security middleware (adds rate limiting, headers, etc.)
register_security_middleware(app)

client = TestClient(app)

async def fire_requests(count: int):
    # Issue `count` GET requests sequentially (fast enough for the test)
    for _ in range(count):
        client.get("/ping")

def test_rate_limiter_stress():
    # Ensure a clean state before the test
    get_rate_limiter().reset()
    cfg = get_rate_limiter().config
    total_requests = cfg.requests_per_window + 5  # exceed limit by a few

    # Run the burst synchronously – the client is blocking, which is fine for this
    fire_requests(total_requests)

    # The last request should receive 429
    response = client.get("/ping")
    assert response.status_code == 429
    assert response.json()["detail"] == "Rate limit exceeded. Please slow down."
