# Texts (iMessage)

Sieve reads your Messages history on your Mac, keeps chats where everyone else is a work contact, and uploads them to 2 of Me's conversations API.

This is stricter than email: a chat only goes if **every** other person in it is known. Group chats with one stranger stay home.

## Setup

1. Give your terminal app Full Disk Access, so it can read Messages: **System Settings → Privacy & Security → Full Disk Access** → turn on Terminal (or iTerm, or whichever app you use). Quit and reopen it.
2. Save your 2 of Me API key (from app.get2ofme.com/integrations/api) in Keychain. It asks you to paste it:

```bash
security add-generic-password -U -s 2ofme-api -a 2ofme -w
```

## Export, filter, check, send

Pick a working folder outside the repo, e.g. `~/sieve-texts`:

```bash
python3 imessage_export.py ~/sieve-texts
```

This reads `chat.db` and your Contacts, read-only, and writes `chats.json`. Nothing is sent.

```bash
python3 imessage_filter.py ~/sieve-texts
```

This writes `upload.json` and `filter_report.txt`, which lists every chat kept and how many messages were dropped as sensitive. Read it.

```bash
python3 imessage_upload.py ~/sieve-texts
```

2 of Me checks everything and saves nothing. When the check is clean:

```bash
python3 imessage_upload.py ~/sieve-texts --for-real
```

## Things to know

- **Phone numbers have to be on the person in 2 of Me.** Texts attach by phone number. A number 2 of Me doesn't know becomes a new person named by the number. Add the number to the right person in 2 of Me first, or merge the number-only person into them afterward.
- **Who counts as a contact:** a chat goes only if every other person in it is already in 2 of Me, looked up by name and cached. Add `--linkedin` to use a `linkedin_names.json` list instead. Anyone in `exclude.txt` keeps the whole chat out.
- **The filter drops single messages** that look like codes, passwords, IDs, account numbers, money transfers, health or legal topics. A chat still goes; that message doesn't.
