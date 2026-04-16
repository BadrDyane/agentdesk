# Plan Comparison and Feature Limits

This document details which features are available on each Heliograph plan.

## Feature matrix

| Feature                       | Starter | Team | Business |
|-------------------------------|---------|------|----------|
| Basic scheduling              | Yes     | Yes  | Yes      |
| Time-off requests             | Yes     | Yes  | Yes      |
| Shift swapping                | No      | Yes  | Yes      |
| Slack integration             | No      | Yes  | Yes      |
| Google Calendar integration   | Yes     | Yes  | Yes      |
| Custom roles                  | No      | Yes  | Yes      |
| Reporting (basic)             | No      | Yes  | Yes      |
| Reporting (advanced)          | No      | No   | Yes      |
| SSO / SAML                    | No      | No   | Yes      |
| Audit logs                    | No      | No   | Yes      |
| API access                    | No      | Yes  | Yes      |
| Custom integrations           | No      | No   | Yes      |
| Priority support              | No      | No   | Yes      |

## Upgrading and downgrading

You can change plans at any time from **Settings > Billing > Change plan**.

When upgrading, the new plan takes effect immediately and you are charged
a prorated amount for the rest of the billing cycle.

When downgrading, the change takes effect at the end of your current billing
cycle. You are not charged extra and you keep access to your higher-tier
features until then.

## SSO and SAML

Single sign-on (SSO) via SAML 2.0 is a Business-tier feature. We support
Okta, Azure AD, Google Workspace, and any SAML 2.0 identity provider.

To enable SSO, go to **Settings > Security > SSO** (Business plan only).
You'll need to configure your IdP and upload metadata. Detailed setup
guides are available for each major IdP.

## User limits

There is no hard cap on team size on any plan, but pricing scales with
seats. Adding a user mid-cycle adds them prorated; removing a user credits
your account for the unused time.