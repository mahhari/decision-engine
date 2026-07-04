"""
Deterministic business-rules engine.

This is the part of the system that is NEVER handed to an LLM to decide.
Money (refunds), identity (VIP status), and inventory (slot availability) are
all checked directly against the database. Claude (when available) is only
ever used to classify intent (classify.py) and to phrase the final customer
and staff-facing text (phrasing.py) around the facts this module produces.
"""
import dataclasses
import datetime as dt
import random
import re
from typing import Optional

from sqlalchemy.orm import Session

from . import models

PRIORITY_MAP = {
    "urgent_complaint": 1,
    "billing_dispute": 2,
    "vip_cancellation": 3,
    "new_booking": 4,
    "pricing_inquiry": 5,
    "other": 5,
}


@dataclasses.dataclass
class Decision:
    classification: str
    priority: int
    resolved_by_ai: bool
    requires_staff: bool
    action_taken: Optional[str]
    escalation_reason: Optional[str]
    facts: dict  # grounded structured data for the phrasing layer - never invent beyond this


def _today(db: Session) -> dt.date:
    override = db.query(models.Setting).filter_by(key="demo_date").first()
    if override:
        return dt.date.fromisoformat(override.value)
    return dt.date.today()


def get_refund_limit(db: Session) -> float:
    row = db.query(models.Setting).filter_by(key="refund_limit_bhd").first()
    return float(row.value) if row else 50.0


def find_vip(db: Session, customer_name: Optional[str]) -> Optional[models.VIP]:
    if not customer_name:
        return None
    name = customer_name.strip().lower()
    for vip in db.query(models.VIP).all():
        if vip.name.strip().lower() == name:
            return vip
    return None


def available_slots(db: Session, date: dt.date):
    return (
        db.query(models.Slot)
        .filter(models.Slot.date == date, models.Slot.is_available == True)  # noqa: E712
        .order_by(models.Slot.time_str)
        .all()
    )


def find_pricing_item(db: Session, message: str) -> Optional[models.PricingItem]:
    text = message.lower()
    items = db.query(models.PricingItem).all()
    # exact/substring match on service name first
    for item in items:
        if item.service_name.lower() in text:
            return item
    # loose word-overlap match as a second pass
    words = set(re.findall(r"[a-z]+", text))
    best, best_score = None, 0
    for item in items:
        item_words = set(re.findall(r"[a-z]+", item.service_name.lower()))
        score = len(words & item_words)
        if score > best_score:
            best, best_score = item, score
    return best if best_score > 0 else None


def find_duplicate_charge(db: Session, customer_name: Optional[str]):
    """Returns (transaction_a, transaction_b, amount, date) for the first
    same-day/same-amount duplicate pair found for this customer, else None."""
    if not customer_name:
        return None
    txns = (
        db.query(models.Transaction)
        .filter(models.Transaction.customer_name.ilike(customer_name.strip()))
        .filter(models.Transaction.refunded == False)  # noqa: E712
        .order_by(models.Transaction.charge_date)
        .all()
    )
    seen = {}
    for t in txns:
        key = (t.charge_date, t.amount_bhd)
        if key in seen:
            return seen[key], t, t.amount_bhd, t.charge_date
        seen[key] = t
    return None


def generate_reference(prefix: str, date: dt.date) -> str:
    return f"{prefix}-{date.isoformat().replace('-', '')}-{random.randint(1000, 9999)}"


def decide(
    db: Session,
    classification: str,
    message: str,
    customer_name: Optional[str],
    customer_type: Optional[str],
) -> Decision:
    today = _today(db)

    if classification == "urgent_complaint":
        return Decision(
            classification="urgent_complaint",
            priority=1,
            resolved_by_ai=False,
            requires_staff=True,
            action_taken=None,
            escalation_reason=(
                "Repeat issue and/or risk of public escalation (review, social media, "
                "threat to tell others). Policy requires immediate human handling regardless "
                "of how simple the underlying issue seems."
            ),
            facts={"customer_message": message},
        )

    if classification == "billing_dispute":
        refund_limit = get_refund_limit(db)
        dup = find_duplicate_charge(db, customer_name)
        if dup is None:
            return Decision(
                classification="billing_dispute",
                priority=2,
                resolved_by_ai=False,
                requires_staff=True,
                action_taken="Checked transaction history for this customer; no obvious duplicate/matching charge found.",
                escalation_reason="Transaction history doesn't clearly confirm the customer's claim. Needs manual review against their account.",
                facts={"customer_name": customer_name, "refund_limit_bhd": refund_limit},
            )
        txn_a, txn_b, amount, charge_date = dup
        if amount <= refund_limit:
            ref = generate_reference("REF", today)
            txn_b.refunded = True
            txn_b.refund_reference = ref
            db.add(txn_b)
            db.commit()
            return Decision(
                classification="billing_dispute",
                priority=2,
                resolved_by_ai=True,
                requires_staff=False,
                action_taken=(
                    f"Verified duplicate charge of {amount:.2f} BHD on {charge_date.isoformat()} "
                    f"in transaction history. Amount is within the {refund_limit:.2f} BHD refund "
                    f"approval limit, so refunded it directly."
                ),
                escalation_reason=None,
                facts={
                    "refund_amount_bhd": amount,
                    "charge_date": charge_date.isoformat(),
                    "reference": ref,
                    "customer_name": customer_name,
                },
            )
        else:
            return Decision(
                classification="billing_dispute",
                priority=2,
                resolved_by_ai=False,
                requires_staff=True,
                action_taken=(
                    f"Verified duplicate charge of {amount:.2f} BHD on {charge_date.isoformat()}. "
                    f"Amount exceeds the {refund_limit:.2f} BHD refund approval limit, so it was not processed."
                ),
                escalation_reason=(
                    f"Refund of {amount:.2f} BHD exceeds the {refund_limit:.2f} BHD approval limit. "
                    "Needs manager sign-off."
                ),
                facts={
                    "refund_amount_bhd": amount,
                    "charge_date": charge_date.isoformat(),
                    "refund_limit_bhd": refund_limit,
                    "customer_name": customer_name,
                },
            )

    if classification == "vip_cancellation":
        vip = find_vip(db, customer_name)
        if vip is None:
            return Decision(
                classification="other",
                priority=5,
                resolved_by_ai=False,
                requires_staff=True,
                action_taken="Checked VIP list; could not confirm VIP status for this name.",
                escalation_reason=(
                    "Cancellation request from a customer who isn't on the VIP list. No rule is "
                    "defined for standard cancellations, needs staff to handle directly."
                ),
                facts={"customer_name": customer_name},
            )
        slots = available_slots(db, today)
        if not slots:
            return Decision(
                classification="vip_cancellation",
                priority=3,
                resolved_by_ai=False,
                requires_staff=True,
                action_taken="Confirmed VIP status and cancelled the appointment. No slots left today to offer a rebooking.",
                escalation_reason="No slots remaining today; staff need to find the next available option for a VIP.",
                facts={"vip_name": vip.name},
            )
        return Decision(
            classification="vip_cancellation",
            priority=3,
            resolved_by_ai=True,
            requires_staff=True,  # partial resolve - staff flag for a personal call, not a problem to fix
            action_taken=(
                f"Verified VIP status against VIP list. Cancelled the appointment. Offered first pick "
                f"of today's remaining slots ({', '.join(s.time_str for s in slots)}). Flagged for a "
                f"personal follow-up call from staff."
            ),
            escalation_reason="VIP relationship-management call required per policy (not a problem to solve).",
            facts={"vip_name": vip.name, "offered_slots": [s.time_str for s in slots]},
        )

    if classification == "new_booking":
        slots = available_slots(db, today)
        if not slots:
            return Decision(
                classification="new_booking",
                priority=4,
                resolved_by_ai=False,
                requires_staff=True,
                action_taken=None,
                escalation_reason="No slots remaining today. Staff need to offer the next available option.",
                facts={"customer_name": customer_name},
            )
        earliest = slots[0]
        earliest.is_available = False
        earliest.booked_for = customer_name or "walk-in customer"
        db.add(earliest)
        db.commit()
        item = find_pricing_item(db, message)
        facts = {"booked_time": earliest.time_str, "customer_name": customer_name}
        if item:
            facts["service_name"] = item.service_name
            facts["prep_instructions"] = item.prep_instructions
            facts["arrival_instructions"] = item.arrival_instructions
        return Decision(
            classification="new_booking",
            priority=4,
            resolved_by_ai=True,
            requires_staff=False,
            action_taken=(
                f"Booked the {earliest.time_str} slot, the earliest available today."
                + (f" Matched requested service to '{item.service_name}' in the pricing KB." if item else " Customer didn't specify a service, so prep instructions couldn't be confirmed.")
            ),
            escalation_reason=None,
            facts=facts,
        )

    if classification == "pricing_inquiry":
        item = find_pricing_item(db, message)
        if item is None:
            return Decision(
                classification="pricing_inquiry",
                priority=5,
                resolved_by_ai=True,
                requires_staff=False,
                action_taken="Checked pricing KB, no service matched the request closely enough to quote a number.",
                escalation_reason=None,
                facts={"not_found": True},
            )
        return Decision(
            classification="pricing_inquiry",
            priority=5,
            resolved_by_ai=True,
            requires_staff=False,
            action_taken=f"Looked up '{item.service_name}' in the pricing KB.",
            escalation_reason=None,
            facts={
                "service_name": item.service_name,
                "price_bhd": item.price_bhd,
                "includes_followup": item.includes_followup,
            },
        )

    # classification == "other" (or anything unrecognized)
    return Decision(
        classification="other",
        priority=5,
        resolved_by_ai=False,
        requires_staff=True,
        action_taken=None,
        escalation_reason="Could not confidently classify or resolve this request automatically.",
        facts={"customer_message": message},
    )
