from typing import Optional

from pydantic import BaseModel


class TriageRequest(BaseModel):
    customer_message: str
    customer_name: Optional[str] = None
    customer_type: Optional[str] = None  # "vip" | "new" | "existing" | None (unknown)


class TriageResponse(BaseModel):
    classification: str
    priority: int
    resolved_by_ai: bool
    action_taken: Optional[str] = None
    customer_response: str
    requires_staff: bool
    staff_case_summary: Optional[str] = None
    escalation_reason: Optional[str] = None
    case_id: int
    phrased_by: str


class VIPIn(BaseModel):
    name: str
    notes: Optional[str] = None


class PricingItemIn(BaseModel):
    service_name: str
    price_bhd: float
    includes_followup: bool = False
    prep_instructions: Optional[str] = None
    arrival_instructions: Optional[str] = None


class TransactionIn(BaseModel):
    customer_name: str
    amount_bhd: float
    charge_date: str  # YYYY-MM-DD
    description: Optional[str] = None


class SlotIn(BaseModel):
    date: str  # YYYY-MM-DD
    time_str: str
    is_available: bool = True


class RefundLimitIn(BaseModel):
    refund_limit_bhd: float


class CaseResolveIn(BaseModel):
    staff_note: Optional[str] = None
