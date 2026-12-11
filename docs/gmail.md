# Gmail

Sieve copies your work email threads into a second Gmail account, and your CRM syncs that account instead of your real one. The CRM never sees your main inbox.

Each message is copied byte for byte with its original sender, recipients and date. Your replies land in the shared account's Sent folder, everyone else's in its inbox, and Gmail threads them back together.

> **Why not just forward?** A forwarded email is a new message from you. The CRM would see thousands of emails from you to yourself and link none of them to the real people.

About 30 minutes the first time, mostly Google setup.

## Step 1. Make the shared account

Create a new Gmail account, e.g. `you.shared@gmail.com`. Turn on 2-step verification for it (myaccount.google.com/signinoptions/two-step-verification). Google asks for this before it lets any app connect.

## Step 2. Create a Google sign-in for Sieve (once, about 15 minutes)

Sieve signs in with Google's own sign-in screen and asks for the least access that works:

| Account | Access Sieve asks for | What that means |
|---|---|---|
| Your main account | Read Gmail, read Calendar | Can't send, delete or change anything |
| The shared account | Add messages; add events to its own calendar | Can't read its mail |

Google needs to know about Sieve first. Signed into your **main** account:

1. Go to [console.cloud.google.com](https://console.cloud.google.com) and create a project. Call it `sieve`.
2. **APIs & Services → Library**: enable **Gmail API** and **Google Calendar API**.
3. **APIs & Services → OAuth consent screen**: choose **External**, name the app `sieve`, and add your email as the support and developer contact.
   - Under **Test users**, add **both** addresses: your main one and the shared one.
4. **APIs & Services → Credentials → Create credentials → OAuth client ID**. Type: **Desktop app**. Name: `sieve`.
5. Download the JSON and move it into place:

```bash
mkdir -p ~/.config/sieve
```

```bash
mv ~/Downloads/client_secret_*.json ~/.config/sieve/google_client.json
```

If you have older `client_secret_*.json` files in Downloads, move the new one by its full name instead.

> New projects start in "Testing" mode. In Testing, Google expires the sign-in 7 days after you grant it, so you'd redo step 3 every week. When it's due, a run stops with `invalid_grant`.
>
> To stop the weekly sign-in, publish the app (optional, about 5 minutes):
>
> 1. **Google Auth Platform → Branding**: fill in the app name, support email and developer contact. Publishing also needs a home page and a privacy policy link. Your fork's GitHub page and its `docs/security.md` work. Add `github.com` under **Authorized domains**. Leave the logo empty: a logo needs brand verification.
> 2. **Google Auth Platform → Audience → Publish app**.
> 3. Redo step 3 for both accounts. Sign-ins made while the app was in Testing still expire after 7 days.
>
> You don't need Google's verification for an app only you use. Google allows apps with fewer than 100 users to skip it, so the sign-in shows a "Google hasn't verified this app" warning: click through it. Sieve asks for the same access either way. Google's docs tie the 7-day expiry to Testing only, so a published sign-in should last until you revoke it, change your Google password or leave it unused for 6 months. Revoke it any time at myaccount.google.com/connections.

## Step 3. Sign in both accounts

Sign in your main account with read access:

```bash
python3 gmail_oauth.py signin you@gmail.com read
```

Your browser opens. Pick your **main** account, then tick every box on the permissions screen.

Then sign in the shared account with add-only access:

```bash
python3 gmail_oauth.py signin you.shared@gmail.com insert
```

Pick the **shared** account this time. If you pick the wrong account, Sieve refuses to save anything and tells you, so you can just run it again.

## Step 4. Set the two addresses

```bash
export GMAIL_SOURCE=you@gmail.com GMAIL_DEST=you.shared@gmail.com
```

This lasts for the current terminal tab only. Open a new tab and you'll need to run it again.

## Step 5. Dry run

```bash
python3 gmail_work_copy.py --since 2026-09-01
```

Start with a few months. Nothing is copied. You get:

- `gmail_copy_report.txt`: every thread that would be copied, and which contact it matched on
- `review_queue.tsv`: threads with people Sieve doesn't know yet ([what to do with it](lists.md#3-the-review-queue))
- counts of what was skipped as automated or excluded

Read the report. If a thread shouldn't be there, add someone to `exclude.txt` and run it again.

## Step 6. Test with 5 threads

```bash
python3 gmail_work_copy.py --since 2026-09-01 --test 5
```

This copies 5 recent threads that include your replies, then lists every message with whether it landed, its labels and its thread. Open the shared account in Gmail and look at them.

## Step 7. Connect the shared account to your CRM

In 2 of Me: **Integrations → Google → Connect**, and sign in as the **shared** account.

Check 2 or 3 of the people from the test threads. Their emails should show up under them, and your replies should show as yours.

## Step 8. Copy everything

When this is done, do the same for meetings: [calendar.md](calendar.md).

```bash
python3 gmail_work_copy.py --since 2020-01-01 --for-real
```

The first run is slow if you have years of mail. Most of the time goes to looking up names in 2 of Me ([why](lists.md#1-who-counts-as-a-work-contact)). It's safe to stop and restart: copied messages are recorded in `gmail_copy_state.json` and never copied twice.

To keep it current, run the same command daily. Use a recent `--since` so it only reads new mail.

## If something goes wrong

| You see | It means | Fix |
|---|---|---|
| `No OAuth client at ~/.config/sieve/google_client.json` | Step 2.5 didn't happen, or the file has another name | Move the downloaded JSON there |
| `You signed in as X, not Y` | You picked the wrong account in the browser | Run the sign-in again and pick the right one |
| `Google didn't grant ...` | A box on the permissions screen was unticked | Run the sign-in again and tick everything |
| `isn't signed in for read access` | No saved sign-in for that account | Run step 3 |
| `Google said 400 ... invalid_grant` | The sign-in expired (7 days in Testing mode, or your Google password changed) or was removed | Run step 3 again. To stop the weekly expiry, publish the app (see step 2) |
| "Access blocked: sieve has not completed the Google verification process" | That address isn't a test user | Add it under OAuth consent screen → Test users |
| A thread you expected isn't in the report | Nobody on it is a known contact, or it looked automated | Check `review_queue.tsv`; add the person to `work_contacts_extra.txt` |
| A message is missing from a copied thread | It tripped a sensitive pattern | Expected. The pattern list is in `imessage_filter.py` |

## Alternative: app passwords instead of Google sign-in

If you'd rather skip the Google Cloud setup, Sieve can use Gmail app passwords over IMAP. It's quicker to set up but less safe: an app password opens the **whole** mailbox, including sending and deleting, until you revoke it.

1. On each account, turn on 2-step verification, then go to myaccount.google.com/apppasswords and create one. It's **16 lowercase letters**, shown once. It isn't your Gmail password.
   - If the page says "The setting you are looking for is not available", 2-step verification is off for that account.
   - Check the account shown in the top right before you click Create. With several Google accounts signed in, it defaults to the first.
2. Save each one (it asks you to paste it twice):

```bash
security add-generic-password -U -s gmail-imap -a you@gmail.com -w
```

```bash
security add-generic-password -U -s gmail-imap -a you.shared@gmail.com -w
```

3. Add `--auth imap` to every `gmail_work_copy.py` command.

Deleting an app password on Google's side breaks it right away. If a run that worked yesterday now says `Invalid credentials`, make a new one and save it again with the `-U` command above.
