"""Sample approval workflows for the Broker documents (offered switched off; each company shapes its own in Settings > Workflows)."""
from __future__ import annotations

APPROVAL_DOCTYPES = ("Debit Note", "Return Premium", "Reinsurance Account", "Reinsurance Recovery", "Claim Settlement Note", "Producer Statement", "Opening Commission Balance")
APPROVERS = ["Finance Manager"]


def definition(doctype: str, approvers=None) -> dict:
    roles = list(approvers or APPROVERS)

    def tr(action, a, b):
        return {"action": action, "label": action, "from_state": a, "to_state": b, "roles": roles, "users": [],
                "approval_mode": "single", "required_approvals": 1,
                "prevent_self_approval": action in ("Approve", "Reject")}
    return {"name": f"SAMPLE (off) - {doctype} Approval", "doctype": doctype, "initial_state": "Pending", "state_field": "approval_status",
            "states": [{"name": "Pending"}, {"name": "Approved", "allows_submit": True, "locks_content": True}, {"name": "Rejected"}],
            "transitions": [tr("Approve", "Pending", "Approved"), tr("Reject", "Pending", "Rejected"),
                            tr("Reopen", "Approved", "Pending"), tr("Reopen for correction", "Rejected", "Pending")],
            "enabled": False}


def templates() -> list:
    return [definition(d) for d in APPROVAL_DOCTYPES]
