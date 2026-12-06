"""The local record that makes publishing idempotent.

A JSONL file, one entry per attempt. Two questions are answered from it: how
many posts went out in the last 24 hours, and has this exact content already
been published. The second one is what saves an account when a retry loop
fires twice.

Limit, deliberately documented: there is no cross-process lock. One writer,
one machine. A second process appending at the same time can interleave a
line, and a line lost in the middle is a post that can be published twice.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .caption import normalize


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def content_hash(account: str, platform: str, caption: str, media_sha256: str) -> str:
    raw = "|".join([account, platform, normalize(caption), media_sha256])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def file_sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 256), b""):
            digest.update(chunk)
    return digest.hexdigest()


class Ledger:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def entries(self) -> list[dict]:
        if not self.path.exists():
            return []
        out: list[dict] = []
        with self.path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    # A truncated line is data corruption worth knowing about,
                    # but not worth crashing a publish run for.
                    continue
        return out

    def append(self, **fields) -> dict:
        entry = {"ts": utcnow().isoformat(timespec="seconds")}
        entry.update(fields)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    def published_since(
        self,
        account: str,
        platform: str,
        hours: int = 24,
        now: datetime | None = None,
    ) -> int:
        cutoff = (now or utcnow()) - timedelta(hours=hours)
        count = 0
        for entry in self.entries():
            if entry.get("action") != "published":
                continue
            if entry.get("account") != account or entry.get("platform") != platform:
                continue
            ts = _parse(entry.get("ts"))
            if ts is not None and ts > cutoff:
                count += 1
        return count

    def is_published(self, digest: str) -> bool:
        return any(
            entry.get("action") == "published" and entry.get("content_hash") == digest
            for entry in self.entries()
        )

    def recent_captions(self, account: str, platform: str, limit: int = 20) -> list[str]:
        found: list[str] = []
        for entry in reversed(self.entries()):
            if entry.get("account") != account or entry.get("platform") != platform:
                continue
            caption = entry.get("caption")
            if caption:
                found.append(str(caption))
            if len(found) >= limit:
                break
        return found


def _parse(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed
