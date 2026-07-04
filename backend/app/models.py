import datetime as dt

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    Integer,
    String,
    Text,
)

from .database import Base


class VIP(Base):
    __tablename__ = "vips"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False, unique=True)
    notes = Column(String, nullable=True)


class PricingItem(Base):
    __tablename__ = "pricing_items"

    id = Column(Integer, primary_key=True, index=True)
    service_name = Column(String, nullable=False)
    price_bhd = Column(Float, nullable=False)
    includes_followup = Column(Boolean, default=False)
    prep_instructions = Column(Text, nullable=True)
    arrival_instructions = Column(Text, nullable=True)


class Slot(Base):
    __tablename__ = "slots"

    id = Column(Integer, primary_key=True, index=True)
    date = Column(Date, nullable=False)
    time_str = Column(String, nullable=False)  # e.g. "10:00"
    is_available = Column(Boolean, default=True)
    booked_for = Column(String, nullable=True)


class Transaction(Base):
    __tablename__ = "transactions"

    id = Column(Integer, primary_key=True, index=True)
    customer_name = Column(String, nullable=False, index=True)
    amount_bhd = Column(Float, nullable=False)
    charge_date = Column(Date, nullable=False)
    description = Column(String, nullable=True)
    refunded = Column(Boolean, default=False)
    refund_reference = Column(String, nullable=True)


class Setting(Base):
    __tablename__ = "settings"

    key = Column(String, primary_key=True)
    value = Column(String, nullable=False)


class Case(Base):
    __tablename__ = "cases"

    id = Column(Integer, primary_key=True, index=True)
    created_at = Column(DateTime, default=dt.datetime.utcnow)
    customer_name = Column(String, nullable=True)
    customer_type = Column(String, nullable=True)
    customer_message = Column(Text, nullable=False)

    classification = Column(String, nullable=False)
    priority = Column(Integer, nullable=False)
    resolved_by_ai = Column(Boolean, default=False)
    action_taken = Column(Text, nullable=True)
    customer_response = Column(Text, nullable=False)
    requires_staff = Column(Boolean, default=False)
    staff_case_summary = Column(Text, nullable=True)
    escalation_reason = Column(Text, nullable=True)

    status = Column(String, default="open")  # open | staff_resolved
    phrased_by = Column(String, default="template")  # template | claude
