- yt-dlp 2026.12.12: YouTube download fixes
- Clearer messages when the license server or the app cannot be reached

**Windows:** download and run `YouTubetoPremiere-Setup.exe`.

**Mac (M1 or newer):** the app is no longer signed with Apple, so opening the `.pkg` directly is blocked. Quit Premiere Pro, open Terminal and paste this line (also use it to update):

```
/bin/bash -c "$(curl -fsSL https://github.com/Selgy/YoutubetoPremiere-V2/releases/latest/download/install-mac.sh)"
```

Guide in English and French, including a way without Terminal: https://github.com/Selgy/YoutubetoPremiere-V2/blob/main/docs/INSTALL-MAC.md
