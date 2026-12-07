"""Copy work meetings from your main Google Calendar into the shared account's
calendar, so a CRM that syncs the shared account sees them like your real ones.

Events are brought in with Google's import call: the original organizer, guests
and their responses come along, and nobody gets an invite or an update email.
Running it again updates the same events instead of adding new ones.

An event is copied when a work contact is on it (same lists as email: 2 of Me,
LinkedIn export, work_contacts_extra.txt) and nobody on it is in exclude.txt.
Events with only unknown people go to calendar_review.tsv. Never copied:
all-day events, events you declined, events with nobody else on them.
If an event's description trips a sensitive pattern, the event is copied
without its description.

Sign-ins (see docs/gmail.md):
  gmail_oauth.py signin <main> read      (read-only Calendar)
  gmail_oauth.py signin <shared> insert  (adds events to its own calendar)

Usage: GMAIL_SOURCE=<main> GMAIL_DEST=<shared> calendar_work_copy.py
         [--since 2024-01-01] [--until 2027-12-31] [--test N] [--for-real]
Without --for-real or --test nothing is written. --test N copies the N most
recent work meetings and prints a link to each one in the shared calendar.
"""
import argparse, datetime as dt, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gmail_oauth
from gmail_work_copy import ADDRESS_NAMES, BOT, TwoOfMe, excluded, work_contacts, sensitive, own_text

CAL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
REVIEW = os.path.join(HERE, "calendar_review.tsv")
REPORT = os.path.join(HERE, "calendar_copy_report.txt")
NOTETAKER = re.compile(r"@(meetings\.claude\.com|fathom\.video|otter\.ai|fireflies\.ai|read\.ai|grain\.com|granola\.so)$")
KEEP = ("summary", "location", "start", "end", "attendees", "organizer", "transparency", "visibility", "status")


def events(account, since, until):
    out, page = [], None
    while True:
        r = gmail_oauth.call(account, "read", "", {
            "timeMin": f"{since}T00:00:00Z", "timeMax": f"{until}T23:59:59Z", "singleEvents": "true",
            "orderBy": "startTime", "maxResults": 2500, **({"pageToken": page} if page else {})}, url=CAL)
        out += r.get("items", [])
        page = r.get("nextPageToken")
        if not page:
            return out


LARGE = 25  # more guests than this is a webinar or all-hands, not a relationship


def address_book():
    """Names and your own addresses, as gmail_work_copy.py's last run saw them in mail."""
    if not os.path.exists(ADDRESS_NAMES):
        sys.exit("Run gmail_work_copy.py once first (a dry run is enough): calendar guests come as "
                 "bare emails, and it learns their names from your mail.")
    seen = json.load(open(ADDRESS_NAMES))
    return seen["names"], set(seen["mine"])


NAMES, MINE = {}, set()


def others(e):
    return [(a.get("displayName") or NAMES.get(a["email"].lower(), ""), a["email"].lower())
            for a in e.get("attendees", [])
            if not a.get("self") and not a.get("resource") and "email" in a and a["email"].lower() not in MINE]


def robot(x):
    """Rooms and notetaker bots: not people, so the CRM shouldn't get them as guests."""
    addr = x.get("email", "").lower()
    return bool(x.get("resource") or addr.endswith("resource.calendar.google.com") or NOTETAKER.search(addr)
                or BOT.match(addr.split("@")[0]))


def to_import(e, dest):
    body = {k: e[k] for k in KEEP if k in e}
    # Google only imports into a calendar whose owner is on the event, so you appear as the shared
    # address, which is the one your CRM treats as you anyway
    me = lambda x: x.get("self") or x.get("email", "").lower() in MINE
    body["attendees"] = [{**{k: v for k, v in x.items() if k not in ("self", "id")}, **({"email": dest} if me(x) else {})}
                         for x in e.get("attendees", []) if me(x) or not robot(x)]
    if not any(x["email"] == dest for x in body["attendees"]):
        body["attendees"].append({"email": dest, "responseStatus": "accepted"})
    if me(body.get("organizer", {})):
        body["organizer"] = {"email": dest}
    if e.get("hangoutLink") and not e.get("location"):
        body["location"] = e["hangoutLink"]  # import can't recreate the Meet link itself, so keep it visible
    desc = e.get("description") or ""
    if desc and not sensitive(own_text(re.sub(r"<[^>]+>", " ", desc))):
        body["description"] = desc
    # recurring meetings arrive as single instances that share one iCalUID; give each its own
    body["iCalUID"] = f"{e['iCalUID']}-{e['start']['dateTime']}" if e.get("recurringEventId") else e["iCalUID"]
    body["reminders"] = {"useDefault": False, "overrides": []}  # no pop-ups on the shared account
    return body


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2024-01-01")
    ap.add_argument("--until", default=(dt.date.today() + dt.timedelta(days=180)).isoformat())
    ap.add_argument("--test", type=int, help="copy the N most recent work meetings and print links")
    ap.add_argument("--for-real", action="store_true")
    a = ap.parse_args()
    source, dest = os.environ.get("GMAIL_SOURCE", "").lower(), os.environ.get("GMAIL_DEST", "").lower()
    if not source or ((a.for_real or a.test) and not dest):
        sys.exit("Set GMAIL_SOURCE (and GMAIL_DEST to copy). See the top of this file.")

    global NAMES, MINE
    NAMES, MINE = address_book()
    work, out, tm = work_contacts(), excluded(), TwoOfMe()
    copy, review = [], []
    skipped = {"all-day": 0, "declined": 0, "nobody else": 0, f"over {LARGE} guests": 0, "excluded": 0, "cancelled": 0}
    for e in events(source, a.since, a.until):
        ppl = others(e)
        why = ("cancelled" if e.get("status") == "cancelled" else
               "all-day" if "dateTime" not in e.get("start", {}) else
               "declined" if any(x.get("self") and x.get("responseStatus") == "declined" for x in e.get("attendees", [])) else
               "nobody else" if not ppl else
               f"over {LARGE} guests" if len(ppl) > LARGE else
               "excluded" if any(out.find(n, m) for n, m in ppl) else None)
        if why:
            skipped[why] += 1
        elif any(work.find(n, m) or tm.find(n) for n, m in ppl):
            copy.append(e)
        else:
            review.append(f"{e['start']['dateTime'][:10]}\t{(e.get('summary') or '')[:80]}\t"
                          + "; ".join(f"{n} <{m}>" if n else m for n, m in ppl))
    tm.save()

    with open(REVIEW, "w") as f:
        f.write("date\ttitle\tpeople (add to work_contacts_extra.txt or exclude.txt)\n" + "\n".join(review) + "\n")
    with open(REPORT, "w") as f:
        f.write("\n".join(f"{e['start']['dateTime'][:16]}  {(e.get('summary') or '')[:70]}  ({len(others(e))} others)" for e in copy) + "\n")
    print(f"work meetings to copy: {len(copy)} -> {REPORT}")
    print(f"waiting for your review: {len(review)} -> {REVIEW}")
    print("skipped:", skipped)

    now = dt.datetime.now(dt.timezone.utc).isoformat()
    if a.test:
        copy = [e for e in copy if e["start"]["dateTime"] <= now][-a.test:]
    elif not a.for_real:
        print("dry run: nothing copied.")
        return
    done = 0
    for e in copy:
        r = gmail_oauth.call(dest, "insert", "", {"conferenceDataVersion": 0}, body=json.dumps(to_import(e, dest)).encode(),
                             headers={"Content-Type": "application/json"}, url=CAL + "/import")
        done += 1
        if a.test:
            print(f"  {e['start']['dateTime'][:16]}  {(e.get('summary') or '')[:60]}\n    {r.get('htmlLink')}")
    print(f"copied {done} events into {dest}'s calendar")


if __name__ == "__main__":
    main()
