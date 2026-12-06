"""Turn a probed media file into a list of violations, using a profile."""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources
from pathlib import Path

import yaml

from .probe import MediaInfo


@dataclass(frozen=True)
class Violation:
    code: str
    message: str

    def __str__(self) -> str:  # pragma: no cover - display only
        return f"{self.code}: {self.message}"


class ProfileError(KeyError):
    pass


def load_profiles(path: str | Path | None = None) -> dict:
    if path is None:
        text = resources.files("publish_gate").joinpath("profiles.yaml").read_text("utf-8")
    else:
        text = Path(path).read_text("utf-8")
    data = yaml.safe_load(text) or {}
    profiles = data.get("profiles")
    if not isinstance(profiles, dict) or not profiles:
        raise ProfileError("no `profiles` mapping in the profiles file")
    return profiles


def get_profile(profiles: dict, name: str) -> dict:
    try:
        profile = profiles[name]
    except KeyError as exc:
        known = ", ".join(sorted(profiles))
        raise ProfileError(f"unknown profile {name!r}; known profiles: {known}") from exc
    for key in ("publish", "media", "caption", "quota"):
        if key not in profile:
            raise ProfileError(f"profile {name!r} has no `{key}` block")
    return profile


def validate_media(info: MediaInfo, profile: dict) -> list[Violation]:
    rules = profile["media"].get(info.kind)
    if not rules:
        allowed = ", ".join(sorted(profile["media"]))
        return [
            Violation(
                "media.kind",
                f"{info.kind} is not published by this profile (accepts: {allowed})",
            )
        ]

    out: list[Violation] = []

    allowed_formats = [str(f).lower() for f in rules.get("formats", [])]
    if allowed_formats and info.format not in allowed_formats:
        out.append(
            Violation(
                "media.format",
                f"codec is {info.format}, profile accepts {', '.join(allowed_formats)}",
            )
        )

    if info.width == 0 or info.height == 0:
        out.append(Violation("media.size", "file has no usable frame size"))

    for key, actual in (("min_width", info.width), ("max_width", info.width)):
        limit = rules.get(key)
        if limit is not None and _out_of_range(key, actual, limit):
            out.append(Violation("media.width", f"width is {actual}px, {key} is {limit}px"))

    for key, actual in (("min_height", info.height), ("max_height", info.height)):
        limit = rules.get(key)
        if limit is not None and _out_of_range(key, actual, limit):
            out.append(Violation("media.height", f"height is {actual}px, {key} is {limit}px"))

    rmin, rmax = rules.get("ratio_min"), rules.get("ratio_max")
    if rmin is not None and info.ratio < float(rmin) - 1e-9:
        out.append(
            Violation("media.ratio", f"ratio is {info.ratio:.3f}, minimum is {rmin}")
        )
    if rmax is not None and info.ratio > float(rmax) + 1e-9:
        out.append(
            Violation("media.ratio", f"ratio is {info.ratio:.3f}, maximum is {rmax}")
        )

    if rules.get("max_bytes") and info.size_bytes > int(rules["max_bytes"]):
        mb = info.size_bytes / 1048576
        out.append(
            Violation(
                "media.bytes",
                f"file is {mb:.1f} MB, maximum is {int(rules['max_bytes']) / 1048576:.1f} MB",
            )
        )

    if info.kind == "video":
        if rules.get("min_seconds") is not None:
            if info.duration is None:
                out.append(Violation("media.duration", "duration is unreadable"))
            elif info.duration < float(rules["min_seconds"]) - 1e-3:
                out.append(
                    Violation(
                        "media.duration",
                        f"duration is {info.duration:.1f}s, minimum is {rules['min_seconds']}s",
                    )
                )
        if rules.get("max_seconds") is not None and info.duration is not None:
            if info.duration > float(rules["max_seconds"]) + 1e-3:
                out.append(
                    Violation(
                        "media.duration",
                        f"duration is {info.duration:.1f}s, maximum is {rules['max_seconds']}s",
                    )
                )

    return out


def _out_of_range(key: str, actual: int, limit: int) -> bool:
    if key.startswith("min_"):
        return actual < int(limit)
    return actual > int(limit)
