#!/usr/bin/env bash
# Downloads TLAPS, the TLA+ proof system: the proof manager `tlapm` with the
# provers it uses (Zenon, Z3, Isabelle, LS4) and its standard library.
#
#   ./scripts/download_tlaps.sh          # Linux x86-64 build for the Docker image -> tools/tlapm/
#   ./scripts/download_tlaps.sh host     # build for this computer, for VERIFY_SANDBOX=none -> tools/tlapm-host/
#
# TLAPS publishes a "rolling" pre-release: the same version name (1.6.0-pre) is
# rebuilt from the newest code, so the download changes over time. The script
# prints the exact version and checksum and saves them in VERSION.txt, so a
# result can be traced back to the build that produced it. Set TLAPM_SHA256 to
# require one particular build.
#
# Builds exist only for Linux on x86-64 and macOS on Apple Silicon. On an Apple
# Silicon Mac, Docker runs the Linux x86-64 image through emulation (Rosetta).
set -euo pipefail
TLAPM_VERSION="${TLAPM_VERSION:-1.6.0-pre}"
TLAPM_SHA256="${TLAPM_SHA256:-}"
target="${1:-docker}"

cd "$(dirname "$0")/.."

case "$target" in
  docker)
    platform="x86_64-linux-gnu"
    dest="tools/tlapm"
    ;;
  host)
    case "$(uname -s)-$(uname -m)" in
      Linux-x86_64) platform="x86_64-linux-gnu" ;;
      Darwin-arm64) platform="arm64-darwin" ;;
      *) echo "No TLAPS build for $(uname -s) $(uname -m); use the Docker sandbox instead." >&2; exit 1 ;;
    esac
    dest="tools/tlapm-host"
    ;;
  *)
    echo "Usage: $0 [docker|host]" >&2
    exit 1
    ;;
esac

archive="$(mktemp)"
unpacked="$(mktemp -d)"
trap 'rm -rf "$archive" "$unpacked"' EXIT

curl -fL -o "$archive" \
  "https://github.com/tlaplus/tlapm/releases/download/${TLAPM_VERSION}/tlapm-${TLAPM_VERSION}-${platform}.tar.gz"

if command -v sha256sum >/dev/null; then
  checksum="$(sha256sum "$archive" | cut -d' ' -f1)"
else
  checksum="$(shasum -a 256 "$archive" | cut -d' ' -f1)"   # macOS
fi
if [ -n "$TLAPM_SHA256" ] && [ "$checksum" != "$TLAPM_SHA256" ]; then
  echo "Checksum mismatch: expected $TLAPM_SHA256, got $checksum" >&2
  exit 1
fi

tar -xzf "$archive" -C "$unpacked"
rm -rf "$dest"
mkdir -p tools
mv "$unpacked/tlapm" "$dest"

# tlapm finds the Community Modules (SequencesExt, Functions, ...) through a
# folder on its search path (-I), the way the tlaplus/Examples CI runs it.
mkdir -p "$dest/community"
unzip -q -o "$dest/lib/tlapm/stdlib/CommunityModules.jar" '*.tla' -d "$dest/community"

{
  echo "release: ${TLAPM_VERSION} (${platform})"
  echo "sha256: ${checksum}"
  echo "downloaded: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
} > "$dest/VERSION.txt"
echo "Saved TLAPS ${TLAPM_VERSION} (${platform}) in ${dest}/"
cat "$dest/VERSION.txt"
