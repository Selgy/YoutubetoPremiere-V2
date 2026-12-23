#!/bin/bash
# YouTube to Premiere Pro - Mac installer.
#
# The package is not notarized by Apple (that needs a paid developer account),
# so a copy downloaded with a browser is blocked on first open. Fetched with
# curl it carries no quarantine flag, and macOS installs it normally.
#
# Usage: /bin/bash -c "$(curl -fsSL https://github.com/Selgy/YoutubetoPremiere-V2/releases/latest/download/install-mac.sh)"
# YTP_PKG=/path/to/file.pkg installs a local package instead (used by CI).

set -euo pipefail

PKG_URL="https://github.com/Selgy/YoutubetoPremiere-V2/releases/latest/download/YouTubetoPremiere-macOS.pkg"
TARGET="/Library/Application Support/Adobe/CEP/extensions/com.selgy.youtubetopremiere"

fail() { echo; echo "ERROR: $1" >&2; exit 1; }

main() {
    [ "$(uname -s)" = "Darwin" ] || fail "This installer is for macOS only."
    # sysctl rather than uname -m: a Terminal running under Rosetta says x86_64
    [ "$(sysctl -n hw.optional.arm64 2>/dev/null || echo 0)" = "1" ] \
        || fail "This version needs an Apple Silicon Mac (M1 or newer)."
    if pgrep -f "/Adobe Premiere Pro[^/]*\.app/Contents/MacOS/" >/dev/null 2>&1; then
        fail "Premiere Pro is open. Quit it, then run this command again."
    fi

    # Not local: the EXIT trap runs after main has returned
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    local pkg="${YTP_PKG:-}"
    if [ -z "$pkg" ]; then
        pkg="$tmp/YouTubetoPremiere-macOS.pkg"
        echo "Downloading YouTube to Premiere Pro..."
        curl -fL --progress-bar --retry 3 "$PKG_URL" -o "$pkg" \
            || fail "Download failed. Check your internet connection."
    fi

    echo "Installing. Type your Mac password if asked (nothing shows while you type)."
    sudo installer -pkg "$pkg" -target / || fail "Installation failed. Details: /var/log/install.log"
    [ -x "$TARGET/exec/YoutubetoPremiere" ] || fail "The extension was not found after installation."

    echo
    echo "Done. Open Premiere Pro, then Window > Extensions > YouTube to Premiere Pro."
}

# Called last, so a download cut half-way never runs a partial script
main
