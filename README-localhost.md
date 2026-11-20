# SURF Robotics local blog

This folder contains a local dynamic version of the blog. All 20 older articles
were migrated from `blog.html` into `blog_posts.json`, along with the previously
published server post. Their original HTML is preserved in
`blog-legacy-archive.txt` for recovery. All 21 posts can now be edited or deleted.

## Run it

Run `run_localhost.bat` or open a terminal in this folder and enter:

```text
python localhost.py
```

Open <http://127.0.0.1:8000>. Pages and assets are imported into this folder,
so this local copy no longer depends on the original folder. The members link
opens the server-side login. After signing in, use the **Edit blog posts** button
in the members area to open the separate blog editor at `/blog/edit`. On a server
handling `team.surfbots.org`, `/blog` also opens the editor; `/blog` on localhost
and the public site remains the public blog. The editor manages all posts saved
in `blog_posts.json`.

The editor's published-post list has a compact search box plus topic and date
filters. Search checks each post's title, summary, and full text; the result
count and clear button help browse older articles.

The outreach page now links to three local forms: `/outreach/reach-out`,
`/outreach/join`, and `/outreach/request-address`. These paths correspond to
`surfbots.org/outreach/form-name` when hosted on the main domain. They reproduce the questions and answer types from the
previous Google Forms. Submissions are saved in `.private/outreach_responses.json` and
shown at `/outreach-responses` after member sign-in; the members page links to
that dashboard. The three form paths are public, while responses require member
sign-in. The dashboard remains at `/outreach-responses`, where members can
delete individual responses after confirming the action.

The same member email and password rules are used as on the existing page.
Sessions expire after eight hours or when the server restarts. New posts remain
in `blog_posts.json` when the server stops.

Members can attach multiple photos or videos while publishing. Uploads are
validated, limited to 100 MB per post, saved in `uploads/`, and displayed with
the post on the blog.

This server binds to `127.0.0.1` for local use. It is not configured as a public
hosting service. The imported `team.html` file is rendered through the server;
open the site through `localhost.py` for the server-side login, publishing,
outreach forms, and response dashboard to apply. The main domain must route
these form paths to this server (or a compatible deployment with shared data
storage) before submissions work online.
