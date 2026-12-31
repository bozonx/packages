#!/usr/bin/env bash
set -euo pipefail

RPMS_DIR=""
OUT_DIR=""
GPG_KEY_ID=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --rpms-dir) RPMS_DIR="$2"; shift 2 ;;
    --out-dir) OUT_DIR="$2"; shift 2 ;;
    --gpg-key-id) GPG_KEY_ID="$2"; shift 2 ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done

for var in RPMS_DIR OUT_DIR GPG_KEY_ID; do
  if [[ -z "${!var}" ]]; then
    echo "Missing required argument for $var" >&2
    exit 2
  fi
done

RPMS_DIR="$(realpath "$RPMS_DIR")"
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
  GPG_SIGN_PASS_FLAG="--passphrase-file $PASS_FILE"
else
  GPG_AUTH_ARGS+=(--passphrase "")
  GPG_SIGN_PASS_FLAG="--passphrase ''"
fi

rm -rf "$OUT_DIR/packages" "$OUT_DIR/repodata"
mkdir -p "$OUT_DIR/packages"

mapfile -t RPM_FILES < <(find "$RPMS_DIR" -type f -name '*.rpm' | sort)
if [[ ${#RPM_FILES[@]} -eq 0 ]]; then
  echo "No .rpm files found in $RPMS_DIR" >&2
  exit 1
fi

for rpm_file in "${RPM_FILES[@]}"; do
  cp -f "$rpm_file" "$OUT_DIR/packages/$(basename "$rpm_file")"
done

GPG_SIGN_CMD="%{__gpg} --batch --yes --no-tty --no-armor --no-secmem-warning --pinentry-mode loopback --digest-algo sha256 ${GPG_SIGN_PASS_FLAG} -u \"%{_gpg_name}\" -sbo %{__signature_filename} %{__plaintext_filename}"

rpmsign \
  --define "_signature gpg" \
  --define "_gpg_name $GPG_KEY_ID" \
  --define "__gpg /usr/bin/gpg" \
  --define "__gpg_sign_cmd $GPG_SIGN_CMD" \
  --addsign "$OUT_DIR"/packages/*.rpm

TMP_PUBKEY="$TMP_DIR/pubkey.asc"
TMP_RPMDB="$TMP_DIR/rpmdb"
mkdir -p "$TMP_RPMDB"
gpg --batch --yes --armor --export "$GPG_KEY_ID" > "$TMP_PUBKEY"
rpm --dbpath "$TMP_RPMDB" --import "$TMP_PUBKEY"
rpm --dbpath "$TMP_RPMDB" --checksig "$OUT_DIR"/packages/*.rpm

createrepo_c --checksum sha256 "$OUT_DIR"

gpg "${GPG_AUTH_ARGS[@]}" --local-user "$GPG_KEY_ID" \
  --armor --detach-sign -o "$OUT_DIR/repodata/repomd.xml.asc" \
  "$OUT_DIR/repodata/repomd.xml"

echo "Built RPM repository at $OUT_DIR (${#RPM_FILES[@]} packages)"
