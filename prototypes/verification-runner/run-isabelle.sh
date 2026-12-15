#!/bin/bash

ISABELLE="/Applications/Isabelle2025-2.app/bin/isabelle"

"$ISABELLE" build -d "$1" -v ListReverse
EXIT_CODE=$?

if [ $EXIT_CODE -eq 0 ]; then
    echo "Verification result: PASS"
else
    echo "Verification result: FAIL"
fi