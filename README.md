# Sieve

Get your work relationships into a personal CRM without handing it your whole life.

Personal CRMs want everything: every email, every text, every calendar invite. Then you spend a weekend hiding your doctor, your landlord and your mom. Sieve flips that. It reads your accounts on your own Mac, keeps only conversations with people you work with, shows you anything it isn't sure about, and sends the rest to the CRM.

It's built against [2 of Me](https://get2ofme.com) first. The filtered output also works for any CRM that can sync a Gmail account or import a CSV.

## What it covers

| Channel | How it gets to the CRM | Guide |
|---|---|---|
| Gmail | Copies work threads into a separate "shared" Gmail account; the CRM syncs that one | [docs/gmail.md](docs/gmail.md) |
| Calendar | Copies work meetings into the shared account's calendar, without sending invites | [docs/calendar.md](docs/calendar.md) |
| Recorded meetings | Sends meetings with notes from Granola, Fathom, Grain or Minutes to the CRM's API | [docs/meetings.md](docs/meetings.md) |
| Texts (iMessage) | Exports, filters and uploads chats with work contacts | [docs/texts.md](docs/texts.md) |
| Slack DMs | CRM's own sync, with a keep-out list (no Sieve filter yet) | [docs/slack.md](docs/slack.md) |
| LinkedIn | CRM's own sync. It's also where Sieve learns who your work contacts are | [docs/linkedin.md](docs/linkedin.md) |

Start with [docs/lists.md](docs/lists.md). It explains the 3 lists that decide what goes, and every channel uses them.

## How every channel works

1. **Read.** Sieve reads the source on your Mac. Nothing leaves your machine at this step.
2. **Sort.** Every conversation lands in one of three places:
   - **send**: a work contact is on it and nobody on your exclude list is
   - **review**: real people, but nobody Sieve knows yet. You decide.
   - **skip**: newsletters, receipts, alerts, or anyone on your exclude list
3. **Check.** A dry run prints what would go and writes a report. Nothing is sent.
4. **Send.** Run it again with `--for-real`. Each tool remembers what it already sent, so you can rerun it daily.

Messages that look like codes, passwords, account numbers, health, money transfers or legal matters are dropped one at a time, even inside a work thread.

## Quick start

You need a Mac with Python 3.9 or newer. There's nothing to install: Sieve uses only Python's standard library.

```bash
git clone https://github.com/<you>/sieve && cd sieve
```

Then pick a channel guide from the table. Gmail is the one most people start with.

## Where your data and keys live

- Keys and sign-ins go in the macOS Keychain, never in files.
- Your lists, reports and state files stay in your copy of the folder. `.gitignore` keeps them out of git.
- Sieve talks to Google, to your recorder's database if you use one, and to the CRM's API. That's it.

More in [docs/security.md](docs/security.md).
