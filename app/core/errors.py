from __future__ import annotations

import logging
import re
from urllib.parse import urlsplit, urlunsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)

_URL_IN_TEXT_RE = re.compile(r"https?://[^\s'\"<>)\]]+")
_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*m")


def sanitize_error_text_for_log(text: str) -> str:
    """Strip ANSI codes and redact URL query/credentials before logging."""
    clean = _ANSI_ESCAPE_RE.sub("", text)

    def _redact(match: re.Match[str]) -> str:
        raw = match.group(0)
        try:
            parts = urlsplit(raw)
            host = parts.hostname or ""
            if parts.port:
                host = f"{host}:{parts.port}"
            return urlunsplit((parts.scheme, host, parts.path, "", ""))
        except Exception:
            return "<redacted-url>"

    return _URL_IN_TEXT_RE.sub(_redact, clean)


class AppError(Exception):
    """Base application exception with HTTP status and user-friendly Vietnamese message."""

    status_code: int = 500
    code: str = "internal_error"

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        code: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if status_code is not None:
            self.status_code = status_code
        if code is not None:
            self.code = code


class InvalidURLError(AppError):
    status_code = 400
    code = "invalid_url"


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class UnsupportedOrUnavailableError(AppError):
    status_code = 422
    code = "unsupported_or_unavailable"


class RateLimitError(AppError):
    status_code = 429
    code = "rate_limit_exceeded"


class UpstreamError(AppError):
    status_code = 502
    code = "upstream_error"


class ValidationAppError(AppError):
    status_code = 422
    code = "validation_error"


_YTDLP_ERROR_RULES: list[tuple[re.Pattern[str], int, str, str]] = [
    (
        re.compile(r"unsupported url|no suitable extractor", re.IGNORECASE),
        422,
        "unsupported_platform",
        "Nền tảng hoặc liên kết này chưa được hỗ trợ.",
    ),
    (
        re.compile(r"drm|protected by drm|widevine|fairplay|playready", re.IGNORECASE),
        422,
        "drm_protected",
        "Video này có bảo vệ bản quyền DRM nên không thể tải.",
    ),
    (
        re.compile(
            r"ffmpeg|ffprobe|postprocessing|you have requested merging of multiple formats",
            re.IGNORECASE,
        ),
        500,
        "ffmpeg_error",
        "Thiếu ffmpeg hoặc lỗi khi xử lý/ghép video bằng ffmpeg. Vui lòng kiểm tra ffmpeg đã được cài đặt trên máy.",
    ),
    (
        re.compile(
            r"requested format is not available|format\b[^\n]{0,40}\bnot available|"
            r"no video formats found|no suitable formats|only images are available",
            re.IGNORECASE,
        ),
        422,
        "format_unavailable",
        "Định dạng chất lượng đã chọn không khả dụng cho video này. Vui lòng chọn chất lượng khác.",
    ),
    (
        re.compile(
            r"sign in|log ?in|cookies|authentication|members[- ]only|subscriber|private video|"
            r"confirm your age|age[- ]restricted|use --cookies",
            re.IGNORECASE,
        ),
        422,
        "auth_required",
        "Video này riêng tư, giới hạn độ tuổi hoặc yêu cầu đăng nhập. Vui lòng cấu hình COOKIES_FILE nếu bạn có quyền xem.",
    ),
    (
        re.compile(
            r"video unavailable|this video is unavailable|video has been removed|has been removed|"
            r"video does not exist|this video is not available|video deleted|has been deleted|"
            r"account associated with this video has been terminated|copyright claim|"
            r"geo[- ]?restrict|not made this video available in your country|http error 404\b",
            re.IGNORECASE,
        ),
        422,
        "video_unavailable",
        "Video không tồn tại, đã bị xóa hoặc bị giới hạn khu vực.",
    ),
    (
        re.compile(r"is live|live event will begin|premieres in", re.IGNORECASE),
        422,
        "live_stream",
        "Không hỗ trợ tải trực tiếp luồng livestream hoặc video công chiếu chưa kết thúc.",
    ),
    (
        re.compile(r"too large|file is larger than max-filesize|max-filesize", re.IGNORECASE),
        422,
        "file_too_large",
        "Dung lượng video vượt quá giới hạn tối đa cho phép.",
    ),
    (
        re.compile(
            r"http error 429|too many requests|rate limit|blocked|captcha|403|forbidden|"
            r"http error 5\d\d|timed out|timeout|connection reset|unable to download|network",
            re.IGNORECASE,
        ),
        502,
        "upstream_error",
        "Trang nguồn đang gặp lỗi, phản hồi chậm hoặc tạm thời chặn yêu cầu. Vui lòng thử lại sau.",
    ),
]


def map_ytdlp_error(exc: Exception) -> AppError:
    """Convert yt-dlp exceptions into user-friendly Vietnamese AppError instances."""
    clean = _ANSI_ESCAPE_RE.sub("", str(exc))

    for pattern, status_code, code, message in _YTDLP_ERROR_RULES:
        if pattern.search(clean):
            return AppError(message, status_code=status_code, code=code)

    logger.warning(
        "Unmapped yt-dlp error (%s): %s",
        type(exc).__name__,
        sanitize_error_text_for_log(clean),
    )
    return UpstreamError(
        "Không thể trích xuất hoặc tải video từ liên kết này. Vui lòng kiểm tra lại URL hoặc thử lại sau."
    )


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.message, "code": exc.code},
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        msg = "Dữ liệu gửi lên không hợp lệ."
        errors = exc.errors()
        if errors:
            first_msg = errors[0].get("msg", "")
            if first_msg:
                msg = f"Dữ liệu không hợp lệ: {first_msg}"
        return JSONResponse(
            status_code=400,
            content={"detail": msg, "code": "bad_request"},
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled server error: %s", type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content={
                "detail": "Đã xảy ra lỗi hệ thống. Vui lòng thử lại sau.",
                "code": "internal_error",
            },
        )
