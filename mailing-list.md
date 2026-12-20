# Surf Robotics mailing list

## Activate once with the team Google account

1. Create a blank **private** Google Sheet. Set its time zone to Pacific time. Limit access to trusted mailing-list administrators. Editors can send messages through the account that installs the trigger. Never publish the spreadsheet or put subscriber data in Git.
2. In Extensions → Apps Script, replace Code.gs with [mailing/Code.gs](mailing/Code.gs). Save, select `setup`, run it and authorize spreadsheet, trigger and email access. Check that five named tabs appear and that the dispatch trigger exists.
3. Choose Deploy → New deployment → Web app. Execute as the team account and allow anyone to access the web app. Only the form handler is public. If anonymous access is disabled by the organization, leave the website fallback enabled.
4. Copy the deployed URL ending in /exec into `mailingEndpoint` at the top of [notifications.js](notifications.js). Test on a preview before publishing the website. An empty URL keeps the manual email draft fallback. Earlier mailbox requests are not imported automatically.
5. Use a team-controlled address to test confirmation, a scheduled message and unsubscribe. Verify each change in Statistics. Update the existing deployment when changing Code.gs.

## Schedule registration or livestream notices

Once details are confirmed, add a **new row** to Announcements. Fill A through D first, then set E to Ready. Leave F through H empty.

| Topic | Subject | Message | Send after | Status |
|---|---|---|---|---|
| workshops | Registration is open | Include date, time zone, location and registration URL | Enter a Sheets date and time | Ready |
| live | Watch Surf Robotics | Include the start time and stream URL | Enter a Sheets date and time | Ready |

Every five minutes the trigger checks due rows. It snapshots confirmed subscribers for the selected topic, checks preferences again before sending, and sends up to ten individual messages per run within the available quota. Do not edit a started campaign or reuse a row. Check Apps Script executions for failures. If a queue entry shows Review, verify whether the message went out before changing that entry to Sent or Waiting and its campaign to Sending. This prevents automatic retries of ambiguous deliveries.

## Measure outreach

Statistics counts unique confirmed email addresses, topic memberships, pending requests and messages submitted for sending. Topic totals overlap. Announcements records each campaign's audience and send count. These are not inbox delivery, open or registration counts. Compare workshop audience size with registration totals from the event organizer separately.

Pending confirmations expire after 24 hours. Confirming again replaces preferences. Unsubscribing removes the active email and its pending request. The queue retains a random identifier and send status. Monitor quotas and unexpected signup volume. The public endpoint throttles repeated pending requests but does not include a CAPTCHA.

Run `node --test mailing/test.cjs` locally for simulated database and mail tests. No Google credentials are needed for these tests.
