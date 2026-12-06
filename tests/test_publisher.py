import pytest

from publish_gate.errors import Decision
from publish_gate.graph import DryRunTransport, GraphClient
from publish_gate.ledger import Ledger, content_hash
from publish_gate.publisher import Post, Status, publish_batch, publish_post
from publish_gate.specs import load_profiles


@pytest.fixture(scope="module")
def profiles():
    return load_profiles()


def make_post(files, **overrides) -> Post:
    values = dict(
        id="card",
        platform="instagram_feed",
        account="acct",
        account_id="1784",
        caption="Qistas blocks a merge when the dialect drifts.",
        media=str(files["card"]),
        media_url="https://example.com/card.jpg",
    )
    values.update(overrides)
    return Post(**values)


def run(post, profiles, ledger, transport=None, **kwargs):
    transport = transport or DryRunTransport()
    return publish_post(
        post,
        profiles[post.platform],
        GraphClient("token", transport),
        ledger,
        sleep=lambda _: None,
        **kwargs,
    )


def test_a_valid_post_is_published_once(tmp_path, profiles, media):
    ledger = Ledger(tmp_path / "ledger.jsonl")
    outcome = run(make_post(media), profiles, ledger)
    assert outcome.status is Status.PUBLISHED
    assert outcome.remote_id == "dryrun_ig_post_1"
    assert ledger.entries()[0]["action"] == "published"


def test_the_same_content_is_never_published_twice(tmp_path, profiles, media):
    ledger = Ledger(tmp_path / "ledger.jsonl")
    run(make_post(media), profiles, ledger)
    again = run(make_post(media), profiles, ledger)
    assert again.status is Status.SKIPPED
    assert "already published" in again.reasons[0]


def test_a_bad_ratio_is_refused_before_any_api_call(tmp_path, profiles, media):
    transport = DryRunTransport()
    outcome = run(make_post(media, media=str(media["wide"])), profiles, Ledger(tmp_path / "l.jsonl"), transport)
    assert outcome.status is Status.REJECTED
    assert any("media.ratio" in reason for reason in outcome.reasons)
    assert transport.calls == []


def test_the_daily_quota_stops_the_post(tmp_path, profiles, media):
    ledger = Ledger(tmp_path / "ledger.jsonl")
    for _ in range(25):
        ledger.append(action="published", account="acct", platform="instagram_feed", content_hash="x")
    outcome = run(make_post(media), profiles, ledger)
    assert outcome.status is Status.SKIPPED
    assert "25 of 25" in outcome.reasons[0]


def test_a_duplicate_caption_is_refused(tmp_path, profiles, media):
    ledger = Ledger(tmp_path / "ledger.jsonl")
    ledger.append(
        action="published",
        account="acct",
        platform="instagram_feed",
        caption="qistas blocks a merge when the dialect drifts.",
        content_hash="other",
    )
    outcome = run(make_post(media), profiles, ledger)
    assert outcome.status is Status.REJECTED
    assert any("caption.duplicate" in reason for reason in outcome.reasons)


def test_a_rate_limit_is_slept_through(tmp_path, profiles, media):
    transport = DryRunTransport()
    transport.fail_next("/media", 400, 613)
    sleeps = []
    outcome = publish_post(
        make_post(media),
        profiles["instagram_feed"],
        GraphClient("token", transport),
        Ledger(tmp_path / "l.jsonl"),
        sleep=sleeps.append,
        max_sleep=1000,
    )
    assert outcome.status is Status.PUBLISHED
    assert outcome.attempts == 2
    assert sleeps == [900]


def test_a_long_wait_is_reported_instead_of_blocking(tmp_path, profiles, media):
    transport = DryRunTransport()
    transport.fail_next("/media", 400, 613)
    outcome = run(make_post(media), profiles, Ledger(tmp_path / "l.jsonl"), transport, max_sleep=60)
    assert outcome.status is Status.RETRY_LATER
    assert outcome.wait_seconds == 900


def test_a_policy_block_stops_the_run(tmp_path, profiles, media):
    transport = DryRunTransport()
    transport.fail_next("/media_publish", 400, 368, "temporarily blocked")
    outcome = run(make_post(media), profiles, Ledger(tmp_path / "l.jsonl"), transport)
    assert outcome.status is Status.STOPPED
    assert any("permanent" in reason for reason in outcome.reasons)


def test_an_api_spec_reject_points_at_the_profile_file(tmp_path, profiles, media):
    transport = DryRunTransport()
    transport.fail_next("/media", 400, 36003, "aspect ratio not supported")
    outcome = run(make_post(media), profiles, Ledger(tmp_path / "l.jsonl"), transport)
    assert outcome.status is Status.REJECTED
    assert any("profiles.yaml" in reason for reason in outcome.reasons)


def test_an_expired_token_is_not_retried(tmp_path, profiles, media):
    transport = DryRunTransport()
    transport.fail_next("/media", 401, 190, "expired")
    outcome = run(make_post(media), profiles, Ledger(tmp_path / "l.jsonl"), transport)
    assert outcome.status is Status.AUTH
    assert outcome.attempts == 1


def test_a_reel_goes_through_the_reels_path(tmp_path, profiles, media):
    transport = DryRunTransport()
    post = make_post(media, platform="instagram_reel", media=str(media["reel"]))
    outcome = run(post, profiles, Ledger(tmp_path / "l.jsonl"), transport)
    assert outcome.status is Status.PUBLISHED
    create = transport.calls[0][2]
    assert create["media_type"] == "REELS"
    assert "video_url" in create


def test_a_facebook_photo_returns_the_page_post_id(tmp_path, profiles, media):
    post = make_post(media, platform="facebook_photo", media=str(media["page"]), account_id="1029")
    outcome = run(post, profiles, Ledger(tmp_path / "l.jsonl"))
    assert outcome.status is Status.PUBLISHED
    assert outcome.remote_id.startswith("dryrun_page_post_")


def test_a_block_stops_the_batch(tmp_path, profiles, media):
    """After a 368, the next post is not attempted: no more calls leave the box."""
    transport = DryRunTransport()
    transport.fail_next("/media_publish", 400, 368, "temporarily blocked")
    posts = [
        make_post(media, id="first"),
        make_post(media, id="second", caption="A different caption."),
    ]
    outcomes = publish_batch(
        posts,
        profiles,
        GraphClient("token", transport),
        Ledger(tmp_path / "l.jsonl"),
        sleep=lambda _: None,
    )
    assert outcomes[0].status is Status.STOPPED
    assert outcomes[1].status is Status.SKIPPED
    assert "not attempted" in outcomes[1].reasons[0]
    assert len(transport.calls) == 3


def test_content_hash_matches_the_ledger_entry(tmp_path, profiles, media):
    ledger = Ledger(tmp_path / "l.jsonl")
    post = make_post(media)
    run(post, profiles, ledger)
    from publish_gate.ledger import file_sha256

    expected = content_hash("acct", "instagram_feed", post.caption, file_sha256(post.media))
    assert ledger.entries()[0]["content_hash"] == expected


