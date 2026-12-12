"""Pure shaping for the Premium Control report (the ledger query lives in the report itself)."""
from __future__ import annotations

from decimal import Decimal
from typing import Dict, List, Mapping

KIND = {"premium_clearing": "Insurer", "due_to_co_brokers": "Co-Broker"}


def premium_control_rows(balances: List[dict], accounts: Mapping[str, str]) -> List[Dict[str, object]]:
    """balances: rows of account, party, owed (credit minus debit). Settled (zero) payees are omitted."""
    by_account = {acc: role for role, acc in accounts.items()}
    rows = []
    for b in balances:
        owed = Decimal(str(b["owed"]))
        if owed == 0 or b["account"] not in by_account:
            continue
        rows.append({"payee": b["party"] or "(no party)", "kind": KIND[by_account[b["account"]]], "owed": owed})
    rows.sort(key=lambda r: (r["kind"] != "Insurer", r["payee"]))
    total = sum((r["owed"] for r in rows), Decimal(0))
    if rows:
        rows.append({"payee": "Total", "kind": "", "owed": total})
    return rows


STATEMENT_ROLES = [("commission_deferred", "Deferred commission", "liability"), ("commission_income", "Commission earned", "income"),
                   ("admin_fee_deferred", "Deferred admin fee", "liability"), ("admin_fee_income", "Admin fee earned", "income")]


def commission_statement_rows(opening: Mapping[str, Dict[str, Decimal]], movement: Mapping[str, Dict[str, Decimal]]):
    """opening/movement: per role, {'debit', 'credit'}. Liability roles show opening, added, released, closing (credit-positive);
    income roles show the amount earned in the period."""
    z = {"debit": Decimal(0), "credit": Decimal(0)}
    rows = []
    for role, label, kind in STATEMENT_ROLES:
        o, m = opening.get(role, z), movement.get(role, z)
        if kind == "liability":
            op = Decimal(o["credit"]) - Decimal(o["debit"])
            added, released = Decimal(m["credit"]), Decimal(m["debit"])
            if op or added or released:
                rows.append({"item": label, "opening": op, "added": added, "released": released, "closing": op + added - released})
        else:
            earned = Decimal(m["credit"]) - Decimal(m["debit"])
            if earned:
                rows.append({"item": label, "opening": Decimal(0), "added": earned, "released": Decimal(0), "closing": earned})
    return rows
