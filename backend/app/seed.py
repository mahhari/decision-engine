"""Seeds the database with the demo scenario used to design this system:
3 slots left today, BHD 50 refund limit, a 4-name VIP list, a 3-item pricing
KB, and the billing-dispute transaction history (two BHD 40 charges same day
for Sara Ahmed). Safe to call repeatedly - it clears and re-seeds."""
import datetime as dt

from .database import Base, SessionLocal, engine
from . import models


def seed(db=None):
    Base.metadata.create_all(bind=engine)
    own_session = db is None
    if own_session:
        db = SessionLocal()

    try:
        db.query(models.Case).delete()
        db.query(models.Transaction).delete()
        db.query(models.Slot).delete()
        db.query(models.PricingItem).delete()
        db.query(models.VIP).delete()
        db.query(models.Setting).delete()
        db.commit()

        today = dt.date.today()

        db.add_all(
            [
                models.VIP(name="Layla Hassan", notes="Long-time patient, 6 years"),
                models.VIP(name="Ahmed Al Khalifa", notes="Referred 5+ clients"),
                models.VIP(name="Noor Al Sayed", notes="Platinum tier"),
                models.VIP(name="Yousif Mattar", notes="Corporate account contact"),
            ]
        )

        db.add_all(
            [
                models.PricingItem(
                    service_name="Full Consultation",
                    price_bhd=40.0,
                    includes_followup=True,
                    prep_instructions="Please bring any prior medical records or referral letters.",
                    arrival_instructions="Arrive 10 minutes early to complete intake forms.",
                ),
                models.PricingItem(
                    service_name="Follow-up Visit",
                    price_bhd=20.0,
                    includes_followup=False,
                    prep_instructions="No prep needed, just bring your patient ID.",
                    arrival_instructions="Arrive 5 minutes early.",
                ),
                models.PricingItem(
                    service_name="Specialist Screening",
                    price_bhd=65.0,
                    includes_followup=False,
                    prep_instructions="Fast for 4 hours before your appointment.",
                    arrival_instructions="Arrive 15 minutes early for pre-screening paperwork.",
                ),
            ]
        )

        db.add_all(
            [
                models.Slot(date=today, time_str="10:00", is_available=True),
                models.Slot(date=today, time_str="14:30", is_available=True),
                models.Slot(date=today, time_str="16:00", is_available=True),
            ]
        )

        db.add_all(
            [
                models.Transaction(
                    customer_name="Sara Ahmed",
                    amount_bhd=40.0,
                    charge_date=today,
                    description="Full Consultation",
                ),
                models.Transaction(
                    customer_name="Sara Ahmed",
                    amount_bhd=40.0,
                    charge_date=today,
                    description="Full Consultation (duplicate charge)",
                ),
            ]
        )

        db.add(models.Setting(key="refund_limit_bhd", value="50"))

        db.commit()
    finally:
        if own_session:
            db.close()


if __name__ == "__main__":
    seed()
    print("Seeded demo data.")
