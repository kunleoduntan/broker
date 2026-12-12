"""Daily jobs."""
from datetime import date


def release_due_commission(today=None):
    """Daily: post every deferred commission or admin-fee release whose date has come."""
    from velora import get_list
    today = today or date.today()
    names = sorted({r["parent"] for r in get_list("Commission Release Line", filters=[["status", "=", "Pending"], ["release_date", "<=", today]],
                                                  fields=["parent"], limit=5000, ignore_permissions=True)})
    post_release_lines(names, today)


def posting_period_is_open(day) -> bool:
    """True when `day` falls in an open Financial Year and Financial Period, so a ledger entry can be dated on it."""
    from velora import get_list
    def open_on(doctype):
        rows = get_list(doctype, filters=[["start_date", "<=", day], ["end_date", ">=", day]], fields=["status"], limit=2, ignore_permissions=True)
        return len(rows) == 1 and rows[0]["status"] == "Open"
    return open_on("Financial Year") and open_on("Financial Period")


def post_release_lines(release_names, today, roles=None, only_open_periods=False):
    """Post the Pending lines of the given Commission Releases that are dated on or before `today`.

    Used by the daily job, and by a Debit Note when Broker Settings says to raise every release entry on submit.
    With `only_open_periods`, a line dated in a year or period that is not open yet stays Pending for the daily job to post when it opens.
    """
    from velora import get_doc
    from broker.engine.legs import transfer_posting
    from broker.velora_binding import documents as D
    from broker.velora_binding.releases import due_lines
    from broker.broker_module.doctype.debit_note.debit_note import _settings
    from broker.core.binding.posting import post_part

    roles = roles or D.role_map_from_settings(_settings())
    for name in release_names:
        cr = get_doc("Commission Release", name, ignore_permissions=True)
        source = get_doc("Debit Note", cr.debit_note, ignore_permissions=True) if cr.debit_note else get_doc("Opening Commission Balance", cr.opening_balance, ignore_permissions=True)   # the submitted document the money belongs to
        rows = [{"status": l.status, "release_date": l.release_date, "amount": l.amount, "row": l} for l in cr.lines]
        for item in due_lines(rows, today):
            row = item["row"]
            if only_open_periods and not item["zero"] and not posting_period_is_open(row.release_date):
                continue
            if item["zero"]:
                row.status = "Cancelled"
                continue
            posting = transfer_posting("Commission Release", f"{cr.name}/{row.name}", row.release_date, cr.currency,
                                       cr.from_role, cr.to_role, row.amount, "deferred amount earned")
            batch = post_part(source, posting, roles, app="broker", part=f"{cr.name}-{row.name}")
            row.status, row.posting_batch = "Posted", batch.name
        cr.save(ignore_permissions=True)


def run_renewal_diary(today=None, lead_days: int = 90):
    """Open a Renewal for every active policy nearing expiry, and mark policies that have run out."""
    from velora import get_doc, get_list, new_doc
    from broker.velora_binding.policies import OPEN_STAGES
    today = today or date.today()
    from datetime import timedelta
    horizon = today + timedelta(days=lead_days)
    have = {r["policy"] for r in get_list("Renewal", fields=["policy"], limit=100000, ignore_permissions=True)}
    for row in get_list("Policy", filters=[["status", "=", "Active"], ["end_date", "<=", horizon]],
                        fields=["name", "end_date", "gross_premium", "producer"], limit=100000, ignore_permissions=True):
        if row["name"] not in have:
            new_doc("Renewal", policy=row["name"], due_date=row["end_date"], expected_premium=row["gross_premium"],
                    assigned_to=row["producer"] or None).insert(ignore_permissions=True)
    for row in get_list("Policy", filters=[["status", "=", "Active"], ["end_date", "<", today]], fields=["name"], limit=100000, ignore_permissions=True):
        pol = get_doc("Policy", row["name"], ignore_permissions=True)
        pol.status = "Expired"
        pol.save(ignore_permissions=True)
        for r in get_list("Renewal", filters={"policy": row["name"]}, fields=["name", "stage"], ignore_permissions=True):
            if r["stage"] in OPEN_STAGES:
                ren = get_doc("Renewal", r["name"], ignore_permissions=True)
                ren.stage = "Lapsed"
                ren.save(ignore_permissions=True)


def expire_quotes(today=None):
    """Mark quotes whose validity has passed as Expired, on submissions still open."""
    from velora import get_doc, get_list
    today = today or date.today()
    for row in get_list("Risk Submission", filters=[["status", "in", ["Sent to Markets", "Quotes Received"]]], fields=["name"], limit=100000, ignore_permissions=True):
        sub = get_doc("Risk Submission", row["name"], ignore_permissions=True)
        changed = False
        for q in sub.quotes or []:
            if q.status == "Quoted" and q.valid_until and q.valid_until < today:
                q.status, changed = "Expired", True
        if changed:
            sub.save(ignore_permissions=True)


def import_public_requests():
    """Hourly: website requests become intakes for the team to review (only when switched on in Broker Settings)."""
    from broker.portal_service import import_public_requests as run
    return run()
