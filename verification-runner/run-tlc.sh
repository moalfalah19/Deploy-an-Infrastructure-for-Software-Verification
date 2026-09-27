#!/bin/bash

TLA_TOOLS="../tla-test/tla2tools.jar"

OUTPUT=$(java -cp "$TLA_TOOLS" tlc2.TLC "$1")

echo "$OUTPUT"

if echo "$OUTPUT" | grep -q "No error has been found"; then
    echo "Verification result: PASS"
else
    echo "Verification result: FAIL"
fi
