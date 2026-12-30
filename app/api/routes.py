from __future__ import annotations

import asyncio
import json
import mimetypes
from collections.abc import AsyncGenerator
from urllib.parse import quote

import yt_dlp
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import FileResponse, StreamingResponse

from app.api.schemas import (
    AuthLoginRequest,
    AuthLoginResponse,
    AuthStatusResponse,
    DownloadRequest,
    DownloadResponse,
    HealthResponse,
    InfoRequest,
    InfoResponse,
)
from app.config import settings
from app.core.auth import (
    clear_access_cookie,
    is_auth_enabled,
    is_request_authenticated,
    require_access,
    set_access_cookie,
    verify_password,
)
from app.core.errors import AppError
from app.core.rate_limit import get_client_ip, rate_limiter
from app.core.security import validate_task_id, validate_url
from app.services.downloader import download_manager, validate_format_id
from app.services.extractor import extract_video_info, is_ffmpeg_available

router = APIRouter(prefix="/api", tags=["api"])


def _build_content_disposition(filename: str) -> str:
    ascii_fallback = filename.encode("ascii", "ignore").decode("ascii").strip()
    if not ascii_fallback or ascii_fallback.startswith("."):
        ext = filename[filename.rfind(".") :] if "." in filename else ""
        ascii_fallback = f"video{ext}"
    ascii_fallback = ascii_fallback.replace('"', "").replace("\r", "").replace("\n", "")
    utf8_encoded = quote(filename, safe="")
    return f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{utf8_encoded}'


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(
        status="ok",
        ytdlp_version=yt_dlp.version.__version__,
        ffmpeg_available=is_ffmpeg_available(),
    )


@router.get("/auth/status", response_model=AuthStatusResponse)
async def auth_status(request: Request) -> AuthStatusResponse:
    return AuthStatusResponse(
        required=is_auth_enabled(),
        authenticated=is_request_authenticated(request),
    )


@router.post("/auth/login", response_model=AuthLoginResponse)
async def auth_login(
    payload: AuthLoginRequest, request: Request, response: Response
) -> AuthLoginResponse:
    client_ip = get_client_ip(request)
    rate_limiter.check("auth_login", client_ip, 10)

    if not is_auth_enabled():
        return AuthLoginResponse(ok=True, required=False)

    if not verify_password(payload.password):
        raise AppError(
            "Mật khẩu truy cập không đúng.",
            status_code=401,
            code="invalid_password",
        )

    set_access_cookie(request, response)
    return AuthLoginResponse(ok=True, required=True)


@router.post("/auth/logout", response_model=AuthLoginResponse)
async def auth_logout(response: Response) -> AuthLoginResponse:
    clear_access_cookie(response)
    return AuthLoginResponse(ok=True, required=is_auth_enabled())


@router.post(
    "/info",
    response_model=InfoResponse,
    dependencies=[Depends(require_access)],
)
async def get_info(payload: InfoRequest, request: Request) -> InfoResponse:
    client_ip = get_client_ip(request)
    rate_limiter.check("info", client_ip, settings.rate_limit_info_per_min)

    valid_url = await asyncio.to_thread(validate_url, payload.url)
    return await asyncio.to_thread(extract_video_info, valid_url)


@router.post(
    "/download",
    response_model=DownloadResponse,
    status_code=202,
    dependencies=[Depends(require_access)],
)
async def start_download(payload: DownloadRequest, request: Request) -> DownloadResponse:
    client_ip = get_client_ip(request)
    rate_limiter.check("download", client_ip, settings.rate_limit_download_per_min)

    valid_url = await asyncio.to_thread(validate_url, payload.url)
    safe_format = validate_format_id(payload.format_id)
    task_id = download_manager.create_task(valid_url, safe_format, payload.speed)
    return DownloadResponse(task_id=task_id)


@router.get("/progress/{task_id}", dependencies=[Depends(require_access)])
async def stream_progress(task_id: str, request: Request) -> StreamingResponse:
    canonical_id = validate_task_id(task_id)
    # Fail fast with 404 before opening the SSE stream if the task does not exist.
    initial_snapshot = download_manager.get_progress_snapshot(canonical_id)

    async def event_generator() -> AsyncGenerator[str, None]:
        last_payload: str | None = None
        idle_ticks = 0

        snapshot = initial_snapshot
        while True:
            if await request.is_disconnected():
                break

            serialized = json.dumps(snapshot, ensure_ascii=False)
            if serialized != last_payload:
                last_payload = serialized
                idle_ticks = 0
                yield f"data: {serialized}\n\n"
            else:
                idle_ticks += 1
                if idle_ticks >= 40:  # ~10 seconds keepalive
                    idle_ticks = 0
                    yield ": keepalive\n\n"

            if snapshot.get("status") in ("done", "error"):
                break

            await asyncio.sleep(0.25)
            snapshot = download_manager.get_progress_snapshot(canonical_id)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/file/{task_id}", dependencies=[Depends(require_access)])
async def download_file(task_id: str) -> FileResponse:
    file_path, clean_name = download_manager.get_download_file(task_id)
    media_type, _ = mimetypes.guess_type(clean_name)
    return FileResponse(
        path=file_path,
        media_type=media_type or "application/octet-stream",
        headers={
            "Content-Disposition": _build_content_disposition(clean_name),
            "X-Content-Type-Options": "nosniff",
        },
    )
