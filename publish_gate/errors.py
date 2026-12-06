"""What a Meta error code means for the run.

The table exists so that a policy block is never retried. Code 368 means the
account is temporarily blocked: retrying is how a one-day block becomes a
permanent one. Rate limits are the opposite case, they are meant to be waited
out. Unknown codes stop the run and leave the decision to a human.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Decision(str, Enum):
    RETRY = "retry"
    STOP = "stop"
    REJECT = "reject"
    AUTH = "auth"


# Suffixes used in the reason strings, so a reader knows what to do next.
_RULES: dict[int, tuple[Decision, int, str]] = {
    4: (Decision.RETRY, 300, "app-level rate limit reached"),
    17: (Decision.RETRY, 300, "user-level rate limit reached"),
    32: (Decision.RETRY, 300, "page-level rate limit reached"),
    613: (Decision.RETRY, 900, "calls to this API exceed the rate limit"),
    80004: (Decision.RETRY, 900, "too many calls to this Instagram account"),
    368: (Decision.STOP, 0, "account temporarily blocked for a policy violation"),
    190: (Decision.AUTH, 0, "access token invalid or expired"),
    100: (Decision.REJECT, 0, "invalid parameter"),
    506: (Decision.REJECT, 0, "duplicate post"),
    9004: (Decision.RETRY, 60, "media processing failed, rebuild the container"),
    36001: (Decision.REJECT, 0, "image size not supported"),
    36003: (Decision.REJECT, 0, "aspect ratio not supported"),
    2207026: (Decision.REJECT, 0, "unsupported media type"),
}

_SPEC_CODES = {36001, 36003, 2207026}


@dataclass(frozen=True)
class MetaError:
    code: int
    message: str
    decision: Decision
    wait_seconds: int
    reason: str

    @property
    def means_bad_profile(self) -> bool:
        """True when the platform rejected media our local gate had accepted."""
        return self.code in _SPEC_CODES


class GraphError(RuntimeError):
    def __init__(self, code: int, message: str, http_status: int | None = None) -> None:
        super().__init__(f"Graph API error {code}: {message}")
        self.code = code
        self.message = message
        self.http_status = http_status
        self.info = classify(code, message)


def classify(code: int, message: str = "") -> MetaError:
    decision, wait, reason = _RULES.get(
        code, (Decision.STOP, 0, "unknown code, a human decides")
    )
    return MetaError(
        code=code,
        message=message,
        decision=decision,
        wait_seconds=wait,
        reason=reason,
    )
