from __future__ import annotations

import os
import time
import uuid
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.api.schemas import FormatOption, InfoResponse
from app.core.errors import AppError
from app.core.rate_limit import rate_limiter
from app.main import app
from app.services.cleanup import cleanup_expired_files
from app.services.downloader import DownloadManager, download_manager


@pytest.fixture(autouse=True)
def reset_rate_limiter() -> None:
    rate_limiter.reset()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


class TestHealthAndIndex:
    def test_health_endpoint(self, client: TestClient) -> None:
        res = client.get("/api/health")
        assert res.status_code == 200
        data = res.json()
        assert data["status"] == "ok"
        assert isinstance(data["ytdlp_version"], str)
        assert isinstance(data["ffmpeg_available"], bool)

    def test_index_serves_html(self, client: TestClient) -> None:
        res = client.get("/")
        assert res.status_code == 200
        assert "Video Downloader" in res.text


class TestInfoEndpoint:
    def test_rejects_ssrf_urls(self, client: TestClient) -> None:
        for url in ("http://localhost", "http://192.168.1.1", "file:///etc/passwd"):
            res = client.post("/api/info", json={"url": url})
            assert res.status_code == 400
            assert "detail" in res.json()

    def test_returns_video_info(self, client: TestClient) -> None:
        mock_response = InfoResponse(
            title="Test Video",
            thumbnail="https://example.com/thumb.jpg",
            duration=120,
            uploader="Tester",
            platform="youtube",
            formats=[
                FormatOption(
                    format_id="best",
                    label="Tốt nhất (MP4)",
                    ext="mp4",
                    type="video",
                    filesize=10_000_000,
                )
            ],
        )
        with (
            patch("app.api.routes.validate_url", return_value="https://example.com/v"),
            patch("app.api.routes.extract_video_info", return_value=mock_response),
        ):
            res = client.post("/api/info", json={"url": "https://example.com/v"})

        assert res.status_code == 200
        assert res.json()["title"] == "Test Video"
        assert res.json()["platform"] == "youtube"

    def test_propagates_422_and_502(self, client: TestClient) -> None:
        with (
            patch("app.api.routes.validate_url", return_value="https://example.com/v"),
            patch(
                "app.api.routes.extract_video_info",
                side_effect=AppError("Nền tảng chưa hỗ trợ", status_code=422, code="unsupported"),
            ),
        ):
            res = client.post("/api/info", json={"url": "https://example.com/v"})
            assert res.status_code == 422

        with (
            patch("app.api.routes.validate_url", return_value="https://example.com/v"),
            patch(
                "app.api.routes.extract_video_info",
                side_effect=AppError("Trang nguồn lỗi", status_code=502, code="upstream_error"),
            ),
        ):
            res = client.post("/api/info", json={"url": "https://example.com/v"})
            assert res.status_code == 502

    def test_rate_limit_info_endpoint(self, client: TestClient) -> None:
        with (
            patch("app.api.routes.validate_url", return_value="https://example.com/v"),
            patch("app.api.routes.settings.rate_limit_info_per_min", 2),
            patch(
                "app.api.routes.extract_video_info",
                return_value=InfoResponse(
                    title="Ok",
                    platform="generic",
                    formats=[],
                ),
            ),
        ):
            assert client.post("/api/info", json={"url": "https://example.com/v"}).status_code == 200
            assert client.post("/api/info", json={"url": "https://example.com/v"}).status_code == 200
            res = client.post("/api/info", json={"url": "https://example.com/v"})
            assert res.status_code == 429


class TestDownloadAndFileEndpoints:
    def test_download_returns_202_and_task_id(self, client: TestClient) -> None:
        fake_tid = str(uuid.uuid4())
        with (
            patch("app.api.routes.validate_url", return_value="https://example.com/v"),
            patch("app.api.routes.download_manager.create_task", return_value=fake_tid),
        ):
            res = client.post(
                "/api/download",
                json={"url": "https://example.com/v", "format_id": "137+140"},
            )
        assert res.status_code == 202
        assert res.json() == {"task_id": fake_tid}

    def test_rejects_invalid_format_id(self, client: TestClient) -> None:
        with patch("app.api.routes.validate_url", return_value="https://example.com/v"):
            res = client.post(
                "/api/download",
                json={"url": "https://example.com/v", "format_id": "best; rm -rf /"},
            )
        assert res.status_code == 400

    def test_progress_validates_task_id_and_streams_done(self, client: TestClient) -> None:
        assert client.get("/api/progress/not-a-uuid").status_code == 400
        assert client.get(f"/api/progress/{uuid.uuid4()}").status_code == 404

        tid = str(uuid.uuid4())
        with patch.object(
            download_manager,
            "get_progress_snapshot",
            return_value={"status": "done", "percent": 100.0, "speed": None, "eta": 0, "filename": "ok.mp4"},
        ):
            res = client.get(f"/api/progress/{tid}")
        assert res.status_code == 200
        assert "text/event-stream" in res.headers["content-type"]
        assert '"status": "done"' in res.text

    def test_file_endpoint_streams_with_attachment(self, client: TestClient, tmp_path: Path) -> None:
        tid = str(uuid.uuid4())
        task_dir = tmp_path / tid
        task_dir.mkdir(parents=True)
        out_file = task_dir / "demo.mp4"
        out_file.write_bytes(b"fake-mp4-bytes")

        with patch.object(
            download_manager,
            "get_download_file",
            return_value=(out_file, "Video tiếng Việt.mp4"),
        ):
            res = client.get(f"/api/file/{tid}")

        assert res.status_code == 200
        assert res.content == b"fake-mp4-bytes"
        assert "attachment;" in res.headers["content-disposition"]
        assert "filename*=UTF-8''" in res.headers["content-disposition"]


class TestCleanup:
    def test_cleanup_removes_expired_folders_and_keeps_fresh(self, tmp_path: Path) -> None:
        old_id = str(uuid.uuid4())
        new_id = str(uuid.uuid4())
        old_dir = tmp_path / old_id
        new_dir = tmp_path / new_id
        old_dir.mkdir()
        new_dir.mkdir()

        now = time.time()
        os.utime(old_dir, (now - 3600, now - 3600))
        os.utime(new_dir, (now - 10, now - 10))

        manager = DownloadManager(max_workers=1)
        try:
            deleted = cleanup_expired_files(tmp_path, ttl_minutes=30, manager=manager, now=now)
        finally:
            manager.shutdown()

        assert deleted == 1
        assert not old_dir.exists()
        assert new_dir.exists()
