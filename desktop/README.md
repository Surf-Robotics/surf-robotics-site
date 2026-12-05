# Surf Chat 2

Surf Chat is a self-contained Electron app for the live Surf Robotics chat.
It includes its own Chromium engine. Users do not need Edge, Chrome, Python,
or Node.js installed. An internet connection and an enabled member account are
required. Channels, DMs, threads, uploads, pins, profiles and chat settings use
the same live website and database.

## Install

- **Windows 10/11, 64-bit:** extract the entire Windows ZIP to a folder, then
  open **Surf Chat.exe**. Keep its DLLs, resources and other files together.
  Run the included `Install.ps1` to copy the whole app to your user Programs
  folder and create Start menu and desktop shortcuts. Then search for Surf Chat
  from Windows Start.
- **Mac, Apple Silicon:** extract **Surf Chat Mac.zip** and drag **Surf Chat.app**
  into Applications.
- **Mac, Intel:** use **Surf Chat Mac Intel.zip** instead. Both Mac packages
  require macOS 13 or later. Mac execution has not been tested from this Windows
  build environment. The main executable is ad-hoc signed; the app is not
  Developer ID signed or notarized. Standard macOS approval may be required.

Windows builds are unsigned and can show a publisher warning. Python and Node.js
are build tools only; neither is needed to run the downloads.

Deploy the website changes from this checkout before distributing version 2.
Older deployments do not provide the Google handoff endpoints.

## Sign-in and links

Email/password sign-in happens inside Surf Chat. The **Stay logged in for 14
days** checkbox applies to either sign-in method. Google is the only feature
that opens the system browser: choose Continue with Google in the app, select
your Google account in the browser, approve the app sign-in, and return to
Surf Chat. The app finishes connecting automatically. The browser tab can close.

The browser receives only a short-lived request ID. A random verifier stays in
the app and is required to exchange the approved request for a fresh session.
Requests expire after five minutes and can be consumed once. Exchange rechecks
account status and session version. No login cookies or secrets are placed in
redirect URLs. Browser and desktop sessions have distinct CSRF tokens.

Message links open in isolated app windows, without Node access, the app bridge
or chat cookies. Attachments and previews stay inside the app. Downloaded files
are saved through a native save dialog. No general link is passed to the system
browser. Google sign-in uses one fixed, validated handoff route on the site.

## Local storage

Electron keeps app state under `%APPDATA%/Surf Chat` on Windows and
`~/Library/Application Support/Surf Chat` on Mac. Each configured server has its
own persistent session partition. Drafts remain associated with the signed-in
member. Sign out in chat to end the app session. To uninstall, close the app,
remove its installed folder/shortcut, and optionally remove its local state.
Version 1 launcher profiles are separate and are not imported automatically.

## Development

Use Node.js 24 LTS or later and Python 3.10+ with Pillow:

```sh
cd desktop
npm ci
npx install-electron
npm test
npm start
```

The optional `--site` argument accepts another HTTPS origin or HTTP on localhost:
`npm start -- --site http://localhost:8000`. The default is
`https://www.surfbots.org`. For local Google sign-in testing, the web service must
be reachable on its configured HTTPS Google callback origin.

Remote renderers have Node integration off, context isolation on and sandboxing
on. The preload exposes only sign-in/cancel/retry operations and constrained
attachment downloads. Main-process handlers validate their originating frame
and attachment URLs. Browser permissions are denied by default. Runtime certificates are validated normally. To run the real Electron
check with a temporary synthetic-data server, use `node tests/electron-smoke.cjs`
from `desktop/` after creating the repository's Python virtual environment and
installing `requirements-dev.txt`. It keeps its windows hidden and simulates the
external Google approval without opening a browser or using a real account.

## Build releases

```sh
cd desktop
npm ci
npm run pack:asar
python build_electron.py --target windows
python build_electron.py --target mac --rcodesign /path/to/rcodesign
python build_electron.py --target mac-intel --rcodesign /path/to/rcodesign
python publish_releases.py
```

Install Pillow into the build Python environment first. Mac packaging uses
[rcodesign](https://gregoryszorc.com/docs/apple-codesign/0.29.0/) to apply an
ad-hoc signature to the renamed app's main executable and its sealed resources.
Stock nested Electron runtime binaries and ZIP symlinks retain their signatures
and metadata. Native Mac launch/sign-in checks and Developer ID notarization
remain separate release steps.

The builder downloads official Electron archives and verifies them against the
checksums shipped by the locked Electron npm package. `package-lock.json` fixes
the build dependencies. Update Electron regularly and rebuild all releases for
security patches.

Outputs are `dist/Surf Chat Windows.zip`, `dist/macos/Surf Chat Mac.zip`, and
`dist/macos/Surf Chat Mac Intel.zip`. They include runtime licenses.
`publish_releases.py` validates the release metadata, then stores the ZIP bytes
in pieces under 50 MB with a checksum manifest in `app/releases/`. This keeps
individual Git files within hosting limits. The website streams them as one
ordinary ZIP after its download confirmation page. Commit all pieces and the
manifest with the matching site changes. The Docker image includes them.
