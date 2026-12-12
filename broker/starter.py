"""First-day setup for a new broker: the accounts the posting engine needs, made and mapped in one step.

``install_starter_accounts()`` only fills gaps. Anything already mapped in Broker Settings is left alone, an existing control account is
reused rather than duplicated, and a role whose account already exists under the same code is mapped to it. It never changes or deletes
an account. Accounts are plain ERP accounts that the company's accountant can rename or renumber afterwards.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from velora import get_doc, get_list, new_doc

# role, suggested code, name, root type, account type, extra fields
STARTER = [
    ("receivable_control", "1100", "Premium receivable (insureds)", "Asset", "RECEIVABLE", {"is_control_account": 1, "control_account_type": "Receivables"}),
    ("claims_due_from_insurer", "1300", "Claims due from insurers", "Asset", "RECEIVABLE", {}),
    ("payable_control", "2100", "Payable to insurers and co-brokers", "Liability", "PAYABLE", {"is_control_account": 1, "control_account_type": "Payables"}),
    ("premium_clearing", "2110", "Premium clearing (insurers)", "Liability", "PAYABLE", {}),
    ("due_to_co_brokers", "2120", "Due to co-brokers", "Liability", "PAYABLE", {}),
    ("claims_payable_to_insured", "2150", "Claims payable to insureds", "Liability", "PAYABLE", {}),
    ("commission_deferred", "2130", "Deferred commission", "Liability", "DEFERRED_INCOME", {}),
    ("admin_fee_deferred", "2140", "Deferred admin fee", "Liability", "DEFERRED_INCOME", {}),
    ("output_tax_commission", "2200", "VAT on commission", "Liability", "TAX_PAYABLE", {}),
    ("output_tax_admin_fee", "2210", "VAT on admin fee", "Liability", "TAX_PAYABLE", {}),
    ("withholding_tax_payable", "2220", "Tax withheld from producers", "Liability", "TAX_PAYABLE", {}),
    ("levy_payable:NAICOM", "2300", "NAICOM levy payable", "Liability", "TAX_PAYABLE", {}),
    ("commission_income", "4000", "Brokerage commission income", "Income", "REVENUE", {}),
    ("admin_fee_income", "4010", "Admin fee income", "Income", "REVENUE", {}),
    ("reinsurance_brokerage_income", "4020", "Reinsurance brokerage income", "Income", "REVENUE", {}),
    ("levy_expense:NAICOM", "5000", "NAICOM levy expense", "Expense", "OPERATING_EXPENSE", {}),
    ("producer_commission_expense", "5100", "Producer commission", "Expense", "OPERATING_EXPENSE", {}),
    ("opening_balance_equity", "3000", "Opening balance equity", "Equity", "EQUITY", {}),
]
OPTIONAL = {"producer_commission_expense", "withholding_tax_payable", "opening_balance_equity", "output_tax_admin_fee", "admin_fee_deferred", "admin_fee_income"}


def _leaf_group(root: str) -> str:
    rows = get_list("Account Group", filters={"root_type": root, "is_group": 0}, fields=["name", "disabled"], limit=50, ignore_permissions=True)
    for r in rows:
        if not r.get("disabled"):
            return r["name"]
    return new_doc("Account Group", group_code=f"BRK-{root[:3].upper()}", group_name=f"Broker {root}", root_type=root, is_group=0).insert(ignore_permissions=True).name


def _free_code(code: str, taken: set) -> str:
    n = int(code)
    while str(n) in taken:
        n += 1
    return str(n)


def plan(required_roles: List[str], mapped: Dict[str, str], include_optional: bool = True) -> List[dict]:
    """Which roles still need an account. Pure: no database."""
    out = []
    for role, code, name, root, typ, extra in STARTER:
        wanted = role in required_roles or (include_optional and role in OPTIONAL)
        if wanted and not mapped.get(role):
            out.append({"role": role, "code": code, "name": name, "root": root, "type": typ, "extra": extra})
    return out


def _norm(text) -> str:
    return " ".join(str(text or "").lower().split())


def install_starter_accounts(include_optional: bool = True, settings=None, save: bool = True) -> Dict[str, List[str]]:
    """Find or create the accounts the posting roles need and map them. With ``settings`` given (the Broker Settings being edited), the
    mapping is written into that document and ``save`` should be False so the caller's own save stores it."""
    from broker.broker_module.doctype.debit_note.debit_note import _rules, _settings
    from broker.engine.roles import required_roles
    from broker.velora_binding import documents as D
    if settings is None:
        if not get_list("Broker Settings", fields=["name"], limit=1, ignore_permissions=True):
            new_doc("Broker Settings").insert(ignore_permissions=True)   # the defaults are the recommended policies
        s = _settings()
    else:
        s = settings
    mapped = dict(D.role_map_from_settings(s))
    todo = plan(required_roles(_rules(s), D.options_from_settings(s), uses_producers=True), mapped, include_optional)
    accounts = get_list("Account", fields=["name", "account_code", "account_name", "is_control_account", "control_account_type", "disabled", "is_group"], limit=200000, ignore_permissions=True)
    taken = {str(a["account_code"]) for a in accounts}
    by_code = {str(a["account_code"]): a for a in accounts}
    report = {"created": [], "reused": [], "kept": sorted(mapped)}
    rows = [{"role": r.role, "account": r.account} for r in s.role_accounts or []]
    for t in todo:
        reuse: Optional[str] = None
        if t["extra"].get("is_control_account"):
            for a in accounts:
                if a.get("is_control_account") and a.get("control_account_type") == t["extra"]["control_account_type"] and not a.get("disabled"):
                    reuse = a["name"]; break
        if not reuse and t["code"] in by_code and by_code[t["code"]]["account_name"] == t["name"]:
            reuse = by_code[t["code"]]["name"]
        if not reuse:   # the chart pack (or the accountant) may have created it under another code: match on the name
            for a in accounts:
                if not a.get("disabled") and not a.get("is_group") and _norm(a["account_name"]) == _norm(t["name"]):
                    reuse = a["name"]; break
        if reuse:
            rows.append({"role": t["role"], "account": reuse}); report["reused"].append(f"{t['role']} -> {reuse}"); continue
        code = _free_code(t["code"], taken); taken.add(code)
        acc = new_doc("Account", account_code=code, account_name=t["name"], account_group=_leaf_group(t["root"]), account_type=t["type"], allow_manual_posting=1,
                      **t["extra"]).insert(ignore_permissions=True)
        rows.append({"role": t["role"], "account": acc.name}); report["created"].append(f"{t['role']} -> {code} {t['name']}")
    changed = False
    if todo:
        s.role_accounts = []
        for r in rows:
            s.append("role_accounts", r)
        changed = True
    if not s.receipt_accounts:   # where receipts are banked: reuse a bank account if one exists, else make one
        found = get_list("Account", filters={"account_type": "BANK", "disabled": 0}, fields=["name"], limit=1, ignore_permissions=True)
        if found:
            acct = found[0]["name"]; report["reused"].append(f"receipts -> {acct}")
        else:
            code = _free_code("1010", taken); taken.add(code)
            acct = new_doc("Account", account_code=code, account_name="Bank - premium receipts", account_group=_leaf_group("Asset"), account_type="BANK",
                           allow_manual_posting=1).insert(ignore_permissions=True).name
            report["created"].append(f"receipts -> {code} Bank - premium receipts")
        s.append("receipt_accounts", {"method": "Bank Transfer", "account": acct, "is_default": 1})
        changed = True
    if changed and save:
        s.save(ignore_permissions=True)
    return report


def main(argv=None) -> int:
    """  python -m broker.starter install   (make and map the accounts)   |   python -m broker.starter check   (print the setup check)
    Run from the Velora workspace folder; add --site NAME or --company ID as for other Velora commands."""
    import argparse
    ap = argparse.ArgumentParser(prog="broker.starter", description=main.__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["install", "check"])
    for a in ("--workspace", "--site", "--company"):
        ap.add_argument(a)
    ap.add_argument("--required-only", action="store_true", help="skip accounts only needed for producers, opening balances and admin fees")
    a = ap.parse_args(argv)
    from velora.cli import _data_context
    site, c1, c2 = _data_context(a)
    with c1, c2:
        site.load()
        if a.what == "install":
            r = install_starter_accounts(include_optional=not a.required_only)
            for k in ("created", "reused"):
                for line in r[k]:
                    print(f"{k}: {line}")
            print(f"{len(r['created'])} account(s) created, {len(r['reused'])} reused, {len(r['kept'])} already mapped and left alone.")
        from broker.setup_check import OK, checks
        items = checks()
        for i in items:
            print(f"[{i['status']:<7}] {i['area']}: {i['check']}. {i['detail']}" + (f"  -> {i['fix']}" if i["fix"] else ""))
        return 0 if all(i["status"] == OK or i["status"] == "Check" for i in items) else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
