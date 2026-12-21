from __future__ import annotations

import hashlib
import hmac

from fastapi import Request, Response

from app.config import settings
from app.core.errors import AppError

ACCESS_COOKIE_NAME = "vd_access"
ACCESS_HEADER_NAME = "X-Access-Password"
COOKIE_MAX_AGE_SECONDS = 7 * 24 * 60 * 60
_TOKEN_DOMAIN = b"video-downloader-access-session-v1"


def is_auth_enabled() -> bool:
    return bool(settings.access_password)


def _derive_session_token(password: str) -> str:
    return hmac.new(
        password.encode("utf-8"),
        _TOKEN_DOMAIN,
        hashlib.sha256,
    ).hexdigest()


def _safe_equal(a: str, b: str) -> bool:
    return hmac.compare_digest(
        hashlib.sha256(a.encode("utf-8")).digest(),
        hashlib.sha256(b.encode("utf-8")).digest(),
    )


def verify_password(candidate: str) -> bool:
    if not is_auth_enabled():
        return True
    if not isinstance(candidate, str) or not candidate:
        return False
    return _safe_equal(candidate, settings.access_password)


def is_request_authenticated(request: Request) -> bool:
    if not is_auth_enabled():
        return True

    header_pw = request.headers.get(ACCESS_HEADER_NAME, "")
    if header_pw and _safe_equal(header_pw, settings.access_password):
        return True

    cookie_token = request.cookies.get(ACCESS_COOKIE_NAME, "")
    if cookie_token:
        expected = _derive_session_token(settings.access_password)
        if _safe_equal(cookie_token, expected):
            return True

    return False


def set_access_cookie(request: Request, response: Response) -> None:
    if not is_auth_enabled():
        return
    forwarded_proto = (request.headers.get("x-forwarded-proto") or "").lower()
    is_https = request.url.scheme == "https" or forwarded_proto.split(",")[0].strip() == "https"
    response.set_cookie(
        key=ACCESS_COOKIE_NAME,
        value=_derive_session_token(settings.access_password),
        max_age=COOKIE_MAX_AGE_SECONDS,
        httponly=True,
        samesite="lax",
        secure=is_https,
        path="/",
    )


def clear_access_cookie(response: Response) -> None:
    response.delete_cookie(key=ACCESS_COOKIE_NAME, path="/")


def require_access(request: Request) -> None:
    """FastAPI dependency enforcing ACCESS_PASSWORD when configured."""
    if not is_request_authenticated(request):
        raise AppError(
            "Vui lòng nhập mật khẩu truy cập để sử dụng ứng dụng.",
            status_code=401,
            code="access_password_required",
        )
