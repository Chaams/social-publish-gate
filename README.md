# social-publish-gate

> Check a post against the platform's rules **before** sending it, publish it through the official Graph API, and stop cleanly when the platform says stop.

A publishing bot gets an account restricted for three reasons, in order: it posts through an unauthorised channel, it ignores a rate limit, or it keeps retrying after a policy block. This tool is built around those three, and around the fourth one people forget: publishing the same thing twice.

It does not hide from detection. It does not rotate proxies, warm up accounts, or drive personal accounts with a password. Those are the things that get a whole device banned, not one account.

## What it checks

| Layer | Rule | Example it catches |
| --- | --- | --- |
| Media | codec, ratio, width, duration, size | a PNG sent to an Instagram feed, which only accepts JPEG |
| Media | probed with `ffprobe`, never the file extension | a `.jpg` that is really a PNG |
| Caption | length, hashtags, mentions, links | 31 hashtags, two links in one post |
| Caption | normalised duplicate against the ledger | the same caption posted twice in a week |
| Caption | `U+FFFD` | text that lost a character on the way |
| Quota | published in the last 24 h, per account and platform | the 26th Instagram post of the day |
| Idempotency | SHA-256 of account + platform + caption + media | a retry loop publishing twice |

Nothing is sent to Meta that this machine already knows is wrong. In `check` mode, nothing is sent at all.

## Quick start

```bash
pip install -e .
publish-gate check examples/posts.yaml          # local rules only, no network
publish-gate publish examples/posts.yaml        # dry run: Graph API answers in process
```

```
| Post | Platform | Status | Why |
| --- | --- | --- | --- |
| `launch-card` | instagram_feed | published |  |
| `demo-reel` | instagram_reel | published |  |
| `page-post` | facebook_photo | published |  |
```

Run it a second time and every row becomes `skipped — already published: the content hash is in the ledger`. That is the ledger doing its job.

A real publish needs an account id, a token and a public media URL:

```bash
export META_ACCESS_TOKEN="..."
publish-gate publish posts.yaml --live --junit junit.xml --md report.md
```

The JUnit file is readable by [release-readiness-gate](https://github.com/Chaams/release-readiness-gate): a rejected post lowers the pass rate and can turn a release into a NO-GO.

## The profiles are data

`publish_gate/profiles.yaml` holds every number: ratios, durations, sizes, caption limits, the 24-hour quota. Each profile carries the documentation page it came from and a `verified_on` date.

```yaml
instagram_feed:
  verified_on: "2026-12-06"
  doc: https://developers.facebook.com/docs/instagram-platform/content-publishing
  media:
    image:
      formats: [jpeg]
      ratio_min: 0.8
      ratio_max: 1.91
```

Meta changes these limits and documents them in several places that do not always agree. When the API rejects a file this file accepted, the report says so and points back here, instead of pretending the post was fine.

## Error codes become decisions

| Code | Decision | Why |
| --- | --- | --- |
| `4`, `17`, `32`, `613`, `80004` | wait, then retry | rate limits exist to be waited out |
| `9004` | retry, rebuild the container | media processing failed |
| `368` | **stop the whole run** | policy block: retrying is what makes it permanent |
| `190` | stop, auth | token expired; nothing else will work |
| `100`, `506`, `36001`, `36003`, `2207026` | reject this post | the content or the profile is wrong |
| anything else | stop, a human decides | an unknown code is not a reason to guess |

A long wait is not slept through blindly: if the platform asks for 15 minutes, the run ends with `retry_later` and the delay, so a scheduler can pick it up.

## What this does not do

- No anti-detection, no proxy rotation, no account warm-up, no multi-account farming.
- No automation of personal accounts with a login and password.
- No engagement, no followers, no comments.
- No bypass of App Review: the token needs the permissions Meta grants for Pages and Instagram content publishing.

## Known limits

- **Instagram does not accept an upload here.** The Content Publishing API downloads the file from `image_url` / `video_url`, so the media must be publicly reachable. This tool validates a local file and passes its URL; hosting is out of scope.
- **The ledger has no cross-process lock.** One writer, one machine. Two processes appending at once can produce a line that cannot be trusted.
- **Facebook video is fire-and-forget.** The API returns an id before processing ends; this tool does not poll the video status.
- **The dry run proves the flow, not the account.** Permissions, App Review and the Page/Instagram link can only fail on a real call.
- **The numbers are a reading of the docs on `verified_on`, not a guarantee.** See above.
- **No resumable upload.** Very large videos must be served by a URL the platform can fetch.

## Tests

61 tests, no token and no network needed for all but three: the HTTP layer is tested against a real socket (`tests/fake_graph.py`), and the rest run on media built by ffmpeg.

```bash
pip install -e ".[dev]"
pytest
```

The media fixtures are generated in `tests/conftest.py`; `ffmpeg` and `ffprobe` must be on the PATH.

MIT.
