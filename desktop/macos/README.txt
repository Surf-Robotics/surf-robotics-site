Surf Chat for Mac

1. Extract Surf Chat Mac.zip in Finder.
2. Drag Surf Chat.app into Applications (or your user's Applications folder).
3. Open Surf Chat and sign in with your existing Surf Robotics account.

Microsoft Edge or Google Chrome must be installed in /Applications or
~/Applications. Surf Chat prefers Edge and falls back to Chrome. Safari is not
used by this launcher. Internet access is required. Python is not required.

The launcher uses macOS system commands, so the same package is intended for
Apple Silicon and Intel Macs. Use a macOS version supported by your installed
browser. This bundle was assembled on Windows; launching it in macOS Finder
and completing Google sign-in have not yet been tested on a Mac.

This app connects to https://www.surfbots.org/chat/ using the chat-only view.
The website changes in this repository must be deployed first. Select the
14-day checkbox during sign-in to retain your session between app launches.
Channels, DMs, messages, threads, uploads, search, pins and chat settings are
served by the same live site. There is no offline messaging.

The app opens a dedicated browser app window. Login and drafts are stored
separately from ordinary browsing at:
~/Library/Application Support/Surf Chat/Profiles
Each server has its own profile folder. Sign out from chat to end that session.

This package is unsigned and not notarized. macOS may block its first launch.
Follow your Mac's standard Privacy & Security approval process only if you
trust the app's source; managed Macs may require administrator approval.

To uninstall, quit Surf Chat and remove Surf Chat.app from Applications.
Remove the profile folder above too if you want to erase saved login and drafts.

Source and rebuild instructions are in desktop/README.md in the repository.
