#!/bin/bash
# Install the package the way users do, then check that the app really runs.
# Usage: mac-smoke-test.sh <package.pkg>
set -euo pipefail

EXEC="/Library/Application Support/Adobe/CEP/extensions/com.selgy.youtubetopremiere/exec"
VERSION="$(node -p "require('./package.json').version")"

YTP_PKG="$1" /bin/bash tools/install-mac.sh

"$EXEC/_internal/deno" --version
"$EXEC/_internal/ffmpeg" -version | head -1

(cd "$EXEC" && exec ./YoutubetoPremiere --verbose) > "$RUNNER_TEMP/server.log" 2>&1 &
pid=$!
answer=""
for _ in $(seq 1 60); do
    answer="$(curl -s --max-time 2 http://localhost:17845/get-version || true)"
    [ -n "$answer" ] && break
    kill -0 "$pid" 2>/dev/null || break
    sleep 1
done
kill "$pid" 2>/dev/null || true

echo "Server answered: ${answer:-nothing}"
if [[ "$answer" != *"\"$VERSION\""* ]]; then
    echo "Expected version $VERSION. Last lines of the log:"
    tail -40 "$RUNNER_TEMP/server.log"
    exit 1
fi
