from __future__ import annotations

import subprocess
import uuid
from pathlib import Path

import pytest

from app.core.errors import AppError
from app.services.downloader import (
    DownloadManager,
    DownloadTask,
    _probe_duration,
    validate_speed,
)
from app.services.extractor import is_ffmpeg_available


def test_rejects_unsupported_speed() -> None:
    for bad in (0, 3.0, -1, float("nan")):
        with pytest.raises(AppError):
            validate_speed(bad)


@pytest.mark.skipif(not is_ffmpeg_available(), reason="needs ffmpeg")
@pytest.mark.parametrize(
    ("name", "inputs", "speed"),
    [
        ("av.mp4", ["testsrc=size=160x120:rate=30", "sine"], 2.0),
        ("silent.mp4", ["testsrc=size=160x120:rate=30"], 0.5),
        ("audio.mp3", ["sine"], 1.5),
    ],
)
def test_change_speed_scales_duration(
    tmp_path: Path, name: str, inputs: list[str], speed: float
) -> None:
    source = tmp_path / name
    cmd = ["ffmpeg", "-loglevel", "error"]
    for item in inputs:
        cmd += ["-f", "lavfi", "-t", "4", "-i", item]
    subprocess.run([*cmd, str(source)], check=True)

    manager = DownloadManager(max_workers=1)
    task_id = str(uuid.uuid4())
    manager._tasks[task_id] = DownloadTask(task_id=task_id, url="x", format_id="best")
    try:
        output = manager._change_speed(task_id, source, speed)
    finally:
        manager.shutdown()

    assert not source.exists()
    assert output.suffix == source.suffix
    assert _probe_duration(output) == pytest.approx(4 / speed, abs=0.2)
