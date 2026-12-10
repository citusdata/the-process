#!/usr/bin/env python3
"""Notify citusdata/citus after all test images for a run are pushed."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import versions  # noqa: E402

SECURITY_SYNC_BRANCH = "automation/dependency-security-sync"
DISPATCH_ENDPOINT = "repos/citusdata/citus/dispatches"


def build_event(versions_data: dict, ref_name: str, sha: str) -> dict | None:
    """Return the repository_dispatch body for this run, or None to skip."""
    full_sha = sha.lower()
    if versions_data["line"] == ref_name:
        return {
            "event_type": "citus-ci-images-ready",
            "client_payload": {
                "line": versions_data["line"],
                "sha": full_sha,
                "tag_suffix": versions.tag_suffix(full_sha, release=True),
            },
        }

    if ref_name == SECURITY_SYNC_BRANCH:
        return {
            "event_type": "citus-ci-branch-sync",
            "client_payload": {
                "line": versions_data["line"],
                "sha": full_sha,
                "tag_suffix": versions.tag_suffix(full_sha, release=False),
                "target_branch": SECURITY_SYNC_BRANCH,
            },
        }

    return None


def send_event(event: dict, runner=subprocess.run) -> None:
    runner(
        ["gh", "api", DISPATCH_ENDPOINT, "--input", "-"],
        input=json.dumps(event),
        text=True,
        check=True,
    )


def main(argv: list[str] | None = None, runner=subprocess.run) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("versions_file", type=Path)
    parser.add_argument("--ref-name", required=True)
    parser.add_argument("--sha", required=True)
    args = parser.parse_args(argv)

    versions_data = versions.load_versions(args.versions_file)
    event = build_event(versions_data, args.ref_name, args.sha)
    if event is None:
        print(f"Skipping citus dispatch for branch '{args.ref_name}'.")
        return 0

    send_event(event, runner=runner)
    payload = event["client_payload"]
    print(f"Dispatched {event['event_type']} ({payload['line']}, {payload['tag_suffix']}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
