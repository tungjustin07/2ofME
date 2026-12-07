# LinkedIn

LinkedIn plays 2 roles. It's a channel your CRM syncs, and it's how Sieve knows who your work contacts are.

## As a channel

Use 2 of Me's own LinkedIn sync: **Integrations → LinkedIn** (app.get2ofme.com/integrations/linkedin). It keeps your connections and their current jobs up to date on its own, so there's nothing to export by hand.

Nothing personal tends to live in LinkedIn, so Sieve doesn't filter it.

## As the work-contact list

Every other channel asks "is this person a work contact?" The best answer is "they're in 2 of Me", and 2 of Me's LinkedIn sync is what keeps that list fresh. So Sieve asks 2 of Me about each name it meets and caches the answer.

Two backups, both optional:

- **LinkedIn's own export.** LinkedIn → Settings → Data privacy → Get a copy of your data → Connections. Save `Connections.csv` next to the scripts (or point `SIEVE_CONNECTIONS` at it). It saves API calls, but it's a snapshot, so newer connections fall back to the 2 of Me lookup.
- **`work_contacts_extra.txt`** for people you work with but aren't connected to. See [lists.md](lists.md).

## The slow part, and the fix

2 of Me's API has no "list everyone" call yet. It can only search one name at a time, 60 a minute. The first big run spends most of its time there; later runs reuse the cache.

A paged list endpoint (or a bulk match taking 100 emails per call) would make this a few seconds. We've asked 2 of Me for one. Once it ships, Sieve will pull the whole list once per run and skip per-name lookups.
