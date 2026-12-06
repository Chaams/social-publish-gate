from publish_gate.caption import check_caption, normalize

RULES = {"max_chars": 2200, "max_hashtags": 30, "max_mentions": 20, "max_links": 1}


def codes(violations):
    return {v.code for v in violations}


def test_a_plain_caption_passes():
    assert check_caption("A new release gate for Arabic LLM apps.", RULES) == []


def test_empty_caption_is_refused():
    assert codes(check_caption("   ", RULES)) == {"caption.empty"}


def test_length_counts_characters_not_bytes():
    found = check_caption("é" * 2201, RULES)
    assert codes(found) == {"caption.length"}


def test_too_many_hashtags():
    text = " ".join(f"#tag{i}" for i in range(31))
    assert codes(check_caption(text, RULES)) == {"caption.hashtags"}


def test_hashtags_in_arabic_are_counted():
    text = " ".join("#وسم" for _ in range(31))
    assert codes(check_caption(text, RULES)) == {"caption.hashtags"}


def test_more_than_one_link():
    found = check_caption("see https://a.example and https://b.example", RULES)
    assert codes(found) == {"caption.links"}


def test_replacement_character_is_a_lost_character():
    assert codes(check_caption("Qistas \ufffd gate", RULES)) == {"caption.broken_text"}


def test_same_caption_twice_is_refused():
    previous = ["Qistas  blocks\na merge."]
    found = check_caption("qistas blocks a merge.", RULES, previous)
    assert codes(found) == {"caption.duplicate"}


def test_normalize_is_for_comparison_only():
    assert normalize("  Qistas\n GATE ") == "qistas gate"
    assert normalize("Qistas") != "Qistas."
