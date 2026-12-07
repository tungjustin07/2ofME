# The 3 lists that decide what goes

Every channel uses the same rules, so you set them up once.

## 1. Who counts as a work contact

Sieve checks these in order and stops at the first match:

1. **Your CRM.** If the person is already in 2 of Me, they count. 2 of Me's LinkedIn sync keeps this current for you, so it's the main source. Sieve asks once per name and caches the answer in `twoofme_lookup_cache.json`.
2. **Your LinkedIn export** (optional, faster). Put LinkedIn's `Connections.csv` next to the scripts (or point `SIEVE_CONNECTIONS` at it). Anyone on it counts. It goes stale, which is fine, because step 1 catches newer connections.
3. **`work_contacts_extra.txt`**, which you edit. One per line:

```text
dana@acme.com        one address
@acme.com            everyone at that domain
Dana Whitfield       by name (Rob matches Robert, Katie matches Katherine)
```

Nicknames and middle names are handled. "Rob Kelly" matches "Robert J. Kelly".

> **Why is the first run slow?** 2 of Me's API can only search people by name, 60 searches a minute. A few years of email can mean a few thousand names, so the first run takes an hour or more. Later runs only look up new names. A bulk "list everyone" endpoint would make this instant, and we've asked 2 of Me for one.

## 2. Who never goes: `exclude.txt`

Same formats as above. This list wins over everything. If anyone on a thread, chat or meeting is on it, the whole thing is skipped.

```text
# family
Pat Lee
@ourfamily.net
# doctor, therapist, lawyer, landlord
frontdesk@clinic.example
```

Contact names work too ("Mom", "My iPad"): a text chat with any of them stays home, 1:1 or group. Start from `exclude.example.txt`.

## 3. The review queue

Real people Sieve doesn't know yet don't get sent, and they don't get thrown away either. Each channel writes them to a file you can open in Numbers or Excel:

| Channel | File |
|---|---|
| Gmail | `review_queue.tsv` |
| Calendar | `calendar_review.tsv` |

For each row, either:

- add the person (or their `@domain`) to `work_contacts_extra.txt`, so their threads go next run, or
- add them to `exclude.txt`, so they never come up again, or
- leave them. They stay in the queue and nothing is sent.

Then rerun the channel. Anything you approved goes out; nothing gets sent twice.

## What gets skipped without asking

- **Automated mail**: anything with an unsubscribe header or mailing-list tag, and senders like `noreply@`, `orders@`, `auto-confirm@`, `notifications@`, or bulk-mail domains like `email.brand.com`.
- **Tool relays**: "Dana via Gong", "Sam (via Google Docs)".
- **You**: Sieve learns your name from mail you sent, so you at any other address (a work or consulting address) isn't treated as a contact.
- **Sensitive messages** inside a thread that's otherwise going: codes, passwords, PINs, account and card numbers, IDs, money transfers, health and legal words. Only that one message is dropped. Quoted replies aren't rechecked, so one sensitive word early on doesn't sink the whole thread.

The patterns live in `SENSITIVE` in `imessage_filter.py`, and every channel uses them. To drop any message that mentions a particular word or name, add it to `sensitive_words.txt` (see `sensitive_words.example.txt`).
