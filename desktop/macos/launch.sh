#!/bin/sh
# Packaged by build_macos.py. Uses the Mac's installed, updated browser engine.
set -eu

chat_url=__SURF_CHAT_URL__
profile="$HOME/Library/Application Support/Surf Chat/Profiles/__PROFILE_ID__"

for browser in "/Applications/Microsoft Edge.app" "$HOME/Applications/Microsoft Edge.app" "/Applications/Google Chrome.app" "$HOME/Applications/Google Chrome.app"; do
    if [ -d "$browser" ]; then
        # Launch a fresh browser instance so the dedicated profile is respected.
        exec /usr/bin/open -n -a "$browser" --args \
            "--app=$chat_url" "--user-data-dir=$profile" \
            --no-first-run --no-default-browser-check --window-size=1280,850
    fi
done

/usr/bin/osascript <<'APPLESCRIPT'
display alert "Surf Chat needs a browser" message "Install Microsoft Edge or Google Chrome in Applications, then open Surf Chat again." as critical buttons {"OK"} default button "OK"
APPLESCRIPT
exit 1
