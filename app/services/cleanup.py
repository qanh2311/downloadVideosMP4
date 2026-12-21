from __future__ import annotations

import asyncio
import logging
import shutil
import time
from pathlib import Path

from app.config import settings
from app.services.downloader import DownloadManager

logger = logging.getLogger(__name__)


def cleanup_expired_files(
    download_dir: Path,
    ttl_minutes: int,
    manager: DownloadManager | None = None,
    *,
    now: float | None = None,
) -> int:
    """Delete expired download directories and stale task records.

    Returns the number of deleted directories.
    """
    current_time = now if now is not None else time.time()
    ttl_seconds = max(0, ttl_minutes) * 60
    cutoff = current_time - ttl_seconds
    deleted = 0

    if manager is not None:
        removed_ids = manager.remove_expired_tasks(cutoff)
        for tid in removed_ids:
            target = (download_dir / tid).resolve()
            if download_dir.resolve() in target.parents and target.exists():
                shutil.rmtree(target, ignore_errors=True)
                deleted += 1

    if not download_dir.exists():
        return deleted

    resolved_root = download_dir.resolve()
    for entry in download_dir.iterdir():
        if entry.name == ".gitkeep":
            continue
        if not entry.is_dir():
            continue
        try:
            resolved_entry = entry.resolve()
            if resolved_root not in resolved_entry.parents:
                continue
            mtime = entry.stat().st_mtime
            if mtime <= cutoff:
                shutil.rmtree(entry, ignore_errors=True)
                deleted += 1
        except OSError:
            logger.warning("Could not inspect/delete temp folder %s", entry.name)

    if deleted:
        logger.info("Cleaned up %d expired download folder(s)", deleted)
    return deleted


async def run_cleanup_loop(
    manager: DownloadManager,
    interval_seconds: int = 60,
) -> None:
    """Periodic background loop removing temporary download files past TTL."""
    while True:
        try:
            await asyncio.to_thread(
                cleanup_expired_files,
                settings.resolved_download_dir,
                settings.file_ttl_minutes,
                manager,
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Error in cleanup background loop")
        await asyncio.sleep(interval_seconds)
