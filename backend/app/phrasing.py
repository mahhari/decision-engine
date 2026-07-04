"""
Turns a deterministic Decision (rules.py) into customer-facing and
staff-facing text.

Templates always work (no API key needed). If ANTHROPIC_API_KEY is set,
Claude is asked to rephrase using ONLY the facts already decided - it is
explicitly instructed not to introduce any fact, number, or promise that
isn't already in the payload. If the Claude call fails for any reason, the
template text is used instead, so the system never breaks because of a
network/API issue.
"""
import json
import os

from .rules import Decision

TONE_RULES = """Tone rules:
- Direct and warm, no corporate filler.
- Never use phrases like "we value your business" or "your satisfaction is our top priority".
- Acknowledge the specifics of what happened, not generic empathy.
- Do not invent any fact, number, name, or promise that is not present in the DECISION_FACTS JSON given to you.
- For urgent_complaint: acknowledge the issue and say a team lead is on it and will follow up with a timeframe. Do NOT promise a specific fix."""


def _template_customer_response(d: Decision) -> str:
    f = d.facts
    c = d.classification

    if c == "urgent_complaint":
        return (
            "That's not okay, especially if it's happened before. I'm putting this in front of "
            "a team lead right now, they'll follow up with you today on what happened and how it's "
            "getting fixed."
        )

    if c == "billing_dispute":
        if not d.resolved_by_ai and "refund_limit_bhd" in f and "refund_amount_bhd" in f:
            return (
                f"You're right, we see a duplicate charge of {f['refund_amount_bhd']:.2f} BHD on "
                f"{f['charge_date']}. That's above what I can refund directly, so I've sent this to "
                f"a manager for approval, you should hear back within one business day with confirmation."
            )
        if not d.resolved_by_ai:
            return (
                "I checked your transaction history and couldn't confirm a clear duplicate charge "
                "matching what you described. I've flagged this for a team member to review your "
                "account directly, they'll follow up shortly."
            )
        return (
            f"You're right, we see a duplicate charge of {f['refund_amount_bhd']:.2f} BHD on "
            f"{f['charge_date']}. I've refunded that now, reference {f['reference']}. It should land "
            f"back on your card in your bank's usual processing time."
        )

    if c == "vip_cancellation":
        if not d.resolved_by_ai:
            return (
                "Your appointment is cancelled. We don't have any slots open today to offer a "
                "rebooking, so a team member will reach out with the next available option."
            )
        slots = ", ".join(f.get("offered_slots", []))
        return (
            f"Done, your appointment is cancelled. If you want to grab another slot today we've got "
            f"{slots} open, just let us know which works. Someone from our team will also give you a "
            f"quick call to check in."
        )

    if c == "new_booking":
        if not d.resolved_by_ai:
            return (
                "We're fully booked today, so I can't get you in right now. A team member will follow "
                "up shortly with the next available option."
            )
        if "service_name" in f:
            prep = f.get("prep_instructions")
            arrival = f.get("arrival_instructions")
            extra = ""
            if arrival:
                extra += f" {arrival}"
            if prep:
                extra += f" {prep}"
            return f"You're booked for {f['booked_time']} today for {f['service_name']}.{extra}".strip()
        return (
            f"You're booked for {f['booked_time']} today, that's the earliest we have open. Can you "
            f"tell me which service you're coming in for? Once I know that I can give you exact "
            f"arrival time and any prep steps."
        )

    if c == "pricing_inquiry":
        if f.get("not_found"):
            return (
                "I don't have that exact service listed in our current pricing info, so I don't want "
                "to quote you a number that might be wrong. Can you tell me which specific service "
                "you're asking about, or I can have someone confirm the exact price?"
            )
        followup = "and yes, it includes a follow-up visit" if f.get("includes_followup") else "it does not include a follow-up visit, that's billed separately"
        return f"A {f['service_name']} is {f['price_bhd']:.2f} BHD, {followup}."

    if c == "other":
        return (
            "Thanks for reaching out. I want to make sure this gets handled properly rather than "
            "guessing, so I've passed it to our team, they'll follow up with you shortly."
        )

    return "Thanks for your message, a team member will follow up shortly."


def _template_staff_summary(d: Decision) -> str | None:
    if not d.requires_staff:
        return None
    f = d.facts
    c = d.classification

    if c == "urgent_complaint":
        return (
            f"URGENT: \"{f.get('customer_message', '')[:200]}\". Threat of public review/escalation. "
            f"No fix attempted. Needs immediate team-lead callback with root cause + resolution. Priority 1."
        )
    if c == "billing_dispute":
        if "refund_amount_bhd" in f and "refund_limit_bhd" in f:
            return (
                f"Duplicate charge of {f['refund_amount_bhd']:.2f} BHD on {f['charge_date']} confirmed "
                f"for {f.get('customer_name', 'customer')}, exceeds {f['refund_limit_bhd']:.2f} BHD refund "
                f"limit. Decision needed: manager approval to refund. Priority 2."
            )
        return (
            f"Customer {f.get('customer_name', '(name not given)')} claims a billing error; transaction "
            f"history didn't show a clear matching duplicate. Decision needed: manually review account "
            f"and confirm/deny refund. Priority 2."
        )
    if c == "vip_cancellation":
        if not d.resolved_by_ai:
            return (
                f"VIP {f.get('vip_name')} cancelled today's appointment, no slots left to rebook. "
                f"Decision needed: find/offer next available slot. Priority 3."
            )
        return (
            f"VIP {f.get('vip_name')} cancelled, slots offered ({', '.join(f.get('offered_slots', []))}). "
            f"Cancellation already processed. Decision needed: none, just make the personal follow-up "
            f"call. Priority 3."
        )
    if c == "new_booking":
        return "Customer wants to book today, no slots remain. Decision needed: find next available option. Priority 4."
    if c == "other":
        return (
            f"Could not confidently classify: \"{f.get('customer_message', '')[:200]}\". Decision needed: "
            f"staff to review and handle directly. Priority {d.priority}."
        )
    return f"Needs staff review. Priority {d.priority}."


def _claude_phrase(d: Decision, message: str, model: str):
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return None
    try:
        import anthropic

        client = anthropic.Anthropic(api_key=api_key)
        payload = {
            "classification": d.classification,
            "priority": d.priority,
            "resolved_by_ai": d.resolved_by_ai,
            "requires_staff": d.requires_staff,
            "action_taken": d.action_taken,
            "escalation_reason": d.escalation_reason,
            "decision_facts": d.facts,
            "original_customer_message": message,
        }
        system = (
            "You write the final customer-facing response and (if requires_staff is true) a five-second "
            "staff case summary for a clinic support system. You are given DECISION_FACTS that already "
            "represent the final, approved decision, your only job is wording.\n\n"
            + TONE_RULES
            + "\n\nRespond with ONLY a JSON object: "
            '{"customer_response": "...", "staff_case_summary": "..." or null}'
        )
        resp = client.messages.create(
            model=model,
            max_tokens=500,
            system=system,
            messages=[{"role": "user", "content": "DECISION_FACTS:\n" + json.dumps(payload)}],
        )
        raw = resp.content[0].text.strip()
        data = json.loads(raw)
        if "customer_response" not in data:
            return None
        return data
    except Exception:
        return None


def phrase(d: Decision, message: str, model: str = "claude-sonnet-4-6"):
    """Returns (customer_response, staff_case_summary, phrased_by)."""
    claude_result = _claude_phrase(d, message, model)
    if claude_result:
        return (
            claude_result.get("customer_response") or _template_customer_response(d),
            claude_result.get("staff_case_summary") if d.requires_staff else None,
            "claude",
        )
    return _template_customer_response(d), _template_staff_summary(d), "template"
