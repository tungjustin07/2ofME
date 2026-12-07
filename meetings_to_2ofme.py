"""Send recorded meetings (Granola, Fathom, Grain, Minutes) with their notes to
2 of Me's POST /v1/meetings. Plain calendar events go through calendar_work_copy.py.

Two sources, joined:
  - Google Calendar of GMAIL_SOURCE, read-only (gmail_oauth.py signin <address> read).
    Gives the real attendee emails, which 2 of Me needs.
  - Recordings from a Supabase `recordings` table, read-only, when SUPABASE_URL and
    SUPABASE_SERVICE_KEY are set (e.g. `set -a; source ".../Meetings to Supabase/.env"`).
    Recorders often know attendees by name only, so each recording borrows the emails
    of the calendar event that started within 15 minutes of it, and is sent once,
    as the recording, with its notes.

Which meetings go:
  - recordings: all, unless someone on it is in exclude.txt, it's under 5 minutes,
    it has no notes, or no other person (recorded on purpose, so the bar is low)

Usage: meetings_to_2ofme.py [--since 2024-01-01] [--for-real]
Without --for-real it calls the API with validate_only: 2 of Me checks every
meeting and saves nothing. Sending again is safe; 2 of Me keeps one meeting per
source + id.
"""
import argparse, datetime as dt, json, os, re, subprocess, sys, time, urllib.error, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gmail_oauth
from gmail_work_copy import ADDRESS_NAMES, TwoOfMe, excluded, work_contacts, words, NICK

REVIEW = os.path.join(HERE, "meetings_review.tsv")
REPORT = os.path.join(HERE, "meetings_report.txt")
MATCHES = os.path.join(HERE, "meetings_matches.txt")
CAL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
VIDEO = re.compile(r"zoom\.us|meet\.google|teams\.microsoft|webex|whereby|around\.co|riverside", re.I)


MAIL, MINE = {}, set()  # name -> address and your own addresses, from gmail_work_copy.py's last run


def iso(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def calendar(account, since):
    events, page = [], None
    while True:
        r = gmail_oauth.call(account, "read", "", {
            "timeMin": f"{since}T00:00:00Z", "timeMax": dt.datetime.now(dt.timezone.utc).isoformat(),
            "singleEvents": "true", "orderBy": "startTime", "maxResults": 2500,
            **({"pageToken": page} if page else {})}, url=CAL)
        for e in r.get("items", []):
            if "dateTime" not in e.get("start", {}) or e.get("status") == "cancelled":
                continue
            att = e.get("attendees", [])  # declined events stay: a recorder bot can join one you skipped
            others = [(a.get("displayName", ""), a["email"].lower()) for a in att
                      if not a.get("self") and not a.get("resource") and "email" in a and a["email"].lower() not in MINE]
            if others:
                where = "video" if e.get("hangoutLink") or e.get("conferenceData") or VIDEO.search(
                    (e.get("location") or "") + (e.get("description") or "")) else (
                    "in person" if e.get("location") else "video")
                events.append({"id": e["id"], "title": e.get("summary") or "(no title)",
                               "start": iso(e["start"]["dateTime"]), "people": others, "where": where})
        page = r.get("nextPageToken")
        if not page:
            return events


def recordings(since, path=None):
    url, key = os.environ.get("SUPABASE_URL"), os.environ.get("SUPABASE_SERVICE_KEY")
    if path:  # rows exported by hand, e.g. through the Supabase connector; notes may be just a length
        rows = [r for r in json.load(open(path)) if r["started_at"] >= since]
        for r in rows:
            r.setdefault("intelligence_notes", {"notes": "x" * r.get("notes_len", 0)})
    elif not (url and key):
        print("No SUPABASE_URL / SUPABASE_SERVICE_KEY: calendar only.")
        return []
    else:
        rows, off = [], 0
        while True:
            q = urllib.parse.urlencode({"select": "id,source,title,started_at,ended_at,attendees,intelligence_notes,action_items",
                                        "started_at": f"gte.{since}", "order": "started_at", "limit": 500, "offset": off})
            req = urllib.request.Request(f"{url}/rest/v1/recordings?{q}", headers={"apikey": key, "Authorization": f"Bearer {key}"})
            with urllib.request.urlopen(req, timeout=120) as r:
                page = json.load(r)
            rows += page
            off += 500
            if len(page) < 500:
                break
    out = []
    for r in rows:
        notes = r.get("intelligence_notes") or {}
        notes = notes.get("notes") if isinstance(notes, dict) else str(notes)
        start = iso(r["started_at"])
        mins = (iso(r["ended_at"]) - start).total_seconds() / 60 if r.get("ended_at") else None
        out.append({"id": r["id"], "source": r["source"], "title": r.get("title") or "(no title)", "start": start,
                    "minutes": mins, "notes": notes or "",
                    "people": [(a.get("name") or "", (a.get("email") or "").lower()) for a in (r.get("attendees") or [])],
                    "actions": [{"text": i["task"], "who": i.get("assignee")} for i in (r.get("action_items") or []) if i.get("task")]})
    return out


def key(name):
    w = words(name)
    return (NICK.get(w[0], w[0]), w[-1]) if len(w) >= 2 else None


def same_person(name, ev_name, ev_email):
    if "," in ev_name:  # "Doe, Jane"
        last, _, first = ev_name.partition(",")
        ev_name = f"{first} {last}"
    k = key(name)
    if k and k == key(ev_name):
        return True
    local = re.sub(r"[^a-z]", "", ev_email.split("@")[0])
    w = words(name)
    # "Jane Doe" vs jane@..., jdoe@..., jane.doe@...
    return bool(w) and (local in ("".join(w), w[0], w[0][0] + w[-1], w[0] + w[-1][0]) if len(w) > 1 else local == w[0])


def match_guest(name, guests, n_recorded):
    """The calendar guest who is this recorded attendee, or None."""
    hit = next((e for n, e in guests if same_person(name, n, e)), None)
    if hit:
        return hit
    w = words(name)
    # "Ana Maria" vs anasmith@: the first name opens exactly one guest's address
    if w and len(w[0]) >= 3:
        opens = [e for _, e in guests if re.sub(r"[^a-z]", "", e.split("@")[0]).startswith(w[0])]
        if len(opens) == 1:
            return opens[0]
    # a 1:1 on both sides is the same person, whatever the names say ("Bob" vs robert.jones@)
    if n_recorded == 1 and len(guests) == 1:
        return guests[0][1]
    return None


def merge_recorders(recs):
    """Granola + Fathom of one call: keep Granola, add Fathom's action items."""
    gran = [r for r in recs if r["source"] == "granola"]
    keep = []
    for r in recs:
        if r["source"] == "fathom":
            twin = next((g for g in gran if abs((g["start"] - r["start"]).total_seconds()) <= 600
                         and {key(n) for n, _ in g["people"]} & {key(n) for n, _ in r["people"]} - {None}), None)
            if twin:
                twin["actions"] += r["actions"]
                continue
        keep.append(r)
    return keep


def post(meetings, real, apikey):
    results = []
    for i in range(0, len(meetings), 100):
        body = json.dumps({"meetings": meetings[i:i + 100], "validate_only": not real}).encode()
        while True:
            req = urllib.request.Request("https://api.get2ofme.com/v1/meetings", data=body, method="POST",
                                         headers={"Authorization": f"Bearer {apikey}", "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=180) as r:
                    results.append(json.load(r))
                break
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    time.sleep(int(e.headers.get("Retry-After", "10")))
                    continue
                sys.exit(f"HTTP {e.code}: {e.read().decode()[:2000]}")
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2024-01-01")
    ap.add_argument("--for-real", action="store_true")
    ap.add_argument("--recordings-file", help="read recordings from this JSON export instead of Supabase")
    ap.add_argument("--match-only", action="store_true", help="match and report; call nothing")
    a = ap.parse_args()
    account = os.environ.get("GMAIL_SOURCE", "").lower()
    if not account:
        sys.exit("Set GMAIL_SOURCE to the account whose calendar to read.")

    global MAIL, MINE
    if os.path.exists(ADDRESS_NAMES):
        seen = json.load(open(ADDRESS_NAMES))
        MINE = set(seen["mine"])
        MAIL = {key(n): addr for addr, n in seen["names"].items() if key(n) and addr not in MINE}
    work, out, tm = work_contacts(), excluded(), TwoOfMe()
    events = calendar(account, a.since)
    recs = merge_recorders(recordings(a.since, a.recordings_file))
    print(f"{len(events)} calendar events with other people, {len(recs)} recordings since {a.since}")

    send, review, skipped, unresolved, matches = [], [], {}, [], []
    used = set()
    for r in recs:
        why = ("under 5 minutes" if r["minutes"] is not None and r["minutes"] < 5 else
               "no notes" if len(r["notes"]) < 300 else
               "no other person" if not r["people"] else
               "excluded" if any(out.find(n, e) for n, e in r["people"]) else None)
        ev = min((e for e in events if abs((e["start"] - r["start"]).total_seconds()) <= 900),
                 key=lambda e: abs((e["start"] - r["start"]).total_seconds()), default=None)
        if ev and not why and any(out.find(n, e) for n, e in ev["people"]):
            why = "excluded"
        if why:
            skipped[why] = skipped.get(why, 0) + 1
            if ev:
                used.add(ev["id"])
            continue
        emails = {e for _, e in r["people"] if e}
        missing = []
        how = []
        for n, e in r["people"]:
            if e:
                continue
            hit = match_guest(n, ev["people"], len(r["people"])) if ev else None
            via = "calendar"
            if not hit and key(n) in MAIL:  # nobody on the calendar event by that name: use the address mail shows
                hit, via = MAIL[key(n)], "mail"
            (emails.add(hit) if hit else missing.append(n))
            how.append(f"{n} -> {hit} ({via})" if hit else f"{n} -> ?")
        matches.append(f"{r['start']:%Y-%m-%d %H:%M}  {r['source']}  {r['title'][:70]}\n"
                       f"    calendar: {ev['title'] + ' @ ' + format(ev['start'], '%H:%M') if ev else 'no event within 15 min'}\n"
                       + "".join(f"    {h}\n" for h in how))
        if ev:
            used.add(ev["id"])
            emails |= {e for _, e in ev["people"]}
        if not emails:
            unresolved.append(f"{r['start']:%Y-%m-%d}  {r['title'][:70]}  [names only: {', '.join(missing)}]")
            continue
        if missing:
            unresolved.append(f"{r['start']:%Y-%m-%d}  {r['title'][:70]}  [sent without: {', '.join(missing)}]")
        send.append({"source": r["source"], "source_id": r["id"], "start": r["start"].isoformat(), "title": r["title"][:1000],
                     "people": sorted(emails), "where": ev["where"] if ev else "video", "summary": r["notes"],
                     **({"action_items": r["actions"]} if r["actions"] else {})})

    # calendar-only events go through calendar_work_copy.py into the shared calendar, not here
    tm.save()

    with open(REVIEW, "w") as f:
        f.write("date\ttitle\tpeople (add to work_contacts_extra.txt or exclude.txt)\n" + "\n".join(review) + "\n")
    with open(REPORT, "w") as f:
        f.write("\n".join(f"{m['start'][:10]}  {m['source']:15s} {m['title'][:70]}  ({len(m['people'])} people)"
                          for m in sorted(send, key=lambda m: m["start"])))
        f.write("\n\nAttendees with no email (2 of Me's API takes emails only):\n" + "\n".join(unresolved) + "\n")
    print(f"recordings to send: {len(send)}")
    print(f"skipped: {skipped}; waiting for your review: {len(review)} -> {REVIEW}")
    print(f"recordings with name-only attendees: {len(unresolved)} (listed in {REPORT})")

    with open(MATCHES, "w") as f:
        f.write("\n".join(matches))
    print(f"recording-to-calendar-and-mail matches -> {MATCHES}")
    if a.match_only:
        print("match only: nothing sent or validated.")
        return
    apikey = subprocess.run(["security", "find-generic-password", "-s", "2ofme-api", "-w"],
                            capture_output=True, text=True, check=True).stdout.strip()
    results = post(send, a.for_real, apikey) if send else []
    name = "meetings_sent.json" if a.for_real else "meetings_validated.json"
    json.dump(results, open(os.path.join(HERE, name), "w"), indent=1, default=str)
    print(("SENT" if a.for_real else "VALIDATED (nothing saved)"), "->", name, json.dumps(results, default=str)[:600])


if __name__ == "__main__":
    main()
