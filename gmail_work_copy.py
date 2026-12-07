"""Copy work-contact email threads from the main Gmail into a separate mailbox
that 2 of Me syncs, so 2 of Me never sees the main inbox.

Messages are copied byte for byte over IMAP (APPEND with the original date),
so From/To/Cc stay the real people. Forwarding would make every message look
like it came from you.

Who counts as a work contact:
  - someone already in 2 of Me (its LinkedIn sync keeps that current). The API
    has no bulk list, so each name is looked up once (60 calls/min) and cached
    in twoofme_lookup_cache.json. The old Connections.csv export is checked
    first only to save calls; anyone on it is still a connection.
  - a line in work_contacts_extra.txt (email, @domain, or "First Last").
Who never goes, whatever else matches: a line in exclude.txt (same formats),
plus the family names already kept out of texts.

Each Gmail thread lands in one of three places:
  - copy:   a work contact is on it, nobody is excluded, nothing is bulk/automated
  - review: real people, but none known yet -> review_queue.tsv. Add them to
            work_contacts_extra.txt or exclude.txt and rerun.
  - skip:   bulk/automated, or someone excluded
Inside a copied thread, a message is dropped when its subject or body trips the
SENSITIVE patterns the iMessage filter uses.

Setup (once):
  export GMAIL_SOURCE=<main address>   GMAIL_DEST=<new address>
  Gmail app passwords (myaccount.google.com/apppasswords on each account) in Keychain:
    security add-generic-password -s gmail-imap -a "$GMAIL_SOURCE" -w
    security add-generic-password -s gmail-imap -a "$GMAIL_DEST" -w

Usage: gmail_work_copy.py [--since 2020-01-01] [--limit N] [--for-real]
Without --for-real nothing is written: it prints counts and writes
gmail_copy_report.txt. Copied Message-IDs go to gmail_copy_state.json, so a
rerun picks up where it stopped and never copies a message twice.
"""
import argparse, csv, email, email.utils, imaplib, io, json, os, re, subprocess, sys, time
import base64, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from email.header import decode_header, make_header

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from imessage_filter import EXCLUDE_PEOPLE, NICK, PATTERNS, words  # same rules as texts
import gmail_oauth

CONNECTIONS = os.environ.get("SIEVE_CONNECTIONS", os.path.join(HERE, "Connections.csv"))  # LinkedIn export, optional
EXTRA = os.path.join(HERE, "work_contacts_extra.txt")
EXCLUDE = os.path.join(HERE, "exclude.txt")
STATE = os.path.join(HERE, "gmail_copy_state.json")
REPORT = os.path.join(HERE, "gmail_copy_report.txt")
REVIEW = os.path.join(HERE, "review_queue.tsv")
LOOKUPS = os.path.join(HERE, "twoofme_lookup_cache.json")
ADDRESS_NAMES = os.path.join(HERE, "address_names.json")
MY_ADDRESSES = os.path.join(HERE, "my_addresses.txt")
THREAD_MAP = os.path.join(HERE, "gmail_thread_map.json")
BOT = re.compile(r"^(no-?reply|do-?not-?reply|notifications?|alerts?|mailer-daemon|bounce|support|info|news|"
                 r"updates?|hello|team|billing|receipts?|calendar-notification|shipment|tracking|order|reminders?|"
                 r"confirm\w*|account|security|service|digest|notify|automated|mailer|messaging|orders?|auto-?reply|"
                 r"[a-z]*no-?reply|[a-z-]*(confirm|return|messages|news|notifications?))(?=$|[-_.+\d])", re.I)
ESP = re.compile(r"@(e|em|email|mail|mailer|news|info|marketing|messaging|txn|notify)\d*\.", re.I)  # bulk-mail subdomains
VIA = re.compile(r"\bvia\b", re.I)  # "Ana via Gong", "Bob (via Google Docs)": tools, not people
HEADERS = "FROM TO CC SUBJECT DATE MESSAGE-ID LIST-ID LIST-UNSUBSCRIBE PRECEDENCE AUTO-SUBMITTED"


class Book:
    """Names, emails and @domains; lookups forgive nicknames and middle names."""

    def __init__(self):
        self.names, self.mails, self.domains = {}, {}, set()

    def add(self, entry, label=None):
        e = entry.strip()
        if not e or e.startswith("#"):
            return
        if e.startswith("@"):
            self.domains.add(e[1:].lower())
        elif "@" in e:
            self.mails[e.lower()] = label or e
        else:
            w = words(e)
            if len(w) >= 2:
                self.names.setdefault((NICK.get(w[0], w[0]), w[-1]), label or e)

    def load(self, path):
        if os.path.exists(path):
            for line in open(path, encoding="utf-8"):
                self.add(line.split("#")[0] if not line.startswith("#") else line)
        return self

    def find(self, name, addr):
        if addr in self.mails:
            return self.mails[addr]
        if addr.split("@")[-1] in self.domains:
            return addr
        w = words(name)
        if len(w) < 2:
            return None
        first = NICK.get(w[0], w[0])
        return next((self.names[(first, l)] for l in [w[-1]] + w[1:-1] if (first, l) in self.names), None)


def work_contacts():
    book = Book()
    if not os.path.exists(CONNECTIONS):
        return book.load(EXTRA)
    text = open(CONNECTIONS, encoding="utf-8-sig").read().split("\n")
    start = next(i for i, l in enumerate(text) if l.startswith("First Name"))
    for r in csv.DictReader(io.StringIO("\n".join(text[start:]))):
        full = f"{r['First Name']} {r['Last Name']}".strip()
        book.add(full)
        if r.get("Email Address"):
            book.add(r["Email Address"], full)
    return book.load(EXTRA)


class TwoOfMe:
    """Is this name someone in 2 of Me? One cached search per name."""

    def __init__(self):
        self.key = subprocess.run(["security", "find-generic-password", "-s", "2ofme-api", "-w"],
                                  capture_output=True, text=True, check=True).stdout.strip()
        self.cache = json.load(open(LOOKUPS)) if os.path.exists(LOOKUPS) else {}
        self.calls = 0

    def find(self, name):
        w = words(name)
        if len(w) < 2:
            return None
        k = f"{NICK.get(w[0], w[0])} {w[-1]}"
        if k not in self.cache:
            self.cache[k] = self._search(name, k)
            if self.calls % 25 == 0:
                self.save()
        return self.cache[k]

    def _search(self, name, k):
        url = "https://api.get2ofme.com/v1/people?limit=5&query=" + urllib.parse.quote(name)
        while True:
            req = urllib.request.Request(url, headers={"Authorization": f"Bearer {self.key}"})
            try:
                time.sleep(1.05)  # 60 calls/min across all keys
                self.calls += 1
                with urllib.request.urlopen(req, timeout=60) as r:
                    for p in json.load(r).get("people", []):
                        pw = words(p["name"])
                        if len(pw) >= 2 and f"{NICK.get(pw[0], pw[0])} {pw[-1]}" == k:
                            return p["name"]
                    return None
            except urllib.error.HTTPError as e:
                if e.code != 429:
                    raise
                time.sleep(int(e.headers.get("Retry-After", "10")))

    def save(self):
        json.dump(self.cache, open(LOOKUPS, "w"), indent=0)


def excluded():
    book = Book()
    for n in EXCLUDE_PEOPLE:
        book.add(n)
    return book.load(EXCLUDE)


def keychain(account):
    r = subprocess.run(["security", "find-generic-password", "-s", "gmail-imap", "-a", account, "-w"],
                       capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"No app password in Keychain for {account} (service gmail-imap). See the top of this file.")
    return r.stdout.strip().replace(" ", "")


def login(account):
    m = imaplib.IMAP4_SSL("imap.gmail.com")
    m.login(account, keychain(account))
    return m


class ImapSource:
    """App-password access over IMAP (full mailbox access; see docs/gmail.md)."""

    def __init__(self, account):
        self.m = login(account)
        self.m.select('"[Gmail]/All Mail"', readonly=True)

    def headers(self, since):
        _, data = self.m.uid("SEARCH", None, f'SINCE {time.strftime("%d-%b-%Y", time.strptime(since, "%Y-%m-%d"))}')
        uids = data[0].split()
        print(f"{len(uids)} messages since {since}; reading headers…", flush=True)
        for i in range(0, len(uids), 500):
            _, rows = self.m.uid("FETCH", b",".join(uids[i:i + 500]),
                                 f"(X-GM-THRID INTERNALDATE BODY.PEEK[HEADER.FIELDS ({HEADERS})])")
            for row in rows:
                if isinstance(row, tuple):
                    meta = row[0].decode()
                    uid = re.search(r"UID (\d+)", meta).group(1)
                    yield (uid, re.search(r"X-GM-THRID (\d+)", meta).group(1), int(uid),
                           re.search(r'INTERNALDATE "([^"]+)"', meta).group(1), row[1])
            print(f"  {min(i + 500, len(uids))}/{len(uids)}", end="\r", flush=True)
        print()

    def raw(self, id):
        _, row = self.m.uid("FETCH", id, "(BODY.PEEK[])")
        return row[0][1]


class MboxSource:
    """A Google Takeout mbox, read locally: for the one-time backfill, with no Gmail read quota.
    Takeout keeps Gmail's thread id in X-GM-THRID, so threads group the same way as over the API."""

    def __init__(self, path):
        import mailbox
        self.box = mailbox.mbox(path, create=False)
        self.skipped = 0

    def headers(self, since):
        cut = time.mktime(time.strptime(since, "%Y-%m-%d"))
        keys = self.box.keys()
        print(f"{len(keys)} messages in the Takeout file; reading headers…", flush=True)
        for n, k in enumerate(keys, 1):
            raw = self.box.get_bytes(k)
            hdr = raw.split(b"\r\n\r\n", 1)[0] if b"\r\n\r\n" in raw[:65536] else raw.split(b"\n\n", 1)[0]
            msg = email.message_from_bytes(hdr)
            labels = {l.strip().lower() for l in (msg.get("X-Gmail-Labels") or "").split(",")}
            if labels & {"spam", "trash", "chat"}:  # Takeout's "All mail" includes these
                self.skipped += 1
                continue
            try:
                when = email.utils.parsedate_to_datetime(msg.get("Date")).timestamp()
            except Exception:
                continue
            if when >= cut:
                thrid = (msg.get("X-GM-THRID") or "").strip()
                # decimal here, hex over the API: hex keeps one thread map for the backfill and the daily runs
                thrid = format(int(thrid), "x") if thrid.isdigit() else (msg.get("Message-ID") or str(k)).strip()
                yield (str(k), thrid, int(when),
                       time.strftime("%d-%b-%Y %H:%M:%S +0000", time.gmtime(when)), hdr)
            if n % 5000 == 0:
                print(f"  {n}/{len(keys)}", end="\r", flush=True)
        print(f"\nskipped {self.skipped} spam, trash and chat messages")

    def raw(self, id):
        return self.box.get_bytes(int(id))


class ApiSource:
    """Google sign-in with read-only access (gmail.readonly)."""

    def __init__(self, account):
        self.acct = account
        gmail_oauth.token(account, "read")

    def _meta(self, id):
        r = gmail_oauth.call(self.acct, "read", f"/messages/{id}",
                             {"format": "metadata", "metadataHeaders": HEADERS.split()})
        hdr = "".join(f"{h['name']}: {h['value']}\r\n" for h in r["payload"].get("headers", []))
        ms = int(r["internalDate"])
        return (id, r["threadId"], ms, time.strftime("%d-%b-%Y %H:%M:%S +0000", time.gmtime(ms / 1000)),
                hdr.encode("utf-8", "replace"))

    def headers(self, since):
        ids, page = [], None
        while True:
            r = gmail_oauth.call(self.acct, "read", "/messages",
                                 {"q": f"after:{since.replace('-', '/')}", "maxResults": 500, **({"pageToken": page} if page else {})})
            ids += [m["id"] for m in r.get("messages", [])]
            page = r.get("nextPageToken")
            if not page:
                break
        print(f"{len(ids)} messages since {since}; reading headers…", flush=True)
        with ThreadPoolExecutor(4) as pool:  # 8 at once got rate-limited on ~4,000 messages
            for n, row in enumerate(pool.map(self._meta, ids), 1):
                yield row
                if n % 500 == 0:
                    print(f"  {n}/{len(ids)}", end="\r", flush=True)
        print()

    def raw(self, id):
        r = gmail_oauth.call(self.acct, "read", f"/messages/{id}", {"format": "raw"})
        return base64.urlsafe_b64decode(r["raw"] + "=" * (-len(r["raw"]) % 4))


class ImapDest:
    def __init__(self, account):
        self.m = login(account)

    def add(self, raw, m):
        # your own messages go to Sent Mail so the shared account reads them as sent
        box = '"[Gmail]/Sent Mail"' if m["mine"] else "INBOX"
        typ, resp = self.m.append(box, r"(\Seen)", f'"{m["date"]}"', raw)
        if typ != "OK":
            sys.exit(f"APPEND failed for {m['mid']}: {resp}")
        return {}

    def check(self, m):
        self.m.select('"[Gmail]/All Mail"', readonly=True)
        _, d = self.m.uid("SEARCH", None, "HEADER", "Message-ID", m["mid"])
        found = d[0].split()
        if not found:
            return None
        _, r = self.m.uid("FETCH", found[0], "(X-GM-LABELS X-GM-THRID)")
        return (r[0].decode() if isinstance(r[0], bytes) else r[0][0].decode())[-90:]


class ApiDest:
    """Google sign-in with add-only access (gmail.insert): it can't read the mailbox,
    so the check uses what Gmail answered when each message went in."""

    def __init__(self, account):
        self.acct = account
        gmail_oauth.token(account, "insert")
        self.answers = {}
        # source thread -> shared-account thread: Gmail doesn't thread inserted messages on its own,
        # and later runs add replies to threads copied earlier, so this is kept on disk
        self.threads = json.load(open(THREAD_MAP)) if os.path.exists(THREAD_MAP) else {}

    def add(self, raw, m):
        boundary = "sieve" + base64.b16encode(os.urandom(8)).decode()
        meta = {"labelIds": ["SENT"] if m["mine"] else ["INBOX"]}
        if m["thread"] in self.threads:
            meta["threadId"] = self.threads[m["thread"]]
        meta = json.dumps(meta)
        body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n"
                f"--{boundary}\r\nContent-Type: message/rfc822\r\n\r\n").encode() + raw + f"\r\n--{boundary}--".encode()
        r = gmail_oauth.call(self.acct, "insert", "", {"uploadType": "multipart", "internalDateSource": "dateHeader"},
                             body=body, headers={"Content-Type": f"multipart/related; boundary={boundary}"},
                             url="https://gmail.googleapis.com/upload/gmail/v1/users/me/messages")
        self.answers[m["mid"]] = r
        if m["thread"] not in self.threads:
            self.threads[m["thread"]] = r["threadId"]
            json.dump(self.threads, open(THREAD_MAP, "w"), indent=0)
        return r

    def check(self, m):
        r = self.answers.get(m["mid"])
        return f"thread {r['threadId']} labels {r.get('labelIds')}" if r else None


def dec(s):
    try:
        return str(make_header(decode_header(s or "")))
    except Exception:
        return s or ""


def people(msg, me):
    out = []
    for h in ("From", "To", "Cc"):
        for name, addr in email.utils.getaddresses([dec(v) for v in msg.get_all(h, [])]):
            addr = addr.lower()
            if addr and addr not in me:
                out.append((name, addr))
    return out


def bulk(msg, me):
    if msg.get("List-Id") or msg.get("List-Unsubscribe") or msg.get("Auto-Submitted", "no").lower() != "no":
        return True
    if (msg.get("Precedence") or "").lower() in ("bulk", "list", "junk"):
        return True
    _, addr = email.utils.parseaddr(dec(msg.get("From")))
    addr = addr.lower()
    return addr not in me and (bool(BOT.match(addr.split("@")[0])) or bool(ESP.search(addr)))


def body_text(raw):
    parts = []
    for p in email.message_from_bytes(raw).walk():
        if p.get_content_type() == "text/plain" and not p.get_filename():
            try:
                parts.append(p.get_payload(decode=True).decode(p.get_content_charset() or "utf-8", "replace"))
            except Exception:
                pass
    return "\n".join(parts)


QUOTE_START = re.compile(r"^(On .{5,200} wrote:|-{2,} ?(Original|Forwarded) Message ?-{2,}|From: .+)$", re.M)
PIN = re.compile(r"\bpin\b\W{0,4}(is|number|code|#)?\W{0,4}\d{4,}", re.I)


def own_text(text):
    """A reply's new text only: quoted history was checked in its own message."""
    m = QUOTE_START.search(text)
    text = text[:m.start()] if m else text
    return "\n".join(l for l in text.splitlines() if not l.lstrip().startswith(">"))


def sensitive(text):
    for rx, why in PATTERNS:
        m = rx.search(text)
        # "pin" alone is usually a map pin; a PIN comes with digits
        if m and not (why == "credential" and m.group(0).lower() == "pin" and not PIN.search(text)):
            return why
    return None


def scan(src, since, me, work, out, twoofme):
    threads = {}
    for id, thread, order, date, header in src.headers(since):
        msg = email.message_from_bytes(header)
        threads.setdefault(thread, []).append({
            "uid": id, "thread": thread, "order": order, "date": date,
            "mid": (msg.get("Message-ID") or f"id-{id}").strip(),
            "subject": dec(msg.get("Subject")), "people": people(msg, me), "bulk": bulk(msg, me),
            "mine": email.utils.parseaddr(dec(msg.get("From")))[1].lower() in me,
            "from_name": email.utils.parseaddr(dec(msg.get("From")))[0]})
    keep, review, why = {}, {}, {"bulk/automated": 0, "excluded": 0}
    pending = []
    # your own name, learned from mail you sent, marks you at any other address too
    def key(name):
        w = words(name)
        return (NICK.get(w[0], w[0]), w[-1]) if len(w) >= 2 else None
    mine = {key(m["from_name"]) for ms in threads.values() for m in ms if m["mine"]} - {None}
    # and any address that sends under your name is yours too (e.g. a work or consulting address)
    my_addrs = {a for ms in threads.values() for m in ms for n, a in m["people"] if key(dec(n)) in mine}
    # calendar guests usually come as bare emails; save the names mail shows for them
    seen = json.load(open(ADDRESS_NAMES)) if os.path.exists(ADDRESS_NAMES) else {"names": {}, "mine": []}
    for ms in threads.values():
        for m in ms:
            for n, a in m["people"]:
                if len(words(dec(n))) >= 2 and "@" not in dec(n):
                    seen["names"][a] = dec(n)
    listed = {l.split("#")[0].strip().lower() for l in open(MY_ADDRESSES)} - {""} if os.path.exists(MY_ADDRESSES) else set()
    seen["mine"] = sorted(set(seen["mine"]) | my_addrs | listed)
    json.dump(seen, open(ADDRESS_NAMES, "w"), indent=0)
    for thrid, msgs in threads.items():
        everyone = [(dec(n), a) for m in msgs for n, a in m["people"]
                    if key(dec(n)) not in mine and a not in my_addrs and not VIA.search(dec(n))]
        if any(m["bulk"] for m in msgs) or not everyone:
            why["bulk/automated"] += 1
        elif any(out.find(n, a) for n, a in everyone):
            why["excluded"] += 1
        elif hits := sorted({h for n, a in everyone if (h := work.find(n, a)) and key(h) not in mine}):
            keep[thrid] = {"msgs": msgs, "who": hits}
        else:
            pending.append((thrid, msgs, everyone))
    names = {n for _, _, ev in pending for n, _ in ev if len(words(n)) >= 2}
    print(f"{len(pending)} threads need a 2 of Me lookup ({len(names)} names; cached ones are free)", flush=True)
    for thrid, msgs, everyone in pending:
        hits = sorted({h for n, _ in everyone if (h := twoofme.find(n))})
        if hits:
            keep[thrid] = {"msgs": msgs, "who": hits}
        else:
            review[thrid] = {"msgs": msgs, "who": sorted({f"{n} <{a}>" if n else a for n, a in everyone})}
    twoofme.save()
    return threads, keep, review, why


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2020-01-01")
    ap.add_argument("--limit", type=int, help="copy at most N threads (for a first test)")
    ap.add_argument("--test", type=int, help="pick N recent threads that include mail you sent, copy them, and verify")
    ap.add_argument("--for-real", action="store_true")
    ap.add_argument("--auth", choices=["oauth", "imap"], default="oauth",
                    help="oauth: Google sign-in with narrow access (default). imap: app passwords")
    ap.add_argument("--mbox", help="read from a Google Takeout .mbox instead of Gmail (one-time backfill)")
    a = ap.parse_args()
    source, dest = os.environ.get("GMAIL_SOURCE", "").lower(), os.environ.get("GMAIL_DEST", "").lower()
    if not source or (a.for_real and not dest):
        sys.exit("Set GMAIL_SOURCE (and GMAIL_DEST for --for-real). See the top of this file.")
    me = {source, dest} - {""}

    work, out = work_contacts(), excluded()
    src = MboxSource(a.mbox) if a.mbox else (ApiSource if a.auth == "oauth" else ImapSource)(source)
    threads, keep, review, why = scan(src, a.since, me, work, out, TwoOfMe())
    with open(REVIEW, "w") as f:
        f.write("date\tmsgs\tsubject\tpeople (add to work_contacts_extra.txt or exclude.txt)\n")
        for _, t in sorted(review.items(), key=lambda kv: -max(m["order"] for m in kv[1]["msgs"])):
            m0 = t["msgs"][0]
            f.write(f"{m0['date'][:11]}\t{len(t['msgs'])}\t{m0['subject'][:80]}\t{'; '.join(t['who'])}\n")
    picked = sorted(keep.items(), key=lambda kv: max(m["order"] for m in kv[1]["msgs"]), reverse=True)
    if a.test:
        done0 = set(json.load(open(STATE))) if os.path.exists(STATE) else set()
        both = [kv for kv in picked if any(m["mine"] for m in kv[1]["msgs"]) and not all(m["mine"] for m in kv[1]["msgs"])
                and any(m["mid"] not in done0 for m in kv[1]["msgs"])]  # threads not copied yet
        picked = both[:a.test]
        a.for_real = True
    elif a.limit:
        picked = picked[:a.limit]

    with open(REPORT, "w") as f:
        for _, t in picked:
            m0 = t["msgs"][0]
            f.write(f"{m0['date'][:11]}  {len(t['msgs']):3d} msgs  {m0['subject'][:80]}  [{'; '.join(t['who'])}]\n")
    print(f"threads read {len(threads)}, keep {len(keep)} "
          f"({sum(len(t['msgs']) for _, t in picked)} msgs in the {len(picked)} picked)")
    print(f"threads waiting for your review: {len(review)} -> {REVIEW}")
    print("threads skipped:", why)
    print("report:", REPORT)
    if not a.for_real:
        print("dry run: nothing copied. Subject/body sensitive checks run during the copy.")
        return

    done = set(json.load(open(STATE))) if os.path.exists(STATE) else set()
    dst = (ApiDest if a.auth == "oauth" else ImapDest)(dest)
    copied, dropped = 0, {}
    for _, t in picked:
        for m in t["msgs"]:
            if m["mid"] in done:
                continue
            raw = src.raw(m["uid"])
            hit = sensitive(m["subject"]) or sensitive(own_text(body_text(raw)))
            if hit:
                dropped[hit] = dropped.get(hit, 0) + 1
                continue  # not marked done, so a rule change gets another look
            dst.add(raw, m)
            copied += 1
            done.add(m["mid"])
        json.dump(sorted(done), open(STATE, "w"))
    print(f"copied {copied} messages; dropped as sensitive: {dropped}")
    if a.test:
        for _, t in picked:
            print("\n" + t["msgs"][0]["subject"][:70], "|", "; ".join(t["who"]))
            for m in t["msgs"]:
                where = dst.check(m)
                print(f"  {'sent' if m['mine'] else 'recv'} {m['date'][:11]} {'OK ' if where else 'MISSING'} {where or ''}")


if __name__ == "__main__":
    main()
