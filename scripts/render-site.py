#!/usr/bin/env python3
"""Render GitHub Pages static site (.nojekyll, bozonx.repo, index.html)."""

from __future__ import annotations

import argparse
import html
import json
import subprocess
from pathlib import Path


def extract_fingerprint(gpg_key: Path) -> str:
    proc = subprocess.run(
        ["gpg", "--show-keys", "--with-colons", str(gpg_key)],
        check=True,
        capture_output=True,
        text=True,
    )
    for line in proc.stdout.splitlines():
        if line.startswith("fpr:"):
            parts = line.split(":")
            if len(parts) >= 10 and parts[9]:
                fpr = parts[9]
                return " ".join(fpr[i : i + 4] for i in range(0, len(fpr), 4))
    raise RuntimeError(f"Could not extract GPG fingerprint from {gpg_key}")


def format_size(size_bytes: int) -> str:
    if size_bytes >= 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MiB"
    if size_bytes >= 1024:
        return f"{size_bytes / 1024:.1f} KiB"
    return f"{size_bytes} B"


def build_package_rows(manifest: dict[str, object]) -> str:
    rows: list[str] = []
    projects = manifest.get("projects", [])
    for proj in projects:
        if not isinstance(proj, dict):
            continue
        repo = str(proj.get("repo", ""))
        releases = proj.get("releases", [])
        for rel in releases:
            if not isinstance(rel, dict):
                continue
            tag = str(rel.get("tag_name", ""))
            url = str(rel.get("html_url", f"https://github.com/{repo}/releases"))
            debs = rel.get("debs", [])
            rpms = rel.get("rpms", [])
            deb_str = ", ".join(
                f"<code>{html.escape(d['name'])}</code> ({format_size(int(d['size']))})"
                for d in debs
                if isinstance(d, dict)
            ) or "—"
            rpm_str = ", ".join(
                f"<code>{html.escape(r['name'])}</code> ({format_size(int(r['size']))})"
                for r in rpms
                if isinstance(r, dict)
            ) or "—"
            rows.append(
                f"""<tr>
          <td><a href="https://github.com/{html.escape(repo)}">{html.escape(repo)}</a></td>
          <td><a href="{html.escape(url)}">{html.escape(tag)}</a></td>
          <td>{deb_str}</td>
          <td>{rpm_str}</td>
        </tr>"""
            )
    return "\n        ".join(rows) if rows else '<tr><td colspan="4">No packages published yet.</td></tr>'


def extract_apt_architectures(out_dir: Path, suite: str) -> str:
    release_file = out_dir / "apt" / "dists" / suite / "Release"
    if release_file.is_file():
        for line in release_file.read_text(encoding="utf-8").splitlines():
            if line.startswith("Architectures:"):
                arches = line.split(":", 1)[1].strip()
                if arches:
                    return arches
    return "amd64"


def format_deb822_inline_key(gpg_key: Path) -> str:
    lines = gpg_key.read_text(encoding="utf-8").strip().splitlines()
    formatted: list[str] = []
    for line in lines:
        stripped = line.rstrip()
        if stripped:
            formatted.append(f" {stripped}")
        else:
            formatted.append(" .")
    return "\n".join(formatted)


def pick_example_package(config: dict[str, object], manifest: dict[str, object]) -> str:
    for source in (manifest.get("projects"), config.get("projects")):
        if isinstance(source, list) and source:
            first = source[0]
            if isinstance(first, dict):
                pkg = first.get("package")
                if isinstance(pkg, str) and pkg.strip():
                    return pkg.strip()
                repo = first.get("repo")
                if isinstance(repo, str) and repo.strip():
                    return repo.strip().split("/")[-1]
    return "tecloid"


def render_html(
    *,
    label: str,
    description: str,
    site_url: str,
    fingerprint: str,
    generated_at: str,
    example_pkg: str,
    package_rows: str,
) -> str:
    e_label = html.escape(label)
    e_desc = html.escape(description)
    e_url = html.escape(site_url.rstrip("/"))
    e_fpr = html.escape(fingerprint)
    e_gen = html.escape(generated_at)
    e_example_pkg = html.escape(example_pkg)

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{e_label}</title>
  <style>
    :root {{
      color-scheme: light dark;
      --bg: #ffffff;
      --fg: #1f2328;
      --muted: #59636e;
      --card: #f6f8fa;
      --border: #d0d7de;
      --accent: #0969da;
    }}
    @media (prefers-color-scheme: dark) {{
      :root {{
        --bg: #0d1117;
        --fg: #e6edf3;
        --muted: #8b949e;
        --card: #161b22;
        --border: #30363d;
        --accent: #58a6ff;
      }}
    }}
    body {{
      font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background: var(--bg);
      color: var(--fg);
      max-width: 920px;
      margin: 0 auto;
      padding: 2rem 1.25rem 3rem;
      line-height: 1.55;
    }}
    h1 {{ margin: 0 0 0.35rem; font-size: 1.9rem; }}
    h2 {{ margin-top: 2rem; font-size: 1.25rem; border-bottom: 1px solid var(--border); padding-bottom: 0.3rem; }}
    h3 {{ margin-top: 1.25rem; font-size: 1rem; }}
    p.lead {{ color: var(--muted); margin-top: 0; }}
    a {{ color: var(--accent); text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}
    pre {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 0.85rem 1rem;
      overflow-x: auto;
      font-size: 0.88rem;
    }}
    code {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      font-size: 0.9em;
    }}
    .meta {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 0.75rem 1rem;
      margin: 1.25rem 0;
      font-size: 0.9rem;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      margin-top: 0.75rem;
      font-size: 0.9rem;
    }}
    th, td {{
      text-align: left;
      border-bottom: 1px solid var(--border);
      padding: 0.55rem 0.65rem;
      vertical-align: top;
    }}
    th {{ background: var(--card); font-weight: 600; }}
    footer {{
      margin-top: 2.5rem;
      color: var(--muted);
      font-size: 0.82rem;
    }}
  </style>
</head>
<body>
  <h1>{e_label}</h1>
  <p class="lead">{e_desc}</p>

  <div class="meta">
    <strong>GPG Key:</strong> <a href="gpg.key">{e_url}/gpg.key</a><br>
    <strong>Fingerprint:</strong> <code>{e_fpr}</code><br>
    <strong>APT Sources File:</strong> <a href="bozonx.sources">{e_url}/bozonx.sources</a><br>
    <strong>RPM Repo File:</strong> <a href="bozonx.repo">{e_url}/bozonx.repo</a>
  </div>

  <h2>Debian / Ubuntu (APT)</h2>
  <pre><code>sudo curl -fsSL {e_url}/bozonx.sources -o /etc/apt/sources.list.d/bozonx.sources
sudo apt update &amp;&amp; sudo apt install {e_example_pkg}</code></pre>

  <h2>Fedora / RHEL (DNF)</h2>
  <pre><code>sudo curl -fsSL {e_url}/bozonx.repo -o /etc/yum.repos.d/bozonx.repo
sudo dnf install {e_example_pkg}</code></pre>

  <h2>openSUSE (Zypper)</h2>
  <pre><code>sudo rpm --import {e_url}/gpg.key
sudo zypper addrepo --refresh {e_url}/rpm bozonx
sudo zypper refresh &amp;&amp; sudo zypper install {e_example_pkg}</code></pre>

  <h2>Upgrading</h2>
  <p>Standard system upgrades pick up new releases automatically:</p>
  <pre><code># Debian / Ubuntu
sudo apt update &amp;&amp; sudo apt upgrade

# Fedora / RHEL
sudo dnf upgrade

# openSUSE
sudo zypper refresh &amp;&amp; sudo zypper update</code></pre>

  <h2>Published Packages</h2>
  <table>
    <thead>
      <tr>
        <th>Project</th>
        <th>Release</th>
        <th>APT (.deb)</th>
        <th>RPM (.rpm)</th>
      </tr>
    </thead>
    <tbody>
        {package_rows}
    </tbody>
  </table>

  <footer>
    Last generated: {e_gen}
  </footer>
</body>
</html>
"""


def main() -> int:
    parser = argparse.ArgumentParser(description="Render static GitHub Pages site.")
    parser.add_argument("--config", required=True, type=Path, help="Path to sources.json")
    parser.add_argument("--manifest", required=True, type=Path, help="Path to manifest.json")
    parser.add_argument("--out-dir", required=True, type=Path, help="Output site directory")
    parser.add_argument("--gpg-key", required=True, type=Path, help="Path to exported public GPG key")
    parser.add_argument("--site-url", default="", help="Optional override for site_url")
    args = parser.parse_args()

    config = json.loads(args.config.read_text(encoding="utf-8"))
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))

    site_url = (args.site_url or config["site_url"]).rstrip("/")
    label = str(config.get("label", "Bozonx Packages"))
    suite = str(config.get("suite", "stable"))
    component = str(config.get("component", "main"))
    description = str(config.get("description", "APT and RPM package repository"))
    generated_at = str(manifest.get("generated_at", ""))

    fingerprint = extract_fingerprint(args.gpg_key)

    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    (out_dir / ".nojekyll").write_text("", encoding="utf-8")

    inline_key = format_deb822_inline_key(args.gpg_key)
    apt_arches = extract_apt_architectures(out_dir, suite)
    sources_file = (
        "Types: deb\n"
        f"URIs: {site_url}/apt\n"
        f"Suites: {suite}\n"
        f"Components: {component}\n"
        f"Architectures: {apt_arches}\n"
        "Signed-By:\n"
        f"{inline_key}\n"
    )
    (out_dir / "bozonx.sources").write_text(sources_file, encoding="utf-8")

    repo_file = (
        "[bozonx]\n"
        f"name={label}\n"
        f"baseurl={site_url}/rpm\n"
        "enabled=1\n"
        "gpgcheck=1\n"
        "repo_gpgcheck=1\n"
        f"gpgkey={site_url}/gpg.key\n"
    )
    (out_dir / "bozonx.repo").write_text(repo_file, encoding="utf-8")

    example_pkg = pick_example_package(config, manifest)
    package_rows = build_package_rows(manifest)
    html_text = render_html(
        label=label,
        description=description,
        site_url=site_url,
        fingerprint=fingerprint,
        generated_at=generated_at,
        example_pkg=example_pkg,
        package_rows=package_rows,
    )
    (out_dir / "index.html").write_text(html_text, encoding="utf-8")
    print(f"Rendered site in {out_dir} for {site_url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
