# Security

Sieve's job is to keep things away from a third party, so here's exactly what it can touch.

## What runs where

All reading and filtering happens on your Mac. Sieve only talks to:

- **Google**, to read your mail and calendar and to add messages to the shared account
- **Your Supabase project**, read-only, if you use it for recordings
- **2 of Me's API**, to look up names and to send meetings and texts

## Access, account by account

| What | Access | How to take it back |
|---|---|---|
| Main Google account | Read Gmail, read Calendar (Google sign-in) | myaccount.google.com/connections → sieve → remove. Then `python3 gmail_oauth.py signout you@gmail.com` |
| Shared Google account | Add messages only; can't read it | Same, on the shared account |
| 2 of Me | Your API key | Delete it at app.get2ofme.com/integrations/api |
| Supabase | Service key, used read-only | Rotate it in the Supabase dashboard |

Sieve checks which account you actually signed into and won't save a sign-in for the wrong one.

## Where secrets live

In the macOS Keychain: Google sign-ins under `gmail-oauth`, app passwords (if you use them) under `gmail-imap`, and the 2 of Me key under `2ofme-api`. The Keychain is encrypted and unlocks with your Mac login. Nothing secret is written to the repo folder.

## Google sign-in vs app passwords

Google sign-in is the default because it's narrower. A read-only sign-in can't send or delete, and you can see and revoke it in your Google account.

An app password opens the whole mailbox, sending and deleting included, until you revoke it. If you use one, revoke it at myaccount.google.com/apppasswords when you're done with a big copy and make a new one when you need it again.

## Before you publish your fork

- Keep `exclude.txt`, `work_contacts_extra.txt`, every `*.tsv`, `*_report.txt`, `*_state.json` and `*_cache.json` out of git. `.gitignore` already does.
- Keep your lists in `exclude.txt`, `work_contacts_extra.txt`, `my_addresses.txt` and `sensitive_words.txt`. All of them are gitignored.
- Rotate any key that ever sat in a file you committed.
