from velora import throw, get_doc
from velora_erp.finance.report.account_ledger.account_ledger import execute as account_ledger


def execute(filters):
    party = (filters.get("insurer") or "").strip()
    if not party:
        throw("Select an Insurer to run the statement.")
    erp = get_doc("Insurance Party", party).get("supplier")
    if not erp:
        throw(f"{party} has no ERP Supplier linked, so it has no ledger activity.")
    result = account_ledger({"party": erp, "party_type": "Supplier",
                              "from_date": filters.get("from_date"), "to_date": filters.get("to_date")})
    result.title = "Insurer Statement — " + party
    return result
