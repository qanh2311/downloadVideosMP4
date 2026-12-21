from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import router as api_router
from app.config import settings
from app.core.errors import register_exception_handlers
from app.services.cleanup import run_cleanup_loop
from app.services.downloader import download_manager
from app.services.extractor import is_ffmpeg_available

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    settings.resolved_download_dir.mkdir(parents=True, exist_ok=True)

    if not is_ffmpeg_available():
        logger.warning(
            "=================================================================\n"
            "CẢNH BÁO: Không tìm thấy 'ffmpeg' trong PATH!\n"
            "Các tính năng ghép video/audio (1080p/1440p/4K) và xuất MP3 sẽ\n"
            "không hoạt động cho tới khi bạn cài đặt ffmpeg.\n"
            "Xem hướng dẫn cài đặt ffmpeg trong README.md.\n"
            "================================================================="
        )
    else:
        logger.info("ffmpeg detected in PATH.")

    cleanup_task = asyncio.create_task(run_cleanup_loop(download_manager, interval_seconds=60))
    logger.info(
        "Video Downloader ready (download_dir=%s, ttl=%dm, max_concurrent=%d)",
        settings.resolved_download_dir,
        settings.file_ttl_minutes,
        settings.max_concurrent_downloads,
    )
    try:
        yield
    finally:
        cleanup_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass
        download_manager.shutdown()
        logger.info("Video Downloader shutdown complete.")


def create_app() -> FastAPI:
    app = FastAPI(
        title="Video Downloader",
        description="Ứng dụng web local tải video từ nhiều nền tảng bằng yt-dlp.",
        version="1.0.0",
        lifespan=lifespan,
    )

    register_exception_handlers(app)

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    app.include_router(api_router)
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    return app


app = create_app()
