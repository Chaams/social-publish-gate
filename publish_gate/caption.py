"""Caption rules, including the one that catches copy-paste campaigns.

A caption repeated word for word across posts is the fastest way to have a
page restricted, so a caption already used on the same account is a violation,
not a warning.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from .specs import Violation

_HASHTAG = re.compile(r"(?<!\w)#\w+", re.UNICODE)
_MENTION = re.compile(r"(?<!\w)@\w+", re.UNICODE)
_URL = re.compile(r"https?://\S+", re.IGNORECASE)
_SPACE = re.compile(r"\s+")


def normalize(text: str) -> str:
    """Lowercase, collapse whitespace. Used for duplicate detection only."""
    return _SPACE.sub(" ", text).strip().casefold()


def check_caption(
    text: str,
    rules: dict,
    recent: Iterable[str] = (),
) -> list[Violation]:
    out: list[Violation] = []

    if not text or not text.strip():
        return [Violation("caption.empty", "caption is empty")]

    max_chars = rules.get("max_chars")
    if max_chars is not None and len(text) > int(max_chars):
        out.append(
            Violation(
                "caption.length",
                f"caption is {len(text)} characters, maximum is {max_chars}",
            )
        )

    hashtags = _HASHTAG.findall(text)
    max_hashtags = rules.get("max_hashtags")
    if max_hashtags is not None and len(hashtags) > int(max_hashtags):
        out.append(
            Violation(
                "caption.hashtags",
                f"{len(hashtags)} hashtags, maximum is {max_hashtags}",
            )
        )

    mentions = _MENTION.findall(text)
    max_mentions = rules.get("max_mentions")
    if max_mentions is not None and len(mentions) > int(max_mentions):
        out.append(
            Violation(
                "caption.mentions",
                f"{len(mentions)} mentions, maximum is {max_mentions}",
            )
        )

    max_links = rules.get("max_links")
    links = _URL.findall(text)
    if max_links is not None and len(links) > int(max_links):
        out.append(
            Violation(
                "caption.links",
                f"{len(links)} links, maximum is {max_links}",
            )
        )

    if "\ufffd" in text:
        out.append(
            Violation("caption.broken_text", "caption contains U+FFFD, a lost character")
        )

    seen = {normalize(item) for item in recent if item}
    if normalize(text) in seen:
        out.append(
            Violation(
                "caption.duplicate",
                "this caption was already used on the account; rewrite it",
            )
        )

    return out
