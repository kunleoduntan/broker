from datetime import date
from decimal import Decimal

from velora.reporting import Column, ReportBuilder

from broker.velora_binding import insight_data as ID, insights as I
from broker.velora_binding.report_support import as_date, month_key

CLOSED = ("Settled", "Repudiated", "Closed")


def execute(filters):
    start, end = as_date(filters.get("from_date")), as_date(filters.get("to_date"), date.today())
    group_by = filters.get("group_by") or "Insurer"
    cur = filters.get("currency") or ID.base_currency()
    claims = ID._all("Claim", [["notified_date", ">=", start], ["notified_date", "<=", end]], ["name", "policy", "insurer", "status", "notified_date", "claimed_amount"])
    pol = ID.policies([c["policy"] for c in claims])
    claims = [c for c in claims if (pol.get(c["policy"], {}).get("currency") or cur) == cur]
    pmap, labels = ID.parties(), ID.class_labels()
    notes = ID._in("Claim Settlement Note", "claim", [c["name"] for c in claims], ["claim", "posting_date", "amount"], [["docstatus", "=", 1]])
    paid, first = {}, {}
    for n in notes:
        paid[n["claim"]] = paid.get(n["claim"], Decimal(0)) + I._d(n["amount"])
        first[n["claim"]] = min(first.get(n["claim"], n["posting_date"]), n["posting_date"])
    def key(c):
        if group_by == "Month":
            return month_key(c["notified_date"])
        if group_by == "Class":
            return labels.get(pol.get(c["policy"], {}).get("class_code"), "(none)")
        return pmap.get(c["insurer"], {}).get("party_name") or c["insurer"] or "(none)"
    buckets = {}
    for c in claims:
        buckets.setdefault(key(c), []).append(c)
    premium = {}
    if group_by != "Month":
        dns = ID.debit_notes(start, end, cur)
        shares = ID.dn_insurers([d["name"] for d in dns]) if group_by == "Insurer" else {}
        for d in dns:
            if group_by == "Class":
                premium[labels.get(d["class_code"], d["class_name"])] = premium.get(labels.get(d["class_code"], d["class_name"]), 0) + I._d(d["gross_premium"])
            else:
                for sh in shares.get(d["name"], []):
                    nm = sh["insurer_name"] or sh["insurer"]
                    premium[nm] = premium.get(nm, 0) + I._d(d["gross_premium"]) * I._d(sh["proportion"]) / 100
    report = ReportBuilder("Claims Performance", columns=[
        Column("group", group_by), Column("notified", "Notified", "Int"), Column("open", "Open", "Int"), Column("settled", "Settled", "Int"), Column("repudiated", "Repudiated", "Int"),
        Column("repudiation_rate", "Repudiated %", "Percent"), Column("claimed", "Claimed", "Currency"), Column("paid", "Paid", "Currency"), Column("paid_ratio", "Paid Of Claimed %", "Percent"),
        Column("avg_days", "Average Days To Settle", "Float", total="none"), *[Column(f"age{i}", b, "Int") for i, b in enumerate(I.CLAIM_AGE_BUCKETS)],
        Column("claims_ratio", "Paid Against Premium %", "Percent")])
    all_open = 0
    for k in sorted(buckets):
        cs = buckets[k]
        opened = [c for c in cs if c["status"] not in CLOSED]
        all_open += len(opened)
        ages = [I.claim_age_bucket((end - c["notified_date"]).days) for c in opened]
        days = [(first[c["name"]] - c["notified_date"]).days for c in cs if c["name"] in first]
        got = sum((paid.get(c["name"], Decimal(0)) for c in cs), Decimal(0))
        claimed = sum((I._d(c["claimed_amount"]) for c in cs), Decimal(0))
        row = {"group": k, "notified": len(cs), "open": len(opened), "settled": sum(1 for c in cs if c["status"] == "Settled"), "repudiated": sum(1 for c in cs if c["status"] == "Repudiated"),
               "claimed": I.money(claimed), "paid": I.money(got), "paid_ratio": I.pct(got, claimed), "avg_days": (Decimal(sum(days)) / len(days)).quantize(Decimal("0.1")) if days else None,
               "claims_ratio": I.pct(got, premium.get(k, 0)) if group_by != "Month" else None}
        row["repudiation_rate"] = I.pct(row["repudiated"], len(cs))
        for i, b in enumerate(I.CLAIM_AGE_BUCKETS):
            row[f"age{i}"] = ages.count(b)
        report.row(row)
    return report.build(summary=[{"label": "Claims notified", "value": len(claims), "fieldtype": "Int"}, {"label": "Open at period end", "value": all_open, "fieldtype": "Int"}],
                        notes=["Claims notified in the period, in the currency chosen. Paid is the total of submitted Claim Settlement Notes. Days to settle run from notification to the first settlement note. Open claims are aged to the To Date.",
                               "Paid Against Premium compares what insurers paid on these claims with the gross premium you placed with them (or in the class) in the same period. It is an indication of how the business is running, not an insurer's loss ratio."])
