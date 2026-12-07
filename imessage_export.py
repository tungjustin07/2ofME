"""Read iMessage chats from this Mac and shape them for 2 of Me's POST /v1/conversations.

Read-only: opens chat.db and the Contacts database with sqlite's read-only mode.
Writes chats.json (every chat, with contact names and messages) to the folder
given as the first argument. Nothing is sent anywhere.
"""
import glob, json, os, re, sqlite3, sys
from datetime import datetime, timezone, timedelta

OUT = sys.argv[1]
HOME = os.path.expanduser("~")
APPLE_EPOCH = datetime(2001, 1, 1, tzinfo=timezone.utc)
LOCAL_TZ = datetime.now().astimezone().tzinfo


def ro(path):
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def norm(h):
    h = h.strip().lower()
    if "@" in h:
        return h
    d = re.sub(r"\D", "", h)
    return d[-10:] if len(d) >= 10 else d


def load_contacts():
    names = {}
    for db in glob.glob(f"{HOME}/Library/Application Support/AddressBook/Sources/*/AddressBook-v22.abcddb"):
        c = ro(db)
        recs = {pk: " ".join(x for x in (f, l) if x) or (o or "")
                for pk, f, l, o in c.execute("select Z_PK, ZFIRSTNAME, ZLASTNAME, ZORGANIZATION from ZABCDRECORD")}
        for owner, num in c.execute("select ZOWNER, ZFULLNUMBER from ZABCDPHONENUMBER"):
            if num and recs.get(owner):
                names[norm(num)] = recs[owner]
        for owner, addr in c.execute("select ZOWNER, ZADDRESS from ZABCDEMAILADDRESS"):
            if addr and recs.get(owner):
                names[norm(addr)] = recs[owner]
    return names


def decode_body(blob):
    # attributedBody is a typedstream; the plain text follows the NSString class
    # marker as a length-prefixed UTF-8 string.
    if not blob:
        return None
    i = blob.find(b"NSString")
    if i < 0:
        return None
    i = blob.find(b"+", i)
    if i < 0:
        return None
    i += 1
    n = blob[i]
    i += 1
    if n == 0x81:
        n = int.from_bytes(blob[i:i + 2], "little"); i += 2
    elif n == 0x82:
        n = int.from_bytes(blob[i:i + 4], "little"); i += 4
    return blob[i:i + n].decode("utf-8", "replace")


def main():
    names = load_contacts()
    db = ro(f"{HOME}/Library/Messages/chat.db")
    handles = {rid: hid for rid, hid in db.execute("select ROWID, id from handle")}
    chats = {}
    for cid, guid, style, display in db.execute("select ROWID, guid, style, display_name from chat"):
        people = [handles[h] for (h,) in db.execute(
            "select handle_id from chat_handle_join where chat_id=?", (cid,)) if h in handles]
        chats[cid] = {"chat_id": guid, "group": style == 43, "display_name": display or "",
                      "people": people,
                      "names": [names.get(norm(p), "") for p in people],
                      "messages": []}
    q = """select cmj.chat_id, m.is_from_me, m.handle_id, m.date, m.text, m.attributedBody
           from message m join chat_message_join cmj on cmj.message_id = m.ROWID
           where m.associated_message_type = 0"""
    for cid, from_me, hid, date, text, body in db.execute(q):
        if cid not in chats:
            continue
        t = text or decode_body(body)
        if not t:
            continue
        t = t.replace("￼", "").strip()
        if not t:
            continue
        secs = date / 1e9 if date > 1e12 else date
        # astimezone() with no zone picks each date's own offset, so PDT dates get -07:00
        at = (APPLE_EPOCH + timedelta(seconds=secs)).astimezone().isoformat(timespec="seconds")
        sender = "me" if from_me else handles.get(hid, "")
        chats[cid]["messages"].append({"from": sender, "at": at, "text": t})
    out = [c for c in chats.values() if c["messages"]]
    json.dump(out, open(os.path.join(OUT, "chats.json"), "w"), ensure_ascii=False)
    print(f"{len(out)} chats with text, {sum(len(c['messages']) for c in out)} messages, "
          f"{len(names)} contact handles")


if __name__ == "__main__":
    main()
