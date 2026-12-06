from datetime import timedelta

from publish_gate.ledger import (
    Ledger,
    content_hash,
    file_sha256,
    utcnow,
)


def test_hash_is_stable_across_whitespace_and_case():
    a = content_hash("acct", "instagram_feed", "Hello  World", "abc")
    b = content_hash("acct", "instagram_feed", "hello world", "abc")
    assert a == b


def test_hash_changes_with_every_input():
    base = content_hash("acct", "instagram_feed", "caption", "media")
    assert base != content_hash("other", "instagram_feed", "caption", "media")
    assert base != content_hash("acct", "instagram_reel", "caption", "media")
    assert base != content_hash("acct", "instagram_feed", "other", "media")
    assert base != content_hash("acct", "instagram_feed", "caption", "other")


def test_file_hash_reads_the_file(tmp_path):
    one = tmp_path / "one.bin"
    one.write_bytes(b"a" * 400_000)
    two = tmp_path / "two.bin"
    two.write_bytes(b"b" * 400_000)
    assert file_sha256(one) == file_sha256(one)
    assert file_sha256(one) != file_sha256(two)


def test_ledger_round_trip(tmp_path):
    ledger = Ledger(tmp_path / "ledger.jsonl")
    ledger.append(action="published", account="a", platform="p", content_hash="h", caption="c")
    entries = ledger.entries()
    assert len(entries) == 1
    assert entries[0]["action"] == "published"
    assert ledger.is_published("h")
    assert not ledger.is_published("other")


def test_only_the_last_24_hours_count(tmp_path):
    ledger = Ledger(tmp_path / "ledger.jsonl")
    now = utcnow()
    old = (now - timedelta(hours=30)).isoformat(timespec="seconds")
    fresh = (now - timedelta(hours=2)).isoformat(timespec="seconds")
    with ledger.path.open("w", encoding="utf-8") as handle:
        handle.write('{"ts": "%s", "action": "published", "account": "a", "platform": "p"}\n' % old)
        handle.write('{"ts": "%s", "action": "published", "account": "a", "platform": "p"}\n' % fresh)
        handle.write('{"ts": "%s", "action": "rejected", "account": "a", "platform": "p"}\n' % fresh)
    assert ledger.published_since("a", "p", 24, now=now) == 1


def test_recent_captions_are_per_account_and_platform(tmp_path):
    ledger = Ledger(tmp_path / "ledger.jsonl")
    ledger.append(action="published", account="a", platform="p", caption="one")
    ledger.append(action="published", account="a", platform="p", caption="two")
    ledger.append(action="published", account="a", platform="other", caption="skip me")
    ledger.append(action="published", account="b", platform="p", caption="skip me too")
    assert ledger.recent_captions("a", "p") == ["two", "one"]


def test_a_corrupt_line_does_not_crash_a_run(tmp_path):
    ledger = Ledger(tmp_path / "ledger.jsonl")
    ledger.path.write_text(
        '{"ts": "2026-12-01T00:00:00+00:00", "action": "published", "account": "a", "platform": "p"}\n'
        '{"ts": "truncated\n',
        encoding="utf-8",
    )
    assert len(ledger.entries()) == 1
