"""Run: python3 examples/demo.py   (from the repository root)"""
import sys
from datetime import date
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from broker.engine import (CoBroker, InsurerShare, PartyRef, PremiumInput, compute_premium, debit_note_posting,
                           credit_note_postings, release_schedule)
from broker.rulepacks.nigeria import nigeria_options, nigeria_rules

inp = PremiumInput(
    insured=PartyRef("customer", "ACME"), gross_premium=D("1000000"), posting_date=date(2026, 3, 15),
    jurisdiction="NG", class_code="other",
    insurers=[InsurerShare(PartyRef("supplier", "AXA"), D(100), D(15))],
    lead_share_pct=D(60), co_brokers=[CoBroker(PartyRef("supplier", "BRK-A"), D(70)), CoBroker(PartyRef("supplier", "BRK-B"), D(30))],
    admin_fee_rate=D(10), deduct_admin_fee=True)
rules, opts = nigeria_rules(), nigeria_options()
res = compute_premium(inp, rules, opts)
dn = debit_note_posting("DN-0001", inp, res, opts, "NGN", date(2026, 3, 15), date(2027, 3, 14))

def show(p):
    print(f"\n{p.source_type} {p.source_id}")
    for l in p.legs:
        who = f" [{l.party.id}]" if l.party else ""
        dr = f"{l.amount:>14,.2f}" if l.side == "Dr" else " " * 14
        cr = f"{l.amount:>14,.2f}" if l.side == "Cr" else " " * 14
        print(f"  {l.role + who:<34}{dr}{cr}")
    print(f"  {'total':<34}{p.total('Dr'):>14,.2f}{p.total('Cr'):>14,.2f}")

show(dn)
for cn in credit_note_postings("DN-0001", res, date(2026, 3, 15), "NGN").values():
    show(cn)
print("\nCommission release (daily weighting):")
for line in release_schedule(res.lead_commission, date(2026, 3, 15), date(2027, 3, 14))[:4]:
    print(f"  {line.release_date}  {line.amount:>12,.2f}")
print("  ...")
