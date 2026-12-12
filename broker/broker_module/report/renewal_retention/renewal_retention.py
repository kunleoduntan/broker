from datetime import date

from velora.reporting import Column, ReportBuilder

from broker.velora_binding import insight_data as ID, insights as I
from broker.velora_binding.report_support import as_date, month_key


def execute(filters):
    start, end = as_date(filters.get("from_date")), as_date(filters.get("to_date"), date.today())
    group_by = filters.get("group_by") or "Class"
    ren = ID._all("Renewal", [["due_date", ">=", start], ["due_date", "<=", end]], ["name", "policy", "insured_name", "stage", "due_date", "assigned_to", "expected_premium"])
    pol = ID.policies([r["policy"] for r in ren])
    labels = ID.class_labels()
    def key(r):
        if group_by == "Month":
            return month_key(r["due_date"])
        if group_by == "Handler":
            return r["assigned_to"] or "(unassigned)"
        if group_by == "Insured":
            return r["insured_name"] or "(none)"
        return labels.get(pol.get(r["policy"], {}).get("class_code"), "(none)")
    buckets = {}
    for r in ren:
        buckets.setdefault(key(r), []).append(r)
    report = ReportBuilder("Renewal Retention", columns=[
        Column("group", group_by), Column("renewed", "Renewed", "Int"), Column("lost", "Lost Or Lapsed", "Int"), Column("open", "Still Open", "Int"),
        Column("rate_count", "Kept By Count %", "Percent"), Column("renewed_premium", "Premium Kept", "Currency"), Column("lost_premium", "Premium Lost", "Currency"), Column("rate_premium", "Kept By Premium %", "Percent")])
    total_rows = []
    for k in sorted(buckets):
        r = I.retention(buckets[k]); total_rows += buckets[k]
        report.row({"group": k, "renewed": r["renewed"], "lost": r["lost"], "open": r["open"], "rate_count": r["rate_by_count"], "renewed_premium": I.money(r["renewed_premium"]),
                    "lost_premium": I.money(r["lost_premium"]), "rate_premium": r["rate_by_premium"]})
    t = I.retention(total_rows)
    heads = [{"label": "Kept by count", "value": t["rate_by_count"], "fieldtype": "Percent"}, {"label": "Kept by premium", "value": t["rate_by_premium"], "fieldtype": "Percent"},
             {"label": "Still open", "value": t["open"], "fieldtype": "Int"}]
    return report.build(summary=heads, notes=["Only renewals that have an outcome count towards the rate: Renewed against Lost and Lapsed. Renewals still being worked are shown apart, because they are neither kept nor lost yet.",
                                              "Premium is the expected premium recorded on each renewal."])
