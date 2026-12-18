#!/usr/bin/env python3
"""Check that master's versions.py works with release-* branches."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

RELEASE_BRANCH_RE = re.compile(r"^release-[0-9]+(?:\.[0-9]+)?$")
DEFAULT_VERSIONS_SCRIPT = Path(__file__).resolve().with_name("versions.py")
SHARED_TARGETS = (
    "push-citusupgradetester-all",
    "push-pgupgradetester-all",
    "push-stylechecker-all",
)
REQUIRED_BUILD_ARGS = (
    "PG_VERSION",
    "PG_MAJOR",
    "PG_VERSIONS",
    "TOOLS_VERSION",
    "CITUS_VERSIONS",
)
EMPTY_BUILD_ARG_RE = re.compile(
    r"(?<=\s)--build-arg(?:=|\s+)("
    + "|".join(REQUIRED_BUILD_ARGS)
    + r")=(?:\"[^\S\n]*\"|'[^\S\n]*'|(?=\s|$))"
)
TAG_RE = re.compile(
    r"(?:(?<=\s)--tag=|(?<=\s)--tag\s+|(?<=\s)-t=|(?<=\s)-t\s+|^docker\s+push\s+)(\S+)"
)


def run_checked(
    cmd: list[str],
    label: str,
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> str:
    res = subprocess.run(cmd, cwd=cwd, env=env, text=True, capture_output=True)
    if res.returncode != 0:
        detail = res.stderr.strip() or res.stdout.strip()
        raise ValueError(f"{label} failed: {detail}")
    return res.stdout


def check_branch(branch: str, repo_dir: Path, versions_script: Path) -> str:
    versions_file = repo_dir / "versions.json"
    base_env = {k: v for k, v in os.environ.items() if k not in ("GITHUB_OUTPUT", "RELEASE")}

    run_checked(
        [sys.executable, str(versions_script), "validate", str(versions_file)],
        "versions.py validate",
        env=base_env,
    )
    gh_out = run_checked(
        [
            sys.executable,
            str(versions_script),
            "github-output",
            str(versions_file),
            f"--ref-name={branch}",
        ],
        "versions.py github-output",
        env=base_env,
    )
    outputs = dict(line.split("=", 1) for line in gh_out.splitlines() if "=" in line)
    if outputs.get("is_release_branch") != "true":
        raise ValueError(
            f"expected is_release_branch=true, got {outputs.get('is_release_branch')!r}"
        )

    pgversions = json.loads(outputs["pgversions"])
    data = json.loads(versions_file.read_text(encoding="utf-8"))
    expected_images = 3 * len(pgversions) + len(data["upgrade_test_pg"]) + 2
    targets = [
        f"push-{cmd}-{pgver}"
        for pgver in pgversions
        for cmd in ("extbuilder", "exttester", "failtester")
    ] + list(SHARED_TARGETS)

    short_sha = run_checked(["git", "rev-parse", "HEAD"], "git rev-parse", cwd=repo_dir).strip()[
        :7
    ].lower()
    images_dir = repo_dir / "circleci" / "images"
    if not (images_dir / "Makefile").is_file():
        raise ValueError("circleci/images/Makefile not found")

    for mode, is_release in (("release", True), ("dev", False)):
        make_env = {**base_env, "RELEASE": "1"} if is_release else base_env
        make_out = run_checked(
            ["make", "-n", f"VERSIONS_SCRIPT={versions_script}", *targets],
            f"{mode}: make -n",
            cwd=images_dir,
            env=make_env,
        )
        suffix = f"-v{short_sha}" if is_release else f"-dev-{short_sha}"
        tag_count = 0
        for raw_line in re.sub(r"\\\r?\n", " ", make_out).splitlines():
            line = raw_line.strip()
            if not line.startswith(("docker build ", "docker push ")):
                continue
            if match := EMPTY_BUILD_ARG_RE.search(line):
                raise ValueError(f"{mode}: empty required build arg {match.group(1)}")
            for ref in TAG_RE.findall(line):
                image, sep, tag = ref.strip("\"'").rpartition(":")
                if not image or not sep or not tag.endswith(suffix) or not tag[: -len(suffix)]:
                    raise ValueError(f"{mode}: bad or empty tag suffix in {ref!r}")
                tag_count += 1
        if tag_count != 2 * expected_images:
            raise ValueError(f"{mode}: expected {2 * expected_images} image tags, got {tag_count}")

    return f"ok: {branch} ({len(pgversions)} PG versions, {expected_images} images)"


def check_remote(remote: str, versions_script: Path) -> int:
    res = subprocess.run(["git", "remote", "get-url", remote], text=True, capture_output=True)
    remote_url = res.stdout.strip() if res.returncode == 0 else remote

    ls_out = run_checked(["git", "ls-remote", "--heads", "--", remote_url], "git ls-remote")
    branches = []
    for line in ls_out.splitlines():
        ref = line.partition("\t")[2]
        name = ref.removeprefix("refs/heads/")
        if ref.startswith("refs/heads/") and RELEASE_BRANCH_RE.match(name):
            branches.append(name)
    branches.sort()

    checked = 0
    failures: list[str] = []
    with tempfile.TemporaryDirectory(prefix="release-compat-") as tmp:
        repo_dir = Path(tmp)
        run_checked(["git", "init", "-q"], "git init", cwd=repo_dir)
        for branch in branches:
            try:
                fetch_cmd = [
                    "git", "fetch", "--no-tags", "--depth=1", "--",
                    remote_url, f"refs/heads/{branch}",
                ]
                run_checked(fetch_cmd, "git fetch", cwd=repo_dir)
                has_versions = subprocess.run(
                    ["git", "cat-file", "-e", "FETCH_HEAD:versions.json"],
                    cwd=repo_dir,
                    capture_output=True,
                )
                if has_versions.returncode != 0:
                    print(f"skip: {branch} (no versions.json)")
                    continue
                checked += 1
                run_checked(
                    ["git", "checkout", "-q", "--force", "--detach", "FETCH_HEAD"],
                    "git checkout",
                    cwd=repo_dir,
                )
                run_checked(["git", "clean", "-fdx", "-q"], "git clean", cwd=repo_dir)
                print(check_branch(branch, repo_dir, versions_script))
            except ValueError as exc:
                failures.append(f"{branch}: {exc}")

    if failures:
        for failure in failures:
            print(f"error: {failure}", file=sys.stderr)
        return 1
    if checked == 0:
        print("No release branches have versions.json yet; compatibility check passed.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--remote", default="origin")
    parser.add_argument("--versions-script", type=Path, default=DEFAULT_VERSIONS_SCRIPT)
    args = parser.parse_args(argv)
    try:
        return check_remote(args.remote, args.versions_script.resolve())
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
