"""Read what a media file actually is, through ffprobe.

The gate refuses to trust a file extension: a `.jpg` that is really a PNG is
rejected before the API sees it, because Instagram rejects it too and the
error is harder to read there.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}
_VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm"}

# ffprobe reports the JPEG encoder as mjpeg; profiles speak the name humans use.
_CODEC_ALIAS = {"mjpeg": "jpeg"}


class ProbeError(RuntimeError):
    pass


@dataclass(frozen=True)
class MediaInfo:
    path: str
    kind: str  # "image" | "video"
    format: str  # normalized codec: jpeg, png, h264, hevc, ...
    width: int
    height: int
    duration: float | None
    size_bytes: int

    @property
    def ratio(self) -> float:
        return self.width / self.height if self.height else 0.0


def probe(path: str | Path) -> MediaInfo:
    p = Path(path)
    if not p.is_file():
        raise ProbeError(f"media file not found: {p}")

    raw = _ffprobe_json(p)
    streams = raw.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video is None:
        raise ProbeError(f"no video or image stream in {p}")

    ext = p.suffix.lower()
    if ext in _IMAGE_EXT:
        kind = "image"
    elif ext in _VIDEO_EXT:
        kind = "video"
    else:
        kind = "image" if raw.get("format", {}).get("format_name") == "image2" else "video"

    codec = (video.get("codec_name") or "unknown").lower()
    fmt = _CODEC_ALIAS.get(codec, codec)
    width = int(video.get("width") or 0)
    height = int(video.get("height") or 0)

    duration: float | None = None
    if kind == "video":
        for candidate in (video.get("duration"), raw.get("format", {}).get("duration")):
            try:
                duration = float(candidate)
                break
            except (TypeError, ValueError):
                continue

    return MediaInfo(
        path=str(p),
        kind=kind,
        format=fmt,
        width=width,
        height=height,
        duration=duration,
        size_bytes=p.stat().st_size,
    )


def _ffprobe_json(path: Path) -> dict:
    exe = shutil.which("ffprobe")
    if exe is None:
        raise ProbeError("ffprobe not found on PATH; install ffmpeg")
    proc = subprocess.run(
        [
            exe,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if proc.returncode != 0:
        raise ProbeError(f"ffprobe failed on {path}: {proc.stderr.strip()[:300]}")
    try:
        return json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:  # pragma: no cover - defensive
        raise ProbeError(f"ffprobe returned invalid JSON for {path}") from exc
