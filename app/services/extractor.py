from __future__ import annotations

import logging
import shutil
from typing import Any

import yt_dlp

from app.api.schemas import FormatOption, InfoResponse
from app.config import settings
from app.core.errors import (
    AppError,
    UnsupportedOrUnavailableError,
    map_ytdlp_error,
    sanitize_error_text_for_log,
)
from app.core.security import redact_url

logger = logging.getLogger(__name__)

TARGET_RESOLUTIONS = (2160, 1440, 1080, 720, 480, 360)
BEST_VIDEO_FORMAT_ID = "best"
BEST_AUDIO_MP3_FORMAT_ID = "best-audio-mp3"


def is_ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def build_base_ydl_opts() -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 15,
        "retries": 2,
        "nocheckcertificate": False,
        "color": "no_color",
    }
    if settings.cookies_file:
        opts["cookiefile"] = settings.cookies_file
    if settings.proxy:
        opts["proxy"] = settings.proxy
    return opts


def _estimate_size(fmt: dict[str, Any]) -> int | None:
    size = fmt.get("filesize") or fmt.get("filesize_approx")
    if isinstance(size, (int, float)) and size > 0:
        return int(size)
    return None


def _get_effective_height(fmt: dict[str, Any]) -> int | None:
    height = fmt.get("height")
    width = fmt.get("width")
    if isinstance(height, (int, float)) and isinstance(width, (int, float)):
        if height > 0 and width > 0:
            # Portrait videos (TikTok/Shorts/Reels) like 1080x1920 belong in the 1080p bucket.
            return int(min(width, height))
    if isinstance(height, (int, float)) and height > 0:
        return int(height)
    return None


def _is_video_format(fmt: dict[str, Any]) -> bool:
    vcodec = fmt.get("vcodec")
    if vcodec in (None, "none"):
        return False
    # Exclude storyboard / image formats
    ext = (fmt.get("ext") or "").lower()
    if ext in {"mhtml", "jpg", "jpeg", "png", "webp"}:
        return False
    return True


def _is_audio_only_format(fmt: dict[str, Any]) -> bool:
    vcodec = fmt.get("vcodec")
    acodec = fmt.get("acodec")
    return (vcodec in (None, "none")) and (acodec not in (None, "none"))


def _has_audio(fmt: dict[str, Any]) -> bool:
    acodec = fmt.get("acodec")
    return acodec not in (None, "none")


def _match_resolution_bucket(height: int) -> int | None:
    # Allow minor aspect-ratio/encoding variance (e.g., 1078p -> 1080p, 718p -> 720p)
    for target in TARGET_RESOLUTIONS:
        if height >= target * 0.92 and height <= target * 1.1:
            return target
    return None


def _score_video_format(fmt: dict[str, Any]) -> tuple[int, int, int, float, float]:
    ext = (fmt.get("ext") or "").lower()
    vcodec = (fmt.get("vcodec") or "").lower()
    is_h264 = 1 if vcodec.startswith(("avc1", "avc", "h264")) else 0
    is_mp4 = 1 if ext == "mp4" else 0
    progressive = 1 if _has_audio(fmt) else 0
    tbr = float(fmt.get("tbr") or fmt.get("vbr") or 0.0)
    fps = float(fmt.get("fps") or 0.0)
    return (is_h264, is_mp4, progressive, fps, tbr)


def _score_audio_format(fmt: dict[str, Any]) -> tuple[int, int, float]:
    ext = (fmt.get("ext") or "").lower()
    acodec = (fmt.get("acodec") or "").lower()
    is_aac = 1 if acodec.startswith("mp4a") else 0
    is_m4a = 1 if ext in {"m4a", "mp4"} else 0
    abr = float(fmt.get("abr") or fmt.get("tbr") or 0.0)
    return (is_aac, is_m4a, abr)


def normalize_formats(raw_formats: list[dict[str, Any]] | None) -> list[FormatOption]:
    """Normalize raw yt-dlp formats into clean, user-friendly format options."""
    formats = [f for f in (raw_formats or []) if isinstance(f, dict)]
    if not formats:
        return [
            FormatOption(
                format_id=BEST_VIDEO_FORMAT_ID,
                label="Tốt nhất (MP4)",
                ext="mp4",
                type="video",
                filesize=None,
            ),
            FormatOption(
                format_id=BEST_AUDIO_MP3_FORMAT_ID,
                label="Chỉ âm thanh MP3",
                ext="mp3",
                type="audio",
                filesize=None,
            ),
        ]

    video_formats = [f for f in formats if _is_video_format(f)]
    audio_formats = [f for f in formats if _is_audio_only_format(f)]

    best_audio = max(audio_formats, key=_score_audio_format) if audio_formats else None
    best_audio_id = str(best_audio["format_id"]) if best_audio and best_audio.get("format_id") else None
    best_audio_size = _estimate_size(best_audio) if best_audio else None

    buckets: dict[int, list[dict[str, Any]]] = {}
    for fmt in video_formats:
        if not fmt.get("format_id"):
            continue
        height = _get_effective_height(fmt)
        if not height:
            continue
        bucket = _match_resolution_bucket(height)
        if bucket is not None:
            buckets.setdefault(bucket, []).append(fmt)

    options: list[FormatOption] = []

    # Estimate size for "Best"
    best_overall_size: int | None = None
    if buckets:
        top_bucket = max(buckets.keys())
        top_video = max(buckets[top_bucket], key=_score_video_format)
        top_size = _estimate_size(top_video)
        if top_size is not None:
            if not _has_audio(top_video) and best_audio_size is not None:
                best_overall_size = top_size + best_audio_size
            else:
                best_overall_size = top_size
    elif video_formats:
        top_video = max(video_formats, key=_score_video_format)
        top_size = _estimate_size(top_video)
        if top_size is not None:
            if not _has_audio(top_video) and best_audio_size is not None:
                best_overall_size = top_size + best_audio_size
            else:
                best_overall_size = top_size

    options.append(
        FormatOption(
            format_id=BEST_VIDEO_FORMAT_ID,
            label="Tốt nhất (MP4)",
            ext="mp4",
            type="video",
            filesize=best_overall_size,
        )
    )

    seen_format_ids: set[str] = {BEST_VIDEO_FORMAT_ID}
    for resolution in TARGET_RESOLUTIONS:
        candidates = buckets.get(resolution)
        if not candidates:
            continue

        chosen = max(candidates, key=_score_video_format)
        vid_id = str(chosen["format_id"])
        vid_size = _estimate_size(chosen)

        if _has_audio(chosen):
            format_id = vid_id
            total_size = vid_size
            label = f"{resolution}p MP4"
        else:
            if best_audio_id:
                format_id = f"{vid_id}+{best_audio_id}"
            else:
                format_id = f"{vid_id}+bestaudio/{vid_id}"
            total_size = (
                vid_size + best_audio_size
                if vid_size is not None and best_audio_size is not None
                else vid_size
            )
            label = f"{resolution}p MP4"

        if format_id in seen_format_ids:
            continue
        seen_format_ids.add(format_id)

        options.append(
            FormatOption(
                format_id=format_id,
                label=label,
                ext="mp4",
                type="video",
                filesize=total_size,
            )
        )

    options.append(
        FormatOption(
            format_id=BEST_AUDIO_MP3_FORMAT_ID,
            label="Chỉ âm thanh MP3",
            ext="mp3",
            type="audio",
            filesize=best_audio_size,
        )
    )

    return options


def _sanitize_thumbnail_url(url: Any) -> str | None:
    if isinstance(url, str) and url.startswith(("https://", "http://")):
        return url
    return None


def _normalize_platform(info: dict[str, Any]) -> str:
    extractor = info.get("extractor_key") or info.get("extractor") or "unknown"
    return str(extractor).lower().split(":")[0]


def _unwrap_entry(info: dict[str, Any]) -> dict[str, Any]:
    if info.get("_type") == "playlist":
        entries = [e for e in (info.get("entries") or []) if isinstance(e, dict)]
        if not entries:
            raise UnsupportedOrUnavailableError("Danh sách phát trống hoặc không truy cập được.")
        return entries[0]
    return info


def extract_video_info(url: str) -> InfoResponse:
    """Extract metadata and normalized format list from a video URL using yt-dlp."""
    opts = build_base_ydl_opts()
    logger.info("Extracting info for %s", redact_url(url))

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            raw_info = ydl.extract_info(url, download=False)
    except AppError:
        raise
    except yt_dlp.utils.DownloadError as exc:
        logger.error("yt-dlp extract error for %s: %s", redact_url(url), sanitize_error_text_for_log(str(exc)))
        raise map_ytdlp_error(exc) from exc
    except Exception as exc:
        logger.error("Unexpected extract error for %s: %s", redact_url(url), sanitize_error_text_for_log(str(exc)))
        raise map_ytdlp_error(exc) from exc

    if not isinstance(raw_info, dict):
        raise UnsupportedOrUnavailableError("Không tìm thấy thông tin video từ liên kết này.")

    info = _unwrap_entry(raw_info)

    if info.get("is_live"):
        raise UnsupportedOrUnavailableError(
            "Không hỗ trợ tải trực tiếp luồng livestream đang phát."
        )

    duration_raw = info.get("duration")
    duration = int(duration_raw) if isinstance(duration_raw, (int, float)) and duration_raw >= 0 else None
    if duration is not None and duration > settings.max_duration_seconds:
        raise UnsupportedOrUnavailableError(
            f"Thời lượng video vượt quá giới hạn tối đa ({settings.max_duration_min} phút)."
        )

    title = str(info.get("title") or "Video").strip() or "Video"
    uploader = str(info.get("uploader") or info.get("channel") or "").strip() or None
    thumbnail = _sanitize_thumbnail_url(info.get("thumbnail"))
    platform = _normalize_platform(info)
    formats = normalize_formats(info.get("formats"))

    return InfoResponse(
        title=title,
        thumbnail=thumbnail,
        duration=duration,
        uploader=uploader,
        platform=platform,
        formats=formats,
    )
