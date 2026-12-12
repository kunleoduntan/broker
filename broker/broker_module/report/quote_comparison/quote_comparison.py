from velora import get_doc
from velora.reporting import Column, ReportBuilder

from broker.velora_binding.quotes import comparison_notes, rank_quotes


def comparison_rows(quotes, sum_insured):
    ranks = rank_quotes(quotes)
    rows = []
    for q in sorted(quotes, key=lambda q: (ranks.get(q["insurer"], 99), q["insurer"])):
        live = q.get("status") in ("Quoted", "Accepted")
        rate = (float(q["premium"]) / float(sum_insured) * 100) if live and float(sum_insured or 0) else None
        rows.append({"insurer": q["insurer"], "status": q["status"], "rank": ranks.get(q["insurer"], 0) or None, "premium": q.get("premium") if live else None,
                     "rate": rate, "commission": q.get("commission_rate") if live else None, "excess": q.get("excess"), "valid_until": q.get("valid_until"),
                     "share": q.get("share_pct") if q["status"] == "Accepted" else None})
    return rows


def execute(filters):
    sub = get_doc("Risk Submission", filters["submission"])
    quotes = [{"insurer": q.insurer, "status": q.status, "premium": q.premium, "commission_rate": q.commission_rate, "excess": q.excess, "valid_until": q.valid_until,
               "share_pct": q.share_pct} for q in sub.quotes or []]
    report = ReportBuilder("Quote Comparison", columns=[
        Column("insurer", "Insurer"), Column("status", "Status"), Column("rank", "Price Rank", "Int"), Column("premium", "Premium", "Currency"),
        Column("rate", "Rate % of Sum Insured", "Float"), Column("commission", "Commission %", "Float"), Column("excess", "Excess", "Currency"),
        Column("valid_until", "Valid Until", "Date"), Column("share", "Share %", "Float")])
    for r in comparison_rows(quotes, sub.sum_insured):
        report.row(r)
    return report.build(notes=comparison_notes(quotes))
