"""A small Graph API client with two transports.

`HttpTransport` talks to graph.facebook.com. `DryRunTransport` answers the
same payloads in process, which is how the whole publish flow is tested
without a token, an account, or a network. Injected failures go through the
same error path as a real 368, so the polite behaviour is tested, not assumed.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Protocol

from .errors import GraphError


@dataclass
class Response:
    status: int
    json: dict
    headers: dict


class Transport(Protocol):
    def request(self, method: str, url: str, params: dict, headers: dict) -> Response: ...


class HttpTransport:
    def __init__(self, timeout: float = 30.0) -> None:
        self.timeout = timeout

    def request(self, method: str, url: str, params: dict, headers: dict) -> Response:
        data = None
        if method == "GET":
            if params:
                url = f"{url}?{urllib.parse.urlencode(params)}"
        else:
            data = urllib.parse.urlencode(params).encode("utf-8")

        request = urllib.request.Request(url, data=data, method=method)
        for key, value in headers.items():
            request.add_header(key, value)
        if data is not None:
            request.add_header("Content-Type", "application/x-www-form-urlencoded")

        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                return _response(resp.status, resp.read(), dict(resp.headers.items()))
        except urllib.error.HTTPError as exc:
            return _response(exc.code, exc.read(), dict(exc.headers.items()))


def _response(status: int, body: bytes, headers: dict) -> Response:
    text = body.decode("utf-8", "replace")
    try:
        payload = json.loads(text or "{}")
    except json.JSONDecodeError:
        payload = {"error": {"code": 0, "message": text[:300]}}
    return Response(status=status, json=payload, headers=headers)


class DryRunTransport:
    """Answers like the Graph API, in process, without a network.

    `fail_next` queues an error for the next call whose URL contains a
    fragment. `container_checks` decides how many status polls a container
    needs before it is FINISHED, so the polling path can be tested too.
    """

    def __init__(self, container_checks: int = 0, usage_percent: int = 0) -> None:
        self.calls: list[tuple[str, str, dict]] = []
        self.failures: list[tuple[str, int, int, str]] = []
        self.container_checks = max(0, container_checks)
        self.usage_percent = usage_percent
        self._containers = 0
        self._posts = 0
        self._polls: dict[str, int] = {}

    def fail_next(
        self, fragment: str, status: int = 400, code: int = 100, message: str = "injected"
    ) -> None:
        self.failures.append((fragment, status, code, message))

    def request(self, method: str, url: str, params: dict, headers: dict) -> Response:
        self.calls.append((method, url, dict(params)))

        for index, (fragment, status, code, message) in enumerate(self.failures):
            if fragment in url:
                self.failures.pop(index)
                return Response(status, {"error": {"code": code, "message": message}}, {})

        path = urllib.parse.urlparse(url).path
        usage_headers = {
            "x-business-use-case-usage": json.dumps(
                {
                    "act_dryrun": [
                        {
                            "type": "instagram" if "instagram" in path or "/media" in path else "pages",
                            "call_count": self.usage_percent,
                            "total_cputime": 1,
                            "total_time": 1,
                            "estimated_time_to_regain_access": 0,
                        }
                    ]
                }
            )
        }

        if method == "GET" and "/dryrun_container_" in path:
            container = path.rsplit("/", 1)[-1]
            self._polls[container] = self._polls.get(container, 0) + 1
            if self._polls[container] > self.container_checks:
                return Response(200, {"status_code": "FINISHED"}, usage_headers)
            return Response(200, {"status_code": "IN_PROGRESS"}, usage_headers)

        if method == "POST" and path.endswith("/media"):
            self._containers += 1
            return Response(200, {"id": f"dryrun_container_{self._containers}"}, usage_headers)

        if method == "POST" and path.endswith("/media_publish"):
            self._posts += 1
            return Response(200, {"id": f"dryrun_ig_post_{self._posts}"}, usage_headers)

        if method == "POST" and path.endswith("/photos"):
            self._posts += 1
            return (
                Response(
                    200,
                    {
                        "id": f"dryrun_photo_{self._posts}",
                        "post_id": f"dryrun_page_post_{self._posts}",
                    },
                    usage_headers,
                )
            )

        if method == "POST" and path.endswith("/videos"):
            self._posts += 1
            return Response(200, {"id": f"dryrun_video_{self._posts}"}, usage_headers)

        return (
            Response(
                404,
                {"error": {"code": 100, "message": f"dry-run has no endpoint for {path}"}},
                usage_headers,
            )
        )


class GraphClient:
    def __init__(
        self,
        token: str,
        transport: Transport | None = None,
        *,
        version: str = "v23.0",
        base: str = "https://graph.facebook.com",
        timeout: float = 30.0,
    ) -> None:
        self.token = token
        self.transport = transport if transport is not None else HttpTransport(timeout)
        self.version = version
        self.base = base.rstrip("/")
        self.last_headers: dict = {}

    def url(self, path: str) -> str:
        return f"{self.base}/{self.version}/{path.lstrip('/')}"

    def call(self, method: str, path: str, params: dict) -> dict:
        payload = dict(params)
        payload["access_token"] = self.token
        response = self.transport.request(method, self.url(path), payload, {})
        self.last_headers = response.headers
        if response.status >= 400 or "error" in response.json:
            error = response.json.get("error") or {}
            code = int(error.get("code") or response.status)
            raise GraphError(code, str(error.get("message") or ""), response.status)
        return response.json

    def create_instagram_container(
        self,
        ig_user_id: str,
        *,
        image_url: str | None = None,
        video_url: str | None = None,
        caption: str = "",
        media_type: str | None = None,
    ) -> str:
        if not (image_url or video_url):
            raise ValueError("a container needs image_url or video_url")
        params: dict = {"caption": caption}
        if image_url:
            params["image_url"] = image_url
        if video_url:
            params["video_url"] = video_url
        if media_type:
            params["media_type"] = media_type
        return str(self.call("POST", f"{ig_user_id}/media", params)["id"])

    def container_status(self, creation_id: str) -> str:
        payload = self.call("GET", creation_id, {"fields": "status_code,status"})
        return str(payload.get("status_code") or "UNKNOWN")

    def wait_for_container(
        self,
        creation_id: str,
        *,
        max_checks: int = 60,
        interval: float = 5.0,
        sleep=time.sleep,
    ) -> str:
        for check in range(1, max_checks + 1):
            status = self.container_status(creation_id)
            if status == "FINISHED":
                return status
            if status in {"ERROR", "EXPIRED"}:
                raise GraphError(9004, f"container {creation_id} ended as {status}")
            if check < max_checks:
                sleep(interval)
        raise GraphError(9004, f"container {creation_id} was not ready after {max_checks} checks")

    def publish_instagram(self, ig_user_id: str, creation_id: str) -> str:
        payload = self.call(
            "POST", f"{ig_user_id}/media_publish", {"creation_id": creation_id}
        )
        return str(payload["id"])

    def publish_facebook_photo(self, page_id: str, image_url: str, message: str) -> str:
        payload = self.call("POST", f"{page_id}/photos", {"url": image_url, "message": message})
        return str(payload.get("post_id") or payload["id"])

    def publish_facebook_video(self, page_id: str, video_url: str, description: str) -> str:
        payload = self.call(
            "POST", f"{page_id}/videos", {"file_url": video_url, "description": description}
        )
        return str(payload["id"])

    def usage(self) -> dict:
        return usage_from_headers(self.last_headers)


def usage_from_headers(headers: dict) -> dict:
    """Read `X-Business-Use-Case-Usage` into {type: percent, regain_seconds}.

    Meta sends the percentage of the allowance already used. At 100 the next
    call is refused, so the gate stops before sending it.
    """
    raw = None
    for key, value in headers.items():
        if key.lower() == "x-business-use-case-usage":
            raw = value
            break
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return {}
    out: dict = {}
    if not isinstance(data, dict):
        return out
    for entries in data.values():
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            kind = str(entry.get("type") or "unknown")
            percent = max(
                _int(entry.get("call_count")),
                _int(entry.get("total_cputime")),
                _int(entry.get("total_time")),
            )
            out[kind] = {
                "percent": percent,
                "regain_seconds": _int(entry.get("estimated_time_to_regain_access")),
            }
    return out


def _int(value: object) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0
