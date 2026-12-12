from datetime import date
from decimal import Decimal

from velora.reporting import Column, ReportBuilder

from broker.broker_module.doctype.debit_note.debit_note import _settings
from broker.velora_binding import insight_data as ID, insights as I
from broker.velora_binding.report_support import as_date

CLOSED = ("Settled", "Repudiated", "Closed")


def measures(start: date, end: date, cur: str, days: int, with_status: bool):
    """Every figure on the scorecard for one period."""
    dns = ID.debit_notes(start, end, cur)
    gross = sum((I._d(d["gross_premium"]) for d in dns), Decimal(0))
    comm = sum((I._d(d["commission_total"]) for d in dns), Decimal(0))
    fees = sum((I._d(d["admin_fee_total"]) for d in dns), Decimal(0))
    levy = sum((I._d(d["levy_total"]) for d in dns), Decimal(0))
    billed = sum((I._d(d["receivable_total"]) for d in dns), Decimal(0))
    rets = [r for r in ID.return_premiums(start, end)]
    returned = sum((I._d(r["return_gross"]) for r in rets), Decimal(0))
    comm_ret = sum((I._d(r["commission_returned"]) for r in rets), Decimal(0))
    rcs = {r["name"]: r for r in ID.receipts(start, end, cur)}
    received = sum((I._d(r["amount"]) for r in rcs.values()), Decimal(0))
    pairs = []
    if rcs:
        lines = ID.receipt_lines(list(rcs))
        base = {d["name"]: d for d in ID._in("Debit Note", "name", [l["debit_note"] for l in lines], ID.DN_FIELDS)}
        pairs = [(l["amount"], (rcs[l["parent"]]["posting_date"] - base[l["debit_note"]]["posting_date"]).days) for l in lines if l["debit_note"] in base]
    # money still owed at the end of the period, from receipts up to that date
    all_dn = ID.debit_notes(None, end, cur)
    paid_by = {}
    allrc = {r["name"]: r for r in ID.receipts(None, end, cur)}
    for l in ID.receipt_lines(list(allrc)):
        paid_by[l["debit_note"]] = paid_by.get(l["debit_note"], Decimal(0)) + I._d(l["amount"])
    owed = overdue_owed = Decimal(0)
    for d in all_dn:
        left = I._d(d["receivable_total"]) - paid_by.get(d["name"], Decimal(0))
        if left > 0:
            owed += left
            if (d["due_date"] or d["posting_date"]) < end:
                overdue_owed += left
    (summary, _o), _ = ID.remittance(end, cur)
    held = sum((s["unremitted"] for s in summary), Decimal(0)); late = sum((s["overdue"] for s in summary), Decimal(0))
    ren = ID._all("Renewal", [["due_date", ">=", start], ["due_date", "<=", end]], ["stage", "expected_premium"])
    kept = I.retention(ren)
    claims = ID._all("Claim", [["notified_date", ">=", start], ["notified_date", "<=", end]], ["name", "status", "policy"])
    notes = ID._all("Claim Settlement Note", [["docstatus", "=", 1], ["posting_date", ">=", start], ["posting_date", "<=", end], ["currency", "=", cur]], ["amount"])
    by_client = {}
    for d in dns:
        by_client[d["insured_name"]] = by_client.get(d["insured_name"], Decimal(0)) + I._d(d["gross_premium"])
    top5 = sum(sorted(by_client.values(), reverse=True)[:5], Decimal(0))
    live = ID._all("Policy", [["status", "in", ["Active", "Renewed"]], ["start_date", "<=", end], ["end_date", ">=", end], ["currency", "=", cur]], ["name"])
    open_claims = None
    if with_status:
        open_claims = len([c for c in ID._all("Claim", [["notified_date", "<=", end]], ["status"]) if c["status"] not in CLOSED])
    return {
        "debit_notes": Decimal(len(dns)), "gross": gross, "net_premium": gross - returned, "income": comm - comm_ret + fees, "rate": I.pct(comm - comm_ret, gross - returned),
        "billed": billed, "received": received, "collection": I.pct(received, billed), "days": I.weighted_average_days(pairs), "owed": owed, "overdue_owed": overdue_owed,
        "overdue_share": I.pct(overdue_owed, owed), "held": held, "late": late, "retention": kept["rate_by_count"], "open_renewals": Decimal(kept["open"]), "notified": Decimal(len(claims)),
        "claims_paid": sum((I._d(n["amount"]) for n in notes), Decimal(0)), "open_claims": None if open_claims is None else Decimal(open_claims), "top5": I.pct(top5, gross), "live": Decimal(len(live))}


LAYOUT = [  # (area, label, key, unit kind, good direction, note)
    ("Production", "Debit Notes issued", "debit_notes", "count", 1, ""), ("Production", "Gross premium written", "gross", "money", 1, ""), ("Production", "Net premium after returns", "net_premium", "money", 1, ""),
    ("Production", "Policies in force at period end", "live", "count", 1, "Status as it stands today"),
    ("Income", "Brokerage income (commission less returns, plus fees)", "income", "money", 1, "Billed, not yet earned"), ("Income", "Average commission rate", "rate", "percent", 0, ""),
    ("Collection", "Premium billed to insureds", "billed", "money", 1, ""), ("Collection", "Premium received", "received", "money", 1, ""), ("Collection", "Received against billed", "collection", "percent", 1, "Money received in the period against billing in the period"),
    ("Collection", "Average days to collect", "days", "days", -1, "Weighted by amount received"), ("Collection", "Owed by insureds at period end", "owed", "money", -1, ""),
    ("Collection", "Of which past due", "overdue_owed", "money", -1, ""), ("Collection", "Past due share of what is owed", "overdue_share", "percent", -1, ""),
    ("Remittance", "Premium held for insurers at period end", "held", "money", 0, "Money received that belongs to insurers"), ("Remittance", "Of which overdue to insurers", "late", "money", -1, "Past the deadline in Broker Settings"),
    ("Renewals", "Renewals kept (of those decided)", "retention", "percent", 1, ""), ("Renewals", "Renewals still open", "open_renewals", "count", 0, ""),
    ("Claims", "Claims notified", "notified", "count", 0, ""), ("Claims", "Claims paid by insurers", "claims_paid", "money", 0, "Settlement Notes in the period"), ("Claims", "Claims open at period end", "open_claims", "count", -1, "Status as it stands today; no comparison"),
    ("Clients", "Five largest clients' share of premium", "top5", "percent", -1, "Concentration risk"),
]


def execute(filters):
    end = as_date(filters.get("to_date"), date.today())
    start = as_date(filters.get("from_date"), end.replace(day=1))
    cur = filters.get("currency") or ID.base_currency()
    days = int(_settings().remittance_days or 30)
    pstart, pend = I.previous_range(start, end)
    now, before = measures(start, end, cur, days, True), measures(pstart, pend, cur, days, False)
    report = ReportBuilder("Broker Scorecard", columns=[
        Column("area", "Area"), Column("measure", "Measure"), Column("unit", "Unit"), Column("current", "This Period", "Float", total="none"), Column("previous", "Previous Period", "Float", total="none"),
        Column("change", "Change %", "Percent"), Column("signal", "Direction"), Column("note", "Note")])
    for area, label, key, kind, good, note in LAYOUT:
        a, b = now[key], before[key] if key != "open_claims" else None
        ch = I.change(a, b) if (a is not None and b is not None and kind != "percent" and kind != "days") else (None if a is None or b is None else (a - b))
        signal = ""
        if ch is not None and good and ch != 0:
            signal = "Better" if (ch > 0) == (good > 0) else "Worse"
        report.row({"area": area, "measure": label, "unit": cur if kind == "money" else ("%" if kind == "percent" else ("days" if kind == "days" else "count")),
                    "current": a, "previous": b, "change": ch, "signal": signal, "note": note})
    return report.build(subtitle=f"{start.isoformat()} to {end.isoformat()} against {pstart.isoformat()} to {pend.isoformat()}, in {cur}",
                        notes=["Percent and day measures show the change in points or days; money and count measures show the change as a percentage of the previous period.",
                               "Figures that depend on status today (policies in force, open claims) are not rebuilt as of the earlier date. Premium held for insurers and overdue amounts are rebuilt from the receipts and payments up to each period end."])
