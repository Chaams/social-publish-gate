import shutil
import subprocess

import pytest


def run_ffmpeg(args: list[str]) -> None:
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", *args],
        check=True,
        capture_output=True,
    )


@pytest.fixture(scope="session")
def media(tmp_path_factory):
    """Real files, built by ffmpeg. The gate is tested on what ffprobe sees."""
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg is not installed")

    folder = tmp_path_factory.mktemp("media")

    card = folder / "card.jpg"
    run_ffmpeg(
        ["-f", "lavfi", "-i", "color=c=0x222222:s=1080x1350", "-frames:v", "1", str(card)]
    )

    page = folder / "page.jpg"
    run_ffmpeg(
        ["-f", "lavfi", "-i", "color=c=0x222222:s=1200x630", "-frames:v", "1", str(page)]
    )

    wide = folder / "wide.jpg"
    run_ffmpeg(
        ["-f", "lavfi", "-i", "color=c=0x222222:s=2400x600", "-frames:v", "1", str(wide)]
    )

    reel = folder / "reel.mp4"
    run_ffmpeg(
        [
            "-f", "lavfi", "-i", "color=c=0x222222:s=1080x1920:r=30",
            "-t", "4",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast",
            str(reel),
        ]
    )

    short = folder / "short.mp4"
    run_ffmpeg(
        [
            "-f", "lavfi", "-i", "color=c=0x222222:s=1080x1920:r=30",
            "-t", "1",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast",
            str(short),
        ]
    )

    return {"card": card, "page": page, "wide": wide, "reel": reel, "short": short}
