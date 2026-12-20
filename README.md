# Surf Robotics · FTC Team 37182

This repository contains the static team website. The homepage is [index.html](index.html). The [Outreach](outreach.html) and [Live & Media](live-media.html) pages share the notification dialog in [notifications.js](notifications.js).

## Preview and verify

Run from the repository root and visit http://127.0.0.1:8000/ in a browser.

```sh
python3 -m http.server 8000 --bind 127.0.0.1
```

You can also open index.html directly. Use the explicit .html extension for local links. The blog editor loads the current blog over HTTP. When using local files, select **Open blog.html** before editing. Review the downloaded file before replacing the original.

Run the following checks with Node.js, npm and Google Chrome installed. The browser checks use temporary test dependencies, block external requests and send no emails.

```sh
node --test mailing/test.cjs
deps=$(mktemp -d)
npm install --prefix "$deps" playwright-core@1.66.1
NODE_PATH="$deps/node_modules" node tests/site.cjs
```

## Publishing

GitHub Pages builds the static files from main. The CNAME file identifies www.surfbots.org. DNS determines where visitors actually go. At the December 2026 review the public hostname pointed to surfbots.sipi.tech, serving a separate Python application. Its source and deployment process are outside this repository.

After a deployment, check the actual public homepage and live-media.html. Confirm which host serves them before changing DNS. The application may have its own login, comments and editing features that a static deployment cannot replace.

## Services and data

- Follow [mailing-list.md](mailing-list.md) to activate the private spreadsheet and email workflow. With no endpoint configured, the form prepares an email draft.
- Surf AI stays offline until a server relay is configured. Keep credentials on the server.
- Treat every file in this repository as public. The client-side Members screen only hides the interface. Restrict access at the document provider or server before sharing private resources.
- Keep subscriber addresses and student records out of the repository. Update event details on the homepage and corresponding program page together.
