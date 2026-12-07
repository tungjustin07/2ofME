# Calendar

Sieve copies your work meetings from your main Google Calendar into the shared account's calendar. Your CRM already syncs the shared account for email, so it picks these up the same way, as if they were on your real calendar.

Do the [Gmail guide](gmail.md) first. Calendar uses the same Google project and the same 2 sign-ins.

## How the copy works

Events come in through Google's import call, so:

- the original organizer, guests and their yes/no/maybe answers come along
- **nobody gets an invite or an update email**
- running it again updates the same events instead of making duplicates
- recurring meetings come in as their individual instances
- the shared calendar gets no reminders or pop-ups for them

The Google Meet link can't be copied as a live Meet button, so Sieve puts it in the event's location field. If an event's description trips a [sensitive pattern](lists.md#what-gets-skipped-without-asking), the event is copied without its description.

## What gets copied

| Event | Copied? |
|---|---|
| A [work contact](lists.md) is a guest, nobody is in `exclude.txt` | Yes |
| Only unknown guests | No. It goes to `calendar_review.tsv` for you |
| Anyone in `exclude.txt` is a guest | No |
| All-day, declined by you, cancelled, or no other guests | No |

## Run it

Same two addresses as email (the setting only lasts for the current terminal tab):

```bash
export GMAIL_SOURCE=you@gmail.com GMAIL_DEST=you.shared@gmail.com
```

Dry run. Nothing is copied:

```bash
python3 calendar_work_copy.py --since 2026-09-01
```

Read `calendar_copy_report.txt` (what would be copied) and `calendar_review.tsv` (unknown guests). Then copy 5 to test:

```bash
python3 calendar_work_copy.py --since 2026-09-01 --test 5
```

Each one prints a link. Open the shared account's Google Calendar and check them: right time, right guests, no emails sent to anyone.

Then everything, including upcoming meetings (the next 6 months by default):

```bash
python3 calendar_work_copy.py --since 2024-01-01 --for-real
```

Run it daily to pick up new and changed meetings.

## If something goes wrong

| You see | Fix |
|---|---|
| `isn't signed in for insert access` or `Google didn't grant ... calendar.events` | Sign the shared account in again. Calendar was added to its sign-in, so older sign-ins don't have it: `python3 gmail_oauth.py signin you.shared@gmail.com insert` |
| `Gmail API 403 ... accessNotConfigured` | Google Calendar API isn't enabled in your Cloud project (Gmail guide, step 2.2) |
| A meeting you expected isn't in the report | Its guests aren't known contacts. Check `calendar_review.tsv` |
