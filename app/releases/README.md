# Surf Chat website downloads

The manifest and versioned file pieces in this directory hold release ZIPs served by
`app/downloads.py` after the visitor confirms the selected platform.
They are not in the public static directory. Normal download links lead to a
confirmation page; the file response requires a POST with the website CSRF token.

To update them, build the Windows and Mac packages, then run from the repository
root:

```sh
python desktop/publish_releases.py
```

Commit the manifest and every piece for Windows, Mac Apple Silicon and Mac Intel
together with the matching website changes. The pieces keep individual Git files
below 50 MB; the site streams the original ZIP as one download and checks sizes
against the manifest before offering a link. The Docker image copies this
directory with `app/`. Neither a desktop build environment nor `desktop/dist/` is needed
on the deployed server.
