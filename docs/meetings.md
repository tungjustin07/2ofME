# Recorded meetings

> Just want your calendar in the CRM? Use [calendar.md](calendar.md). This guide is for meetings you recorded, which carry notes and action items.

Sieve sends your recorded meetings, with their notes and action items, to 2 of Me's meetings API.

It joins 2 sources:

- **Your Google Calendar**, read-only. It has the real attendee emails, which 2 of Me needs to link a meeting to a person.
- **Your recorded meetings** (Granola, Fathom, Grain, Minutes), if you keep them in a Supabase `recordings` table. These carry the notes and action items, but recorders often know people by name only.

When a recording started within 15 minutes of a calendar event, Sieve treats them as one meeting. The recording supplies the notes and the event supplies the emails, and it's sent once. When Granola and Fathom both recorded the same call, Sieve keeps the Granola notes and adds Fathom's action items to them.

## What goes

| Kind | Goes when | Skipped when |
|---|---|---|
| Recorded meeting | It has notes and at least one other person | Under 5 minutes, no notes, or anyone on it is in `exclude.txt` |

Recordings get a lower bar than email or calendar because you chose to record them. Plain calendar events go through [calendar.md](calendar.md).

## Setup

1. Do steps 2 and 3 of the [Gmail guide](gmail.md) for your main account. The read sign-in includes Calendar. If you signed in before Calendar was added, sign in again:

```bash
python3 gmail_oauth.py signin you@gmail.com read
```

2. Point Sieve at the calendar account:

```bash
export GMAIL_SOURCE=you@gmail.com
```

3. Optional, for recordings: load your Supabase URL and service key from wherever you keep them. For example, if they're in a `.env` file:

```bash
set -a; source path/to/.env; set +a
```

Sieve only reads `recordings`. It never writes to Supabase.

## Check, then send

```bash
python3 meetings_to_2ofme.py --since 2024-01-01
```

This asks 2 of Me to check every meeting without saving anything (`validate_only`). Then read:

- `meetings_report.txt`: every meeting that would go, plus recordings whose attendees have **names but no emails**. 2 of Me's API only takes emails, so those people are left off the meeting. If none of the attendees has an email, the meeting isn't sent.

When it looks right:

```bash
python3 meetings_to_2ofme.py --since 2024-01-01 --for-real
```

Sending twice is safe. 2 of Me keeps one meeting per source and id.

## Why some people are missing from a meeting

Usually the recorder only knew a first name ("Sai") and there was no calendar event at that time to borrow emails from, e.g. an ad-hoc Zoom. Add the meeting to your calendar after the fact with the right guests and rerun, or add the person in 2 of Me by hand.
