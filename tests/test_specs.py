import pytest

from publish_gate.probe import MediaInfo
from publish_gate.specs import ProfileError, get_profile, load_profiles, validate_media


@pytest.fixture(scope="module")
def profiles():
    return load_profiles()


def info(
    *,
    kind="image",
    fmt="jpeg",
    width=1080,
    height=1350,
    duration=None,
    size=500_000,
) -> MediaInfo:
    return MediaInfo("test", kind, fmt, width, height, duration, size)


def codes(violations):
    return {v.code for v in violations}


def test_profiles_are_shipped_with_the_package(profiles):
    assert {"instagram_feed", "instagram_reel", "facebook_photo", "facebook_video"} <= set(
        profiles
    )


def test_unknown_profile_lists_the_known_ones(profiles):
    with pytest.raises(ProfileError, match="instagram_feed"):
        get_profile(profiles, "tiktok")


def test_valid_instagram_card_passes(profiles):
    assert validate_media(info(), get_profile(profiles, "instagram_feed")) == []


def test_instagram_feed_refuses_png(profiles):
    found = validate_media(
        info(fmt="png"), get_profile(profiles, "instagram_feed")
    )
    assert codes(found) == {"media.format"}
    assert "jpeg" in found[0].message


def test_too_wide_for_the_feed(profiles):
    found = validate_media(
        info(width=2400, height=600), get_profile(profiles, "instagram_feed")
    )
    assert "media.ratio" in codes(found)
    assert "media.width" in codes(found)


def test_too_tall_for_the_feed(profiles):
    found = validate_media(
        info(width=900, height=1600), get_profile(profiles, "instagram_feed")
    )
    assert codes(found) == {"media.ratio"}


def test_a_video_is_not_published_as_a_feed_image(profiles):
    found = validate_media(
        info(kind="video", fmt="h264", duration=4.0),
        get_profile(profiles, "instagram_feed"),
    )
    assert codes(found) == {"media.kind"}


def test_reel_needs_three_seconds(profiles):
    found = validate_media(
        info(kind="video", fmt="h264", width=1080, height=1920, duration=1.0),
        get_profile(profiles, "instagram_reel"),
    )
    assert codes(found) == {"media.duration"}
    assert "3" in found[0].message


def test_reel_ratio_window_catches_a_square(profiles):
    found = validate_media(
        info(kind="video", fmt="h264", width=1080, height=1080, duration=10.0),
        get_profile(profiles, "instagram_reel"),
    )
    assert codes(found) == {"media.ratio"}


def test_file_size_is_checked_in_megabytes(profiles):
    found = validate_media(
        info(size=9 * 1048576), get_profile(profiles, "instagram_feed")
    )
    assert codes(found) == {"media.bytes"}
    assert "8.0 MB" in found[0].message
