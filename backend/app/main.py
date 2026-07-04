import datetime as dt
import os
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from . import models, schemas
from .classify import classify
from .database import Base, SessionLocal, engine, get_db
from .phrasing import phrase
from .rules import decide, _today

Base.metadata.create_all(bind=engine)

CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-4-6")

app = FastAPI(title="Clinic Triage & Resolution Engine")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------- Triage ----------

@app.post("/api/triage", response_model=schemas.TriageResponse)
def triage(req: schemas.TriageRequest, db: Session = Depends(get_db)):
    classification, source = classify(req.customer_message, CLAUDE_MODEL)
    decision = decide(db, classification, req.customer_message, req.customer_name, req.customer_type)
    customer_response, staff_summary, phrased_by = phrase(decision, req.customer_message, CLAUDE_MODEL)

    case = models.Case(
        customer_name=req.customer_name,
        customer_type=req.customer_type,
        customer_message=req.customer_message,
        classification=decision.classification,
        priority=decision.priority,
        resolved_by_ai=decision.resolved_by_ai,
        action_taken=decision.action_taken,
        customer_response=customer_response,
        requires_staff=decision.requires_staff,
        staff_case_summary=staff_summary,
        escalation_reason=decision.escalation_reason,
        status="open" if decision.requires_staff else "staff_resolved",
        phrased_by=phrased_by,
    )
    db.add(case)
    db.commit()
    db.refresh(case)

    return schemas.TriageResponse(
        classification=decision.classification,
        priority=decision.priority,
        resolved_by_ai=decision.resolved_by_ai,
        action_taken=decision.action_taken,
        customer_response=customer_response,
        requires_staff=decision.requires_staff,
        staff_case_summary=staff_summary,
        escalation_reason=decision.escalation_reason,
        case_id=case.id,
        phrased_by=phrased_by,
    )


# ---------- Clinic state ----------

@app.get("/api/state")
def get_state(db: Session = Depends(get_db)):
    today = _today(db)
    slots = db.query(models.Slot).filter(models.Slot.date == today).order_by(models.Slot.time_str).all()
    vips = db.query(models.VIP).all()
    pricing = db.query(models.PricingItem).all()
    limit_row = db.query(models.Setting).filter_by(key="refund_limit_bhd").first()
    return {
        "date": today.isoformat(),
        "slots": [
            {"id": s.id, "time": s.time_str, "available": s.is_available, "booked_for": s.booked_for}
            for s in slots
        ],
        "refund_limit_bhd": float(limit_row.value) if limit_row else 50.0,
        "vips": [{"id": v.id, "name": v.name, "notes": v.notes} for v in vips],
        "pricing": [
            {
                "id": p.id,
                "service_name": p.service_name,
                "price_bhd": p.price_bhd,
                "includes_followup": p.includes_followup,
                "prep_instructions": p.prep_instructions,
                "arrival_instructions": p.arrival_instructions,
            }
            for p in pricing
        ],
    }


@app.put("/api/state/refund-limit")
def set_refund_limit(body: schemas.RefundLimitIn, db: Session = Depends(get_db)):
    row = db.query(models.Setting).filter_by(key="refund_limit_bhd").first()
    if row:
        row.value = str(body.refund_limit_bhd)
    else:
        row = models.Setting(key="refund_limit_bhd", value=str(body.refund_limit_bhd))
        db.add(row)
    db.commit()
    return {"refund_limit_bhd": body.refund_limit_bhd}


@app.post("/api/vips")
def add_vip(body: schemas.VIPIn, db: Session = Depends(get_db)):
    vip = models.VIP(name=body.name, notes=body.notes)
    db.add(vip)
    db.commit()
    db.refresh(vip)
    return {"id": vip.id, "name": vip.name, "notes": vip.notes}


@app.delete("/api/vips/{vip_id}")
def delete_vip(vip_id: int, db: Session = Depends(get_db)):
    vip = db.query(models.VIP).get(vip_id)
    if not vip:
        raise HTTPException(404, "VIP not found")
    db.delete(vip)
    db.commit()
    return {"ok": True}


@app.post("/api/pricing")
def add_pricing(body: schemas.PricingItemIn, db: Session = Depends(get_db)):
    item = models.PricingItem(**body.dict())
    db.add(item)
    db.commit()
    db.refresh(item)
    return {"id": item.id}


@app.delete("/api/pricing/{item_id}")
def delete_pricing(item_id: int, db: Session = Depends(get_db)):
    item = db.query(models.PricingItem).get(item_id)
    if not item:
        raise HTTPException(404, "Pricing item not found")
    db.delete(item)
    db.commit()
    return {"ok": True}


@app.post("/api/slots")
def add_slot(body: schemas.SlotIn, db: Session = Depends(get_db)):
    slot = models.Slot(
        date=dt.date.fromisoformat(body.date), time_str=body.time_str, is_available=body.is_available
    )
    db.add(slot)
    db.commit()
    db.refresh(slot)
    return {"id": slot.id}


@app.delete("/api/slots/{slot_id}")
def delete_slot(slot_id: int, db: Session = Depends(get_db)):
    slot = db.query(models.Slot).get(slot_id)
    if not slot:
        raise HTTPException(404, "Slot not found")
    db.delete(slot)
    db.commit()
    return {"ok": True}


@app.post("/api/transactions")
def add_transaction(body: schemas.TransactionIn, db: Session = Depends(get_db)):
    txn = models.Transaction(
        customer_name=body.customer_name,
        amount_bhd=body.amount_bhd,
        charge_date=dt.date.fromisoformat(body.charge_date),
        description=body.description,
    )
    db.add(txn)
    db.commit()
    db.refresh(txn)
    return {"id": txn.id}


@app.get("/api/transactions")
def list_transactions(customer_name: Optional[str] = None, db: Session = Depends(get_db)):
    q = db.query(models.Transaction)
    if customer_name:
        q = q.filter(models.Transaction.customer_name.ilike(customer_name))
    txns = q.order_by(models.Transaction.charge_date.desc()).all()
    return [
        {
            "id": t.id,
            "customer_name": t.customer_name,
            "amount_bhd": t.amount_bhd,
            "charge_date": t.charge_date.isoformat(),
            "description": t.description,
            "refunded": t.refunded,
            "refund_reference": t.refund_reference,
        }
        for t in txns
    ]


# ---------- Staff case queue ----------

@app.get("/api/cases")
def list_cases(status: Optional[str] = None, db: Session = Depends(get_db)):
    q = db.query(models.Case)
    if status:
        q = q.filter(models.Case.status == status)
    cases = q.order_by(models.Case.priority.asc(), models.Case.created_at.asc()).all()
    return [
        {
            "id": c.id,
            "created_at": c.created_at.isoformat(),
            "customer_name": c.customer_name,
            "customer_type": c.customer_type,
            "customer_message": c.customer_message,
            "classification": c.classification,
            "priority": c.priority,
            "resolved_by_ai": c.resolved_by_ai,
            "action_taken": c.action_taken,
            "customer_response": c.customer_response,
            "requires_staff": c.requires_staff,
            "staff_case_summary": c.staff_case_summary,
            "escalation_reason": c.escalation_reason,
            "status": c.status,
            "phrased_by": c.phrased_by,
        }
        for c in cases
    ]


@app.post("/api/cases/{case_id}/resolve")
def resolve_case(case_id: int, db: Session = Depends(get_db)):
    case = db.query(models.Case).get(case_id)
    if not case:
        raise HTTPException(404, "Case not found")
    case.status = "staff_resolved"
    db.commit()
    return {"ok": True}


# ---------- Demo seed ----------

@app.post("/api/seed-demo")
def seed_demo(db: Session = Depends(get_db)):
    from .seed import seed as run_seed

    run_seed(db)
    return {"ok": True}


# ---------- Frontend ----------

frontend_dir = Path(__file__).resolve().parent.parent.parent / "frontend"
if frontend_dir.exists():
    app.mount("/", StaticFiles(directory=str(frontend_dir), html=True), name="frontend")
