"""Migration helper: turns exports from the old broker app into import files for the new apps.

What moves: classes of business, insureds, insurers, co-brokers, cedants, reinsurers, and opening balances by party.
What does not: historical Debit Notes, Credit Notes and the old accounting entries. Posting them again would count the
same money twice. Keep the old system (or an export of it) as the archive and open the new books with balances.

Input files (JSON lists exported from the old app) in one folder:
  customers.json, suppliers.json, insurance_classes.json, reinsurers.json, cedants.json, balances.json
Output files (JSON, loadable with ``velora import-data``) in load order:
  1 Customer, 2 Supplier, 3 Insurance Class, 4 Insurance Party, 5 Opening Balance Entry
"""
from __future__ import annotations

import argparse
import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Dict, Iterable, List, Mapping


def code(text: str, prefix: str = "") -> str:
    """Stable short code from a name: upper-case letters and digits, hyphen separated."""
    c = re.sub(r"[^A-Za-z0-9]+", "-", str(text or "").strip()).strip("-").upper()
    return (prefix + c)[:60] or "UNNAMED"


def class_code(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(name or "").strip().lower()).strip("_")[:60]


def business_type(name: str) -> str:
    n = (name or "").lower()
    if "life" in n or "annuity" in n:
        return "Life"
    if "health" in n or "medical" in n:
        return "Health"
    return "General"


def insurance_classes(old: Iterable[Mapping]) -> List[Dict]:
    return [{"class_code": class_code(r["class_name"]), "class_name": r["class_name"], "business_type": business_type(r["class_name"]),
             "tail": "Long" if business_type(r["class_name"]) == "Life" else "Short",
             "default_commission_rate": float(r.get("commission_rate") or 0)} for r in old if r.get("class_name")]


def customers(old: Iterable[Mapping], control_account: str, group: str) -> List[Dict]:
    return [{"customer_code": code(r["name"], "C-"), "customer_name": r.get("customer_name") or r["name"], "customer_group": group,
             "customer_type": "Individual" if (r.get("customer_type") == "Individual") else "Company",
             "tax_registration_number": r.get("tax_id") or "", "email": r.get("email_id") or "", "phone": r.get("mobile_no") or "",
             "control_account": control_account} for r in old]


def suppliers(old: Iterable[Mapping], control_account: str, group: str) -> List[Dict]:
    return [{"supplier_code": code(r["name"], "S-"), "supplier_name": r.get("supplier_name") or r["name"], "supplier_group": group,
             "supplier_type": "Individual" if (r.get("supplier_type") == "Individual") else "Company",
             "tax_registration_number": r.get("tax_id") or "", "email": r.get("email_id") or "", "phone": r.get("mobile_no") or "",
             "control_account": control_account} for r in old]


def parties(customers_old, suppliers_old, reinsurers_old, cedants_old, cfg: Mapping) -> Dict[str, List[Dict]]:
    """Insurance Party rows plus the extra Customer/Supplier rows reinsurers and cedants need.

    cfg: insurer_groups, co_broker_groups (old supplier group names); other suppliers are skipped as ordinary suppliers.
    """
    insurer_g, cobroker_g = set(cfg.get("insurer_groups", [])), set(cfg.get("co_broker_groups", []))
    out: List[Dict] = []
    for r in customers_old:
        out.append({"party_name": r.get("customer_name") or r["name"], "is_insured": 1, "customer": code(r["name"], "C-")})
    for r in suppliers_old:
        g = r.get("supplier_group")
        if g in insurer_g or g in cobroker_g:
            out.append({"party_name": r.get("supplier_name") or r["name"], "is_insurer": 1 if g in insurer_g else 0,
                        "is_co_broker": 1 if g in cobroker_g else 0, "supplier": code(r["name"], "S-")})
    extra_suppliers, extra_customers = [], []
    for r in reinsurers_old:
        nm = r.get("reinsurer_name") or r.get("reinsurer_code")
        sup = code(r.get("reinsurer_code") or nm, "R-")
        extra_suppliers.append({"name": sup, "supplier_name": nm, "tax_id": r.get("tax_id"), "supplier_group": None})
        rating = r.get("am_best_rating") or r.get("sp_rating") or ""
        out.append({"party_name": nm, "is_reinsurer": 1, "supplier": sup, "licence_no": r.get("naicom_approval_number") or "",
                    "regulator": "NAICOM" if r.get("is_naicom_approved") else "", "rating": rating})
    for r in cedants_old:
        nm = r.get("cedant_name") or r.get("cedant_code")
        cus = code(r.get("cedant_code") or nm, "CD-")
        extra_customers.append({"name": cus, "customer_name": nm, "tax_id": r.get("tax_id")})
        out.append({"party_name": nm, "is_cedant": 1, "customer": cus, "licence_no": r.get("license_number") or ""})
    return {"parties": out, "extra_suppliers": extra_suppliers, "extra_customers": extra_customers}


def opening_balance_entry(balances: Iterable[Mapping], opening_date: str, account_map: Mapping[str, str], reference: str) -> Dict:
    """balances: rows {party_type, party, account, debit, credit} from the old trial balance by party.

    ``account_map`` renames old accounts to the new account names. Unmapped accounts stop the run, never guessed.
    """
    lines, dr, cr = [], Decimal(0), Decimal(0)
    for b in balances:
        acc = account_map.get(b["account"])
        if not acc:
            raise ValueError(f"no new account mapped for old account {b['account']!r}")
        d, c = Decimal(str(b.get("debit") or 0)), Decimal(str(b.get("credit") or 0))
        if d < 0 or c < 0 or (d and c):
            raise ValueError(f"balance row for {b.get('party') or b['account']} must have a positive debit or credit, not both")
        if not d and not c:
            continue
        pt, party = b.get("party_type"), b.get("party")
        line = {"account": acc, "debit": str(d), "credit": str(c), "line_description": "Opening balance"}
        if pt and party:
            line.update(party_type=pt, party=code(party, "C-" if pt == "Customer" else "S-"))
        lines.append(line); dr += d; cr += c
    if dr != cr:
        raise ValueError(f"opening balances do not balance: debit {dr}, credit {cr}. Add the offsetting equity or suspense line.")
    return {"opening_date": opening_date, "migration_reference": reference, "narration": "Opening balances migrated from the previous broker system",
            "lines": lines}


def convert(src: Path, dst: Path, cfg: Mapping) -> Dict[str, int]:
    load = lambda n: json.loads((src / n).read_text()) if (src / n).exists() else []
    cu, su, cl, ri, ce, bal = (load(f"{n}.json") for n in ("customers", "suppliers", "insurance_classes", "reinsurers", "cedants", "balances"))
    p = parties(cu, su, ri, ce, cfg)
    ctrl = cfg["accounts"]
    cust = customers(cu, ctrl["customer_control"], cfg["customer_group"]) + \
        [{"customer_code": e["name"], "customer_name": e["customer_name"], "customer_group": cfg["customer_group"], "customer_type": "Company",
          "tax_registration_number": e.get("tax_id") or "", "control_account": ctrl["customer_control"]} for e in p["extra_customers"]]
    sup = suppliers([r for r in su if r.get("supplier_group") in set(cfg.get("insurer_groups", [])) | set(cfg.get("co_broker_groups", []))],
                    ctrl["supplier_control"], cfg["supplier_group"]) + \
        [{"supplier_code": e["name"], "supplier_name": e["supplier_name"], "supplier_group": cfg["supplier_group"], "supplier_type": "Company",
          "tax_registration_number": e.get("tax_id") or "", "control_account": ctrl["supplier_control"]} for e in p["extra_suppliers"]]
    files = {"1_customer.json": cust, "2_supplier.json": sup, "3_insurance_class.json": insurance_classes(cl),
             "4_insurance_party.json": p["parties"]}
    if bal:
        files["5_opening_balance_entry.json"] = [opening_balance_entry(bal, cfg["opening_date"], cfg["account_map"], cfg.get("reference", "BROKER-MIGRATION"))]
    dst.mkdir(parents=True, exist_ok=True)
    for name, rows in files.items():
        (dst / name).write_text(json.dumps(rows, indent=2, default=str))
    return {n: len(r) for n, r in files.items()}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Convert old broker exports to import files for the new apps.")
    ap.add_argument("src"); ap.add_argument("dst"); ap.add_argument("config")
    a = ap.parse_args(argv)
    counts = convert(Path(a.src), Path(a.dst), json.loads(Path(a.config).read_text()))
    for n, c in counts.items():
        print(f"{n}: {c} records")


if __name__ == "__main__":
    main()
