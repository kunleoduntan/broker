"""Maker-checker for insurance documents, using the ERP's own approval helpers.

Who approves, and in how many steps, is the company's workflow (Settings > Workflows); the code only refuses to submit
a document that is not approved, and keeps the approver's identity system-controlled.
"""


def check_transition(doc):
    from velora_erp.finance.source_documents import validate_approval_transition
    validate_approval_transition(doc)


def require_approved(doc):
    from velora_erp.finance.source_documents import ensure_approved
    ensure_approved(doc, required=True)
