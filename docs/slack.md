# Slack DMs

Sieve doesn't filter Slack yet. For now, use 2 of Me's own sync and keep specific people out.

## Turn it on

In 2 of Me: **Integrations → Messages → Slack DMs**. It runs through the 2 of Me Mac app and syncs your direct messages.

Work Slack is mostly work contacts already, so this is the channel where filtering matters least.

## Keep someone out

2 of Me's Privacy list removes a person's messages on every channel, now and later. To add people from the command line (it checks first and saves nothing):

```bash
python3 twoofme_keepout.py someone@example.com
```

Then for real:

```bash
python3 twoofme_keepout.py someone@example.com --for-real
```

You can also add them to the Privacy list in the 2 of Me app.

## Planned

A Sieve filter for Slack would read DMs through a Slack app with read-only access, apply the same [lists](lists.md), and upload through 2 of Me's conversations API, like texts.
