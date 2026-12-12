"""Claim lifecycle rules."""
from __future__ import annotations

from datetime import date

from .policies import _date

OPEN = ("Notified", "Documents Pending", "With Insurer", "Assessed", "Part Settled")
CLOSED_STATES = ("Settled", "Repudiated", "Closed")
ORDER = {s: i for i, s in enumerate(["Notified", "Documents Pending", "With Insurer", "Assessed", "Part Settled", "Settled"])}
COMMON_DOCUMENTS = ["Claim form", "Proof of loss", "Photographs", "Police report (where applicable)"]
BY_CLASS = {"motor": ["Driver's licence", "Vehicle registration", "Repair estimate"],
            "fire": ["Fire service report", "Inventory of loss"],
            "marine": ["Bill of lading", "Survey report"],
            "health": ["Medical report", "Hospital bills"]}


def default_documents(class_code: str):
    return COMMON_DOCUMENTS + BY_CLASS.get((class_code or "").lower(), [])


def validate_claim(c, policy) -> None:
    if getattr(c, "legacy_ref", None):  # a claim brought from the previous system is a record of what happened, not a new notification to be judged
        if c.insurer not in {r.insurer for r in policy.insurers or []}:
            raise ValueError("Choose one of the policy's insurers.")
        return
    loss, noted = _date(c.loss_date), _date(c.notified_date)
    if loss < _date(policy.start_date) or loss > _date(policy.end_date):
        raise ValueError("The loss falls outside the policy period, so it is not covered. Check the date of loss.")
    if noted and noted < loss:
        raise ValueError("A claim cannot be notified before the loss happened.")
    if policy.status in ("Draft", "Cancelled"):
        raise ValueError("This policy is not in force.")
    if c.insurer not in {r.insurer for r in policy.insurers or []}:
        raise ValueError("Choose one of the policy's insurers.")
    if getattr(c, "cause_of_loss", None) in ("Theft", "Burglary") and not getattr(c, "police_report_no", None):
        raise ValueError("A theft or burglary claim needs the police report number.")
    if getattr(c, "injuries", 0) and not getattr(c, "description", None):
        raise ValueError("Describe what happened, since people were hurt.")
    if c.status == "Repudiated" and not c.repudiation_reason:
        raise ValueError("Say why the claim was repudiated.")
    if c.status in ("Assessed", "Part Settled", "Settled") and not float(c.assessed_amount or 0) and c.status != "Settled":
        raise ValueError("Enter the assessed amount.")
    for row in c.documents or []:
        if row.received and not row.received_on:
            row.received_on = date.today()


def settlement_status(assessed, settled) -> str:
    """Status after payments: Settled once the assessed amount is paid, Part Settled before that."""
    assessed, settled = float(assessed or 0), float(settled or 0)
    return "Settled" if settled > 0 and settled >= assessed else "Part Settled"


def ageing_bucket(days: int) -> str:
    return "0-30" if days <= 30 else "31-60" if days <= 60 else "61-90" if days <= 90 else "90+"
