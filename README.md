# Bozonx Packages

APT and RPM package repository for Bozonx projects, hosted on GitHub Pages at `https://bozonx.github.io/packages`.

Currently included:
- [`bozonx/tecloid`](https://github.com/bozonx/tecloid)

## Installation

### Debian / Ubuntu (APT)

```bash
curl -fsSL https://bozonx.github.io/packages/gpg.key | sudo gpg --dearmor -o /usr/share/keyrings/bozonx.gpg
cat <<EOF | sudo tee /etc/apt/sources.list.d/bozonx.sources
Types: deb
URIs: https://bozonx.github.io/packages/apt
Suites: stable
Components: main
Signed-By: /usr/share/keyrings/bozonx.gpg
EOF

sudo apt update && sudo apt install tecloid
```

### Fedora / RHEL (DNF)

```bash
sudo curl -fsSL https://bozonx.github.io/packages/bozonx.repo -o /etc/yum.repos.d/bozonx.repo
sudo dnf install tecloid
```

### openSUSE (Zypper)

```bash
sudo rpm --import https://bozonx.github.io/packages/gpg.key
sudo zypper addrepo --refresh https://bozonx.github.io/packages/rpm bozonx
sudo zypper refresh && sudo zypper install tecloid
```

### Upgrading

```bash
# Debian / Ubuntu
sudo apt update && sudo apt upgrade

# Fedora / RHEL
sudo dnf upgrade

# openSUSE
sudo zypper refresh && sudo zypper update
```

## Maintainer Setup

### 1. Generate a dedicated GPG signing key

Generate a key specifically for signing packages (no expiration or long expiration recommended):

```bash
gpg --batch --full-generate-key <<'EOF'
Key-Type: RSA
Key-Length: 4096
Name-Real: Bozonx Packages
Name-Email: bozonx@users.noreply.github.com
Expire-Date: 0
%no-protection
%commit
EOF
```

*(Or omit `%no-protection` and set a passphrase, then store it in `GPG_PASSPHRASE`.)*

Export the private key for GitHub Secrets:

```bash
gpg --armor --export-secret-keys bozonx@users.noreply.github.com
```

> **Back up the private key** in a password manager. If it is lost and replaced with a new key, existing users will need to re-import the public key.

### 2. Add GitHub Actions secrets

In this repository's **Settings → Secrets and variables → Actions**:
- `GPG_PRIVATE_KEY` — armored output from `gpg --armor --export-secret-keys ...`
- `GPG_PASSPHRASE` — optional passphrase if the key is protected

### 3. Enable GitHub Pages

In **Settings → Pages → Build and deployment**:
- Set **Source** to **GitHub Actions**.

### 4. Adding a new project

Add an entry to [`sources.json`](sources.json):

```json
{
  "repo": "bozonx/my-new-app",
  "keep_releases": 2,
  "checksum_asset": "SHA256SUMS",
  "deb_pattern": "*.deb",
  "rpm_pattern": "*.rpm"
}
```

### 5. Auto-trigger rebuilds on release (optional)

In each application repository (e.g. `bozonx/tecloid`), you can add a workflow that dispatches `release-published` to `bozonx/packages` whenever a release is published:

```yaml
name: Notify packages repo

on:
  release:
    types: [published]

jobs:
  dispatch:
    runs-on: ubuntu-latest
    steps:
      - name: Trigger bozonx/packages rebuild
        env:
          GH_TOKEN: ${{ secrets.PACKAGES_DISPATCH_TOKEN }}
        run: |
          gh api repos/bozonx/packages/dispatches \
            -f event_type=release-published \
            -f "client_payload[repo]=${{ github.repository }}" \
            -f "client_payload[tag]=${{ github.event.release.tag_name }}"
```

`PACKAGES_DISPATCH_TOKEN` needs a fine-grained PAT with **Contents: Read and write** permission on `bozonx/packages` (or use `workflow_dispatch` / the weekly Monday schedule in `.github/workflows/publish.yml`).
