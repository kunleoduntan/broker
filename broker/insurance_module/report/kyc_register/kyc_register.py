from datetime import date

from velora import get_doc, get_list
from velora.reporting import Column, ReportBuilder

from broker.core.engine import kyc as K


def register_rows(parties, today, within_days=60):
    """parties: dicts with party facts and ``identifications``. Flags what needs attention and why."""
    rows = []
    for p in parties:
        expiring = K.expiring(p.get("identifications", []), today, within_days)
        review = p.get("kyc_review_due")
        notes = []
        if p.get("kyc_status") in ("Pending", "In Review", "Rejected", "Expired"):
            notes.append(f"KYC {p['kyc_status'].lower()}")
        if review and review < today:
            notes.append("review overdue")
        notes += [f"{i['id_type']} {'expired' if i['days_left'] < 0 else 'expires in %d days' % i['days_left']}" for i in expiring]
        rows.append({"party": p["name"], "party_name": p["party_name"], "party_type": p.get("party_type") or "", "kyc_status": p.get("kyc_status") or "",
                     "risk_rating": p.get("risk_rating") or "", "review_due": review, "attention": "; ".join(notes)})
    rows.sort(key=lambda r: (not r["attention"], r["party_name"]))
    return rows


def execute(filters):
    today = date.today()
    parties = []
    for row in get_list("Insurance Party", filters={"disabled": 0}, fields=["name"], limit=100000, ignore_permissions=True):
        d = get_doc("Insurance Party", row["name"], ignore_permissions=True)
        parties.append({"name": d.name, "party_name": d.party_name, "party_type": d.party_type, "kyc_status": d.kyc_status, "risk_rating": d.risk_rating,
                        "kyc_review_due": d.kyc_review_due,
                        "identifications": [{"id_type": i.id_type, "expiry_date": i.expiry_date} for i in d.identifications or []]})
    rows = register_rows(parties, today, int(filters.get("within_days") or 60))
    if filters.get("only_attention"):
        rows = [r for r in rows if r["attention"]]
    report = ReportBuilder("KYC Register", columns=[
        Column("party_name", "Party"), Column("party_type", "Type"), Column("kyc_status", "KYC Status"), Column("risk_rating", "Risk"),
        Column("review_due", "Next Review", "Date"), Column("attention", "Needs Attention")])
    for r in rows:
        report.row(r)
    return report.build(summary=[{"label": "Parties", "value": len(rows), "fieldtype": "Int"},
                                 {"label": "Needing attention", "value": sum(1 for r in rows if r["attention"]), "fieldtype": "Int"}])
