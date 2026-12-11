"""Filter chats.json before anything goes to 2 of Me.

Chat rules: keep a chat only if every other person in it is a saved contact
(drops short codes, unknown numbers, spam, delivery and bank texts), nobody in
it is excluded (exclude.txt: family, your own other devices), and every other person is
already in 2 of Me (or, with --linkedin, on the LinkedIn name list).
Message rules: drop any message that looks like a code, credential, ID or
account number, or mentions health, money transfers or legal matters.

Usage: imessage_filter.py <dir with chats.json> [--linkedin] [--since YYYY-MM-DD]   -> writes upload.json + filter_report.txt
"""
import json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))


def _lines(name):
    """Non-comment lines of one of your private list files next to this script (see *.example.txt)."""
    path = os.path.join(HERE, name)
    if not os.path.exists(path):
        return []
    return [l.split("#")[0].strip() for l in open(path, encoding="utf-8") if l.split("#")[0].strip()]


# Names in exclude.txt (family, your own other devices...) keep a chat out, 1:1 or group,
# on every channel. Exact contact names, so "Mom" or "My iPad" work too.
EXCLUDE_PEOPLE = {l for l in _lines("exclude.txt") if "@" not in l}

# A chat goes only if every other person in it is already in 2 of Me
# (or, with --linkedin, matches a first + last name in linkedin_names.json),
# allowing common nicknames.
NICK = {"rob": "robert", "bob": "robert", "matt": "matthew", "nate": "nathan", "mike": "michael",
        "jon": "jonathan", "andy": "andrew", "drew": "andrew", "chris": "christopher", "dan": "daniel",
        "danny": "daniel", "will": "william", "bill": "william", "tom": "thomas", "steve": "steven",
        "alex": "alexander", "ben": "benjamin", "sam": "samuel", "tim": "timothy", "jim": "james",
        "joe": "joseph", "katie": "katherine", "kate": "katherine", "liz": "elizabeth", "jen": "jennifer",
        "jenn": "jennifer", "nick": "nicholas", "pat": "patrick", "rick": "richard", "ken": "kenneth",
        "greg": "gregory", "jeff": "jeffrey", "tony": "anthony", "vicky": "victoria", "abby": "abigail"}


def words(s):
    return re.sub(r"[^a-z ]", " ", s.lower()).split()


def linkedin_index(d):
    idx = {}
    for first, last in json.load(open(os.path.join(d, "linkedin_names.json"))):
        f, l = words(first), words(last)
        if f and l:
            idx.setdefault((NICK.get(f[0], f[0]), l[-1]), " ".join([first, last]))
    return idx


def on_linkedin(name, idx):
    w = words(name)
    if len(w) < 2:
        return None
    first = NICK.get(w[0], w[0])
    for last in [w[-1]] + w[1:-1]:
        if (first, last) in idx:
            return idx[(first, last)]
    return None

SENSITIVE = [
    (r"\b(verification|security|login|one[- ]time|access|auth\w*)\s+code\b", "code"),
    (r"\bcode( is|:)\s*\w+", "code"),
    (r"\b\d{6}\b.*\b(code|verify)\b|\b(code|verify)\b.*\b\d{6}\b", "code"),
    (r"\b(password|passcode|passwd|pin|login|username|wifi pw|wi-fi password)\b", "credential"),
    (r"\b\d{3}-\d{2}-\d{4}\b", "ssn"),
    (r"\b(ssn|social security|passport|driver'?s licen[cs]e|license number)\b", "id"),
    (r"\b(?:\d[ -]?){13,19}\b", "card/account number"),
    (r"\b(routing|account|acct)\s*(number|no\.?|#)", "account"),
    (r"\b(venmo|zelle|wire|paypal|bank|credit card|debit card|card number|cvv)\b", "money"),
    (r"\b(doctor|dr\.|hospital|clinic|diagnos\w*|prescription|meds?|medication|therap(y|ist)|"
     r"pregnan\w*|ob-?gyn|biopsy|surgery|er visit|urgent care|mri|ct scan|blood test|"
     r"lab results|covid test|tested positive|miscarriage|fertility|ivf)\b", "health"),
    (r"\b(lawyer|attorney|lawsuit|divorce|custody|subpoena|settlement)\b", "legal"),
    (r"\b(tax return|w-?2|1099|salary|offer letter|comp package)\b", "finances"),
]
# words that make a single message private wherever they appear (e.g. a partner's name): sensitive_words.txt
SENSITIVE += [(r"\b" + re.escape(w) + r"\b", f"mentions {w}") for w in _lines("sensitive_words.txt")]
PATTERNS = [(re.compile(p, re.I), why) for p, why in SENSITIVE]


def label(ch):
    return ch["display_name"] or ", ".join(n or p for n, p in zip(ch["names"], ch["people"]))


def main():
    d = sys.argv[1]
    use_linkedin = "--linkedin" in sys.argv
    chats = json.load(open(os.path.join(d, "chats.json")))
    # daily runs: only messages on or after this date; 2 of Me skips ones it already has
    since = sys.argv[sys.argv.index("--since") + 1] if "--since" in sys.argv else ""
    if since:
        for ch in chats:
            ch["messages"] = [m for m in ch["messages"] if m["at"][:10] >= since]
        chats = [ch for ch in chats if ch["messages"]]
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from gmail_work_copy import TwoOfMe, excluded
    out = excluded()  # family + exclude.txt, the same list email and calendar use
    if use_linkedin:
        idx = linkedin_index(d)
        find = lambda n: on_linkedin(n, idx)
    else:
        tm = TwoOfMe()
        find = tm.find
    src = "LinkedIn" if use_linkedin else "2 of Me"
    keep, report, dropped_why = [], [], {}
    skipped = {"not all contacts": 0, f"not all in {src}": 0, "excluded by name": 0, "too many people": 0}
    for ch in chats:
        if not ch["people"] or not all(ch["names"]):
            skipped["not all contacts"] += 1
            continue
        # exclusions first, so family never even gets looked up
        if any(n in EXCLUDE_PEOPLE or out.find(n, p) for n, p in zip(ch["names"], ch["people"])):
            skipped["excluded by name"] += 1
            report.append(f"EXCLUDED  {label(ch)} ({len(ch['messages'])} msgs)")
            continue
        if len(ch["people"]) > 8:
            skipped["too many people"] += 1
            continue
        matches = [find(n) for n in ch["names"]]
        if not all(matches):
            skipped[f"not all in {src}"] += 1
            continue
        ch["linkedin"] = matches
        msgs, n_drop = [], 0
        for m in ch["messages"]:
            hit = next((why for rx, why in PATTERNS if rx.search(m["text"])), None)
            if hit:
                n_drop += 1
                dropped_why[hit] = dropped_why.get(hit, 0) + 1
                continue
            if m["from"] != "me" and m["from"] not in ch["people"]:
                continue
            msgs.append({"from": m["from"], "at": m["at"], "text": m["text"][:20000]})
        if not msgs:
            continue
        keep.append({"channel": "text", "people": ch["people"], "chat_id": ch["chat_id"][:200],
                     "messages": msgs[-5000:]})
        report.append(f"KEEP {len(msgs):5d} msgs, dropped {n_drop:3d}  {label(ch)}  [{src}: {'; '.join(ch['linkedin'])}]")
    if not use_linkedin:
        tm.save()
    json.dump(keep, open(os.path.join(d, "upload.json"), "w"), ensure_ascii=False)
    with open(os.path.join(d, "filter_report.txt"), "w") as f:
        f.write("\n".join(sorted(report, key=lambda s: s[5:].strip())))
    print(f"keep {len(keep)} chats, {sum(len(c['messages']) for c in keep)} messages")
    print("chats skipped:", skipped)
    print("messages dropped by rule:", dropped_why)


if __name__ == "__main__":
    main()
