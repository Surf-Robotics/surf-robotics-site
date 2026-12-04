# Surf Chat

Surf Chat is a Windows and macOS desktop client for the live Surf Robotics chat service.
It opens a dedicated browser app window with no address bar or website
navigation. Channels, direct messages, threads, invitations, pins, search,
attachments, profiles, and chat settings use the existing live server. The app
does not start a local website or copy the chat database.

## Run on Windows

1. Deploy the website changes from this checkout, using the existing
   `uvicorn surf_chat.asgi:app` deployment. The desktop presentation and sign-in
   return flow require this server update.
2. Extract `Surf Chat Windows.zip` and double-click `Surf Chat.exe`.
3. Sign in using the existing Surf Robotics membership account. Google sign-in
   and password sign-in use the site's normal authentication. Select the
   14-day checkbox to keep the login between app launches.

Requires Windows 10/11, Microsoft Edge, and an internet connection. Python is
not required to run the packaged EXE. If the connection drops, use the chat's
retry control or close and reopen the app. No offline messaging is provided.

The default service is `https://www.surfbots.org/chat/`. Login cookies and drafts
live in a separate Edge profile under `%LOCALAPPDATA%\Surf Chat\Profiles`,
isolated from normal browsing. Each configured site gets a different profile.
Sign out in chat to end the app session. Ordinary website browsers retain
their own sessions. External links open in a separate window.

The executable is unsigned; Windows may show a publisher warning. Release
signing should be added before broad distribution.

## Run on Mac

Extract `desktop/dist/macos/Surf Chat Mac.zip`, drag **Surf Chat.app** into
Applications, and open it. Install Microsoft Edge or Google Chrome in
`/Applications` or `~/Applications` first. Edge is preferred when both are
installed. Python is not required on the user's Mac.

The Mac launcher uses the macOS shell and system tools instead of a bundled
processor-specific runtime, so the package is intended for both Apple Silicon
and Intel Macs. Use a macOS version supported by the installed browser. Its
saved login and drafts live under
`~/Library/Application Support/Surf Chat/Profiles`, separate from normal browsing.

The package is unsigned and not notarized. macOS may require approval through
Privacy & Security before first launch. The app bundle and ZIP permissions have
been checked on Windows; Finder launch and Google sign-in still need a Mac check.
Deploy the same website changes described above before using either client.

To uninstall, quit the app and remove `Surf Chat.app`. Remove its profile folder
too if you want to erase saved sign-in and drafts.

## Optional Windows installation

Right-click `Install.ps1` and select **Run with PowerShell**. This copies the
EXE to `%LOCALAPPDATA%\Programs\Surf Chat` and adds a Start menu shortcut.
No administrator privileges are needed. To uninstall, close the app, remove
that folder and the Surf Chat Start menu shortcut. Remove the profile folder
above too if you want to erase saved sign-in and drafts.

## Build the Windows executable

From the repository root, on Windows with Python 3.10 or later:

```powershell
.\.venv\Scripts\python.exe -m pip install -r desktop\requirements-build.txt
.\desktop\build.ps1
```

The build produces `desktop\dist\Surf Chat.exe` and
`desktop\dist\Surf Chat Windows.zip` with the existing Surf Robotics logo.

For another deployment or a local development server:

```powershell
& '.\desktop\dist\Surf Chat.exe' --site https://team.example.org
.\.venv\Scripts\python.exe desktop\surf_chat.py --site http://localhost:8000
.\.venv\Scripts\python.exe desktop\surf_chat.py --print-command
```

Only HTTPS origins are accepted, except HTTP on localhost. A server using
Google sign-in must have that deployment's OAuth client and callback configured.
The Windows launcher uses Edge's app mode without disabling browser security. The server
serves a chat-only presentation for `?desktop=1`; ordinary website visits keep
their existing layout. The optional manifest also permits browser installation.

## Build the Mac package

The Mac bundle can be assembled on Windows, Linux, or macOS with Python 3.10+
and Pillow. Run from the repository root:

```sh
python -m pip install 'Pillow>=11,<13'
python desktop/build_macos.py
```

Output: `desktop/dist/macos/Surf Chat.app` and `Surf Chat Mac.zip`.
Use the ZIP when transferring the app from Windows so UNIX executable
permissions are preserved. No cross compilation or PyInstaller is needed.
For another deployment, use `--site https://team.example.org` during packaging.

The bundle uses `Contents/Info.plist`, the existing logo as an ICNS icon, and a
shell launcher. Browser discovery checks system and per-user Applications
folders. The browser opens the same `?desktop=1` chat view and handles normal
TLS validation and site authentication. This follows Chromium's documented
[custom profile launcher pattern](https://chromium.googlesource.com/chromium/src/+/HEAD/docs/user_data_dir.md).

## Website download releases

After building both packages, run `python desktop/publish_releases.py` from
the repository root. This validates and copies the two ZIPs into `app/releases/`,
which is included in the website Docker image. Commit those release files with
the website changes so downloads work after deployment.

The public `/surf-chat` page offers both platforms. Each link opens a separate
confirmation page, and **Confirm download** submits the form to start saving the
ZIP. The website footer and the member page's team chat section link to downloads.

