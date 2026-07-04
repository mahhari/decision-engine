"""
Intent classification for incoming customer messages.

Two paths:
  1. Claude-assisted (used when ANTHROPIC_API_KEY is set) - asks Claude to pick
     a category label only. Claude is never trusted to make the actual business
     decision (refunds, VIP verification, slot booking) - that stays in rules.py.
  2. Keyword fallback - deterministic, offline, no API key required.

Either path returns one of:
  pricing_inquiry, new_booking, vip_cancellation, billing_dispute,
  urgent_complaint, other
"""
import json
import os

CATEGORIES = [
    "pricing_inquiry",
    "new_booking",
    "vip_cancellation",
    "billing_dispute",
    "urgent_complaint",
    "other",
]

# Keyword sets checked in priority order (most urgent first), matching the
# business priority ranking so an ambiguous message resolves to the more
# important category rather than a shallow one.
_URGENT_SIGNALS = [
    "1 star", "one star", "1-star", "bad review", "public review",
    "social media", "everyone", "leaving a review", "post about",
    "tell everyone", "lawyer", "legal action", "again", "second time",
    "third time", "keeps happening", "unacceptable", "done with this",
]
_BILLING_SIGNALS = [
    "charged twice", "double charge", "double charged", "overcharged",
    "refund", "wrong amount", "charged incorrectly", "billed twice",
    "duplicate charge", "came out of my account", "charge on my card",
]
_VIP_CANCEL_SIGNALS = [
    "cancel my", "cancel the", "need to cancel", "cancel my appointment",
    "can't make it", "cant make it", "won't be able to make",
]
_BOOKING_SIGNALS = [
    "book", "booking", "appointment", "slot", "schedule", "earliest",
    "available today", "reserve",
]
_PRICING_SIGNALS = [
    "how much", "price", "pricing", "cost", "fee", "rates", "charge for",
]


def classify_fallback(message: str) -> str:
    text = message.lower()

    if any(sig in text for sig in _URGENT_SIGNALS):
        return "urgent_complaint"
    if any(sig in text for sig in _BILLING_SIGNALS):
        return "billing_dispute"
    if any(sig in text for sig in _VIP_CANCEL_SIGNALS):
        return "vip_cancellation"
    if any(sig in text for sig in _PRICING_SIGNALS):
        return "pricing_inquiry"
    if any(sig in text for sig in _BOOKING_SIGNALS):
        return "new_booking"
    return "other"


_CLASSIFY_SYSTEM_PROMPT = """You are an intent classifier for a clinic customer service system.
Read the customer message and pick exactly one category from this list:

pricing_inquiry, new_booking, vip_cancellation, billing_dispute, urgent_complaint, other

Rules of thumb:
- urgent_complaint: anything mentioning public reviews, social media, repeated failures, or threats to escalate publicly.
- billing_dispute: double charges, incorrect charges, refund requests.
- vip_cancellation: any request to cancel an existing appointment.
- new_booking: a request to book/schedule a new appointment.
- pricing_inquiry: asking about cost/price/fees of a service.
- other: anything that doesn't confidently fit the above.

Respond with ONLY a JSON object: {"classification": "<one_of_the_categories_above>"}
No other text."""


def classify_with_claude(message: str, model: str) -> str | None:
    """Returns a category string, or None if Claude is unavailable / call fails."""
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return None
    try:
        import anthropic

        client = anthropic.Anthropic(api_key=api_key)
        resp = client.messages.create(
            model=model,
            max_tokens=100,
            system=_CLASSIFY_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": message}],
        )
        raw = resp.content[0].text.strip()
        data = json.loads(raw)
        label = data.get("classification")
        if label in CATEGORIES:
            return label
        return None
    except Exception:
        return None


def classify(message: str, model: str = "claude-sonnet-4-6") -> tuple[str, str]:
    """Returns (classification, source) where source is 'claude' or 'fallback'."""
    claude_label = classify_with_claude(message, model)
    if claude_label:
        return claude_label, "claude"
    return classify_fallback(message), "fallback"
