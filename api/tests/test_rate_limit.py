"""Tests for rate limiting middleware."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from api.app.middleware.rate_limit import RateLimitMiddleware


@pytest.fixture
def rate_limit_app():
    """Create a minimal FastAPI app with rate limiting."""
    app = FastAPI()
    app.add_middleware(
        RateLimitMiddleware,
        limits={"/api/login": (2, 60), "/api/payments/": (5, 60)},
        fallback_limit=(10, 60),
    )

    @app.get("/api/health")
    async def health():
        return {"status": "ok"}

    @app.post("/api/login")
    async def login():
        return {"token": "test"}

    @app.get("/other")
    async def other():
        return {"data": "test"}

    return app


class TestRateLimitMiddleware:
    def test_exempt_path_not_rate_limited(self, rate_limit_app):
        """Health endpoint should not be rate limited."""
        client = TestClient(rate_limit_app)

        # Make many requests — should all succeed
        for _ in range(20):
            resp = client.get("/api/health")
            assert resp.status_code == 200

    def test_rate_limit_headers_present(self, rate_limit_app):
        """Response should include rate limit headers."""
        mock_redis = AsyncMock()
        mock_redis.zremrangebyscore = AsyncMock()
        mock_redis.zcard = AsyncMock(return_value=0)
        mock_redis.zadd = AsyncMock()
        mock_redis.expire = AsyncMock()

        mock_client = AsyncMock()
        mock_client.client = mock_redis

        with patch(
            "api.app.middleware.rate_limit.redis_client",
            mock_client,
        ):
            client = TestClient(rate_limit_app)
            resp = client.post("/api/login")

        assert resp.status_code == 200
        assert "X-RateLimit-Limit" in resp.headers
        assert "X-RateLimit-Window" in resp.headers
        assert resp.headers["X-RateLimit-Limit"] == "2"

    def test_rate_limit_429_response(self, rate_limit_app):
        """Should return 429 when limit exceeded."""
        import time

        future_ts = time.time() + 30  # 30 seconds in the future

        mock_redis = AsyncMock()
        mock_redis.zremrangebyscore = AsyncMock()
        mock_redis.zcard = AsyncMock(return_value=5)  # Over limit
        mock_redis.zrange = AsyncMock(return_value=[[b"", future_ts]])

        mock_client = AsyncMock()
        mock_client.client = mock_redis

        with patch(
            "api.app.middleware.rate_limit.redis_client",
            mock_client,
        ):
            client = TestClient(rate_limit_app)
            resp = client.post("/api/login")

        assert resp.status_code == 429
        # Retry-After should be approximately future_ts + window - now ≈ 90s
        retry_after = int(resp.headers["Retry-After"])
        assert 85 <= retry_after <= 95
        assert "Too many requests" in resp.text

    def test_fallback_limit_for_unmatched_paths(self, rate_limit_app):
        """Paths without specific limits use fallback."""
        mock_redis = AsyncMock()
        mock_redis.zremrangebyscore = AsyncMock()
        mock_redis.zcard = AsyncMock(return_value=0)
        mock_redis.zadd = AsyncMock()
        mock_redis.expire = AsyncMock()

        mock_client = AsyncMock()
        mock_client.client = mock_redis

        with patch(
            "api.app.middleware.rate_limit.redis_client",
            mock_client,
        ):
            client = TestClient(rate_limit_app)
            resp = client.get("/other")

        assert resp.status_code == 200
        assert resp.headers["X-RateLimit-Limit"] == "10"

    def test_client_ip_from_x_forwarded_for(self, rate_limit_app):
        """Should use X-Forwarded-For header for client IP."""
        mock_redis = AsyncMock()
        mock_redis.zremrangebyscore = AsyncMock()
        mock_redis.zcard = AsyncMock(return_value=0)
        mock_redis.zadd = AsyncMock()
        mock_redis.expire = AsyncMock()

        mock_client = AsyncMock()
        mock_client.client = mock_redis

        with patch(
            "api.app.middleware.rate_limit.redis_client",
            mock_client,
        ):
            client = TestClient(rate_limit_app)
            resp = client.post(
                "/api/login",
                headers={"X-Forwarded-For": "1.2.3.4, 5.6.7.8"},
            )

        assert resp.status_code == 200
        # Check Redis key includes the forwarded IP
        calls = mock_redis.zadd.call_args_list
        assert len(calls) > 0
        redis_key = calls[0][0][0]
        assert "1.2.3.4" in redis_key

    def test_redis_failure_fail_open(self, rate_limit_app):
        """If Redis fails, allow the request (fail open)."""
        mock_redis = AsyncMock()
        mock_redis.zremrangebyscore = AsyncMock(side_effect=Exception("Redis down"))

        mock_client = AsyncMock()
        mock_client.client = mock_redis

        with patch(
            "api.app.middleware.rate_limit.redis_client",
            mock_client,
        ):
            client = TestClient(rate_limit_app)
            resp = client.post("/api/login")

        assert resp.status_code == 200


def _full_redis(count: int):
    import time

    mock_redis = AsyncMock()
    mock_redis.zremrangebyscore = AsyncMock()
    mock_redis.zcard = AsyncMock(return_value=count)
    mock_redis.zadd = AsyncMock()
    mock_redis.expire = AsyncMock()
    mock_redis.zrange = AsyncMock(return_value=[[b"", time.time()]])
    mock_client = AsyncMock()
    mock_client.client = mock_redis
    return mock_client


class TestServerAndBoothTraffic:
    """Server-hosted booth bridge + local browser share 127.0.0.1 (site, 2026-12-01)."""

    def test_loopback_skips_fallback_but_not_named_limits(self, rate_limit_app):
        with patch("api.app.middleware.rate_limit.redis_client", _full_redis(99)):
            client = TestClient(rate_limit_app)
            local = {"X-Real-IP": "127.0.0.1"}
            assert client.get("/other", headers=local).status_code == 200
            assert client.post("/api/login", headers=local).status_code == 429
            assert client.get("/other", headers={"X-Real-IP": "192.168.1.81"}).status_code == 429

    def test_faked_forwarded_for_does_not_count_as_loopback(self, rate_limit_app):
        with patch("api.app.middleware.rate_limit.redis_client", _full_redis(99)):
            client = TestClient(rate_limit_app)
            resp = client.get("/other", headers={
                "X-Forwarded-For": "127.0.0.1, 192.168.1.50", "X-Real-IP": "192.168.1.50",
            })
            assert resp.status_code == 429

    def test_booth_poll_endpoints_exempt(self):
        app = FastAPI()
        app.add_middleware(RateLimitMiddleware, fallback_limit=(1, 60))

        @app.post("/api/pos/pending-print")
        async def pending_print():
            return {}

        with patch("api.app.middleware.rate_limit.redis_client", _full_redis(99)):
            client = TestClient(app)
            for _ in range(5):
                resp = client.post("/api/pos/pending-print", headers={"X-Real-IP": "192.168.1.81"})
                assert resp.status_code == 200


class TestIdentityBuckets:
    """Logged-in POS / booth bridge get their own generous bucket, not the IP's."""

    @pytest.fixture
    def app(self, rate_limit_app):
        @rate_limit_app.post("/api/payments/cash")
        async def cash():
            return {}

        return rate_limit_app

    def test_session_cookie_uses_user_bucket(self, app):
        from api.app.utils.jwt import create_access_token

        mock_client = _full_redis(0)
        with patch("api.app.middleware.rate_limit.redis_client", mock_client):
            client = TestClient(app)
            client.cookies.set("access_token", create_access_token({"sub": "7"}))
            resp = client.post("/api/payments/cash")
        assert resp.headers["X-RateLimit-Limit"] == "600"
        assert mock_client.client.zadd.call_args[0][0] == "rate_limit:user:7:testclient"

    def test_forged_cookie_falls_back_to_ip(self, app):
        with patch("api.app.middleware.rate_limit.redis_client", _full_redis(0)):
            client = TestClient(app)
            client.cookies.set("access_token", "not-a-jwt")
            resp = client.post("/api/payments/cash")
        assert resp.headers["X-RateLimit-Limit"] == "5"

    def test_loopback_exemption_kept_for_logged_in(self, app):
        from api.app.utils.jwt import create_access_token

        with patch("api.app.middleware.rate_limit.redis_client", _full_redis(9999)):
            client = TestClient(app)
            client.cookies.set("access_token", create_access_token({"sub": "7"}))
            resp = client.get("/other", headers={"X-Real-IP": "127.0.0.1"})
        assert resp.status_code == 200
        assert "X-RateLimit-Limit" not in resp.headers

    def test_login_stays_ip_limited_even_when_logged_in(self):
        from api.app.utils.jwt import create_access_token

        app = FastAPI()
        app.add_middleware(RateLimitMiddleware, limits={"/api/auth/login": (2, 60)})

        @app.post("/api/auth/login")
        async def login():
            return {}

        with patch("api.app.middleware.rate_limit.redis_client", _full_redis(0)):
            client = TestClient(app)
            client.cookies.set("access_token", create_access_token({"sub": "7"}))
            resp = client.post("/api/auth/login")
        assert resp.headers["X-RateLimit-Limit"] == "2"

    def test_api_key_uses_per_booth_bucket(self, app, monkeypatch):
        from shared.config import get_settings

        monkeypatch.setattr(get_settings(), "internal_api_key", "booth-key")
        mock_client = _full_redis(0)
        with patch("api.app.middleware.rate_limit.redis_client", mock_client):
            client = TestClient(app)
            resp = client.post(
                "/api/payments/cash",
                headers={"X-API-Key": "booth-key", "X-Real-IP": "10.0.0.9"},
            )
            wrong = client.post("/api/payments/cash", headers={"X-API-Key": "nope"})
        assert resp.headers["X-RateLimit-Limit"] == "600"
        assert mock_client.client.zadd.call_args_list[0][0][0] == "rate_limit:apikey:10.0.0.9"
        assert wrong.headers["X-RateLimit-Limit"] == "5"
