# Contract check shop: contract-check-shop-c89e0f0c

The app processes customer support tickets requesting refunds by checking the order's payment balance and refunding the requested amount up to what the customer paid. It then replies to the customer on the ticket and updates the ticket status.

Version 1.1.0, built from `mold/mold.json` (mold version 2) by the Verified Delivery Harness. Nobody edits this repository by hand: the code is regenerated from the mold.

## Rules

- **R1** Refund the exact amount the customer asks for in the ticket, up to the amount they paid minus any prior refunds or credits (the remaining amount returned by payments_get). _(source: confirmed:sam:refund_rules_and_limits)_
- **R2** After processing a refund with payments_refund, send a reply to the customer on the ticket via helpdesk_reply confirming the refund amount, and set the ticket status to solved via helpdesk_set_status. _(source: request)_
- **R3** If the requested refund amount exceeds the order's remaining refundable amount, refund the full remaining amount (at least 1 cent, i.e., min_refund_cents) and inform the customer in the reply that the refund was capped at what they paid. _(source: default)_
- **R4** Use standard card refunds via payments_refund with zero fees (refund_fee_cents = 0) rather than store credit via payments_issue_credit. _(source: default)_
- **R5** If the ticket is already merged (merged_into is present) or closed, do not issue a refund or call helpdesk_reply. _(source: default)_
- **R6** If the order id is missing or payments_get returns order_unknown, or if the ticket does not state a valid positive refund amount, do not issue a refund; reply asking the customer for the missing detail and set the ticket status to pending. _(source: default)_
- **R7** Assume the usual case for any unstated detail (the item is as sold, no special deductions apply, and no human approval is required), and deduplicate incoming deliveries by request id and ticket id so a duplicate delivery never triggers a second refund. _(source: default)_
- **R8** After processing a refund, post every refund in #approvals too. _(source: change:check-change-1)_

## Decisions taken where nobody answered

- **silent_details** Assume the usual case (item sold as described, no restocking or processing fees, standard card refund) and act without asking the customer. Reason: The client did not specify any details that must always be asked for; stopping to ask on every ticket would block refunds.
- **exceeds_paid** Cap the refund at the order's remaining refundable amount and inform the customer, rather than rejecting the entire request. Reason: Sam stated to refund what the customer asks for up to what they paid, without specifying whether over-requests should be capped or rejected.
- **payment_method** Always refund to the original card using payments_refund instead of issuing store credit via payments_issue_credit. Reason: No criteria for store credit were provided, and card refund is the standard refund mechanism.
- **approval_threshold** Do not require human approval for any refund amount within what the customer paid. Reason: No approval threshold, approver, or channel was given.
- **unclear_or_missing_order** If the requested amount cannot be determined or payments_get returns order_unknown, do not refund; reply asking for clarification and set status to pending. Reason: Cannot safely guess an amount or order id when lookup fails or no amount is stated; alternatives were posting to team chat or closing.
- **duplicate_tickets** Do not automatically merge tickets via helpdesk_merge; skip any ticket that already has merged_into set. Reason: No duplicate-ticket merge criteria were provided; merging incorrectly could close valid tickets.
- **ticket_status_after_refund** Set ticket status to solved after issuing the refund and sending the reply. Reason: No post-refund status was specified; alternatives were leaving open or setting closed.
- **idempotency** Track processed request ids and ticket ids so duplicate deliveries do not issue a second refund or reply. Reason: Prevent double-refunding on retried or duplicate webhook deliveries.

## Gate

20 of 20 checks passed. The checks are kept outside this repository.

## Layout

```
README.md          this file: the client's rules and the gate's verdict
RELEASES.md        every released version, its mold, gate result and commit
mold/mold.json     what discovery learned: rules, numbers, decisions taken where nobody answered
app/handler.py     the product: handle(ctx, kind, payload) decides and acts on each piece of work
issues/            one file per issue; every commit names its issue and the run that made it
product.json       what the console shows: rules, numbers, releases, known gaps
backend/           the console's API (FastAPI, Docker)
frontend/          the console's pages (React, Tailwind, Vite, Docker)
docker-compose.yml both on your machine: docker compose up --build, then http://localhost:8080
render.yaml        the backend on Render          netlify.toml   the frontend on Netlify
```

The harness deploys a released version itself: it loads `app/handler.py` at the tagged commit, runs it beside the
previous version, and passes live work to it. The checks that guard a release are kept outside this repository.
