#!/bin/bash
# Apple Silicon refuses to run code with no signature at all. An ad-hoc one
# ("-") is free, needs no Apple account, and is enough once installed.
# No "--options runtime": the hardened runtime would refuse to load Python's
# libraries, which carry another (or no) team ID.
set -euo pipefail

signed=0
total=0
while IFS= read -r -d '' f; do
    file -b "$f" | grep -q 'Mach-O' || continue
    total=$((total + 1))
    if ! codesign --verify "$f" 2>/dev/null; then
        codesign --force --sign - "$f"
        codesign --verify "$f"
        signed=$((signed + 1))
    fi
done < <(find "$1" -type f \( -name '*.dylib' -o -name '*.so' -o -perm +111 \) -print0)

echo "$total Mach-O files, $signed signed ad hoc"
[ "$total" -gt 0 ]
