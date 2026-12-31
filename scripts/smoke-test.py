#!/usr/bin/env python3
"""Smoke-test installing a package from the built APT and RPM repositories via Docker."""

from __future__ import annotations

import argparse
import functools
import http.server
import re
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
    parser.add_argument("--package", default="tecloid", help="Package name to install")
    parser.add_argument("--port", default=0, type=int, help="Port to bind on 127.0.0.1 (0=ephemeral)")
    args = parser.parse_args()

    site_dir = args.site_dir.resolve()
    if not (site_dir / "gpg.key").is_file():
        raise RuntimeError(f"Missing {site_dir / 'gpg.key'}")
    if not (site_dir / "bozonx.repo").is_file():
        raise RuntimeError(f"Missing {site_dir / 'bozonx.repo'}")

    handler = functools.partial(QuietHandler, directory=str(site_dir))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    port = server.server_address[1]
    base_url = f"http://127.0.0.1:{port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    print(f"Serving {site_dir} at {base_url}", flush=True)

    pkg = args.package
    apt_script = f"""set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends curl ca-certificates gnupg
curl -fsSL {base_url}/gpg.key | gpg --dearmor -o /usr/share/keyrings/bozonx.gpg
cat <<'EOF' > /etc/apt/sources.list.d/bozonx.sources
Types: deb
URIs: {base_url}/apt
Suites: stable
Components: main
Signed-By: /usr/share/keyrings/bozonx.gpg
EOF
apt-get update
apt-get install -y {pkg}
{pkg} --version
"""

    local_repo = rewrite_repo_url((site_dir / "bozonx.repo").read_text(encoding="utf-8"), base_url)
    fedora_script = f"""set -euo pipefail
cat <<'EOF' > /etc/yum.repos.d/bozonx.repo
{local_repo}EOF
dnf install -y {pkg}
{pkg} --version
"""

    suse_script = f"""set -euo pipefail
rpm --import {base_url}/gpg.key
zypper --non-interactive addrepo --refresh {base_url}/rpm bozonx
zypper --non-interactive refresh
zypper --non-interactive install {pkg}
{pkg} --version
"""

    tests = [
        ("debian:12", apt_script),
        ("ubuntu:24.04", apt_script),
        ("fedora:latest", fedora_script),
        ("opensuse/tumbleweed", suse_script),
    ]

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
