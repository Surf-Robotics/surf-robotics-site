"""Smoke checks for authenticated blog editing using temporary post data."""

import json
import re
import tempfile
import threading
import unittest
import urllib.parse
import urllib.request
from pathlib import Path

import localhost


class BlogEditorTest(unittest.TestCase):
    def test_migrated_articles_appear_once_with_media(self):
        posts = localhost._load_posts()
        page = localhost._render_blog().decode("utf-8")
        editor = localhost._render_editor()
        self.assertGreater(len(posts), 0)
        self.assertEqual(len(re.findall(r"<article\b", page)), len(posts))
        self.assertIn('<time datetime="2026-11-14">Saturday, November 14, 2026</time>', page)
        self.assertEqual(editor.count('class="editor-post"'), len(posts))
        self.assertIn("/10172026%20Shooter%20Prototype.mp4", page)
        self.assertIn("OnShape Design", page)
        self.assertIn('href="/team" class="active"', editor)
        self.assertIn('id="editor-filters"', editor)
        self.assertIn('id="editor-search"', editor)
        self.assertIn('id="editor-topic"', editor)
        self.assertIn('id="editor-date-mode"', editor)
        self.assertIn('id="editor-results"', editor)
        self.assertIn('src="/blog-editor.js"', editor)
        self.assertIn('data-search="Webiste update ', editor)
        self.assertIn('data-topic="Website" data-date="2026-11-14"', editor)

    def test_edit_and_delete_saved_post(self):
        original_posts_file = localhost.POSTS_FILE
        with tempfile.TemporaryDirectory() as directory:
            localhost.POSTS_FILE = Path(directory) / "posts.json"
            localhost.POSTS_FILE.write_text(json.dumps([{
                "id": "test1", "title": "Before", "category": "Hardware",
                "theme": "card-sand", "date": "2026-11-19",
                "excerpt": "Summary", "body": "Body", "media": [],
            }]), encoding="utf-8")
            server = localhost.ThreadingHTTPServer(("127.0.0.1", 0), localhost.SurfHandler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}"
                cookie = localhost.SESSION_COOKIE + "=" + localhost._make_session(
                    next(iter(localhost.ALLOWED_EMAIL_HASHES))
                )
                fields = {
                    "id": "test1", "title": "After", "category": "Hardware",
                    "theme": "card-sand", "date": "2026-11-19",
                    "excerpt": "Updated summary", "body": "Updated body",
                }
                boundary = "blog-editor-test-boundary"
                payload = b"".join(
                    f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
                    for key, value in fields.items()
                ) + f"--{boundary}--\r\n".encode()
                request = urllib.request.Request(url + "/publish", data=payload, headers={
                    "Cookie": cookie, "Content-Type": f"multipart/form-data; boundary={boundary}",
                })
                urllib.request.urlopen(request).close()
                self.assertEqual(localhost._load_posts()[0]["title"], "After")

                request = urllib.request.Request(
                    url + "/delete-post",
                    data=urllib.parse.urlencode({"id": "test1"}).encode(),
                    headers={"Cookie": cookie},
                )
                urllib.request.urlopen(request).close()
                self.assertEqual(localhost._load_posts(), [])
            finally:
                server.shutdown()
                server.server_close()
                localhost.POSTS_FILE = original_posts_file


if __name__ == "__main__":
    unittest.main()
