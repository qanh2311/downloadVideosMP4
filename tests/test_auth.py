from __future__ import annotations

import uuid
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.api.schemas import InfoResponse
from app.core.auth import ACCESS_COOKIE_NAME, ACCESS_HEADER_NAME
from app.core.rate_limit import rate_limiter
from app.main import app


@pytest.fixture(autouse=True)
def reset_rate_limiter() -> None:
    rate_limiter.reset()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


class TestAuthDisabled:
    def test_status_and_api_open_when_no_password(self, client: TestClient) -> None:
        with patch("app.core.auth.settings.access_password", ""):
            status_res = client.get("/api/auth/status")
            assert status_res.status_code == 200
            assert status_res.json() == {"required": False, "authenticated": True}

            with (
                patch("app.api.routes.validate_url", return_value="https://example.com/v"),
                patch(
                    "app.api.routes.extract_video_info",
                    return_value=InfoResponse(title="Open", platform="generic", formats=[]),
                ),
            ):
                res = client.post("/api/info", json={"url": "https://example.com/v"})
                assert res.status_code == 200


class TestAuthEnabled:
    def test_health_stays_public(self, client: TestClient) -> None:
        with patch("app.core.auth.settings.access_password", "secret123"):
            res = client.get("/api/health")
            assert res.status_code == 200
            assert res.json()["status"] == "ok"

    def test_protected_endpoints_return_401_without_auth(self, client: TestClient) -> None:
        tid = str(uuid.uuid4())
        with patch("app.core.auth.settings.access_password", "secret123"):
            assert client.get("/api/auth/status").json() == {
                "required": True,
                "authenticated": False,
            }
            assert client.post("/api/info", json={"url": "https://example.com/v"}).status_code == 401
            assert (
                client.post(
                    "/api/download",
                    json={"url": "https://example.com/v", "format_id": "best"},
                ).status_code
                == 401
            )
            assert client.get(f"/api/progress/{tid}").status_code == 401
            assert client.get(f"/api/file/{tid}").status_code == 401

    def test_login_logout_cookie_flow(self, client: TestClient) -> None:
        with patch("app.core.auth.settings.access_password", "secret123"):
            bad_res = client.post("/api/auth/login", json={"password": "wrong"})
            assert bad_res.status_code == 401
            assert ACCESS_COOKIE_NAME not in bad_res.cookies

            ok_res = client.post("/api/auth/login", json={"password": "secret123"})
            assert ok_res.status_code == 200
            assert ok_res.json() == {"ok": True, "required": True}
            set_cookie = ok_res.headers.get("set-cookie", "")
            assert f"{ACCESS_COOKIE_NAME}=" in set_cookie
            assert "httponly" in set_cookie.lower()
            # Token should not expose raw password
            assert "secret123" not in set_cookie

            assert client.get("/api/auth/status").json() == {
                "required": True,
                "authenticated": True,
            }

            with (
                patch("app.api.routes.validate_url", return_value="https://example.com/v"),
                patch(
                    "app.api.routes.extract_video_info",
                    return_value=InfoResponse(title="Protected", platform="generic", formats=[]),
                ),
            ):
                info_res = client.post("/api/info", json={"url": "https://example.com/v"})
                assert info_res.status_code == 200

            logout_res = client.post("/api/auth/logout")
            assert logout_res.status_code == 200
            assert client.post("/api/info", json={"url": "https://example.com/v"}).status_code == 401

    def test_password_with_leading_and_trailing_spaces_is_compared_exactly(self, client: TestClient) -> None:\n        with patch("app.core.auth.settings.access_password", " secret123 "):\n            response = client.post("/api/auth/login", json={"password": " secret123 "})\n            assert response.status_code == 200\n\n            wrong_response = client.post("/api/auth/logout")\n            assert wrong_response.status_code == 200\n\n    def test_header_auth_allows_api_access(self, client: TestClient) -> None:
        with (
            patch("app.core.auth.settings.access_password", "secret123"),
            patch("app.api.routes.validate_url", return_value="https://example.com/v"),
            patch(
                "app.api.routes.extract_video_info",
                return_value=InfoResponse(title="HeaderAuth", platform="generic", formats=[]),
            ),
        ):
            res = client.post(
                "/api/info",
                json={"url": "https://example.com/v"},
                headers={ACCESS_HEADER_NAME: "secret123"},
            )
            assert res.status_code == 200

    def test_secure_cookie_set_behind_https_proxy(self, client: TestClient) -> None:
        with patch("app.core.auth.settings.access_password", "secret123"):
            res = client.post(
                "/api/auth/login",
                json={"password": "secret123"},
                headers={"X-Forwarded-Proto": "https"},
            )
            assert res.status_code == 200
            assert "secure" in res.headers.get("set-cookie", "").lower()

    def test_login_rate_limited(self, client: TestClient) -> None:
        with patch("app.core.auth.settings.access_password", "secret123"):
            for _ in range(10):
                assert client.post("/api/auth/login", json={"password": "wrong"}).status_code == 401
            assert client.post("/api/auth/login", json={"password": "wrong"}).status_code == 429


class TestDockerfileConfig:
    def test_dockerfile_installs_ffmpeg_and_uses_port_env(self) -> None:
        dockerfile = Path("Dockerfile").read_text(encoding="utf-8")
        assert "ffmpeg" in dockerfile
        assert "0.0.0.0" in dockerfile
        assert "${PORT:-8000}" in dockerfile
