#!/usr/bin/env bash
set -euo pipefail

DEBS_DIR=""
OUT_DIR=""
GPG_KEY_ID=""
ORIGIN=""
LABEL=""
SUITE="stable"
COMPONENT="main"
DESCRIPTION="APT package repository"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --debs-dir) DEBS_DIR="$2"; shift 2 ;;
    --out-dir) OUT_DIR="$2"; shift 2 ;;
    --gpg-key-id) GPG_KEY_ID="$2"; shift 2 ;;
    --origin) ORIGIN="$2"; shift 2 ;;
    --label) LABEL="$2"; shift 2 ;;
    --suite) SUITE="$2"; shift 2 ;;
    --component) COMPONENT="$2"; shift 2 ;;
    --description) DESCRIPTION="$2"; shift 2 ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done

for var in DEBS_DIR OUT_DIR GPG_KEY_ID ORIGIN LABEL SUITE COMPONENT DESCRIPTION; do
  if [[ -z "${!var}" ]]; then
    echo "Missing required argument for $var" >&2
    exit 2
  fi
done

DEBS_DIR="$(realpath "$DEBS_DIR")"
mkdir -p "$OUT_DIR"
OUT_DIR="$(realpath "$OUT_DIR")"

TMP_DIR="$(mktemp -d)"
cleanup() {
  rm -rf "$TMP_DIR"
}
trap cleanup EXIT

GPG_AUTH_ARGS=(
  --batch
  --yes
  --no-tty
  --pinentry-mode loopback
  --digest-algo SHA256
)

if [[ -n "${GPG_PASSPHRASE:-}" ]]; then
  PASS_FILE="$TMP_DIR/gpg-pass"
  (umask 077 && printf '%s' "$GPG_PASSPHRASE" > "$PASS_FILE")
  GPG_AUTH_ARGS+=(--passphrase-file "$PASS_FILE")
else
  GPG_AUTH_ARGS+=(--passphrase "")
fi

rm -rf "$OUT_DIR/pool" "$OUT_DIR/dists"
mkdir -p "$OUT_DIR/pool/$COMPONENT"

mapfile -t DEB_FILES < <(find "$DEBS_DIR" -type f -name '*.deb' | sort)
if [[ ${#DEB_FILES[@]} -eq 0 ]]; then
  echo "No .deb files found in $DEBS_DIR" >&2
  exit 1
fi

declare -A ARCH_SET=()
for deb in "${DEB_FILES[@]}"; do
  pkg_name="$(dpkg-deb -f "$deb" Package)"
  arch="$(dpkg-deb -f "$deb" Architecture)"
  first_char="${pkg_name:0:1}"
  dest_dir="$OUT_DIR/pool/$COMPONENT/$first_char/$pkg_name"
  mkdir -p "$dest_dir"
  cp -f "$deb" "$dest_dir/$(basename "$deb")"
  if [[ "$arch" != "all" ]]; then
    ARCH_SET["$arch"]=1
  fi
done

if [[ ${#ARCH_SET[@]} -eq 0 ]]; then
  ARCH_SET["amd64"]=1
fi

mapfile -t ARCHES < <(printf '%s\n' "${!ARCH_SET[@]}" | sort)
ARCH_LIST="${ARCHES[*]}"

for arch in "${ARCHES[@]}"; do
  bin_dir="$OUT_DIR/dists/$SUITE/$COMPONENT/binary-$arch"
  mkdir -p "$bin_dir"
  (
    cd "$OUT_DIR"
    dpkg-scanpackages --multiversion --arch "$arch" "pool/$COMPONENT"
  ) > "$bin_dir/Packages"
  gzip -9c "$bin_dir/Packages" > "$bin_dir/Packages.gz"
  xz -9c "$bin_dir/Packages" > "$bin_dir/Packages.xz"
done

TMP_RELEASE="$TMP_DIR/Release"
(
  cd "$OUT_DIR/dists/$SUITE"
  apt-ftparchive \
    -o "APT::FTPArchive::Release::Origin=$ORIGIN" \
    -o "APT::FTPArchive::Release::Label=$LABEL" \
    -o "APT::FTPArchive::Release::Suite=$SUITE" \
    -o "APT::FTPArchive::Release::Codename=$SUITE" \
    -o "APT::FTPArchive::Release::Architectures=$ARCH_LIST" \
    -o "APT::FTPArchive::Release::Components=$COMPONENT" \
    -o "APT::FTPArchive::Release::Description=$DESCRIPTION" \
    release .
) > "$TMP_RELEASE"

mv "$TMP_RELEASE" "$OUT_DIR/dists/$SUITE/Release"

gpg "${GPG_AUTH_ARGS[@]}" --local-user "$GPG_KEY_ID" \
  --clearsign -o "$OUT_DIR/dists/$SUITE/InRelease" \
  "$OUT_DIR/dists/$SUITE/Release"

gpg "${GPG_AUTH_ARGS[@]}" --local-user "$GPG_KEY_ID" \
  --armor --detach-sign -o "$OUT_DIR/dists/$SUITE/Release.gpg" \
  "$OUT_DIR/dists/$SUITE/Release"

echo "Built APT repository at $OUT_DIR (suite=$SUITE, component=$COMPONENT, arches=$ARCH_LIST)"
