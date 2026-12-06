"""Check, then publish.

Order matters: every local check runs before the first API call. Nothing is
sent to Meta that this machine already knows is wrong. And when the platform
answers 368, the run stops instead of trying the next post: that is the
difference between a one-day block and a lost account.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum

from .caption import check_caption
from .errors import Decision, GraphError
from .graph import GraphClient, HttpTransport
from .ledger import Ledger, content_hash, file_sha256, utcnow
from .probe import ProbeError, probe
from .specs import Violation, validate_media


class Status(str, Enum):
    READY = "ready"  # check mode: local rules pass, nothing was sent
    PUBLISHED = "published"
    SKIPPED = "skipped"
    REJECTED = "rejected"
    STOPPED = "stopped"
    AUTH = "auth"
    RETRY_LATER = "retry_later"


@dataclass
class Post:
    id: str
    platform: str
    account: str
    account_id: str
    caption: str
    media: str | None = None
    media_url: str | None = None
    media_sha256: str | None = None


@dataclass
class Outcome:
    id: str
    platform: str
    status: Status
    reasons: list[str] = field(default_factory=list)
    remote_id: str | None = None
    attempts: int = 0
    wait_seconds: int = 0

    @property
    def ok(self) -> bool:
        return self.status in {Status.READY, Status.PUBLISHED, Status.SKIPPED}


def local_violations(post: Post, profile: dict, ledger: Ledger, now=None) -> list[Violation]:
    out: list[Violation] = []

    if post.media:
        try:
            info = probe(post.media)
        except ProbeError as exc:
            return [Violation("media.probe", str(exc))]
        out.extend(validate_media(info, profile))
    else:
        out.append(Violation("media.missing", "no local media file to validate"))

    out.extend(
        check_caption(
            post.caption,
            profile["caption"],
            ledger.recent_captions(post.account, post.platform, limit=50),
        )
    )
    return out


def quota_block(post: Post, profile: dict, ledger: Ledger, now=None) -> str | None:
    """True when the account has used its daily allowance.

    Kept out of `local_violations` on purpose: the post is not wrong, the day
    is over. It is reported as skipped, not as rejected.
    """
    quota = int(profile["quota"].get("max_per_24h") or 0)
    if not quota:
        return None
    used = ledger.published_since(post.account, post.platform, 24, now=now or utcnow())
    if used >= quota:
        return f"quota: {used} of {quota} posts already published in the last 24 hours"
    return None


def publish_post(
    post: Post,
    profile: dict,
    client: GraphClient,
    ledger: Ledger,
    *,
    sleep=time.sleep,
    max_retries: int = 2,
    max_sleep: int = 300,
    now=None,
) -> Outcome:
    digest = content_hash(
        post.account,
        post.platform,
        post.caption,
        post.media_sha256 or (file_sha256(post.media) if post.media else "no-media"),
    )

    if ledger.is_published(digest):
        return Outcome(
            post.id,
            post.platform,
            Status.SKIPPED,
            ["already published: the content hash is in the ledger"],
        )

    blocked = quota_block(post, profile, ledger, now=now)
    if blocked:
        return Outcome(post.id, post.platform, Status.SKIPPED, [blocked])

    if isinstance(client.transport, HttpTransport) and not post.media_url:
        return Outcome(
            post.id,
            post.platform,
            Status.REJECTED,
            [
                "media_url is required for a real publish: the platform downloads the file, "
                "this tool does not upload it"
            ],
        )

    violations = local_violations(post, profile, ledger, now=now)
    if violations:
        ledger.append(
            action="rejected",
            account=post.account,
            platform=post.platform,
            content_hash=digest,
            caption=post.caption,
            status=Status.REJECTED.value,
            reasons=[str(v) for v in violations],
        )
        return Outcome(
            post.id,
            post.platform,
            Status.REJECTED,
            [f"{v.code}: {v.message}" for v in violations],
        )

    attempt = 0
    while attempt < max_retries + 1:
        attempt += 1
        try:
            remote_id = _publish_once(post, profile, client, sleep)
        except GraphError as exc:
            info = exc.info
            if info.decision is Decision.AUTH:
                return Outcome(
                    post.id,
                    post.platform,
                    Status.AUTH,
                    [f"{exc.code}: {info.reason}"],
                    attempts=attempt,
                )
            if info.decision is Decision.STOP:
                return Outcome(
                    post.id,
                    post.platform,
                    Status.STOPPED,
                    [
                        f"{exc.code}: {info.reason}",
                        "the run stops here: retrying a policy block is what turns it permanent",
                    ],
                    attempts=attempt,
                )
            if info.decision is Decision.REJECT:
                reasons = [f"{exc.code}: {exc.message}"]
                if info.means_bad_profile:
                    reasons.append(
                        "the local gate accepted this file: the numbers in profiles.yaml need fixing"
                    )
                ledger.append(
                    action="rejected",
                    account=post.account,
                    platform=post.platform,
                    content_hash=digest,
                    caption=post.caption,
                    status=Status.REJECTED.value,
                    reasons=reasons,
                )
                return Outcome(
                    post.id,
                    post.platform,
                    Status.REJECTED,
                    reasons,
                    attempts=attempt,
                )

            if attempt > max_retries or info.wait_seconds > max_sleep:
                return Outcome(
                    post.id,
                    post.platform,
                    Status.RETRY_LATER,
                    [
                        f"{exc.code}: {info.reason}",
                        f"the platform asks for {info.wait_seconds}s; this run did not wait",
                    ],
                    attempts=attempt,
                    wait_seconds=info.wait_seconds,
                )
            sleep(info.wait_seconds)
            continue

        ledger.append(
            action="published",
            account=post.account,
            platform=post.platform,
            content_hash=digest,
            caption=post.caption,
            status=Status.PUBLISHED.value,
            post_id=remote_id,
            usage=client.usage(),
        )
        return Outcome(
            post.id,
            post.platform,
            Status.PUBLISHED,
            remote_id=remote_id,
            attempts=attempt,
        )

    # Unreachable: the loop always returns.
    raise AssertionError("publish loop ended without a decision")  # pragma: no cover


def publish_batch(
    posts: list[Post],
    profiles: dict,
    client: GraphClient,
    ledger: Ledger,
    *,
    sleep=time.sleep,
    max_retries: int = 2,
    max_sleep: int = 300,
    now=None,
) -> list[Outcome]:
    """Publish in order, and stop the whole batch on a block.

    One post that hits 368 means the account is already in trouble. Trying the
    next one is how an automated run turns a warning into a suspension.
    """
    outcomes: list[Outcome] = []
    stopped = False
    for post in posts:
        if stopped:
            outcomes.append(
                Outcome(
                    post.id,
                    post.platform,
                    Status.SKIPPED,
                    ["not attempted: the run stopped after a block or an auth error"],
                )
            )
            continue
        outcome = publish_post(
            post,
            profiles[post.platform],
            client,
            ledger,
            sleep=sleep,
            max_retries=max_retries,
            max_sleep=max_sleep,
            now=now,
        )
        outcomes.append(outcome)
        if outcome.status in {Status.STOPPED, Status.AUTH}:
            stopped = True
    return outcomes


def _publish_once(post: Post, profile: dict, client: GraphClient, sleep) -> str:
    target = profile["publish"]
    media_kind = target["media"]
    account_id = post.account_id

    if target["type"] == "instagram":
        if media_kind == "image":
            creation = client.create_instagram_container(
                account_id, image_url=post.media_url, caption=post.caption
            )
        else:
            creation = client.create_instagram_container(
                account_id,
                video_url=post.media_url,
                caption=post.caption,
                media_type="REELS",
            )
        client.wait_for_container(creation, sleep=sleep)
        return client.publish_instagram(account_id, creation)

    if target["type"] == "facebook":
        if media_kind == "image":
            return client.publish_facebook_photo(account_id, post.media_url or "", post.caption)
        return client.publish_facebook_video(account_id, post.media_url or "", post.caption)

    raise ValueError(f"unknown publish target: {target['type']}")
