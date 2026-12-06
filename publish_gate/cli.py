"""Command line: `check` never touches the network, `publish` talks to Meta."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import yaml

from . import __version__
from .graph import DryRunTransport, GraphClient
from .ledger import Ledger
from .publisher import Outcome, Post, Status, local_violations, publish_batch, publish_post
from .report import to_junit, to_markdown, write
from .specs import ProfileError, get_profile, load_profiles


class ConfigError(RuntimeError):
    pass


def load_posts(path: Path, profiles: dict) -> tuple[str, list[Post]]:
    data = yaml.safe_load(path.read_text("utf-8")) or {}
    account = data.get("account") or {}
    label = str(account.get("label") or "default")
    base = path.parent

    posts: list[Post] = []
    for index, item in enumerate(data.get("posts") or [], start=1):
        platform = str(item["platform"])
        profile = get_profile(profiles, platform)
        media = item.get("media")
        posts.append(
            Post(
                id=str(item.get("id") or f"post-{index}"),
                platform=platform,
                account=label,
                account_id=_account_id(account, profile, platform),
                caption=str(item.get("caption") or ""),
                media=str(base / media) if media else None,
                media_url=item.get("media_url"),
                media_sha256=item.get("media_sha256"),
            )
        )
    if not posts:
        raise ConfigError(f"no posts in {path}")
    return label, posts


def _account_id(account: dict, profile: dict, platform: str) -> str:
    kind = profile["publish"]["type"]
    key = "instagram_id" if kind == "instagram" else "facebook_page_id"
    value = account.get(key)
    if not value:
        raise ConfigError(
            f"profile {platform!r} publishes to {kind}, but the posts file has no `{key}`"
        )
    return str(value)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="publish-gate",
        description="Check media against platform rules, then publish through the Graph API.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    for name, help_text in (
        ("check", "run every local rule, never touches the network"),
        ("publish", "check, then publish (dry-run unless --live)"),
    ):
        cmd = sub.add_parser(name, help=help_text)
        cmd.add_argument("posts", type=Path, help="posts YAML file")
        cmd.add_argument("--profiles", type=Path, help="override publish_gate/profiles.yaml")
        cmd.add_argument("--junit", type=Path, help="write a JUnit XML report")
        cmd.add_argument("--md", type=Path, help="write a Markdown report")
        cmd.add_argument("--json", type=Path, help="write raw outcomes as JSON")
        if name == "publish":
            cmd.add_argument(
                "--live",
                action="store_true",
                help="call graph.facebook.com; requires META_ACCESS_TOKEN",
            )
            cmd.add_argument("--ledger", type=Path, default=Path("ledger.jsonl"))
            cmd.add_argument("--max-retries", type=int, default=2)
            cmd.add_argument("--max-sleep", type=int, default=300)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        profiles = load_profiles(args.profiles)
        account, posts = load_posts(args.posts, profiles)
        if args.command == "check":
            outcomes = [_check(post, profiles) for post in posts]
        else:
            outcomes = _publish(args, posts, profiles)
    except (ProfileError, ConfigError, FileNotFoundError, KeyError, yaml.YAMLError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print(to_markdown(outcomes), end="")
    if args.junit:
        write(args.junit, to_junit(outcomes))
        print(f"\nJUnit report: {args.junit}")
    if args.md:
        write(args.md, to_markdown(outcomes))
    if args.json:
        write(args.json, json.dumps([o.__dict__ | {"status": o.status.value} for o in outcomes], indent=2, ensure_ascii=False))

    return 0 if all(o.ok for o in outcomes) else 1


def _check(post: Post, profiles: dict) -> Outcome:
    profile = get_profile(profiles, post.platform)
    violations = local_violations(post, profile, Ledger(os.devnull))
    if violations:
        return Outcome(
            post.id,
            post.platform,
            Status.REJECTED,
            [f"{v.code}: {v.message}" for v in violations],
        )
    return Outcome(post.id, post.platform, Status.READY, ["local rules pass, nothing sent"])


def _publish(args, posts: list[Post], profiles: dict) -> list[Outcome]:
    ledger = Ledger(args.ledger)
    if args.live:
        token = os.environ.get("META_ACCESS_TOKEN")
        if not token:
            raise ConfigError("--live needs META_ACCESS_TOKEN in the environment")
        client = GraphClient(token)
    else:
        client = GraphClient("dry-run", DryRunTransport())

    return publish_batch(
        posts,
        profiles,
        client,
        ledger,
        max_retries=args.max_retries,
        max_sleep=args.max_sleep,
    )


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
