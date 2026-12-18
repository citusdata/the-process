#!/usr/bin/env python3
"""Table-driven scenario test for .github/scripts/check_release_compat.py."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import check_release_compat  # noqa: E402

SAMPLE_MAKEFILE = """\
DOCKER_REPO = ghcr.io/citusdata
VERSIONS_SCRIPT := ../../.github/scripts/versions.py
TAG_SUFFIX := $(shell python3 $(VERSIONS_SCRIPT) tag-suffix $(if $(RELEASE),--release,))

.versions.mk: ../../versions.json $(VERSIONS_SCRIPT)
\tpython3 $(VERSIONS_SCRIPT) make-vars $< --output $@

include .versions.mk

define add-targets
$(eval $(call $(1),$(2)))
endef

define make-image-targets
push-extbuilder-$1:
\tdocker build extbuilder/ --build-arg=PG_VERSION=$${PG_APT_$1} \\
\t\t--build-arg=PG_MAJOR=$${PG_MAJOR_$1} --tag=$${DOCKER_REPO}/extbuilder:$1$${TAG_SUFFIX}
\tdocker push $${DOCKER_REPO}/extbuilder:$1$${TAG_SUFFIX}
push-exttester-$1:
\tdocker build exttester/ --build-arg=PG_VERSION=$${PG_APT_$1} \\
\t\t--build-arg=CITUS_VERSION="$$(lastword $${CITUS_UPGRADE_VERSIONS_$${PG_MAJOR_$1}})" \\
\t\t--tag=$${DOCKER_REPO}/exttester:$1$${TAG_SUFFIX}
\tdocker push $${DOCKER_REPO}/exttester:$1$${TAG_SUFFIX}
push-failtester-$1:
\tdocker build failtester/ --build-arg=PG_VERSION=$${PG_APT_$1} \\
\t\t--tag=$${DOCKER_REPO}/failtester:$1$${TAG_SUFFIX}
\tdocker push $${DOCKER_REPO}/failtester:$1$${TAG_SUFFIX}
endef
$(foreach ver,$(PG_VERSIONS),$(call add-targets,make-image-targets,$(ver)))

define make-citus-upgrade-targets
push-citusupgradetester-all::
\tdocker build citusupgradetester/ --build-arg=PG_VERSION=$${PG_APT_$1} \\
\t\t--build-arg=CITUS_VERSIONS="$${CITUS_UPGRADE_VERSIONS_$${PG_MAJOR_$1}}" \\
\t\t--tag=$${DOCKER_REPO}/citusupgradetester:$1$${TAG_SUFFIX}
\tdocker push $${DOCKER_REPO}/citusupgradetester:$1$${TAG_SUFFIX}
endef
push-citusupgradetester-all::
$(foreach ver,$(CITUS_UPGRADE_PG_VERSIONS),$(call add-targets,make-citus-upgrade-targets,$(ver)))

push-pgupgradetester-all:
\tdocker build pgupgradetester/ --build-arg=PG_VERSIONS="${PG_APT_VERSIONS}" \\
\t\t--tag=${DOCKER_REPO}/pgupgradetester:${PG_UPGRADE_TESTER_VERSION}${TAG_SUFFIX}
\tdocker push ${DOCKER_REPO}/pgupgradetester:${PG_UPGRADE_TESTER_VERSION}${TAG_SUFFIX}

push-stylechecker-all:
\tdocker build stylechecker/ --build-arg=TOOLS_VERSION=${STYLE_CHECKER_TOOLS_VERSION} \\
\t\t--tag=${DOCKER_REPO}/stylechecker:${STYLE_CHECKER_TOOLS_VERSION}${TAG_SUFFIX}
\tdocker push ${DOCKER_REPO}/stylechecker:${STYLE_CHECKER_TOOLS_VERSION}${TAG_SUFFIX}
"""


def branch_files(
    line: str,
    *,
    makefile: str = SAMPLE_MAKEFILE,
    extra_pg: bool = False,
    default_pg: str = "18",
) -> dict[str, str]:
    postgres = {"17": "17.12", "18": "18.7"}
    if extra_pg:
        postgres["19"] = "19rc1"
    return {
        "versions.json": json.dumps({
            "line": line,
            "postgres": postgres,
            "default_pg_major": default_pg,
            "upgrade_test_pg": ["17", "18"],
            "upgrade_from": {"17": ["v13.4.0"], "18": ["v14.2.0"]},
            "style_checker_tools_version": "0.8.33",
        }),
        "circleci/images/Makefile": makefile,
    }


def build_bare_remote(base: Path, branches: dict[str, dict[str, str]]) -> Path:
    bare = base / "remote.git"
    subprocess.run(["git", "init", "--bare", "-q", str(bare)], check=True)
    for branch, files in branches.items():
        work = base / f"work-{branch.replace('/', '_')}"
        work.mkdir()
        for cmd in (
            ["git", "init", "-q"],
            ["git", "config", "user.name", "Test"],
            ["git", "config", "user.email", "test@example.com"],
            ["git", "checkout", "-q", "-b", branch],
        ):
            subprocess.run(cmd, cwd=work, check=True)
        for rel_path, content in files.items():
            target = work / rel_path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        for cmd in (
            ["git", "add", "."],
            ["git", "-c", "commit.gpgsign=false", "commit", "-q", "-m", f"seed {branch}"],
            ["git", "push", "-q", str(bare), f"HEAD:refs/heads/{branch}"],
        ):
            subprocess.run(cmd, cwd=work, check=True)
    return bare


class ReleaseCompatScenarios(unittest.TestCase):
    def test_release_branch_compatibility_scenarios(self) -> None:
        missing_target = SAMPLE_MAKEFILE.split("push-stylechecker-all:")[0]
        empty_arg = SAMPLE_MAKEFILE.replace(
            'CITUS_VERSIONS="$${CITUS_UPGRADE_VERSIONS_$${PG_MAJOR_$1}}"',
            'CITUS_VERSIONS=""',
        )
        missing_suffix = SAMPLE_MAKEFILE.replace(
            "${STYLE_CHECKER_TOOLS_VERSION}${TAG_SUFFIX}",
            "${STYLE_CHECKER_TOOLS_VERSION}",
        )
        cases = [
            (
                "valid branch passes; unmigrated and non-release branches skipped",
                {
                    "release-14": branch_files("release-14", extra_pg=True),
                    "release-11": {"README.md": "legacy branch\n"},
                    "release-13-image": {"versions.json": "{not valid json"},
                },
                0,
                ("ok: release-14", "skip: release-11"),
                (),
            ),
            (
                "no branch with versions.json passes with a notice",
                {"release-12": {"README.md": "not migrated yet\n"}},
                0,
                ("No release branches have versions.json yet",),
                (),
            ),
            (
                "invalid versions.json fails",
                {"release-14": branch_files("release-14", default_pg="99")},
                1,
                (),
                ("release-14", "default_pg_major"),
            ),
            (
                "line mismatch fails is_release_branch check",
                {"release-14": branch_files("master")},
                1,
                (),
                ("release-14", "is_release_branch=true"),
            ),
            (
                "missing Makefile target fails",
                {"release-13": branch_files("release-13", makefile=missing_target)},
                1,
                (),
                ("release-13", "push-stylechecker-all"),
            ),
            (
                "empty required build arg fails",
                {"release-13": branch_files("release-13", makefile=empty_arg)},
                1,
                (),
                ("release-13", "CITUS_VERSIONS"),
            ),
            (
                "empty tag suffix fails",
                {"release-12": branch_files("release-12", makefile=missing_suffix)},
                1,
                (),
                ("release-12", "tag suffix"),
            ),
        ]

        for name, branches, expected_code, expected_out, expected_err in cases:
            with self.subTest(name=name):
                with tempfile.TemporaryDirectory() as tmp:
                    bare = build_bare_remote(Path(tmp), branches)
                    stdout, stderr = io.StringIO(), io.StringIO()
                    with redirect_stdout(stdout), redirect_stderr(stderr):
                        code = check_release_compat.main(["--remote", str(bare)])
                self.assertEqual(
                    code,
                    expected_code,
                    f"stdout={stdout.getvalue()!r} stderr={stderr.getvalue()!r}",
                )
                for fragment in expected_out:
                    self.assertIn(fragment, stdout.getvalue())
                for fragment in expected_err:
                    self.assertIn(fragment, stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
