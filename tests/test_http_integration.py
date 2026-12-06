import pytest

from publish_gate.graph import GraphClient, HttpTransport
from publish_gate.ledger import Ledger
from publish_gate.publisher import Post, Status, publish_post
from publish_gate.specs import load_profiles

from fake_graph import FakeGraph


@pytest.fixture()
def fake():
    server = FakeGraph()
    base = server.start()
    try:
        yield server, base
    finally:
        server.stop()


def post_file(media):
    return Post(
        id="http-card",
        platform="instagram_feed",
        account="acct",
        account_id="1784",
        caption="Published through a real socket.",
        media=str(media["card"]),
        media_url="https://example.com/card.jpg",
    )


def publish(media, base, ledger, sleep=lambda _: None):
    return publish_post(
        post_file(media),
        load_profiles()["instagram_feed"],
        GraphClient("token", HttpTransport(timeout=5), base=base),
        ledger,
        sleep=sleep,
    )


def test_form_encoding_and_status_codes_survive_the_network(fake, media, tmp_path):
    server, base = fake
    outcome = publish(media, base, Ledger(tmp_path / "l.jsonl"))

    assert outcome.status is Status.PUBLISHED
    assert outcome.remote_id == "http_post_1"

    method, path, params = server.requests[0]
    assert method == "POST"
    assert path == "/v23.0/1784/media"
    assert params["image_url"] == "https://example.com/card.jpg"
    assert params["access_token"] == "token"


def test_a_real_368_is_read_from_the_response(fake, media, tmp_path):
    server, base = fake
    server.fail_next("/media_publish", 368, message="blocked for policy")

    outcome = publish(media, base, Ledger(tmp_path / "l.jsonl"))
    assert outcome.status is Status.STOPPED
    assert "policy" in outcome.reasons[0]


def test_a_real_http_error_is_not_swallowed(fake, media, tmp_path):
    server, base = fake
    server.fail_next("/media", 613, message="rate limit")

    outcome = publish(media, base, Ledger(tmp_path / "l.jsonl"))
    assert outcome.status is Status.RETRY_LATER
    assert outcome.wait_seconds == 900
