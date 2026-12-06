import json

from publish_gate.errors import Decision, GraphError
from publish_gate.graph import DryRunTransport, GraphClient, usage_from_headers


def client(transport=None):
    return GraphClient("token", transport or DryRunTransport())


def test_instagram_container_lifecycle():
    transport = DryRunTransport()
    graph = client(transport)

    creation = graph.create_instagram_container(
        "1784", image_url="https://example.com/a.jpg", caption="hello"
    )
    assert graph.container_status(creation) == "FINISHED"
    assert graph.publish_instagram("1784", creation) == "dryrun_ig_post_1"
    assert [call[0] for call in transport.calls] == ["POST", "GET", "POST"]


def test_a_container_that_is_not_ready_is_polled():
    transport = DryRunTransport(container_checks=1)
    graph = client(transport)
    sleeps = []

    creation = graph.create_instagram_container(
        "1784", image_url="https://example.com/a.jpg"
    )
    graph.wait_for_container(creation, sleep=sleeps.append)
    assert sleeps == [5.0]


def test_a_container_stuck_in_progress_is_an_error():
    graph = client(DryRunTransport(container_checks=99))
    creation = graph.create_instagram_container(
        "1784", image_url="https://example.com/a.jpg"
    )
    try:
        graph.wait_for_container(creation, max_checks=2, sleep=lambda _: None)
    except GraphError as exc:
        assert exc.code == 9004
    else:  # pragma: no cover
        raise AssertionError("a stuck container must raise")


def test_an_error_payload_becomes_a_graph_error():
    transport = DryRunTransport()
    transport.fail_next("/media", 400, 368, "blocked")
    graph = client(transport)
    try:
        graph.create_instagram_container("1784", image_url="https://example.com/a.jpg")
    except GraphError as exc:
        assert exc.code == 368
        assert exc.info.decision is Decision.STOP
    else:  # pragma: no cover
        raise AssertionError("the error must surface")


def test_usage_header_is_read_per_type():
    headers = {
        "X-Business-Use-Case-Usage": json.dumps(
            {
                "act_1": [
                    {"type": "instagram", "call_count": 88, "total_cputime": 12,
                     "total_time": 30, "estimated_time_to_regain_access": 120}
                ]
            }
        )
    }
    assert usage_from_headers(headers)["instagram"] == {
        "percent": 88,
        "regain_seconds": 120,
    }


def test_a_missing_usage_header_is_empty_not_an_error():
    assert usage_from_headers({}) == {}
