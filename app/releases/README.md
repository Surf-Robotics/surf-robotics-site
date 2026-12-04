# Surf Chat website downloads

The ZIP files in this directory are versioned release artifacts served by
`app/downloads.py` after the visitor confirms the selected platform.
They are not in the public static directory. Normal download links lead to a
confirmation page; the file response requires a POST with the website CSRF token.

To update them, build the Windows and Mac packages, then run from the repository
root:

```sh
python desktop/publish_releases.py
```

Commit both ZIPs together with the matching website changes. The Docker image
copies this directory with `app/`; `.dockerignore` explicitly includes these
release ZIPs. Neither a desktop build environment nor `desktop/dist/` is needed
on the deployed server.
