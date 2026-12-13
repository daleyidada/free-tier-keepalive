#!/usr/bin/env python3
"""free-tier-keepalive: health checks for free-tier services.

Free hosting plans, free cloud machines, and similar services often
reclaim accounts that look inactive, or suspend sites that stop
responding. This tool reads a small JSON config listing the URLs you
care about, checks each one (reachability, expected HTTP status, and
optionally a keyword in the response body), and prints a clear report.

It uses only the Python standard library, so there is nothing to
install. Run it from cron or any scheduler; the exit code is 0 when
every target passes and 1 when at least one target fails, which makes
it easy to wire into alerting.

Usage:
    python3 keepalive.py --config config.json
    python3 keepalive.py --config config.json --timeout 15 --quiet
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_TIMEOUT = 10.0
DEFAULT_EXPECT_STATUS = 200
USER_AGENT = "free-tier-keepalive/1.0 (+https://github.com/daleyidada/free-tier-keepalive)"
# Only read this much of the body; enough for keyword checks and keeps
# memory bounded if a target serves a huge page.
MAX_BODY_BYTES = 256 * 1024


@dataclass
class Target:
    """One URL to check, as described in the config file."""

    name: str
    url: str
    expect_status: int = DEFAULT_EXPECT_STATUS
    keyword: str | None = None
    timeout: float | None = None


@dataclass
class CheckResult:
    """Outcome of checking a single target."""

    target: Target
    ok: bool
    status: int | None = None
    elapsed_seconds: float = 0.0
    detail: str = ""
    problems: list[str] = field(default_factory=list)


class ConfigError(ValueError):
    """Raised when the config file is missing or malformed."""


def parse_target(raw: Any, index: int) -> Target:
    """Validate one raw config entry and turn it into a Target."""
    where = f"targets[{index}]"
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: expected an object, got {type(raw).__name__}")

    url = raw.get("url")
    if not isinstance(url, str) or not url:
        raise ConfigError(f"{where}: 'url' is required and must be a non-empty string")
    if not url.startswith(("http://", "https://")):
        raise ConfigError(f"{where}: 'url' must start with http:// or https://")

    name = raw.get("name", url)
    if not isinstance(name, str) or not name:
        raise ConfigError(f"{where}: 'name' must be a non-empty string")

    expect_status = raw.get("expect_status", DEFAULT_EXPECT_STATUS)
    if not isinstance(expect_status, int) or not 100 <= expect_status <= 599:
        raise ConfigError(f"{where}: 'expect_status' must be an HTTP status code")

    keyword = raw.get("keyword")
    if keyword is not None and not isinstance(keyword, str):
        raise ConfigError(f"{where}: 'keyword' must be a string")

    timeout = raw.get("timeout")
    if timeout is not None and (not isinstance(timeout, (int, float)) or timeout <= 0):
        raise ConfigError(f"{where}: 'timeout' must be a positive number of seconds")

    return Target(
        name=name,
        url=url,
        expect_status=expect_status,
        keyword=keyword,
        timeout=float(timeout) if timeout is not None else None,
    )


def load_config(path: str | Path) -> list[Target]:
    """Load and validate the JSON config file, returning its targets."""
    config_path = Path(path)
    try:
        text = config_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"cannot read config file {config_path}: {exc}") from exc

    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"config file {config_path} is not valid JSON: {exc}") from exc

    if isinstance(data, dict):
        raw_targets = data.get("targets")
    else:
        raw_targets = None
    if not isinstance(raw_targets, list) or not raw_targets:
        raise ConfigError(
            "config must be a JSON object with a non-empty 'targets' list"
        )

    return [parse_target(raw, i) for i, raw in enumerate(raw_targets)]


def evaluate_response(
    target: Target, status: int | None, body_text: str
) -> list[str]:
    """Return the list of problems with a response (empty means healthy).

    Kept separate from the network code so the judgement logic can be
    unit-tested without making real requests.
    """
    problems: list[str] = []
    if status is None:
        problems.append("no response")
        return problems
    if status != target.expect_status:
        problems.append(f"expected HTTP {target.expect_status}, got {status}")
    if target.keyword is not None and target.keyword not in body_text:
        problems.append(f"keyword {target.keyword!r} not found in response body")
    return problems


def check_target(target: Target, default_timeout: float) -> CheckResult:
    """Perform one HTTP check and return its result."""
    timeout = target.timeout if target.timeout is not None else default_timeout
    request = urllib.request.Request(
        target.url,
        headers={"User-Agent": USER_AGENT},
        method="GET",
    )
    started = time.monotonic()
    status: int | None = None
    body_text = ""
    detail = ""
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = response.status
            body_text = response.read(MAX_BODY_BYTES).decode(
                "utf-8", errors="replace"
            )
    except urllib.error.HTTPError as exc:
        # An HTTP error status is still a response; judge it by the
        # expected-status rule instead of treating it as unreachable.
        status = exc.code
        try:
            body_text = exc.read(MAX_BODY_BYTES).decode("utf-8", errors="replace")
        except Exception:
            body_text = ""
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        detail = f"request failed: {exc}"
    elapsed = time.monotonic() - started

    problems = evaluate_response(target, status, body_text)
    if detail:
        problems = [detail] + [p for p in problems if p != "no response"]
    return CheckResult(
        target=target,
        ok=not problems,
        status=status,
        elapsed_seconds=elapsed,
        detail=detail,
        problems=problems,
    )


def format_result(result: CheckResult) -> str:
    """Format one result as a single report line."""
    mark = "OK  " if result.ok else "FAIL"
    status = str(result.status) if result.status is not None else "---"
    line = (
        f"[{mark}] {result.target.name} "
        f"({result.target.url}) status={status} "
        f"time={result.elapsed_seconds:.2f}s"
    )
    if result.problems:
        line += " -- " + "; ".join(result.problems)
    return line


def run_checks(
    targets: list[Target], default_timeout: float, quiet: bool = False
) -> int:
    """Check every target, print the report, return the exit code."""
    now = datetime.now(timezone.utc).astimezone()
    if not quiet:
        print(f"free-tier-keepalive check at {now.isoformat(timespec='seconds')}")
        print(f"checking {len(targets)} target(s)")

    results = [check_target(target, default_timeout) for target in targets]
    for result in results:
        if quiet and result.ok:
            continue
        print(format_result(result))

    failed = [r for r in results if not r.ok]
    if not quiet or failed:
        print(f"summary: {len(results) - len(failed)}/{len(results)} OK")
    return 1 if failed else 0


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        prog="keepalive.py",
        description=(
            "Check that free-tier services are still alive: reachability, "
            "expected HTTP status, and optional keyword match."
        ),
    )
    parser.add_argument(
        "--config",
        default="config.json",
        help="path to the JSON config file (default: config.json)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help=(
            "default per-request timeout in seconds; a target's own "
            f"'timeout' overrides it (default: {DEFAULT_TIMEOUT:g})"
        ),
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="only print failures and the summary (handy for cron mail)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point. Returns 0 if all targets pass, 1 on any failure,
    2 on a config or usage error."""
    args = build_parser().parse_args(argv)
    if args.timeout <= 0:
        print("error: --timeout must be a positive number", file=sys.stderr)
        return 2
    try:
        targets = load_config(args.config)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return run_checks(targets, args.timeout, quiet=args.quiet)


if __name__ == "__main__":
    sys.exit(main())
