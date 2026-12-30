from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class InfoRequest(BaseModel):
    url: str = Field(..., min_length=1, max_length=2048, description="Video URL")


class FormatOption(BaseModel):
    format_id: str
    label: str
    ext: str
    type: Literal["video", "audio"]
    filesize: int | None = None


class InfoResponse(BaseModel):
    title: str
    thumbnail: str | None = None
    duration: int | None = None
    uploader: str | None = None
    platform: str
    formats: list[FormatOption]


class DownloadRequest(BaseModel):
    url: str = Field(..., min_length=1, max_length=2048, description="Video URL")
    format_id: str = Field(
        default="best",
        min_length=1,
        max_length=128,
        description="Selected format ID from /api/info",
    )
    speed: float = Field(default=1.0, description="Playback speed of the saved file")


class DownloadResponse(BaseModel):
    task_id: str


class HealthResponse(BaseModel):
    status: str
    ytdlp_version: str
    ffmpeg_available: bool


class AuthStatusResponse(BaseModel):
    required: bool
    authenticated: bool


class AuthLoginRequest(BaseModel):
    password: str = Field(..., min_length=1, max_length=256)


class AuthLoginResponse(BaseModel):
    ok: bool
    required: bool
