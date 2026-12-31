#!/usr/bin/env python3
"""Smoke-test installing packages from the built APT and RPM repositories via Docker."""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import re
import shlex
import subprocess
import sys
import threading
from pathlib import Path


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


def rewrite_repo_url(content: str, base_url: str) -> str:
    content = re.sub(r"^baseurl=.*$", f"baseurl={base_url}/rpm", content, flags=re.MULTILINE)
    content = re.sub(r"^gpgkey=.*$", f"gpgkey={base_url}/gpg.key", content, flags=re.MULTILINE)
    return content


def rewrite_sources_url(content: str, base_url: str) -> str:
    return re.sub(r"^URIs:.*$", f"URIs: {base_url}/apt", content, flags=re.MULTILINE)


def collect_targets(
    manifest_path: Path | None,
    fallback_package: str,
) -> tuple[list[tuple[str, str | None]], list[tuple[str, str | None]]]:
    if manifest_path is None:
        default = [(fallback_package, f"{fallback_package} --version")]
        return default, default

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    deb_targets: list[tuple[str, str | None]] = []
    rpm_targets: list[tuple[str, str | None]] = []

    for proj in manifest.get("projects", []):
        if not isinstance(proj, dict):
            continue
        repo = str(proj.get("repo", ""))
        pkg = str(proj.get("package") or repo.split("/")[-1]).strip()
        if not pkg:
            continue
        raw_cmd = proj.get("smoke_command")
        smoke_cmd = str(raw_cmd).strip() if raw_cmd else None
        releases = proj.get("releases", [])
        if not isinstance(releases, list):
            continue
        has_deb = any(isinstance(rel, dict) and rel.get("debs") for rel in releases)
        has_rpm = any(isinstance(rel, dict) and rel.get("rpms") for rel in releases)
        if has_deb:
            deb_targets.append((pkg, smoke_cmd))
        if has_rpm:
            rpm_targets.append((pkg, smoke_cmd))

    return deb_targets, rpm_targets


def format_checks(targets: list[tuple[str, str | None]], query_prefix: str) -> str:
    lines: list[str] = []
    for pkg, smoke_cmd in targets:
        lines.append(f"{query_prefix} {shlex.quote(pkg)} >/dev/null")
        if smoke_cmd:
            lines.append(smoke_cmd)
    return "\n".join(lines)


def run_docker(image: str, script: str) -> None:
    print(f"==> Smoke testing {image}...", flush=True)
    proc = subprocess.run(
        ["docker", "run", "--rm", "--network", "host", image, "bash", "-c", script],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        print(f"FAILED: {image} (exit {proc.returncode})", file=sys.stderr)
        if proc.stdout:
            print("--- stdout ---\n" + proc.stdout, file=sys.stderr)
        if proc.stderr:
            print("--- stderr ---\n" + proc.stderr, file=sys.stderr)
        raise RuntimeError(f"Smoke test failed for {image}")
    print(f"PASSED: {image}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke-test APT and RPM repos in Docker.")
    parser.add_argument("--site-dir", required=True, type=Path, help="Built site directory")
    parser.add_argument("--manifest", default=None, type=Path, help="Optional manifest.json from fetch-packages.py")
    parser.add_argument("--package", default="tecloid", help="Fallback package name when --manifest is omitted")
    parser.add_argument("--port", default=0, type=int, help="Port to bind on 127.0.0.1 (0=ephemeral)")
    args = parser.parse_args()

    site_dir = args.site_dir.resolve()
    for required in ("gpg.key", "bozonx.sources", "bozonx.repo"):
        if not (site_dir / required).is_file():
            raise RuntimeError(f"Missing {site_dir / required}")

    deb_targets, rpm_targets = collect_targets(args.manifest, args.package)
    if not deb_targets and not rpm_targets:
        raise RuntimeError("No packages found to smoke-test.")

    handler = functools.partial(QuietHandler, directory=str(site_dir))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    port = server.server_address[1]
    base_url = f"http://127.0.0.1:{port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    print(f"Serving {site_dir} at {base_url}", flush=True)

    tests: list[tuple[str, str]] = []

    if deb_targets:
        local_sources = rewrite_sources_url(
            (site_dir / "bozonx.sources").read_text(encoding="utf-8"), base_url
        )
        deb_pkgs = " ".join(shlex.quote(pkg) for pkg, _ in deb_targets)
        deb_checks = format_checks(deb_targets, "dpkg -s")
        apt_script = f"""set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
cat <<'EOF' > /etc/apt/sources.list.d/bozonx.sources
{local_sources}EOF
apt-get update
apt-get install -y {deb_pkgs}
{deb_checks}
"""
        tests.extend(
            [
                ("debian:12", apt_script),
                ("ubuntu:24.04", apt_script),
            ]
        )

    if rpm_targets:
        local_repo = rewrite_repo_url(
            (site_dir / "bozonx.repo").read_text(encoding="utf-8"), base_url
        )
        rpm_pkgs = " ".join(shlex.quote(pkg) for pkg, _ in rpm_targets)
        rpm_checks = format_checks(rpm_targets, "rpm -q")
        fedora_script = f"""set -euo pipefail
cat <<'EOF' > /etc/yum.repos.d/bozonx.repo
{local_repo}EOF
dnf install -y {rpm_pkgs}
{rpm_checks}
"""
        suse_script = f"""set -euo pipefail
rpm --import {base_url}/gpg.key
zypper --non-interactive addrepo --refresh {base_url}/rpm bozonx
zypper --non-interactive refresh
zypper --non-interactive install {rpm_pkgs}
{rpm_checks}
"""
        tests.extend(
            [
                ("fedora:latest", fedora_script),
                ("opensuse/tumbleweed", suse_script),
            ]
        )

    failures: list[str] = []
    try:
        for image, script in tests:
            try:
                run_docker(image, script)
            except RuntimeError:
                failures.append(image)
    finally:
        server.shutdown()
        server.server_close()

    if failures:
        print(f"Smoke tests failed for: {', '.join(failures)}", file=sys.stderr)
        return 1
    print("All smoke tests passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
