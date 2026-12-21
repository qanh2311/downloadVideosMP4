from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
import yt_dlp

from app.core.errors import AppError
from app.services.extractor import extract_video_info, normalize_formats


class TestNormalizeFormats:
    def test_groups_resolutions_and_pairs_video_only_with_best_audio(self) -> None:
        raw_formats = [
            {
                "format_id": "140",
                "ext": "m4a",
                "vcodec": "none",
                "acodec": "mp4a.40.2",
                "abr": 128,
                "filesize": 3_000_000,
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
                "format_id": "137",
                "ext": "mp4",
                "vcodec": "avc1.640028",
                "acodec": "none",
                "width": 1920,
                "height": 1080,
                "fps": 30,
                "filesize": 40_000_000,
            },
            {
                "format_id": "22",
                "ext": "mp4",
                "vcodec": "avc1.64001f",
                "acodec": "mp4a.40.2",
                "width": 1280,
                "height": 720,
                "fps": 30,
                "filesize": 20_000_000,
            },
            {
                "format_id": "18",
                "ext": "mp4",
                "vcodec": "avc1.42001e",
                "acodec": "mp4a.40.2",
                "width": 640,
                "height": 360,
                "fps": 30,
                "filesize": 8_000_000,
            },
        ]

        options = normalize_formats(raw_formats)
        by_id = {opt.format_id: opt for opt in options}

        assert options[0].format_id == "best"
        assert options[-1].format_id == "best-audio-mp3"
        assert options[-1].ext == "mp3"
        assert options[-1].type == "audio"

        # Only 1080p, 720p, 360p should be shown (no 2160p, 1440p, 480p)
        labels = [opt.label for opt in options]
        assert "1080p MP4" in labels
        assert "720p MP4" in labels
        assert "360p MP4" in labels
        assert "2160p MP4" not in labels
        assert "1440p MP4" not in labels
        assert "480p MP4" not in labels

        # Video-only 1080p paired with m4a audio (preferred for mp4)
        assert "137+140" in by_id
        assert by_id["137+140"].filesize == 43_000_000

        # Progressive 720p kept as single format id
        assert "22" in by_id
        assert by_id["22"].filesize == 20_000_000

    def test_handles_portrait_video_resolution(self) -> None:
        raw_formats = [
            {
                "format_id": "v1080",
                "ext": "mp4",
                "vcodec": "h264",
                "acodec": "aac",
                "width": 1080,
                "height": 1920,
                "filesize": 12_000_000,
            }
        ]
        options = normalize_formats(raw_formats)
        labels = [opt.label for opt in options]
        assert "1080p MP4" in labels
        assert "2160p MP4" not in labels

    def test_fallback_when_no_formats(self) -> None:
        options = normalize_formats([])
        assert [o.format_id for o in options] == ["best", "best-audio-mp3"]


class TestExtractVideoInfo:
    def test_extracts_metadata_and_maps_fields(self) -> None:
        fake_info = {
            "title": "Sample Video",
            "thumbnail": "https://i.ytimg.com/vi/abc/hqdefault.jpg",
            "duration": 213,
            "uploader": "Channel Name",
            "extractor_key": "Youtube",
            "formats": [
                {
                    "format_id": "22",
                    "ext": "mp4",
                    "vcodec": "avc1",
                    "acodec": "mp4a",
                    "width": 1280,
                    "height": 720,
                    "filesize": 15_000_000,
                }
            ],
        }
        mock_ydl = MagicMock()
        mock_ydl.__enter__.return_value = mock_ydl
        mock_ydl.extract_info.return_value = fake_info

        with patch("app.services.extractor.yt_dlp.YoutubeDL", return_value=mock_ydl):
            result = extract_video_info("https://www.youtube.com/watch?v=abc")

        assert result.title == "Sample Video"
        assert result.duration == 213
        assert result.uploader == "Channel Name"
        assert result.platform == "youtube"
        assert any(f.format_id == "22" for f in result.formats)

    def test_rejects_excessive_duration(self) -> None:
        fake_info = {
            "title": "Very Long Video",
            "duration": 999999,
            "extractor_key": "Youtube",
            "formats": [],
        }
        mock_ydl = MagicMock()
        mock_ydl.__enter__.return_value = mock_ydl
        mock_ydl.extract_info.return_value = fake_info

        with patch("app.services.extractor.yt_dlp.YoutubeDL", return_value=mock_ydl):
            with pytest.raises(AppError) as exc_info:
                extract_video_info("https://www.youtube.com/watch?v=long")
        assert exc_info.value.status_code == 422

    def test_maps_private_video_error(self) -> None:
        mock_ydl = MagicMock()
        mock_ydl.__enter__.return_value = mock_ydl
        mock_ydl.extract_info.side_effect = yt_dlp.utils.DownloadError("ERROR: Private video. Sign in")

        with patch("app.services.extractor.yt_dlp.YoutubeDL", return_value=mock_ydl):
            with pytest.raises(AppError) as exc_info:
                extract_video_info("https://www.youtube.com/watch?v=priv")
        assert exc_info.value.status_code == 422
        assert "đăng nhập" in exc_info.value.message.lower()

    def test_maps_unsupported_url_error(self) -> None:
        mock_ydl = MagicMock()
        mock_ydl.__enter__.return_value = mock_ydl
        mock_ydl.extract_info.side_effect = yt_dlp.utils.DownloadError("ERROR: Unsupported URL")

        with patch("app.services.extractor.yt_dlp.YoutubeDL", return_value=mock_ydl):
            with pytest.raises(AppError) as exc_info:
                extract_video_info("https://example.com/not-a-video")
        assert exc_info.value.status_code == 422
        assert "chưa được hỗ trợ" in exc_info.value.message.lower()

    def test_rejects_live_stream(self) -> None:
        mock_ydl = MagicMock()
        mock_ydl.__enter__.return_value = mock_ydl
        mock_ydl.extract_info.return_value = {"title": "Live", "is_live": True, "formats": []}

        with patch("app.services.extractor.yt_dlp.YoutubeDL", return_value=mock_ydl):
            with pytest.raises(AppError) as exc_info:
                extract_video_info("https://www.youtube.com/watch?v=live")
        assert exc_info.value.status_code == 422
