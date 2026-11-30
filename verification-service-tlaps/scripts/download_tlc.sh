#!/usr/bin/env bash
# Downloads TLC and the module libraries that real-world specs use into tools/:
#   tools/tla2tools.jar             TLC and the standard modules (Naturals, Sequences, ...)
#   tools/CommunityModules-deps.jar Community Modules (SequencesExt, Functions, FiniteSetsExt, ...)
#   tools/tlaps/                    TLAPS proof library (TLAPS, NaturalsInduction, ...), which
#                                   specs with proofs EXTEND even when they are only model checked
set -euo pipefail
TLC_VERSION="${TLC_VERSION:-v1.8.0}"
COMMUNITY_MODULES_VERSION="${COMMUNITY_MODULES_VERSION:-202609120237}"
TLAPM_VERSION="${TLAPM_VERSION:-1.6.0-pre}"
TLAPS_MODULES="TLAPS NaturalsInduction SequenceTheorems FiniteSetTheorems WellFoundedInduction BagsTheorems"

cd "$(dirname "$0")/.."
mkdir -p tools/tlaps

curl -fL -o tools/tla2tools.jar \
  "https://github.com/tlaplus/tlaplus/releases/download/${TLC_VERSION}/tla2tools.jar"

curl -fL -o tools/CommunityModules-deps.jar \
  "https://github.com/tlaplus/CommunityModules/releases/download/${COMMUNITY_MODULES_VERSION}/CommunityModules-deps.jar"

for module in $TLAPS_MODULES; do
  curl -fsSL -o "tools/tlaps/${module}.tla" \
    "https://raw.githubusercontent.com/tlaplus/tlapm/${TLAPM_VERSION}/library/${module}.tla"
done

echo "Saved TLC ${TLC_VERSION}, Community Modules ${COMMUNITY_MODULES_VERSION} and TLAPS ${TLAPM_VERSION} modules in tools/"
