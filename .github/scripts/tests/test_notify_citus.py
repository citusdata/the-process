#!/usr/bin/env python3
"""Scenario tests for .github/scripts/notify_citus.py."""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import notify_citus  # noqa: E402

SAMPLE_SHA = "68a2654184b1eb8a8ebe4b4b231108676e31de42"


def write_manifest(temp_dir: str, line: str = "master") -> Path:
    manifest = {
        "line": line,
        "postgres": {"17": "17.12", "18": "18.7", "19": "19.0"},
        "default_pg_major": "18",
        "upgrade_test_pg": ["17", "18"],
        "upgrade_from": {"17": ["v13.4.0"], "18": ["v14.2.0"]},
        "style_checker_tools_version": "0.8.33",
    }
    path = Path(temp_dir) / "versions.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


class NotifyCitusScenarios(unittest.TestCase):
    def _run_notify(self, manifest_path: Path, ref_name: str) -> tuple[int, list[tuple]]:
        calls: list[tuple] = []

        def fake_runner(cmd, **kwargs):
            calls.append((cmd, kwargs))

        with redirect_stdout(io.StringIO()):
            code = notify_citus.main(
                [str(manifest_path), f"--ref-name={ref_name}", f"--sha={SAMPLE_SHA}"],
                runner=fake_runner,
            )
        return code, calls

    def test_release_line_sends_images_ready_event(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            code, calls = self._run_notify(write_manifest(temp_dir, "master"), "master")

        self.assertEqual(code, 0)
        self.assertEqual(len(calls), 1)
        cmd, kwargs = calls[0]
        self.assertEqual(cmd, ["gh", "api", "repos/citusdata/citus/dispatches", "--input", "-"])
        self.assertEqual(
            json.loads(kwargs["input"]),
            {
                "event_type": "citus-ci-images-ready",
                "client_payload": {
                    "line": "master",
                    "sha": SAMPLE_SHA,
                    "tag_suffix": "-v68a2654",
                },
            },
        )

    def test_security_sync_branch_sends_branch_sync_event(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            code, calls = self._run_notify(
                write_manifest(temp_dir, "master"),
                "automation/dependency-security-sync",
            )

        self.assertEqual(code, 0)
        self.assertEqual(len(calls), 1)
        self.assertEqual(
            json.loads(calls[0][1]["input"]),
            {
                "event_type": "citus-ci-branch-sync",
                "client_payload": {
                    "line": "master",
                    "sha": SAMPLE_SHA,
                    "tag_suffix": "-dev-68a2654",
                    "target_branch": "automation/dependency-security-sync",
                },
            },
        )

    def test_scratch_and_newly_cut_release_branches_send_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = write_manifest(temp_dir, "master")
            for branch in ("release-13-image", "release-15", "dev/my-change"):
                code, calls = self._run_notify(path, branch)
                self.assertEqual(code, 0)
                self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
