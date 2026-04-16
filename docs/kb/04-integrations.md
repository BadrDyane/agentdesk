# Integrations

Heliograph integrates with the tools your team already uses. This document
covers our supported integrations.

## Slack integration

Available on Team and Business plans. The Slack integration lets you:

- Receive shift assignment notifications in Slack
- Get alerts for time-off request approvals or denials
- Post schedule changes to a designated channel
- Use slash commands to check the schedule (`/schedule today`)

To install: go to **Settings > Integrations > Slack** and click "Connect to
Slack." You'll be taken through Slack's OAuth flow. You'll need workspace
admin permissions on the Slack side to complete the install.

After connecting, you can configure which channel to post to and which
events to notify on.

## Google Calendar integration

Available on all plans. Heliograph automatically syncs scheduled shifts to
each team member's Google Calendar.

To set up: each team member individually goes to **My profile > Calendar
sync** and connects their Google account. The sync is one-way (Heliograph
to Google) by default. Two-way sync (where Google Calendar events block
out availability in Heliograph) is available on Team and Business plans.

## API access

Team and Business plans include REST API access. Generate an API key in
**Settings > Developers > API keys**. Documentation is at
docs.heliograph.example/api.

The API supports:
- Reading schedules and shifts
- Creating and updating shifts programmatically
- Querying time-off balances
- Webhook subscriptions for shift changes

Rate limit: 1,000 requests per minute per API key.

## Custom integrations

Business plan customers can request custom integrations through our
professional services team. Contact sales@heliograph.example for a quote.