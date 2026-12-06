"""JUnit and Markdown reports, so the gate plugs into the rest of the pipeline."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from .publisher import Outcome, Status

_FAILURES = {Status.REJECTED, Status.STOPPED, Status.AUTH}


def to_junit(outcomes: list[Outcome], suite: str = "social-publish-gate") -> str:
    root = ET.Element("testsuite")
    root.set("name", suite)
    root.set("tests", str(len(outcomes)))
    root.set("failures", str(sum(1 for o in outcomes if o.status in _FAILURES)))
    root.set("skipped", str(sum(1 for o in outcomes if o.status not in _FAILURES and o.status is not Status.PUBLISHED)))

    for outcome in outcomes:
        case = ET.SubElement(root, "testcase")
        case.set("classname", outcome.platform)
        case.set("name", outcome.id)

        if outcome.status in _FAILURES:
            failure = ET.SubElement(case, "failure")
            failure.set("message", outcome.reasons[0] if outcome.reasons else outcome.status.value)
            failure.text = "\n".join(outcome.reasons)
        elif outcome.status is not Status.PUBLISHED:
            skipped = ET.SubElement(case, "skipped")
            skipped.set("message", outcome.reasons[0] if outcome.reasons else outcome.status.value)

        if outcome.remote_id:
            ET.SubElement(case, "system-out").text = f"remote_id={outcome.remote_id}"

    ET.indent(root)
    return ET.tostring(root, encoding="unicode")


def to_markdown(outcomes: list[Outcome]) -> str:
    lines = [
        "| Post | Platform | Status | Why |",
        "| --- | --- | --- | --- |",
    ]
    for outcome in outcomes:
        why = " — ".join(outcome.reasons) if outcome.reasons else ""
        why = why.replace("|", "\\|")
        lines.append(f"| `{outcome.id}` | {outcome.platform} | {outcome.status.value} | {why} |")
    return "\n".join(lines) + "\n"


def write(path: str | Path, text: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
