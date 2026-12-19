#!/usr/bin/env python3
"""Trigger and monitor the weekly LeetCode contest plagiarism scan via the backend API."""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime
from zoneinfo import ZoneInfo

BASE_DATE = date(2026, 12, 20)
BASE_CONTEST = 532
IST = ZoneInfo("Asia/Kolkata")
DEFAULT_BASE_URL = "http://130.210.41.114"


def calculate_contest_slug(target_date: date | None = None) -> str:
    """Compute the weekly contest slug for the given IST date (defaults to today in IST)."""
    current_ist = target_date or datetime.now(IST).date()
    weeks_elapsed = (current_ist - BASE_DATE).days // 7
    return f"weekly-contest-{BASE_CONTEST + weeks_elapsed}"


def api_request(base_url: str, path: str, method: str = "GET", payload=None, timeout: int = 15):
    """Send an HTTP JSON request and return (status_code, parsed_json)."""
    url = f"{base_url.rstrip('/')}{path}"
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def ensure_contest_registered(base_url: str, slug: str) -> None:
    """Add the contest to /api/contests if it is not already present."""
    _, contests = api_request(base_url, "/api/contests")
    if any(c.get("slug") == slug for c in contests):
        print(f"Contest '{slug}' is already registered.")
        return

    name = " ".join(word.capitalize() for word in slug.split("-"))
    contests.append({"name": name, "slug": slug})
    api_request(base_url, "/api/contests", method="POST", payload=contests)
    print(f"Registered contest '{slug}' ({name}).")


def trigger_scan(base_url: str, slug: str, limit: int, start_rank: int, questions: list[str]) -> None:
    """Start the AI plagiarism scan via /api/top500_scan."""
    payload = {
        "contest_slug": slug,
        "limit": limit,
        "start_rank": start_rank,
        "questions": questions,
    }
    try:
        status, body = api_request(base_url, "/api/top500_scan", method="POST", payload=payload)
        print(f"Scan triggered ({status}): {body.get('message', body)}")
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", errors="replace")
        if err.code == 409:
            print(f"Scan already in progress for '{slug}': {detail}")
            return
        raise RuntimeError(f"Failed to start scan (HTTP {err.code}): {detail}") from err


def wait_for_completion(base_url: str, slug: str, poll_interval: int) -> int:
    """Poll /api/status until top500_scan finishes or errors. Returns process exit code."""
    last_state = None
    while True:
        _, status_data = api_request(base_url, f"/api/status?contest_slug={slug}")
        scan = status_data.get("top500_scan", {})
        state = scan.get("status", "unknown")
        progress = scan.get("progress", 0)
        message = scan.get("message", "")

        snapshot = (state, progress, message)
        if snapshot != last_state:
            print(f"[{state}] {progress}% - {message}")
            last_state = snapshot

        if state == "success":
            return 0
        if state == "error":
            return 1

        time.sleep(poll_interval)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run weekly LeetCode contest plagiarism scan via API.")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help=f"Backend base URL (default: {DEFAULT_BASE_URL})")
    parser.add_argument("--slug", default=None, help="Override contest slug (default: auto-calculated from IST date)")
    parser.add_argument("--limit", type=int, default=10000, help="End rank / user count (default: 10000)")
    parser.add_argument("--start-rank", type=int, default=1, help="Start rank (default: 1)")
    parser.add_argument("--questions", nargs="+", default=["Q2", "Q3", "Q4"], help="Questions to scan (default: Q2 Q3 Q4)")
    parser.add_argument("--poll-interval", type=int, default=5, help="Status poll interval in seconds (default: 5)")
    parser.add_argument("--no-wait", action="store_true", help="Exit immediately after triggering the scan")
    parser.add_argument("--dry-run", action="store_true", help="Print calculated parameters without calling the API")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    slug = args.slug or calculate_contest_slug()

    print(f"Contest slug : {slug}")
    print(f"Base URL     : {args.base_url}")
    print(f"Rank range   : {args.start_rank} to {args.limit}")
    print(f"Questions    : {', '.join(args.questions)}")

    if args.dry_run:
        print("Dry run enabled; no API requests sent.")
        return 0

    ensure_contest_registered(args.base_url, slug)
    trigger_scan(args.base_url, slug, args.limit, args.start_rank, args.questions)

    if args.no_wait:
        return 0

    return wait_for_completion(args.base_url, slug, args.poll_interval)


if __name__ == "__main__":
    sys.exit(main())
