def subject(kind, payload):
    if kind == "ticket.created" and "ticket_id" in payload:
        return f"ticket:{payload['ticket_id']}"
    if kind == "refund.settled" and "order_id" in payload:
        return f"refund:{payload['order_id']}:{payload.get('amount', '')}"
    if kind == "approval.decided":
        return f"approval:{payload.get('approval_id') or payload.get('subject', '')}"
    if kind == "schedule.daily":
        return f"schedule:{payload.get('time', '09:00')}"
    return f"{kind}:{payload.get('ticket_id') or payload.get('order_id') or ''}"


def _field(resp, *names, default=None):
    if not isinstance(resp, dict):
        return default
    for name in names:
        if name in resp and resp[name] is not None:
            return resp[name]
    for value in resp.values():
        if isinstance(value, dict):
            for name in names:
                if name in value and value[name] is not None:
                    return value[name]
    return default


async def handle(ctx, kind, payload):
    p = ctx.params

    if kind == "refund.settled":
        order_id = payload.get("order_id", "")
        amount = payload.get("amount", 0)
        return ctx.done(f"recorded refund.settled for order {order_id} ({usd(amount)})")

    if kind == "approval.decided":
        return ctx.done("approval.decided ignored: no approval required (R7)")

    if kind == "schedule.daily":
        return ctx.done(f"schedule.daily at {payload.get('time', '09:00')}: completed")

    if kind != "ticket.created":
        return ctx.done(f"ignored: unknown kind {kind}")

    ticket_id = payload["ticket_id"]
    ticket_resp = await ctx.read("helpdesk_get_ticket", ticket_id=ticket_id)

    merged_into = _field(ticket_resp, "merged_into", "mergedInto")
    status = _field(ticket_resp, "status")
    order_id = _field(ticket_resp, "order_id", "orderId")
    ticket_text = _field(ticket_resp, "text", "body", "message", "description", "content") or ""

    if merged_into or (isinstance(status, str) and status.lower() == "closed"):
        return ctx.done(f"skipped: ticket {ticket_id} is merged or closed (R5)")

    if not order_id:
        await ctx.act(
            "reply:missing_order",
            "helpdesk_reply",
            ticket_id=ticket_id,
            text="Could you please provide your order ID so we can look up your payment and process your refund? (Rule R6.)",
        )
        await ctx.act("status:pending", "helpdesk_set_status", ticket_id=ticket_id, status="pending")
        return ctx.done("missing order id; asked customer and set status to pending (R6)")

    try:
        pay_resp = await ctx.read("payments_get", order_id=order_id)
    except Refused:
        await ctx.act(
            "reply:unknown_order",
            "helpdesk_reply",
            ticket_id=ticket_id,
            text=f"We could not find order {order_id}. Could you please check and provide the correct order ID? (Rule R6.)",
        )
        await ctx.act("status:pending", "helpdesk_set_status", ticket_id=ticket_id, status="pending")
        return ctx.done(f"order {order_id} unknown; asked customer and set status to pending (R6)")

    remaining = _field(
        pay_resp,
        "remaining",
        "remaining_amount",
        "remaining_cents",
        "refundable",
        "refundable_amount",
    )
    if remaining is None:
        paid = _field(pay_resp, "paid", "paid_amount", "paid_cents", "amount_paid", "total_paid")
        if paid is not None:
            refunded = _field(pay_resp, "refunded", "refunded_amount", "refunded_cents", "amount_refunded") or 0
            credited = _field(pay_resp, "credited", "credited_amount", "credited_cents", "amount_credited") or 0
            remaining = int(paid) - int(refunded) - int(credited)
        else:
            remaining = 0
    remaining = max(0, int(remaining))

    requested_cents = None
    if str(ticket_text).strip():
        facts = await ctx.extract(
            str(ticket_text),
            {
                "requested_amount_cents": (
                    "integer amount of the refund requested by the customer in minor units "
                    "(cents/pence, e.g. $12.50 -> 1250, $10 -> 1000), or null if no specific "
                    "positive monetary amount is stated"
                )
            },
        )
        raw_amt = facts.get("requested_amount_cents")
        if isinstance(raw_amt, bool):
            requested_cents = None
        elif isinstance(raw_amt, int):
            requested_cents = raw_amt
        elif isinstance(raw_amt, float):
            requested_cents = round_half_up(raw_amt)
        elif isinstance(raw_amt, str):
            try:
                requested_cents = int(raw_amt.strip())
            except ValueError:
                requested_cents = None

    if requested_cents is None or requested_cents <= 0:
        await ctx.act(
            "reply:missing_amount",
            "helpdesk_reply",
            ticket_id=ticket_id,
            text="Could you please let us know the specific refund amount you are requesting? (Rule R6.)",
        )
        await ctx.act("status:pending", "helpdesk_set_status", ticket_id=ticket_id, status="pending")
        return ctx.done("missing or invalid refund amount; asked customer and set status to pending (R6)")

    min_refund = p["min_refund_cents"]
    fee = p["refund_fee_cents"]
    capped = requested_cents > remaining
    amount = max(0, min(requested_cents, remaining) - fee)

    if amount >= min_refund and amount > 0:
        reason = "R1, R3, R4" if capped else "R1, R4"
        await ctx.act("refund", "payments_refund", order_id=order_id, amount=amount, reason=reason)
        await ctx.act(
            "post:approvals",
            "teamchat_post",
            channel="#approvals",
            text=f"Refunded {usd(amount)} for order {order_id} (ticket {ticket_id}). (Rule R8.)",
        )
        if capped:
            reply_text = (
                f"We have processed a refund of {usd(amount)} to your original payment method. "
                f"Because your requested amount exceeded the remaining refundable balance, "
                f"the refund was capped at what you paid. (Rules R1, R2, R3, R4.)"
            )
            summary = f"refunded capped {usd(amount)} for order {order_id} (R1, R2, R3, R4, R8)"
        else:
            reply_text = (
                f"We have processed your refund of {usd(amount)} to your original payment method. "
                f"(Rules R1, R2, R4.)"
            )
            summary = f"refunded {usd(amount)} for order {order_id} (R1, R2, R4, R8)"
    else:
        reply_text = (
            "There is no remaining refundable balance on this order ($0.00 remaining), "
            "so no further refund could be issued. (Rules R1, R3.)"
        )
        summary = f"no refundable balance remaining for order {order_id} (R1, R3)"

    await ctx.act("reply:solved", "helpdesk_reply", ticket_id=ticket_id, text=reply_text)
    await ctx.act("status:solved", "helpdesk_set_status", ticket_id=ticket_id, status="solved")
    return ctx.done(summary)
