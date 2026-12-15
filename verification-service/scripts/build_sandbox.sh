#!/usr/bin/env bash
# Builds the Docker images that jobs run in, downloading the tools if needed.
#
#   ./scripts/build_sandbox.sh             # all images
#   ./scripts/build_sandbox.sh tlc         # only TLC
#   ./scripts/build_sandbox.sh apalache    # only Apalache
#   ./scripts/build_sandbox.sh tlaps       # only TLAPS
set -euo pipefail
cd "$(dirname "$0")/.."

build_tlc() {
  if [ ! -f tools/tla2tools.jar ] || [ ! -f tools/CommunityModules-deps.jar ] || [ ! -f tools/tlaps/TLAPS.tla ]; then
    ./scripts/download_tlc.sh
  fi
  docker build -f sandbox/tlc/Dockerfile -t "${VERIFY_TLC_IMAGE:-verify-tlc:latest}" .
}

build_apalache() {
  if [ ! -f tools/apalache/lib/apalache.jar ]; then
    ./scripts/download_apalache.sh
  fi
  docker build -f sandbox/apalache/Dockerfile -t "${VERIFY_APALACHE_IMAGE:-verify-apalache:latest}" .
}

build_tlaps() {
  if [ ! -x tools/tlapm/bin/tlapm ]; then
    ./scripts/download_tlaps.sh
  fi
  docker build --platform linux/amd64 -f sandbox/tlaps/Dockerfile -t "${VERIFY_TLAPS_IMAGE:-verify-tlaps:latest}" .
}

if [ "$#" -eq 0 ]; then
  set -- tlc apalache tlaps
fi
for tool in "$@"; do
  case "$tool" in
    tlc) build_tlc ;;
    apalache) build_apalache ;;
    tlaps) build_tlaps ;;
    *) echo "Unknown tool: $tool (use tlc, apalache or tlaps)" >&2; exit 1 ;;
  esac
done
