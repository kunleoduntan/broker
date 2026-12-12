"""Database reads for reinsurance documents (the rules themselves live in ``treaties``)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Dict, List

from velora import get_doc, get_list, throw

from . import treaties as T
from .documents import _d


def security_mode() -> str:
    rows = get_list("Broker Settings", fields=["name"], limit=1, ignore_permissions=True)
    if not rows:
        return "Warn"
    return get_doc("Broker Settings", rows[0]["name"], ignore_permissions=True).get("reinsurer_security_enforcement") or "Warn"


def security_records(reinsurers: List[str]) -> Dict[str, dict]:
    if not reinsurers:
        return {}
    rows = get_list("Reinsurer Security", filters=[["reinsurer", "in", list(set(reinsurers))]],
                    fields=["reinsurer", "status", "approved_until", "maximum_line"], limit=1000, ignore_permissions=True)
    return {r["reinsurer"]: r for r in rows}


def note_role(party: str, flag: str, label: str = "") -> None:
    """A party is whatever its documents make it. Using it as a cedant, reinsurer, insurer or agent records that role and makes sure its ERP Customer or Supplier exists."""
    from broker.velora_binding import parties
    used_as = {v: k for k, v in parties.USED_AS.items()}[flag]
    parties.erp_id(party, parties.ROLE_SIDE[flag], used_as)


def check_panel_security(doc, today: date, binding: bool) -> None:
    """Set the warning text; under Block, refuse when the document is being bound."""
    mode = security_mode()
    rows = list(doc.reinsurers or [])
    records = security_records([r.reinsurer for r in rows])
    problems = T.panel_security_problems(rows, records, today, mode)
    doc.security_warning = ("; ".join(problems))[:140]
    if problems and mode == "Block" and binding:
        throw("Cannot bind: " + "; ".join(problems) + ". Approve the reinsurer in Reinsurer Security, or change the rule in Broker Settings.")


def prior_recovered_by_layer(treaty: str, exclude: str = "") -> Dict[int, Decimal]:
    rows = get_list("Reinsurance Recovery", filters={"treaty": treaty, "docstatus": 1}, fields=["name"], limit=100000, ignore_permissions=True)
    out: Dict[int, Decimal] = {}
    for r in rows:
        if r["name"] == exclude:
            continue
        doc = get_doc("Reinsurance Recovery", r["name"], ignore_permissions=True)
        for lr in doc.layers or []:
            out[int(lr.layer_no)] = out.get(int(lr.layer_no), Decimal(0)) + _d(lr.recovery, "recovery")
    return out


def account_figures_for(account) -> dict:
    """Figures for a Reinsurance Account that names a treaty."""
    treaty = get_doc("Reinsurance Treaty", account.treaty, ignore_permissions=True)
    layer = int(account.layer_no or 0)
    if treaty.treaty_type == "Excess of Loss" and layer not in {int(l.layer_no) for l in treaty.layers}:
        throw("Choose one of the treaty's layers for an excess of loss account.")
    if treaty.treaty_type != "Excess of Loss" and layer != 0:
        throw("Leave the layer at 0 unless the treaty is excess of loss.")
    bdx = []
    for b in get_list("Treaty Bordereau", filters={"treaty": account.treaty, "status": "Final"},
                      fields=["name", "kind", "period_start", "period_end", "total_ceded_premium", "total_ceded_return", "total_ceded_paid"],
                      limit=100000, ignore_permissions=True):
        if b["period_start"] >= account.period_start and b["period_end"] <= account.period_end:
            bdx.append({"kind": b["kind"], "ceded_premium": b["total_ceded_premium"], "ceded_return": b["total_ceded_return"], "ceded_paid": b["total_ceded_paid"]})
    recs = []
    for r in get_list("Reinsurance Recovery", filters={"treaty": account.treaty, "docstatus": 1, "settlement_method": "Through Account"},
                      fields=["name", "loss_date", "recovery_total", "reinstatement_premium"], limit=100000, ignore_permissions=True):
        if not (account.period_start <= r["loss_date"] <= account.period_end):
            continue
        if treaty.treaty_type == "Excess of Loss":
            doc = get_doc("Reinsurance Recovery", r["name"], ignore_permissions=True)
            rows = [l for l in doc.layers if int(l.layer_no) == layer]
            recs.append({"recovery_total": sum((_d(l.recovery, "recovery") for l in rows), Decimal(0)),
                         "reinstatement_premium": sum((_d(l.reinstatement_premium, "reinstatement") for l in rows), Decimal(0))})
        else:
            recs.append(r)
    figs = T.account_figures(treaty, layer, bdx, recs)
    if treaty.treaty_type == "Excess of Loss":
        figs["premium"] += _d(account.instalment_premium, "instalment premium")
    return figs
