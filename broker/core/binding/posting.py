"""Generic posting adapter for VeloraERP, shared by every insurance app.

Apps build balanced legs that name account *roles*. This module converts them
into a VeloraERP ``PostingInstruction`` using the company's role-to-account map,
and reports which roles are still unmapped. VeloraERP is imported lazily.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Callable, Dict, Iterable, List, Mapping

from ..engine.errors import ValidationError

PARTY_ROLES = {"receivable_control", "payable_control", "claims_due_from_insurer", "claims_payable_to_insured"}


def party_type(kind: str) -> str:
    return "Customer" if kind == "customer" else "Supplier"


def idempotency_key(app: str, source_type: str, source_id: str, event: str = "original") -> str:
    return f"{app}-{source_type.lower().replace(' ', '-')}:{source_id}:{event}"


def account_for(role: str, role_map: Mapping[str, str]) -> str:
    account = role_map.get(role)
    if not account:
        raise ValidationError(f"Settings have no account mapped for '{role}'. Map it before posting.")
    return account


def to_instruction(posting, role_map: Mapping[str, str], *, app: str, exchange_rate="1", remarks: str = "", event: str = "original"):
    """Convert a validated Posting (legs with role, side, amount, party) into a PostingInstruction."""
    from velora_erp.finance.adapters import PostingInstruction, PostingLine  # lazy: needs the ERP

    posting.validate()
    lines = []
    for leg in posting.legs:
        account = account_for(leg.role, role_map)
        pt = pid = None
        if leg.party is not None:
            pt, pid = party_type(leg.party.kind), leg.party.id
        elif leg.role in PARTY_ROLES:
            raise ValidationError(f"Leg '{leg.role}' needs a party.")
        lines.append(PostingLine(
            account=account,
            debit=leg.amount if leg.side == "Dr" else Decimal("0"),
            credit=leg.amount if leg.side == "Cr" else Decimal("0"),
            party_type=pt, party=pid,
            line_description=leg.memo or f"{posting.source_type} {posting.source_id}",
            transaction_date=posting.posting_date))
    return PostingInstruction(
        posting_date=posting.posting_date, currency=posting.currency,
        exchange_rate=Decimal(str(exchange_rate)),
        idempotency_key=idempotency_key(app, posting.source_type, posting.source_id, event),
        lines=tuple(lines), posting_event="Original", remarks=remarks)


@dataclass
class PostingAdapter:
    """Implements the ERP ``build_posting(source)`` contract."""
    app: str
    build: Callable[[object], object]
    load_role_map: Callable[[], Mapping[str, str]]
    exchange_rate: Callable[[object], object] = lambda source: "1"

    def build_posting(self, source):
        return to_instruction(self.build(source), self.load_role_map(), app=self.app,
                              exchange_rate=self.exchange_rate(source),
                              remarks=getattr(source, "narration", "") or "")


def submit_to_ledger(doc, adapter: PostingAdapter):
    from velora_erp.finance.adapters import post_source_document
    return post_source_document(doc, adapter)


def readiness(role_map: Mapping[str, str], required: Iterable[str]) -> Dict[str, object]:
    missing: List[str] = [r for r in required if not role_map.get(r)]
    return {"ready": not missing, "missing_roles": missing,
            "message": "Ready to post." if not missing else
            "Map these roles to ERP accounts in Settings: " + ", ".join(missing)}


def post_part(doc, posting, role_map: Mapping[str, str], *, app: str, part: str, exchange_rate="1", remarks: str = ""):
    """Post one of several independent postings that belong to the same document (for example each monthly release).

    Uses the ERP's public posting service directly because ``source_part`` keeps each part's source key distinct.
    """
    from velora_erp.finance.engine import post_financial_transaction  # lazy: needs the ERP

    instruction = to_instruction(posting, role_map, app=app, exchange_rate=exchange_rate, remarks=remarks, event=f"part-{part}")
    return post_financial_transaction(
        source_doctype=doc.doctype, source_name=doc.name, posting_date=instruction.posting_date,
        currency=instruction.currency, exchange_rate=instruction.exchange_rate, posting_event="Original",
        remarks=remarks, idempotency_key=instruction.idempotency_key,
        lines=[l.as_payload() for l in instruction.lines], source_part=str(part))
