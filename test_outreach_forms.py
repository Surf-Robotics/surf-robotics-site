"""Integration checks for the public outreach forms and private responses page."""

import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import localhost
from outreach_forms import FORMS, RESPONSE_NOTE


class OutreachFormsTest(unittest.TestCase):
    def test_questions_and_submission_flow(self):
        previous_file = localhost.OUTREACH_RESPONSES_FILE
        with tempfile.TemporaryDirectory() as directory:
            localhost.OUTREACH_RESPONSES_FILE = Path(directory) / "outreach_responses.json"
            server = localhost.ThreadingHTTPServer(("127.0.0.1", 0), localhost.SurfHandler)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                root = f"http://127.0.0.1:{server.server_port}"
                for kind, config in FORMS.items():
                    page = urllib.request.urlopen(root + "/outreach/" + kind).read().decode("utf-8")
                    for question in config["questions"]:
                        self.assertIn(question["label"], page)
                    self.assertIn(f'value="{kind}"', page)
                    self.assertIn(RESPONSE_NOTE, page)
                    self.assertGreater(page.index(RESPONSE_NOTE), page.index("Send response"))

                with self.assertRaises(urllib.error.HTTPError) as request_error:
                    urllib.request.urlopen(root + "/outreach_responses.json")
                self.assertEqual(request_error.exception.code, 404)
                with self.assertRaises(urllib.error.HTTPError) as request_error:
                    urllib.request.urlopen(root + "/.private/outreach_responses.json")
                self.assertEqual(request_error.exception.code, 404)

                signed_out_page = urllib.request.urlopen(root + "/outreach-responses").read().decode("utf-8")
                self.assertIn("Please login to continue.", signed_out_page)
                self.assertIn('class="nav-links"', signed_out_page)
                self.assertIn('href="/team" class="active" aria-current="page"', signed_out_page)
                self.assertIn('action="/login" method="post"', signed_out_page)
                self.assertNotIn("Read contact messages, team applications", signed_out_page)
                bad_login = urllib.request.Request(
                    root + "/login",
                    data=urllib.parse.urlencode({"email": "invalid@example.com", "password": "invalid"}).encode(),
                )
                with self.assertRaises(urllib.error.HTTPError) as login_error:
                    urllib.request.urlopen(bad_login)
                self.assertEqual(login_error.exception.code, 401)
                self.assertIn("Email or password was incorrect", login_error.exception.read().decode("utf-8"))

                values = {
                    "kind": "reach-out", "email": "sponsor@example.com",
                    "purpose": ["Sponsorship", "Outreach"],
                    "message": "We would like to help the team.",
                }
                request = urllib.request.Request(
                    root + "/submit-outreach",
                    data=urllib.parse.urlencode(values, doseq=True).encode(),
                    headers={"Origin": root},
                )
                confirmation = urllib.request.urlopen(request).read().decode("utf-8")
                self.assertIn("Your response has been sent", confirmation)
                saved = localhost._load_outreach_responses()
                self.assertEqual(len(saved), 1)
                self.assertEqual(saved[0]["answers"]["purpose"], ["Sponsorship", "Outreach"])

                for values in (
                    {
                        "kind": "join", "email": "student@example.com", "name": "Student",
                        "experience": ["Hardware", "Software"], "school": "Example School",
                        "times": ["Monday Afternoon", "Saturday Afternoon"], "grade": "10",
                        "why": "I enjoy building robots.", "contribute": "I can help with CAD.",
                        "laptop": "Yes", "trial": "Yes", "heard": "At school",
                    },
                    {
                        "kind": "request-address", "email": "donor@example.com",
                        "purpose": "Donation of Parts (e.g. gears)",
                        "reason": "I have extra gears.", "comments": "Thank you!",
                    },
                ):
                    request = urllib.request.Request(
                        root + "/submit-outreach",
                        data=urllib.parse.urlencode(values, doseq=True).encode(),
                        headers={"Origin": root},
                    )
                    self.assertIn("Your response has been sent", urllib.request.urlopen(request).read().decode("utf-8"))
                self.assertEqual(len(localhost._load_outreach_responses()), 3)

                token = localhost._make_session(next(iter(localhost.ALLOWED_EMAIL_HASHES)))
                request = urllib.request.Request(root + "/outreach-responses", headers={
                    "Cookie": localhost.SESSION_COOKIE + "=" + token,
                })
                admin = urllib.request.urlopen(request).read().decode("utf-8")
                self.assertIn("sponsor@example.com", admin)
                self.assertIn(f'<time>{saved[0]["submitted_at"].replace("T", " ", 1)}</time>', admin)
                self.assertIn("We would like to help the team.", admin)
                self.assertIn("student@example.com", admin)
                self.assertIn("donor@example.com", admin)
                self.assertIn("Delete response", admin)

                sponsor_id = next(response["id"] for response in localhost._load_outreach_responses()
                                  if response["answers"]["email"] == "sponsor@example.com")
                delete_data = urllib.parse.urlencode({"id": sponsor_id, "form": "reach-out"}).encode()
                request = urllib.request.Request(root + "/delete-outreach-response", data=delete_data)
                self.assertIn("Please login to continue.", urllib.request.urlopen(request).read().decode("utf-8"))
                self.assertEqual(len(localhost._load_outreach_responses()), 3)

                request = urllib.request.Request(root + "/delete-outreach-response", data=delete_data,
                                                 headers={"Cookie": localhost.SESSION_COOKIE + "=" + token,
                                                          "Origin": root})
                result = urllib.request.urlopen(request).read().decode("utf-8")
                self.assertIn("Response deleted.", result)
                self.assertNotIn("sponsor@example.com", result)
                remaining = localhost._load_outreach_responses()
                self.assertEqual(len(remaining), 2)
                self.assertEqual({response["answers"]["email"] for response in remaining},
                                 {"student@example.com", "donor@example.com"})

                self.assertIn('href="/outreach/join"', urllib.request.urlopen(root + "/outreach/request-address").read().decode("utf-8"))
            finally:
                server.shutdown()
                server.server_close()
                localhost.OUTREACH_RESPONSES_FILE = previous_file


if __name__ == "__main__":
    unittest.main()
