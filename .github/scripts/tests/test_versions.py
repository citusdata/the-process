#!/usr/bin/env python3
"""Scenario tests for .github/scripts/versions.py."""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import versions  # noqa: E402

SAMPLE_SHA = "68a2654184b1eb8a8ebe4b4b231108676e31de42"


def master_manifest() -> dict:
    return {
        "line": "master",
        "postgres": {"17": "17.12", "18": "18.7", "19": "19.0"},
        "default_pg_major": "18",
        "upgrade_test_pg": ["17", "18"],
        "upgrade_from": {"17": ["v13.4.0"], "18": ["v14.2.0"]},
        "style_checker_tools_version": "0.8.33",
    }


def write_manifest(temp_dir: str, data: dict) -> Path:
    path = Path(temp_dir) / "versions.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


class VersionsScenarios(unittest.TestCase):
    def test_current_manifest_generates_expected_make_vars_and_tags(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = write_manifest(temp_dir, master_manifest())
            mk_file = Path(temp_dir) / ".versions.mk"
            code = versions.main(["make-vars", str(path), "--output", str(mk_file)])
            self.assertEqual(code, 0)
            rendered = mk_file.read_text(encoding="utf-8")

        self.assertEqual(
            rendered,
            "\n".join(
                [
                    "# Generated from versions.json by .github/scripts/versions.py.",
                    "PG_VERSIONS := 17.12 18.7 19.0",
                    "PG_APT_VERSIONS := 17.12 18.7 19.0",
                    "PG_UPGRADE_TESTER_VERSION := 17.12-18.7-19.0",
                    "STYLE_CHECKER_TOOLS_VERSION := 0.8.33",
                    "CITUS_UPGRADE_PG_VERSIONS := 17.12 18.7",
                    "PG_MAJOR_17.12 := 17",
                    "PG_APT_17.12 := 17.12",
                    "PG_MAJOR_18.7 := 18",
                    "PG_APT_18.7 := 18.7",
                    "PG_MAJOR_19.0 := 19",
                    "PG_APT_19.0 := 19.0",
                    "CITUS_UPGRADE_VERSIONS_17 := v13.4.0",
                    "CITUS_UPGRADE_VERSIONS_18 := v14.2.0",
                    "",
                ]
            ),
        )
        self.assertEqual(versions.tag_suffix(SAMPLE_SHA, release=True), "-v68a2654")
        self.assertEqual(versions.tag_suffix(SAMPLE_SHA, release=False), "-dev-68a2654")

    def test_prerelease_gets_tilde_only_for_apt(self) -> None:
        manifest = master_manifest()
        manifest["postgres"]["19"] = "19rc1"
        with tempfile.TemporaryDirectory() as temp_dir:
            path = write_manifest(temp_dir, manifest)
            mk_file = Path(temp_dir) / ".versions.mk"
            code = versions.main(["make-vars", str(path), "--output", str(mk_file)])
            self.assertEqual(code, 0)
            rendered = mk_file.read_text(encoding="utf-8")

        self.assertIn("PG_VERSIONS := 17.12 18.7 19rc1\n", rendered)
        self.assertIn("PG_APT_VERSIONS := 17.12 18.7 19~rc1\n", rendered)
        self.assertIn("PG_UPGRADE_TESTER_VERSION := 17.12-18.7-19rc1\n", rendered)
        self.assertIn("PG_MAJOR_19rc1 := 19\n", rendered)
        self.assertIn("PG_APT_19rc1 := 19~rc1\n", rendered)

    def test_github_output_marks_only_declared_line_as_release(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = write_manifest(temp_dir, master_manifest())
            out_file = Path(temp_dir) / "github_output.txt"

            with redirect_stdout(io.StringIO()):
                code = versions.main(
                    ["github-output", str(path), "--ref-name=master", "--output", str(out_file)]
                )
            self.assertEqual(code, 0)
            self.assertEqual(
                out_file.read_text(encoding="utf-8"),
                'pgversions=["17.12","18.7","19.0"]\nis_release_branch=true\n',
            )

            scratch_out = Path(temp_dir) / "scratch_output.txt"
            versions.main(
                [
                    "github-output",
                    str(path),
                    "--ref-name=release-13-image",
                    "--output",
                    str(scratch_out),
                ]
            )
            self.assertIn("is_release_branch=false", scratch_out.read_text(encoding="utf-8"))

    def test_default_major_missing_from_postgres_gives_clear_error(self) -> None:
        manifest = master_manifest()
        manifest["default_pg_major"] = "16"
        with tempfile.TemporaryDirectory() as temp_dir:
            path = write_manifest(temp_dir, manifest)
            mk_file = Path(temp_dir) / ".versions.mk"
            stderr = io.StringIO()
            with redirect_stderr(stderr):
                code = versions.main(["make-vars", str(path), "--output", str(mk_file)])
            self.assertEqual(code, 1)
            self.assertIn("default_pg_major '16'", stderr.getvalue())
            self.assertFalse(mk_file.exists())

    def test_mismatched_version_or_dangling_upgrade_major_gives_clear_error(self) -> None:
        wrong_major = master_manifest()
        wrong_major["postgres"]["17"] = "18.7"
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaisesRegex(ValueError, "does not match major key '17'"):
                versions.load_versions(write_manifest(temp_dir, wrong_major))

        dangling_upgrade = master_manifest()
        dangling_upgrade["upgrade_test_pg"] = ["16"]
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaisesRegex(ValueError, "upgrade_test_pg major '16'"):
                versions.load_versions(write_manifest(temp_dir, dangling_upgrade))

        string_upgrade_from = master_manifest()
        string_upgrade_from["upgrade_from"]["17"] = "v13.4.0"
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaisesRegex(ValueError, "must be a list of strings"):
                versions.load_versions(write_manifest(temp_dir, string_upgrade_from))

        missing_upgrade_tags = master_manifest()
        missing_upgrade_tags["upgrade_test_pg"] = ["17", "18", "19"]
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaisesRegex(ValueError, "has no entries in upgrade_from"):
                versions.load_versions(write_manifest(temp_dir, missing_upgrade_tags))


if __name__ == "__main__":
    unittest.main()
