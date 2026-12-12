"""Broker posting adapter: the shared adapter from broker.core with broker role requirements."""
from __future__ import annotations

from typing import Dict, Mapping

from broker.core.binding import posting as core

from ..engine import roles as R
from ..engine.legs import Posting
from ..engine.rules import PolicyOptions, RuleSet

APP = "broker"
PARTY_ROLES, party_type, account_for = core.PARTY_ROLES, core.party_type, core.account_for


def idempotency_key(source_type: str, source_id: str, event: str = "original") -> str:
    return core.idempotency_key(APP, source_type, source_id, event)


def to_instruction(posting: Posting, role_map: Mapping[str, str], **kw):
    return core.to_instruction(posting, role_map, app=APP, **kw)


def BrokerPostingAdapter(build, load_role_map, exchange_rate=lambda source: "1"):
    return core.PostingAdapter(APP, build, load_role_map, exchange_rate)


submit_to_ledger = core.submit_to_ledger


def finance_readiness(role_map: Mapping[str, str], rules: RuleSet, opts: PolicyOptions, **kw) -> Dict[str, object]:
    """Go-live check: every role in use must have an ERP account."""
    return core.readiness(role_map, R.required_roles(rules, opts, **kw))


def persist(doc, **values):
    """Write fields on a submitted document inside its own transaction (documents have no per-field setter)."""
    from sqlalchemy import update
    from velora import db
    from velora.db.tables import get_table
    db.conn().execute(update(get_table(doc.doctype)).where(get_table(doc.doctype).c.name == doc.name).values(**values))
    for k, v in values.items():
        setattr(doc, k, v)
