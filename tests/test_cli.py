import yaml

from publish_gate.cli import main


def posts_file(tmp_path, items, instagram_id="1784"):
    payload = {
        "account": {
            "label": "acct",
            "instagram_id": instagram_id,
            "facebook_page_id": "1029",
        },
        "posts": items,
    }
    path = tmp_path / "posts.yaml"
    path.write_text(yaml.safe_dump(payload, allow_unicode=True), encoding="utf-8")
    return path


def card(media, caption="A card."):
    return {
        "id": "card",
        "platform": "instagram_feed",
        "media": str(media["card"]),
        "media_url": "https://example.com/card.jpg",
        "caption": caption,
    }


def test_check_reports_ready_without_publishing(tmp_path, media, capsys):
    path = posts_file(tmp_path, [card(media)])
    assert main(["check", str(path)]) == 0
    out = capsys.readouterr().out
    assert "ready" in out
    assert "published" not in out


def test_check_fails_on_media_the_profile_refuses(tmp_path, media, capsys):
    item = card(media)
    item["media"] = str(media["wide"])
    path = posts_file(tmp_path, [item])
    assert main(["check", str(path)]) == 1
    assert "media.ratio" in capsys.readouterr().out


def test_publish_dry_run_writes_a_ledger_and_a_report(tmp_path, media, capsys):
    path = posts_file(tmp_path, [card(media)])
    ledger = tmp_path / "ledger.jsonl"
    junit = tmp_path / "junit.xml"

    code = main(
        ["publish", str(path), "--ledger", str(ledger), "--junit", str(junit)]
    )

    assert code == 0
    assert "published" in capsys.readouterr().out
    assert ledger.exists()
    assert "testsuite" in junit.read_text(encoding="utf-8")


def test_a_second_identical_run_is_skipped(tmp_path, media, capsys):
    path = posts_file(tmp_path, [card(media)])
    ledger = tmp_path / "ledger.jsonl"
    main(["publish", str(path), "--ledger", str(ledger)])
    main(["publish", str(path), "--ledger", str(ledger)])
    out = capsys.readouterr().out
    assert "skipped" in out


def test_live_without_a_token_is_a_configuration_error(tmp_path, media, capsys):
    path = posts_file(tmp_path, [card(media)])
    assert main(["publish", str(path), "--live"]) == 2
    assert "META_ACCESS_TOKEN" in capsys.readouterr().err


def test_a_profile_that_needs_an_id_we_do_not_have(tmp_path, media, capsys):
    payload = {
        "account": {"label": "acct"},
        "posts": [card(media)],
    }
    path = tmp_path / "posts.yaml"
    path.write_text(yaml.safe_dump(payload), encoding="utf-8")
    assert main(["check", str(path)]) == 2
    assert "instagram_id" in capsys.readouterr().err
