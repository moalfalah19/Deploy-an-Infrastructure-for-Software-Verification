#!/usr/bin/env bash
# Builds the Docker image that TLC jobs run in.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ ! -f tools/tla2tools.jar ] || [ ! -f tools/CommunityModules-deps.jar ] || [ ! -f tools/tlaps/TLAPS.tla ]; then
  ./scripts/download_tlc.sh
fi
docker build -f sandbox/tlc/Dockerfile -t "${VERIFY_TLC_IMAGE:-verify-tlc:latest}" .
