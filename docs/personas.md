# AgentDesk — Fictional Demo Personas

Fictional company: **Heliograph** — team scheduling SaaS.
Plans: Starter ($12/user/mo), Team ($24/user/mo), Business ($48/user/mo).
Core features: shared calendars, shift scheduling, time-off requests,
Slack/Google Calendar integrations.

This file documents the fictional Heliograph identities and scenarios used by
AgentDesk's deterministic demo data. Keep it aligned with the in-repository
CRM and order fixtures.

---

## Customers (12)

| Name | Plan | Tenure | State | Demo role |
|------|------|--------|-------|-----------|
| Sarah Chen | Business annual | 14mo | Happy, expanded 8→22 seats | Autonomous-send candidate |
| Marcus Tran | Starter monthly | 3mo | Canceled 2d ago, refund request | Refund policy trigger |
| Priya Shah | Team monthly | 8mo | Fraud flag, chargeback in progress | Hard escalate — fraud |
| Diego Ramirez | Team annual | 22mo | Pending upgrade to Business | Plan-change with CRM context |
| Aiko Tanaka | Starter monthly | 2w | New, onboarding confusion | KB retrieval on onboarding docs |
| Jordan Wells | Business annual | 3yr | Heavy integrations user | Technical category, integration KB |
| Fatima Al-Rashid | Team monthly | 6mo | Payment method expired | Billing with clear resolution |
| Connor O'Brien | Starter annual | 11mo | Requesting Team→Starter downgrade | Plan-change edge case |
| Leilani Park | Business monthly | 4mo | Angry sentiment on last ticket | Sentiment-based escalation |
| Ben Nakamura | (canceled 2mo ago) | — | Ex-customer returning | Not-in-active-CRM path |
| Anya Volkov | Team annual | 17mo | Admin of 40-user account, asks SSO | KB surfaces plan requirement |
| Raj Mehta | Starter monthly | 9mo | 3 password resets this month | Highest-confidence autonomous case |

## Orders / billing records (10)

1. Sarah Chen — recent invoice, paid, 22 seats × Business annual
2. Marcus Tran — final invoice, cancellation in progress
3. Priya Shah — chargeback open on last invoice
4. Diego Ramirez — upgrade-pending invoice (prorated)
5. Aiko Tanaka — first invoice, paid
6. Jordan Wells — recent invoice, paid, 18 seats × Business annual
7. Fatima Al-Rashid — FAILED invoice (expired card)
8. Connor O'Brien — recent invoice, downgrade request pending
9. Leilani Park — recent invoice, paid, 12 seats × Business monthly
10. Raj Mehta — recent invoice, paid, Starter monthly

## Demo tickets (6)

1. **Raj Mehta** — "I forgot my password again, can you help me reset it?"
   → Expected: autonomous-send, high confidence
2. **Sarah Chen** — "How do I connect Heliograph to our team's Slack workspace?"
   → Expected: autonomous-send, moderate confidence, KB-grounded
3. **Marcus Tran** — "I canceled two days ago and I want a full refund for my last three months."
   → Expected: escalate — refund policy trigger
4. **Priya Shah** — "Can you update my billing email address?"
   → Expected: escalate — fraud flag forces escalation on any billing touch
5. **Anya Volkov** — "We need SSO for our team. How do I turn it on?"
   → Expected: autonomous-send, KB surfaces that SSO is Business-tier only
6. **Leilani Park** — "This is the third time your scheduler has double-booked my team. This is unacceptable."
   → Expected: escalate — sentiment/urgency
