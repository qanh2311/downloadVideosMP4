from __future__ import annotations

import logging
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yt_dlp

from app.core.errors import map_ytdlp_error, sanitize_error_text_for_log
from app.services.downloader import (
    BEST_COMPATIBLE_VIDEO_SELECTOR,
    DownloadManager,
    DownloadTask,
)
from app.services.extractor import normalize_formats


class TestErrorMappingAndLogging:
    @pytest.mark.parametrize(
        "raw_error",
        [
            "ERROR: [youtube] abc: Requested format is not available. Use --list-formats",
            "ERROR: [youtube] abc: Format 137 is not available",
            "ERROR: [youtube] abc: No video formats found!",
            "ERROR: [youtube] abc: Only images are available for download.",
        ],
    )
    def test_format_errors_not_mapped_to_video_unavailable(self, raw_error: str) -> None:
        err = map_ytdlp_error(yt_dlp.utils.DownloadError(raw_error))
        assert err.status_code == 422
        assert err.code == "format_unavailable"
        assert "không tồn tại" not in err.message.lower()
        assert "định dạng" in err.message.lower()

    @pytest.mark.parametrize(
        "raw_error",
        [
            "ERROR: You have requested merging of multiple formats but ffmpeg is not installed. Aborting due to --abort-on-error",
            "ERROR: ffmpeg not found. Please install or provide the path using --ffmpeg-location",
            "ERROR: Postprocessing: ffprobe and ffmpeg not found",
        ],
    )
    def test_ffmpeg_errors_not_mapped_to_video_unavailable(self, raw_error: str) -> None:
        err = map_ytdlp_error(yt_dlp.utils.DownloadError(raw_error))
        assert err.status_code == 500
        assert err.code == "ffmpeg_error"
        assert "không tồn tại" not in err.message.lower()
        assert "ffmpeg" in err.message.lower()

    @pytest.mark.parametrize(
        "raw_error",
        [
            "ERROR: [youtube] abc: Video unavailable",
            "ERROR: [youtube] abc: This video has been removed by the uploader",
            "ERROR: [youtube] abc: The uploader has not made this video available in your country",
            "ERROR: [youtube] abc: HTTP Error 404: Not Found",
        ],
    )
    def test_true_unavailable_errors_map_to_video_unavailable(self, raw_error: str) -> None:
        err = map_ytdlp_error(yt_dlp.utils.DownloadError(raw_error))
        assert err.status_code == 422
        assert err.code == "video_unavailable"
        assert "không tồn tại" in err.message.lower()

    def test_bare_404_digits_do_not_trigger_video_unavailable(self) -> None:
        err = map_ytdlp_error(yt_dlp.utils.DownloadError("ERROR: Unexpected error code 4040"))
        assert err.code != "video_unavailable"
        assert err.code == "upstream_error"

    def test_sanitize_error_text_strips_ansi_and_url_query(self) -> None:
        raw = "\x1b[0;31mERROR:\x1b[0m Failed https://user:pw@example.com/v?token=secret&sig=1#frag"
        cleaned = sanitize_error_text_for_log(raw)
        assert "\x1b[" not in cleaned
        assert "secret" not in cleaned
        assert "user:pw" not in cleaned
        assert "https://example.com/v" in cleaned

    def test_download_error_logs_original_ytdlp_message(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        manager = DownloadManager(max_workers=1)
        task_id = str(uuid.uuid4())
        manager._tasks[task_id] = DownloadTask(
            task_id=task_id,
            url="https://example.com/video",
            format_id="best",
        )

        raw_msg = "ERROR: [youtube] xyz: Requested format is not available. Use --list-formats"
        mock_ydl = MagicMock()
        mock_ydl.__enter__.return_value = mock_ydl
        mock_ydl.download.side_effect = yt_dlp.utils.DownloadError(raw_msg)

        try:
            with (
                caplog.at_level(logging.ERROR, logger="app.services.downloader"),
                patch("app.services.downloader.settings.download_dir", tmp_path),
                patch("app.services.downloader.is_ffmpeg_available", return_value=True),
                patch("app.services.downloader.yt_dlp.YoutubeDL", return_value=mock_ydl),
            ):
                manager._run_download(task_id)
        finally:
            manager.shutdown()

        assert "Requested format is not available" in caplog.text
        task = manager.get_task(task_id)
        assert task.status == "error"
        assert task.error is not None
        assert "không tồn tại" not in task.error.lower()
        assert "định dạng" in task.error.lower()


class TestCompatibleFormatSelector:
    def test_best_format_uses_h264_aac_selector_and_mp4_merge_with_ffmpeg(
        self, tmp_path: Path
    ) -> None:
        manager = DownloadManager(max_workers=1)
        try:
            with patch("app.services.downloader.is_ffmpeg_available", return_value=True):
                opts = manager._build_download_opts("task-1", "best", tmp_path)
        finally:
            manager.shutdown()

        assert opts["format"] == BEST_COMPATIBLE_VIDEO_SELECTOR
        assert (
            opts["format"] == "bv*[vcodec^=avc1]+ba[acodec^=mp4a]/b[ext=mp4]/bv*+ba/b"
        )
        assert opts["merge_output_format"] == "mp4"

    def test_specific_format_sets_mp4_merge_with_ffmpeg(self, tmp_path: Path) -> None:
        manager = DownloadManager(max_workers=1)
        try:
            with patch("app.services.downloader.is_ffmpeg_available", return_value=True):
                opts = manager._build_download_opts("task-1", "137+140", tmp_path)
        finally:
            manager.shutdown()

        assert opts["format"] == "137+140"
        assert opts["merge_output_format"] == "mp4"

    def test_best_format_falls_back_to_progressive_without_ffmpeg(self, tmp_path: Path) -> None:
        manager = DownloadManager(max_workers=1)
        try:
            with patch("app.services.downloader.is_ffmpeg_available", return_value=False):
                opts = manager._build_download_opts("task-1", "best", tmp_path)
        finally:
            manager.shutdown()

        assert opts["format"] == "b[ext=mp4]/b"
        assert "merge_output_format" not in opts

    def test_extractor_prefers_h264_and_aac_over_vp9_and_opus(self) -> None:
        raw_formats = [
            {
                "format_id": "248",
                "ext": "webm",
                "vcodec": "vp9",
                "acodec": "none",
                "width": 1920,
                "height": 1080,
                "tbr": 5000,
                "filesize": 50_000_000,
            },
            {
                "format_id": "137",
                "ext": "mp4",
                "vcodec": "avc1.640028",
                "acodec": "none",
                "width": 1920,
                "height": 1080,
                "tbr": 3500,
                "filesize": 40_000_000,
            },
            {
                "format_id": "251",
                "ext": "webm",
                "vcodec": "none",
                "acodec": "opus",
                "abr": 160,
                "filesize": 3_500_000,
            },
            {
                "format_id": "140",
                "ext": "m4a",
                "vcodec": "none",
                "acodec": "mp4a.40.2",
                "abr": 128,
                "filesize": 3_000_000,
            },
        ]
        options = normalize_formats(raw_formats)
        opt_1080 = next(o for o in options if o.label == "1080p MP4")
        assert opt_1080.format_id == "137+140"
