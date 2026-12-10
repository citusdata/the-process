#!/usr/bin/env python3
"""Read and validate release metadata from versions.json."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

REQUIRED_KEYS = (
    "line",
    "postgres",
    "default_pg_major",
    "upgrade_test_pg",
    "upgrade_from",
    "style_checker_tools_version",
)
PG_VERSION_RE = re.compile(r"^(\d+)(?:\.\d+|((?:alpha|beta|rc)\d+))\Z")


def _parse_pg_version(version: str) -> re.Match[str]:
    if not isinstance(version, str):
        raise ValueError(f"PostgreSQL version must be a string, got {version!r}")
    match = PG_VERSION_RE.match(version)
    if not match:
        raise ValueError(
            f"Invalid PostgreSQL version '{version}' (store prereleases like '19rc1')"
        )
    return match


def pg_major(version: str) -> str:
    return _parse_pg_version(version).group(1)


def apt_version(version: str) -> str:
    match = _parse_pg_version(version)
    prerelease = match.group(2)
    return f"{match.group(1)}~{prerelease}" if prerelease else version


def load_versions(path: Path) -> dict:
    with path.open(encoding="utf-8") as handle:
        data = json.load(handle)

    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")

    missing = [key for key in REQUIRED_KEYS if key not in data]
    if missing:
        raise ValueError(f"Missing keys in {path}: {', '.join(missing)}")

    for key in ("line", "style_checker_tools_version"):
        if not isinstance(data[key], str) or not data[key].strip():
            raise ValueError(f"{key} must be a non-empty string")

    postgres = data["postgres"]
    if not isinstance(postgres, dict):
        raise ValueError("postgres must be a JSON object")
    for major, version in postgres.items():
        if pg_major(version) != major:
            raise ValueError(
                f"PostgreSQL version '{version}' does not match major key '{major}'"
            )

    default_major = data["default_pg_major"]
    if not isinstance(default_major, str) or default_major not in postgres:
        raise ValueError(f"default_pg_major '{default_major}' is not in postgres")

    upgrade_from = data["upgrade_from"]
    if not isinstance(upgrade_from, dict):
        raise ValueError("upgrade_from must be a JSON object")
    for major, tags in upgrade_from.items():
        if major not in postgres:
            raise ValueError(f"upgrade_from major '{major}' is not in postgres")
        if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
            raise ValueError(f"upgrade_from['{major}'] must be a list of strings")

    upgrade_test_pg = data["upgrade_test_pg"]
    if not isinstance(upgrade_test_pg, list):
        raise ValueError("upgrade_test_pg must be a list")
    seen_upgrade: set[str] = set()
    for major in upgrade_test_pg:
        if not isinstance(major, str) or major not in postgres:
            raise ValueError(f"upgrade_test_pg major '{major}' is not in postgres")
        if major in seen_upgrade:
            raise ValueError(f"upgrade_test_pg lists major '{major}' more than once")
        seen_upgrade.add(major)
        if not upgrade_from.get(major):
            raise ValueError(
                f"upgrade_test_pg major '{major}' has no entries in upgrade_from"
            )

    return data


def pg_versions(data: dict) -> list[str]:
    return [data["postgres"][major] for major in sorted(data["postgres"], key=int)]


def pg_apt_versions(data: dict) -> list[str]:
    return [apt_version(version) for version in pg_versions(data)]


def pg_upgrade_tag(data: dict) -> str:
    return "-".join(pg_versions(data))


def upgrade_pg_versions(data: dict) -> list[str]:
    return [data["postgres"][major] for major in sorted(data["upgrade_test_pg"], key=int)]


def tag_suffix(sha: str, release: bool = False) -> str:
    short_sha = sha[:7].lower()
    return f"-v{short_sha}" if release else f"-dev-{short_sha}"


def git_head_sha() -> str:
    return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()


def _make_var(name: str, value: str) -> str:
    return f"{name} := {value}" if value else f"{name} :="


def render_make_vars(data: dict) -> str:
    lines = [
        "# Generated from versions.json by .github/scripts/versions.py.",
        _make_var("PG_VERSIONS", " ".join(pg_versions(data))),
        _make_var("PG_APT_VERSIONS", " ".join(pg_apt_versions(data))),
        _make_var("PG_UPGRADE_TESTER_VERSION", pg_upgrade_tag(data)),
        _make_var("STYLE_CHECKER_TOOLS_VERSION", data["style_checker_tools_version"]),
        _make_var("CITUS_UPGRADE_PG_VERSIONS", " ".join(upgrade_pg_versions(data))),
    ]
    for major in sorted(data["postgres"], key=int):
        version = data["postgres"][major]
        lines.append(_make_var(f"PG_MAJOR_{version}", major))
        lines.append(_make_var(f"PG_APT_{version}", apt_version(version)))
    for major in sorted(data["upgrade_from"], key=int):
        tags = " ".join(data["upgrade_from"][major])
        lines.append(_make_var(f"CITUS_UPGRADE_VERSIONS_{major}", tags))
    return "\n".join(lines) + "\n"


def write_make_vars(data: dict, output_path: Path | None) -> None:
    content = render_make_vars(data)
    if output_path is None:
        sys.stdout.write(content)
        return
    tmp_path = output_path.with_name(f".{output_path.name}.tmp.{os.getpid()}")
    try:
        tmp_path.write_text(content, encoding="utf-8")
        tmp_path.replace(output_path)
    except OSError:
        tmp_path.unlink(missing_ok=True)
        raise


def write_github_output(data: dict, ref_name: str, output_path: Path | None) -> None:
    pg_json = json.dumps(pg_versions(data), separators=(",", ":"))
    is_release = "true" if data["line"] == ref_name else "false"
    content = f"pgversions={pg_json}\nis_release_branch={is_release}\n"
    if output_path is None:
        sys.stdout.write(content)
        return
    with output_path.open("a", encoding="utf-8") as handle:
        handle.write(content)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate_cmd = subparsers.add_parser("validate")
    validate_cmd.add_argument("versions_file", type=Path)

    make_cmd = subparsers.add_parser("make-vars")
    make_cmd.add_argument("versions_file", type=Path)
    make_cmd.add_argument("--output", type=Path)

    suffix_cmd = subparsers.add_parser("tag-suffix")
    suffix_cmd.add_argument("--release", action="store_true")
    suffix_cmd.add_argument("--sha")

    gh_cmd = subparsers.add_parser("github-output")
    gh_cmd.add_argument("versions_file", type=Path)
    gh_cmd.add_argument("--ref-name", required=True)
    gh_cmd.add_argument("--output", type=Path)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "tag-suffix":
            sha = args.sha if args.sha is not None else git_head_sha()
            print(tag_suffix(sha, release=args.release))
            return 0

        data = load_versions(args.versions_file)
        if args.command == "validate":
            print("ok")
        elif args.command == "make-vars":
            write_make_vars(data, args.output)
        elif args.command == "github-output":
            env_output = os.environ.get("GITHUB_OUTPUT")
            output_path = args.output or (Path(env_output) if env_output else None)
            write_github_output(data, args.ref_name, output_path)
        return 0
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
