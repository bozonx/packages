#!/usr/bin/env python3
"""Fetch .deb and .rpm release assets from GitHub Releases and verify checksums."""

from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path


USER_AGENT = "bozonx-packages-builder"


def github_headers(accept: str = "application/vnd.github+json") -> dict[str, str]:
    headers = {
        "Accept": accept,
        "User-Agent": USER_AGENT,
    }
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def fetch_json(url: str) -> object:
    req = urllib.request.Request(url, headers=github_headers())
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"GET {url} failed with HTTP {exc.code}: {body}") from exc


def download_file(url: str, dest: Path) -> int:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(
        url,
        headers=github_headers(accept="application/octet-stream"),
    )
    total = 0
    try:
        with urllib.request.urlopen(req, timeout=300) as resp, dest.open("wb") as fh:
            while True:
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                fh.write(chunk)
                total += len(chunk)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"Download {url} failed with HTTP {exc.code}: {body}") from exc
    return total


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def parse_sha256sums(text: str) -> dict[str, str]:
    sums: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if " *" in line:
            digest, filename = line.split(" *", 1)
        elif "  " in line:
            digest, filename = line.split("  ", 1)
        else:
            parts = line.split(None, 1)
            if len(parts) != 2:
                continue
            digest, filename = parts
        name = Path(filename.strip()).name
        sums[name] = digest.strip().lower()
    return sums


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Fetch .deb and .rpm assets from GitHub Releases."
    )
    parser.add_argument("--config", required=True, type=Path, help="Path to sources.json")
    parser.add_argument("--out-dir", required=True, type=Path, help="Output directory")
    args = parser.parse_args()

    config = json.loads(args.config.read_text(encoding="utf-8"))
    projects_cfg = config.get("projects", [])
    if not projects_cfg:
        raise RuntimeError("No projects defined in config.")

    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    debs_root = out_dir / "debs"
    rpms_root = out_dir / "rpms"
    debs_root.mkdir(parents=True, exist_ok=True)
    rpms_root.mkdir(parents=True, exist_ok=True)

    manifest_projects: list[dict[str, object]] = []

    for proj in projects_cfg:
        repo = proj["repo"]
        keep_releases = int(proj.get("keep_releases", 2))
        checksum_asset = proj.get("checksum_asset")
        deb_pattern = proj.get("deb_pattern", "*.deb")
        rpm_pattern = proj.get("rpm_pattern", "*.rpm")
        slug = repo.replace("/", "__")

        api_url = f"https://api.github.com/repos/{repo}/releases?per_page=30"
        print(f"Fetching releases for {repo}...", file=sys.stderr)
        releases_raw = fetch_json(api_url)
        if not isinstance(releases_raw, list):
            raise RuntimeError(f"Unexpected response for {repo} releases.")

        qualifying = [
            rel
            for rel in releases_raw
            if not rel.get("draft", False) and not rel.get("prerelease", False)
        ][:keep_releases]

        if not qualifying:
            raise RuntimeError(f"No published non-prerelease releases found for {repo}.")

        proj_releases: list[dict[str, object]] = []

        for rel in qualifying:
            tag = rel["tag_name"]
            assets = rel.get("assets", [])
            assets_by_name = {a["name"]: a for a in assets}

            deb_assets = [
                a for a in assets if fnmatch.fnmatch(a["name"], deb_pattern)
            ]
            rpm_assets = [
                a for a in assets if fnmatch.fnmatch(a["name"], rpm_pattern)
            ]

            checksums: dict[str, str] | None = None
            if checksum_asset:
                if checksum_asset not in assets_by_name:
                    raise RuntimeError(
                        f"Configured checksum asset {checksum_asset!r} missing from {repo} {tag}."
                    )
                cs_path = out_dir / "checksums" / slug / f"{tag}-{checksum_asset}"
                download_file(assets_by_name[checksum_asset]["browser_download_url"], cs_path)
                checksums = parse_sha256sums(cs_path.read_text(encoding="utf-8"))
                print(
                    f"  [{repo} {tag}] Loaded {len(checksums)} entries from {checksum_asset}",
                    file=sys.stderr,
                )

            deb_records: list[dict[str, object]] = []
            for asset in deb_assets:
                name = asset["name"]
                dest = debs_root / slug / name
                size = download_file(asset["browser_download_url"], dest)
                actual = sha256_file(dest)
                if checksums is not None:
                    expected = checksums.get(name)
                    if not expected:
                        raise RuntimeError(
                            f"Asset {name} ({repo} {tag}) missing from {checksum_asset}."
                        )
                    if actual != expected:
                        raise RuntimeError(
                            f"SHA-256 mismatch for {name} ({repo} {tag}): "
                            f"expected {expected}, got {actual}."
                        )
                deb_records.append({"name": name, "size": size, "sha256": actual})
                print(f"  [{repo} {tag}] deb: {name} ({size} bytes) OK", file=sys.stderr)

            rpm_records: list[dict[str, object]] = []
            for asset in rpm_assets:
                name = asset["name"]
                dest = rpms_root / slug / name
                size = download_file(asset["browser_download_url"], dest)
                actual = sha256_file(dest)
                if checksums is not None:
                    expected = checksums.get(name)
                    if not expected:
                        raise RuntimeError(
                            f"Asset {name} ({repo} {tag}) missing from {checksum_asset}."
                        )
                    if actual != expected:
                        raise RuntimeError(
                            f"SHA-256 mismatch for {name} ({repo} {tag}): "
                            f"expected {expected}, got {actual}."
                        )
                rpm_records.append({"name": name, "size": size, "sha256": actual})
                print(f"  [{repo} {tag}] rpm: {name} ({size} bytes) OK", file=sys.stderr)

            proj_releases.append(
                {
                    "tag_name": tag,
                    "published_at": rel.get("published_at", ""),
                    "html_url": rel.get("html_url", ""),
                    "debs": deb_records,
                    "rpms": rpm_records,
                }
            )

        manifest_projects.append(
            {
                "repo": repo,
                "package": proj.get("package") or repo.split("/")[-1],
                "smoke_command": proj.get("smoke_command"),
                "releases": proj_releases,
            }
        )

    manifest = {
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "projects": manifest_projects,
    }
    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote manifest to {manifest_path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
