from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yt_dlp

from app.config import settings
from app.core.errors import (
    AppError,
    InvalidURLError,
    NotFoundError,
    map_ytdlp_error,
    sanitize_error_text_for_log,
)
from app.core.security import redact_url, safe_resolve_child, sanitize_filename, validate_task_id
from app.services.extractor import (
    BEST_AUDIO_MP3_FORMAT_ID,
    BEST_VIDEO_FORMAT_ID,
    build_base_ydl_opts,
    is_ffmpeg_available,
)

logger = logging.getLogger(__name__)

BEST_COMPATIBLE_VIDEO_SELECTOR = "bv*[vcodec^=avc1]+ba[acodec^=mp4a]/b[ext=mp4]/bv*+ba/b"
_SAFE_FORMAT_ID_RE = re.compile(r"^[a-zA-Z0-9_+.\-/]{1,128}$")
_IGNORED_EXTENSIONS = frozenset({".part", ".ytdl", ".temp", ".aria2"})
# ffmpeg's atempo filter keeps the voice pitch; this list stays inside its 0.5-2.0 sweet spot.
ALLOWED_SPEEDS = (0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0)


def validate_format_id(format_id: str) -> str:
    value = (format_id or "").strip()
    if value in (BEST_VIDEO_FORMAT_ID, BEST_AUDIO_MP3_FORMAT_ID):
        return value
    if not _SAFE_FORMAT_ID_RE.fullmatch(value):
        raise InvalidURLError("Mã định dạng (format_id) không hợp lệ.")
    return value


def validate_speed(speed: float) -> float:
    if speed not in ALLOWED_SPEEDS:
        allowed = ", ".join(f"{s:g}x" for s in ALLOWED_SPEEDS)
        raise AppError(
            f"Tốc độ phát không hợp lệ. Chỉ hỗ trợ: {allowed}.",
            status_code=400,
            code="invalid_speed",
        )
    return float(speed)


def _probe_duration(path: Path) -> float | None:
    """Return media duration in seconds, or None if ffprobe cannot tell."""
    try:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", str(path),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        )
        return float(result.stdout.strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _build_speed_command(source: Path, target: Path, speed: float) -> list[str]:
    cmd = [
        "ffmpeg", "-y", "-nostdin", "-loglevel", "error",
        "-progress", "pipe:1", "-nostats", "-i", str(source),
    ]
    if target.suffix == ".mp3":
        cmd += ["-vn", "-filter:a", f"atempo={speed}", "-c:a", "libmp3lame", "-b:a", "192k"]
    else:
        cmd += [
            # First real video stream (not cover art) plus audio if there is any.
            "-map", "0:V:0", "-map", "0:a:0?",
            "-filter:v", f"setpts=PTS/{speed},scale=trunc(iw/2)*2:trunc(ih/2)*2",
            "-filter:a", f"atempo={speed}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart",
        ]
    return [*cmd, str(target)]


def _format_speed(speed_bps: float | int | None) -> str | None:
    if not isinstance(speed_bps, (int, float)) or speed_bps <= 0:
        return None
    units = ("B/s", "KiB/s", "MiB/s", "GiB/s")
    value = float(speed_bps)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            if unit == "B/s":
                return f"{int(value)}{unit}"
            return f"{value:.1f}{unit}"
        value /= 1024
    return None


@dataclass
class DownloadTask:
    task_id: str
    url: str
    format_id: str
    playback_speed: float = 1.0
    status: str = "queued"
    percent: float = 0.0
    speed: str | None = None
    eta: int | None = None
    filename: str | None = None
    file_path: Path | None = None
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    completed_at: float | None = None

    def to_progress_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "status": self.status,
            "percent": round(self.percent, 1),
            "speed": self.speed,
            "eta": self.eta,
        }
        if self.status == "done" and self.filename:
            payload["filename"] = self.filename
        if self.status == "error" and self.error:
            payload["error"] = self.error
        return payload


class DownloadManager:
    def __init__(self, max_workers: int | None = None) -> None:
        self._tasks: dict[str, DownloadTask] = {}
        self._lock = threading.Lock()
        self._max_workers = max(1, max_workers or settings.max_concurrent_downloads)
        self._executor = ThreadPoolExecutor(
            max_workers=self._max_workers,
            thread_name_prefix="ytdlp-worker",
        )

    def create_task(self, url: str, format_id: str, playback_speed: float = 1.0) -> str:
        safe_format = validate_format_id(format_id)
        safe_speed = validate_speed(playback_speed)
        if safe_speed != 1.0 and not is_ffmpeg_available():
            raise AppError(
                "Cần cài ffmpeg để đổi tốc độ video. Vui lòng cài ffmpeg và thử lại.",
                status_code=500,
                code="ffmpeg_missing",
            )
        task_id = str(uuid.uuid4())
        task = DownloadTask(
            task_id=task_id, url=url, format_id=safe_format, playback_speed=safe_speed
        )

        with self._lock:
            self._tasks[task_id] = task

        self._executor.submit(self._run_download, task_id)
        logger.info(
            "Queued download task %s (format=%s) for %s",
            task_id,
            safe_format,
            redact_url(url),
        )
        return task_id

    def get_task(self, task_id: str) -> DownloadTask:
        canonical_id = validate_task_id(task_id)
        with self._lock:
            task = self._tasks.get(canonical_id)
        if task is None:
            raise NotFoundError("Không tìm thấy tác vụ tải xuống hoặc tệp đã hết hạn.")
        return task

    def get_progress_snapshot(self, task_id: str) -> dict[str, Any]:
        canonical_id = validate_task_id(task_id)
        with self._lock:
            task = self._tasks.get(canonical_id)
            if task is None:
                raise NotFoundError("Không tìm thấy tác vụ tải xuống hoặc tệp đã hết hạn.")
            return task.to_progress_dict()

    def get_download_file(self, task_id: str) -> tuple[Path, str]:
        canonical_id = validate_task_id(task_id)
        with self._lock:
            task = self._tasks.get(canonical_id)
            if task is None:
                raise NotFoundError("Không tìm thấy tác vụ tải xuống hoặc tệp đã hết hạn.")
            status = task.status
            file_path = task.file_path
            filename = task.filename

        if status != "done" or file_path is None or filename is None:
            raise AppError(
                "Tệp chưa sẵn sàng để tải về.",
                status_code=409,
                code="file_not_ready",
            )

        task_dir = safe_resolve_child(settings.resolved_download_dir, canonical_id)
        resolved_file = file_path.resolve()
        if task_dir not in resolved_file.parents or not resolved_file.is_file():
            raise NotFoundError("Tệp đã bị xóa hoặc hết hạn.")

        return resolved_file, sanitize_filename(filename)

    def remove_expired_tasks(self, cutoff_timestamp: float) -> list[str]:
        removed_ids: list[str] = []
        with self._lock:
            for tid, task in list(self._tasks.items()):
                ref_time = task.completed_at or task.created_at
                if task.status in ("done", "error") and ref_time <= cutoff_timestamp:
                    removed_ids.append(tid)
                    del self._tasks[tid]
        return removed_ids

    def _update_task(self, task_id: str, **changes: Any) -> None:
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                return
            for key, value in changes.items():
                setattr(task, key, value)

    def _build_download_opts(
        self, task_id: str, format_id: str, task_dir: Path
    ) -> dict[str, Any]:
        ffmpeg_ok = is_ffmpeg_available()
        opts = build_base_ydl_opts()
        opts["outtmpl"] = str(task_dir / "%(title).100B.%(ext)s")
        opts["restrictfilenames"] = False
        opts["windowsfilenames"] = True
        opts["max_filesize"] = settings.max_filesize_bytes
        opts["nopart"] = False
        opts["overwrites"] = True

        def _duration_filter(info_dict: dict[str, Any], *, incomplete: bool = False) -> str | None:
            if incomplete:
                return None
            if info_dict.get("is_live"):
                return "is live"
            dur = info_dict.get("duration")
            if isinstance(dur, (int, float)) and dur > settings.max_duration_seconds:
                raise AppError(
                    f"Thời lượng video vượt quá giới hạn tối đa ({settings.max_duration_min} phút).",
                    status_code=422,
                    code="duration_limit_exceeded",
                )
            return None

        opts["match_filter"] = _duration_filter

        if format_id == BEST_AUDIO_MP3_FORMAT_ID:
            if not ffmpeg_ok:
                raise AppError(
                    "Máy chủ chưa cài đặt ffmpeg nên chưa thể chuyển đổi sang MP3. Vui lòng cài ffmpeg và thử lại.",
                    status_code=500,
                    code="ffmpeg_missing",
                )
            opts["format"] = "bestaudio/best"
            opts["postprocessors"] = [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "192",
                }
            ]
        elif format_id == BEST_VIDEO_FORMAT_ID:
            if ffmpeg_ok:
                opts["format"] = BEST_COMPATIBLE_VIDEO_SELECTOR
                opts["merge_output_format"] = "mp4"
            else:
                opts["format"] = "b[ext=mp4]/b"
        else:
            if "+" in format_id and not ffmpeg_ok:
                raise AppError(
                    "Định dạng này cần ffmpeg để ghép video và âm thanh. Vui lòng cài ffmpeg hoặc chọn chất lượng khác.",
                    status_code=500,
                    code="ffmpeg_missing",
                )
            opts["format"] = format_id
            if ffmpeg_ok:
                opts["merge_output_format"] = "mp4"

        def _progress_hook(d: dict[str, Any]) -> None:
            status = d.get("status")
            if status == "downloading":
                downloaded = d.get("downloaded_bytes") or 0
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                if downloaded > settings.max_filesize_bytes:
                    raise AppError(
                        f"Dung lượng video vượt quá giới hạn tối đa ({settings.max_filesize_mb} MB).",
                        status_code=422,
                        code="file_too_large",
                    )
                percent = (downloaded / total * 100.0) if total > 0 else 0.0
                percent = min(max(percent, 0.0), 99.9)
                eta_raw = d.get("eta")
                eta = int(eta_raw) if isinstance(eta_raw, (int, float)) and eta_raw >= 0 else None
                self._update_task(
                    task_id,
                    status="downloading",
                    percent=percent,
                    speed=_format_speed(d.get("speed")),
                    eta=eta,
                )
            elif status == "finished":
                self._update_task(
                    task_id,
                    status="processing",
                    percent=99.0,
                    speed=None,
                    eta=0,
                )

        def _postprocessor_hook(d: dict[str, Any]) -> None:
            if d.get("status") in ("started", "processing"):
                self._update_task(
                    task_id,
                    status="processing",
                    percent=99.0,
                    speed=None,
                    eta=0,
                )

        opts["progress_hooks"] = [_progress_hook]
        opts["postprocessor_hooks"] = [_postprocessor_hook]
        return opts

    def _find_output_file(self, task_dir: Path, expected_ext: str | None = None) -> Path:
        candidates = [
            p
            for p in task_dir.iterdir()
            if p.is_file() and p.suffix.lower() not in _IGNORED_EXTENSIONS
        ]
        if not candidates:
            raise AppError(
                "Không tìm thấy tệp sau khi tải xuống.",
                status_code=500,
                code="output_missing",
            )
        if expected_ext:
            matching = [p for p in candidates if p.suffix.lower() == expected_ext.lower()]
            if matching:
                return max(matching, key=lambda p: p.stat().st_size)
        return max(candidates, key=lambda p: p.stat().st_size)

    def _change_speed(self, task_id: str, source: Path, speed: float) -> Path:
        """Re-encode the downloaded file at a new speed and drop the original."""
        ext = ".mp3" if source.suffix.lower() == ".mp3" else ".mp4"
        target = source.with_name(f"{source.stem} ({speed:g}x){ext}")
        duration = _probe_duration(source)
        expected = duration / speed if duration else None
        self._update_task(task_id, status="speeding", percent=0.0, speed=None, eta=None)

        failed = AppError(
            "Không thể đổi tốc độ video bằng ffmpeg. Vui lòng thử lại.",
            status_code=500,
            code="speed_change_failed",
        )
        with tempfile.TemporaryFile() as errors:
            with subprocess.Popen(
                _build_speed_command(source, target, speed),
                stdout=subprocess.PIPE,
                stderr=errors,
                text=True,
            ) as process:
                for line in process.stdout:
                    key, _, value = line.strip().partition("=")
                    if key != "out_time_us" or not value.isdigit():
                        continue
                    if expected:
                        percent = min(int(value) / 1_000_000 / expected * 100.0, 99.9)
                        self._update_task(task_id, percent=percent)
                    # Keeps the cleanup loop from treating a long encode as stale.
                    os.utime(source.parent)
            if process.returncode != 0 or not target.is_file():
                errors.seek(0)
                logger.error(
                    "ffmpeg speed change failed for %s: %s",
                    task_id,
                    errors.read()[-2000:].decode("utf-8", "replace"),
                )
                raise failed

        if target.stat().st_size > settings.max_filesize_bytes:
            raise AppError(
                f"Dung lượng video vượt quá giới hạn tối đa ({settings.max_filesize_mb} MB).",
                status_code=422,
                code="file_too_large",
            )
        source.unlink(missing_ok=True)
        return target

    def _run_download(self, task_id: str) -> None:
        task_dir = safe_resolve_child(settings.resolved_download_dir, task_id)
        try:
            task = self.get_task(task_id)
            task_dir.mkdir(parents=True, exist_ok=True)
            self._update_task(task_id, status="downloading", percent=0.0)

            opts = self._build_download_opts(task_id, task.format_id, task_dir)
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([task.url])

            expected_ext = ".mp3" if task.format_id == BEST_AUDIO_MP3_FORMAT_ID else None
            output_file = self._find_output_file(task_dir, expected_ext=expected_ext)
            if task.playback_speed != 1.0:
                output_file = self._change_speed(task_id, output_file, task.playback_speed)
            clean_name = sanitize_filename(output_file.name)

            self._update_task(
                task_id,
                status="done",
                percent=100.0,
                speed=None,
                eta=0,
                filename=clean_name,
                file_path=output_file,
                completed_at=time.time(),
            )
            logger.info("Completed download task %s (%s)", task_id, clean_name)

        except AppError as exc:
            logger.error("Download task %s failed (%s): %s", task_id, exc.code, exc.message)
            self._cleanup_dir(task_dir)
            self._update_task(
                task_id,
                status="error",
                speed=None,
                eta=None,
                error=exc.message,
                completed_at=time.time(),
            )
        except yt_dlp.utils.DownloadError as exc:
            logger.error(
                "yt-dlp download error for task %s: %s",
                task_id,
                sanitize_error_text_for_log(str(exc)),
            )
            mapped = map_ytdlp_error(exc)
            self._cleanup_dir(task_dir)
            self._update_task(
                task_id,
                status="error",
                speed=None,
                eta=None,
                error=mapped.message,
                completed_at=time.time(),
            )
        except Exception as exc:
            logger.exception(
                "Unexpected download failure for %s: %s",
                task_id,
                sanitize_error_text_for_log(str(exc)),
            )
            self._cleanup_dir(task_dir)
            self._update_task(
                task_id,
                status="error",
                speed=None,
                eta=None,
                error="Đã xảy ra lỗi khi tải video. Vui lòng thử lại sau.",
                completed_at=time.time(),
            )

    @staticmethod
    def _cleanup_dir(path: Path) -> None:
        try:
            if path.exists():
                shutil.rmtree(path, ignore_errors=True)
        except Exception:
            logger.warning("Failed to remove temp directory %s", path.name)

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)


download_manager = DownloadManager()
