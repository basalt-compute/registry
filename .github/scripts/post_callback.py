#!/usr/bin/env python3
"""Signs CI verification results with HMAC-SHA256 and posts them back to Basalt."""

import argparse
import hashlib
import hmac
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


def _validate_callback_url(raw_url: str) -> str:
    parsed = urllib.parse.urlsplit(raw_url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "https":
        return raw_url
    if parsed.scheme == "http" and host in ("127.0.0.1", "localhost"):
        return raw_url
    raise ValueError(
        f"BASALT_CALLBACK_URL must use HTTPS (got scheme={parsed.scheme!r}, host={host!r})."
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--submission-id", required=True)
    parser.add_argument("--speculative-sha", required=True)
    parser.add_argument("--candidate-repo", required=True)
    parser.add_argument("--candidate-tag", required=True)
    parser.add_argument("--candidate-digest", default="")
    parser.add_argument("--passed", required=True)
    parser.add_argument("--failure-reason", default="")
    parser.add_argument("--results-dir", required=True, type=Path)
    args = parser.parse_args()

    callback_url = _validate_callback_url(os.environ["BASALT_CALLBACK_URL"].strip())
    secret = os.environ["BASALT_VERIFICATION_WEBHOOK_SECRET"]

    results: list[dict[str, Any]] = []
    if args.results_dir.is_dir():
        for path in sorted(args.results_dir.rglob("*.json")):
            results.append(json.loads(path.read_text(encoding="utf-8")))

    payload = {
        "submission_id": args.submission_id,
        "speculative_merge_sha": args.speculative_sha,
        "passed": args.passed.lower() == "true",
        "candidate_repository": args.candidate_repo,
        "candidate_tag": args.candidate_tag,
        "candidate_digest": args.candidate_digest,
        "results": results,
        "failure_reason": args.failure_reason,
    }
    body = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8")
    sig = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()

    req = urllib.request.Request(
        callback_url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Basalt-Signature-256": f"sha256={sig}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            if resp.status >= 400:
                print(f"Callback failed: HTTP {resp.status}", file=sys.stderr)
                sys.exit(1)
    except urllib.error.HTTPError as exc:
        detail = exc.read(512).decode("utf-8", errors="replace")
        print(f"Callback rejected: HTTP {exc.code} {detail}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
