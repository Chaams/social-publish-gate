from publish_gate.errors import Decision, classify


def test_rate_limit_is_waited_out():
    info = classify(613, "too many calls")
    assert info.decision is Decision.RETRY
    assert info.wait_seconds > 0


def test_policy_block_stops_the_run():
    info = classify(368, "temporarily blocked")
    assert info.decision is Decision.STOP
    assert info.wait_seconds == 0


def test_expired_token_is_not_retried():
    assert classify(190).decision is Decision.AUTH


def test_spec_rejection_blames_the_profile_file():
    info = classify(36003, "aspect ratio")
    assert info.decision is Decision.REJECT
    assert info.means_bad_profile


def test_invalid_parameter_is_a_reject_not_a_stop():
    assert classify(100, "bad param").decision is Decision.REJECT


def test_unknown_code_is_left_to_a_human():
    info = classify(999999, "who knows")
    assert info.decision is Decision.STOP
    assert "human" in info.reason
