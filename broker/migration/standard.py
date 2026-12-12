"""Standard data import: bring parties, policies, risk items, claims and opening balances into the broker app from a plain spreadsheet.

The layout is the one a broker would expect, not the layout of any particular old system. Headings are matched loosely (case, spaces and
punctuation are ignored, and common alternatives such as "Policy No", "Assured" or "Underwriter" are understood), so an export from almost any
system can be pasted under the right sheet with little or no renaming. Download the template with ``python -m broker.migration.standard template out.xlsx``.

Rules that keep it safe:
* Everything is checked before anything is written, and a dry run writes nothing.
* Each record carries the reference it had before (``legacy_ref``). Running the same file again skips what is already loaded.
* Historical Debit Notes and their accounting are not re-posted (that would count the money twice). Money still owed is brought in on the
  Opening Balances sheet, which makes a draft Opening Balance Entry for a person to approve.
* Parties arrive with KYC Pending, so the KYC Register shows the firm exactly who still needs a review.
"""
from __future__ import annotations

import csv
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

# ---------------------------------------------------------------- reading values

def norm(text: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}


def to_date(v: Any) -> Optional[date]:
    """A date from an Excel date, an Excel serial number, ISO text or day-first text. Blank gives None; anything else raises ValueError."""
    if v is None or str(v).strip() == "":
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if 20000 < float(v) < 80000:
            return (datetime(1899, 12, 30) + timedelta(days=float(v))).date()
        raise ValueError(f"'{v}' is not a date")
    s = str(v).strip()
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[ T].*)?", s)
    if m:
        return date(int(m[1]), int(m[2]), int(m[3]))
    m = re.fullmatch(r"(\d{1,2})[-/. ](\d{1,2})[-/. ](\d{2,4})", s)
    if m:  # day first, as is usual for a Nigerian broker
        y = int(m[3]); y = y + 2000 if y < 100 else y
        return date(y, int(m[2]), int(m[1]))
    m = re.fullmatch(r"(\d{1,2})[-/. ]([A-Za-z]{3})[A-Za-z]*[-/. ,]*(\d{2,4})", s)
    if m and m[2].lower() in MONTHS:
        y = int(m[3]); y = y + 2000 if y < 100 else y
        return date(y, MONTHS[m[2].lower()], int(m[1]))
    raise ValueError(f"'{s}' is not a date. Use day/month/year or year-month-day")


def to_money(v: Any) -> Optional[Decimal]:
    if v is None or str(v).strip() in ("", "-"):
        return None
    if isinstance(v, (int, float, Decimal)) and not isinstance(v, bool):
        return Decimal(str(v))
    s = str(v).strip()
    neg = s.startswith("(") and s.endswith(")") or s.startswith("-")
    s = re.sub(r"[^0-9.]", "", s.replace(",", ""))
    if not s:
        raise ValueError(f"'{v}' is not an amount")
    try:
        d = Decimal(s)
    except InvalidOperation:
        raise ValueError(f"'{v}' is not an amount")
    return -d if neg else d


def to_pct(v: Any) -> Optional[Decimal]:
    d = to_money(v)
    if d is None:
        return None
    if isinstance(v, (int, float)) and 0 < float(v) < 1 and not isinstance(v, bool):
        d = d * 100  # Excel stores 12.5% as 0.125
    return d


def to_bool(v: Any) -> bool:
    return norm(v) in ("1", "y", "yes", "true", "x", "ok")


def to_int(v: Any) -> Optional[int]:
    d = to_money(v)
    return None if d is None else int(d)


# ---------------------------------------------------------------- the layout

# key, label, required, kind, alternative headings, help
F = lambda key, label, req, kind, alts, help="": dict(key=key, label=label, required=req, kind=kind, alts=alts, help=help)

SHEETS: Dict[str, Dict[str, Any]] = {
    "parties": {"title": "Parties", "alts": ["parties", "clients", "customers", "insureds", "contacts", "masters"], "fields": [
        F("legacy_ref", "Reference", False, "text", ["code", "client code", "customer code", "id", "account no", "party id"], "Its code in the old system"),
        F("party_name", "Name", True, "text", ["party name", "client name", "customer name", "insured name", "company name", "full name", "name"]),
        F("roles", "Type", True, "text", ["party type", "category", "role", "client type", "kind"], "Insured, Insurer, Co-broker, Agent, Reinsurer or Cedant. Separate several with commas"),
        F("entity", "Individual or Company", False, "text", ["entity type", "individual company", "legal form"], "Individual, Company, Government or Non-Profit"),
        F("email", "Email", False, "text", ["email address", "e-mail", "mail"]),
        F("phone", "Phone", False, "text", ["telephone", "mobile", "mobile no", "phone number", "tel", "gsm"]),
        F("tax_id", "Tax ID", False, "text", ["tin", "tax number", "tax identification number", "vat no"]),
        F("registration_no", "Registration No", False, "text", ["rc number", "rc no", "cac number", "company registration", "reg no"]),
        F("date_of_birth", "Date of Birth", False, "date", ["dob", "birth date"]),
        F("licence_no", "Licence No", False, "text", ["naicom licence", "license no", "licence number"], "For insurers, brokers and agents"),
        F("address", "Address", False, "text", ["street address", "postal address", "location"]),
        F("notes", "Notes", False, "text", ["remarks", "comment", "comments"])]},
    "policies": {"title": "Policies", "alts": ["policies", "policy", "policy register", "business", "production", "portfolio"], "fields": [
        F("legacy_ref", "Policy Reference", True, "text", ["policy no", "policy number", "policy ref", "reference", "ref", "cover note no", "old reference"], "Its number in the old system"),
        F("insured", "Insured", True, "text", ["client", "customer", "assured", "insured name", "client name", "policyholder", "policy holder"], "Name, or the Reference used on the Parties sheet"),
        F("class_name", "Class", True, "text", ["class of business", "business class", "line of business", "product", "type of insurance", "insurance class"]),
        F("start_date", "Start Date", True, "date", ["inception", "inception date", "effective date", "cover start", "from", "period from", "commencement"]),
        F("end_date", "End Date", True, "date", ["expiry", "expiry date", "cover end", "to", "period to", "renewal date", "maturity"]),
        F("sum_insured", "Sum Insured", False, "money", ["si", "sum assured", "value", "limit"]),
        F("gross_premium", "Gross Premium", True, "money", ["premium", "total premium", "annual premium", "gross"]),
        F("insurer", "Insurer", True, "text", ["underwriter", "company", "insurance company", "lead insurer", "carrier", "insurer 1"], "Name or Reference of the lead insurer"),
        F("share", "Insurer Share %", False, "pct", ["share", "participation", "line", "insurer 1 share", "share 1"], "Blank means 100"),
        F("commission_rate", "Commission %", False, "pct", ["commission", "commission rate", "brokerage", "brokerage rate", "insurer 1 commission", "commission 1"]),
        F("insurer_2", "Insurer 2", False, "text", ["co insurer", "coinsurer", "second insurer"]), F("share_2", "Insurer 2 Share %", False, "pct", ["insurer 2 share"]),
        F("commission_2", "Insurer 2 Commission %", False, "pct", ["insurer 2 commission"], "Blank uses the first insurer's rate"),
        F("insurer_3", "Insurer 3", False, "text", ["third insurer"]), F("share_3", "Insurer 3 Share %", False, "pct", []), F("commission_3", "Insurer 3 Commission %", False, "pct", []),
        F("insurer_policy_no", "Insurer Policy No", False, "text", ["insurer ref", "insurer reference", "underwriter policy no", "certificate no"]),
        F("status", "Status", False, "text", ["policy status", "state"], "Active, Expired, Cancelled or Renewed. Blank is worked out from the dates"),
        F("currency", "Currency", False, "text", ["ccy", "curr"]),
        F("business_source", "Business Source", False, "text", ["source", "channel"], "Direct, Referral, Agent, Co-Broker or Tender"),
        F("agent", "Agent", False, "text", ["producer", "sales agent", "referrer", "marketer", "account officer"]),
        F("notes", "Notes", False, "text", ["remarks", "comment", "comments"])]},
    "risks": {"title": "Risk Items", "alts": ["risk items", "risks", "vehicles", "vehicle register", "schedule", "assets", "insured items"], "fields": [
        F("policy", "Policy Reference", True, "text", ["policy no", "policy number", "policy ref", "policy"]),
        F("description", "Description", True, "text", ["item", "description of risk", "risk", "vehicle", "asset"]),
        F("reference_no", "Registration / Reference", False, "text", ["reg no", "registration no", "registration number", "plate number", "vehicle reg", "serial no"]),
        F("make_model", "Make and Model", False, "text", ["make", "model", "vehicle make", "make model"]), F("year", "Year", False, "int", ["year of manufacture", "yom", "model year"]),
        F("chassis_no", "Chassis No", False, "text", ["chassis", "chassis number", "vin"]), F("engine_no", "Engine No", False, "text", ["engine", "engine number"]),
        F("location", "Location", False, "text", ["address", "risk location", "situation"]),
        F("sum_insured", "Sum Insured", False, "money", ["value", "si", "insured value"]), F("premium", "Premium", False, "money", ["item premium"])]},
    "claims": {"title": "Claims", "alts": ["claims", "claim", "claims register", "losses"], "fields": [
        F("legacy_ref", "Claim Reference", True, "text", ["claim no", "claim number", "claim ref", "reference", "ref"], "Its number in the old system"),
        F("policy", "Policy Reference", True, "text", ["policy no", "policy number", "policy ref", "policy"]),
        F("loss_date", "Date of Loss", True, "date", ["loss date", "date of incident", "incident date", "accident date", "dol"]),
        F("notified_date", "Date Notified", False, "date", ["notification date", "reported", "reported date", "date reported", "date of notification"]),
        F("claimed_amount", "Amount Claimed", False, "money", ["claimed", "claim amount", "amount of claim", "estimate"]),
        F("reserve", "Reserve", False, "money", ["outstanding", "reserve amount", "os reserve"]), F("settled_amount", "Amount Paid", False, "money", ["paid", "settled", "settlement", "amount settled", "paid amount"]),
        F("assessed_amount", "Amount Assessed", False, "money", ["assessed", "adjusted amount", "agreed amount", "agreed"]),
        F("status", "Status", False, "text", ["claim status", "state"], "Open, Settled, Repudiated or Closed"),
        F("cause_of_loss", "Cause of Loss", False, "text", ["cause", "peril", "type of loss", "nature of loss"]),
        F("description", "Description", False, "text", ["details", "circumstances", "narration", "remarks"]),
        F("insurer_claim_no", "Insurer Claim No", False, "text", ["insurer ref", "insurer reference", "insurer claim number"]),
        F("insurer", "Insurer", False, "text", ["underwriter", "insurance company"], "Blank uses the policy's lead insurer"),
        F("adjuster", "Adjuster", False, "text", ["loss adjuster", "assessor"])]},
    "balances": {"title": "Opening Balances", "alts": ["opening balances", "balances", "outstanding", "outstanding premium", "debtors", "creditors"], "fields": [
        F("party", "Party", True, "text", ["name", "client", "insured", "insurer", "customer", "account"], "Name or Reference"),
        F("amount", "Amount", True, "money", ["balance", "outstanding", "amount due", "amount owed"], "Positive: the party owes the firm (an insured with unpaid premium). Negative: the firm owes the party (premium owed to an insurer)"),
        F("narration", "Narration", False, "text", ["note", "remarks", "description"])]},
}

CLASS_WORDS = [("life", "Life"), ("annuity", "Life"), ("health", "Health"), ("medical", "Health"), ("reinsurance", "Reinsurance")]
ROLE_WORDS = {"insured": "is_insured", "client": "is_insured", "customer": "is_insured", "assured": "is_insured", "policyholder": "is_insured", "individual": "is_insured", "corporate": "is_insured",
              "insurer": "is_insurer", "underwriter": "is_insurer", "insurancecompany": "is_insurer", "cobroker": "is_co_broker", "broker": "is_co_broker", "agent": "is_agent",
              "producer": "is_agent", "reinsurer": "is_reinsurer", "cedant": "is_cedant", "cedent": "is_cedant"}
POLICY_STATUS = {"active": "Active", "inforce": "Active", "live": "Active", "current": "Active", "running": "Active", "valid": "Active", "expired": "Expired", "lapsed": "Expired", "matured": "Expired",
                 "cancelled": "Cancelled", "canceled": "Cancelled", "void": "Cancelled", "terminated": "Cancelled", "renewed": "Renewed"}
CLAIM_STATUS = {"open": "Notified", "notified": "Notified", "new": "Notified", "reported": "Notified", "pending": "With Insurer", "withinsurer": "With Insurer", "submitted": "With Insurer",
                "documentspending": "Documents Pending", "assessed": "Assessed", "partsettled": "Part Settled", "partpaid": "Part Settled", "settled": "Settled", "paid": "Settled", "approved": "Assessed",
                "repudiated": "Repudiated", "declined": "Repudiated", "rejected": "Repudiated", "closed": "Closed", "withdrawn": "Closed"}
CAUSES = {"accident": "Accident", "collision": "Accident", "theft": "Theft", "stolen": "Theft", "fire": "Fire", "flood": "Flood", "windstorm": "Windstorm", "storm": "Windstorm",
          "burglary": "Burglary", "illness": "Illness", "sickness": "Illness", "death": "Death", "liability": "Liability"}
SOURCES = {"direct": "Direct", "referral": "Referral", "agent": "Agent", "cobroker": "Co-Broker", "tender": "Tender"}
ENTITIES = {"individual": "Individual", "person": "Individual", "company": "Company", "corporate": "Company", "government": "Government", "nonprofit": "Non-Profit", "ngo": "Non-Profit"}


def code(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(text or "").strip().lower()).strip("_")[:60]


def business_type(name: str) -> str:
    n = (name or "").lower()
    return next((t for w, t in CLASS_WORDS if w in n), "General")


# ---------------------------------------------------------------- mapping a sheet (no database)

def match_headers(sheet: str, headers: List[str]) -> Tuple[Dict[int, dict], List[str], List[str]]:
    """Which spreadsheet column is which field. Returns (column index -> field, missing required labels, headings that were not understood)."""
    spec = SHEETS[sheet]["fields"]
    lookup: Dict[str, dict] = {}
    for f in spec:  # exact labels and keys win over alternative headings
        lookup.setdefault(norm(f["label"]), f); lookup.setdefault(norm(f["key"]), f)
    for f in spec:
        for a in f["alts"]:
            lookup.setdefault(norm(a), f)
    found: Dict[int, dict] = {}
    used, unknown = set(), []
    for i, h in enumerate(headers):
        if not str(h or "").strip():
            continue
        f = lookup.get(norm(h))
        if f and f["key"] not in used:
            found[i] = f; used.add(f["key"])
        else:
            unknown.append(str(h))
    missing = [f["label"] for f in spec if f["required"] and f["key"] not in used]
    return found, missing, unknown


def parse_value(f: dict, raw: Any):
    k = f["kind"]
    if k == "date":
        return to_date(raw)
    if k == "money":
        return to_money(raw)
    if k == "pct":
        return to_pct(raw)
    if k == "int":
        return to_int(raw)
    s = str(raw).strip() if raw is not None else ""
    return s or None


def map_sheet(sheet: str, table: List[List[Any]]) -> dict:
    """Turn a table (first row headings) into clean records. Returns {records: [(row number, dict)], errors: [(row, message)], notes: [...]}."""
    errors: List[Tuple[int, str]] = []
    notes: List[str] = []
    if not table:
        return {"records": [], "errors": [], "notes": []}
    found, missing, unknown = match_headers(sheet, [str(h or "") for h in table[0]])
    if missing:
        return {"records": [], "errors": [(1, f"The {SHEETS[sheet]['title']} sheet needs a column for: {', '.join(missing)}")], "notes": []}
    if unknown:
        notes.append(f"{SHEETS[sheet]['title']}: columns not used: {', '.join(unknown)}")
    records = []
    for n, row in enumerate(table[1:], start=2):
        if all(c is None or str(c).strip() == "" for c in row):
            continue
        rec: Dict[str, Any] = {}
        bad = False
        for i, f in found.items():
            raw = row[i] if i < len(row) else None
            try:
                rec[f["key"]] = parse_value(f, raw)
            except ValueError as e:
                errors.append((n, f"{f['label']}: {e}")); bad = True
        for f in SHEETS[sheet]["fields"]:
            if f["required"] and not bad and rec.get(f["key"]) in (None, ""):
                errors.append((n, f"{f['label']} is empty")); bad = True
        if not bad:
            msg = refine(sheet, rec)
            if msg:
                errors.append((n, msg))
            else:
                records.append((n, rec))
    return {"records": records, "errors": errors, "notes": notes}


def refine(sheet: str, r: Dict[str, Any]) -> Optional[str]:
    """Sheet-specific meaning of the cleaned values. Returns an error message or None."""
    if sheet == "parties":
        roles = [ROLE_WORDS.get(norm(w)) for w in re.split(r"[,/;&]| and ", r["roles"] or "")]
        unknown = [w for w, k in zip(re.split(r"[,/;&]| and ", r["roles"] or ""), roles) if not k]
        if unknown:
            return f"Type '{', '.join(x.strip() for x in unknown)}' is not one of Insured, Insurer, Co-broker, Agent, Reinsurer, Cedant"
        r["role_flags"] = sorted(set(roles))
        explicit = ENTITIES.get(norm(r.get("entity")))
        r["entity"] = explicit or ("Individual" if "individual" in norm(r["roles"]) else "Company")
        return None
    if sheet == "policies":
        if r["end_date"] <= r["start_date"]:
            return "End Date must be after Start Date"
        if r["gross_premium"] is not None and r["gross_premium"] < 0:
            return "Gross Premium cannot be negative"
        shares = [(r["insurer"], r.get("share"), r.get("commission_rate"))]
        for i in (2, 3):
            if r.get(f"insurer_{i}"):
                shares.append((r[f"insurer_{i}"], r.get(f"share_{i}"), r.get(f"commission_{i}")))
        if len(shares) == 1:
            shares[0] = (shares[0][0], Decimal(100), shares[0][2])
        else:
            blank = [s for s in shares if s[1] is None]
            if blank:
                return "Several insurers are listed, so each needs its share %"
        total = sum(Decimal(str(s[1])) for s in shares)
        if abs(total - 100) > Decimal("0.0001"):
            return f"Insurer shares add up to {total}%, they must add up to 100%"
        lead_rate = shares[0][2] or 0   # a co-insurer with no rate of its own gets the lead's: one brokerage rate per policy is the usual case
        r["insurers"] = [{"insurer": n, "proportion": Decimal(str(s)), "commission_rate": Decimal(str(c if c is not None else lead_rate))} for n, s, c in shares]
        st = norm(r.get("status"))
        if st and st not in POLICY_STATUS:
            return f"Status '{r['status']}' is not Active, Expired, Cancelled or Renewed"
        r["status"] = POLICY_STATUS.get(st) or ("Expired" if r["end_date"] < date.today() else "Active")
        src = norm(r.get("business_source"))
        if src and src not in SOURCES:
            return f"Business Source '{r['business_source']}' is not Direct, Referral, Agent, Co-Broker or Tender"
        r["business_source"] = SOURCES.get(src) or ("Agent" if r.get("agent") else "Direct")
        return None
    if sheet == "risks":
        return None
    if sheet == "claims":
        st = norm(r.get("status"))
        if st and st not in CLAIM_STATUS:
            return f"Status '{r['status']}' is not understood. Use Open, Settled, Repudiated or Closed"
        paid = r.get("settled_amount") or Decimal(0)
        r["status"] = CLAIM_STATUS.get(st) or ("Settled" if paid > 0 and (r.get("assessed_amount") or r.get("claimed_amount") or 0) <= paid else "Notified")
        c = norm(r.get("cause_of_loss"))
        r["cause_of_loss"] = CAUSES.get(c) or ("Other" if c else "")
        if r.get("notified_date") and r["notified_date"] < r["loss_date"]:
            r["notified_date"] = r["loss_date"]  # old records often carry a notification date typed before the loss
        return None
    if sheet == "balances":
        return None if r["amount"] != 0 else "Amount is zero"
    return None


def read_table(path: Path, sheet_hint: Optional[str] = None) -> Dict[str, List[List[Any]]]:
    """Sheets of a workbook (or one CSV, whose kind is given by sheet_hint) as lists of rows, keyed by our sheet keys."""
    path = Path(path)
    out: Dict[str, List[List[Any]]] = {}
    if path.suffix.lower() in (".csv", ".txt"):
        if sheet_hint not in SHEETS:
            raise ValueError(f"A CSV file holds one sheet. Say which: {', '.join(SHEETS)}")
        with open(path, newline="", encoding="utf-8-sig") as fh:
            out[sheet_hint] = [list(r) for r in csv.reader(fh)]
        return out
    from openpyxl import load_workbook
    wb = load_workbook(path, data_only=True, read_only=True)
    for ws in wb.worksheets:
        key = next((k for k, s in SHEETS.items() if norm(ws.title) in {norm(a) for a in s["alts"]} | {norm(s["title"])}), None)
        if key and key not in out:
            out[key] = [list(r) for r in ws.iter_rows(values_only=True)]
    return out


def write_template(path: Path) -> None:
    """A workbook with one sheet per kind of record, the headings, a worked example row and notes on each column."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    ws = wb.active; ws.title = "Read Me"
    lines = ["Broker data import template", "",
             "Fill one sheet for each kind of record. You can paste an export from your old system under the headings: the importer understands many common heading names.",
             "Columns marked * are required. Dates are day/month/year. Amounts may have commas. Leave a column out if you do not have it.",
             "Load Parties first, then Policies, Risk Items, Claims and Opening Balances. A policy refers to its insured and insurer by name or by Reference.",
             "The example rows (row 2) are only a guide: delete them before loading.", "Run a dry run first: it reports every problem and writes nothing. Running the same file again never creates duplicates.",
             "Money still owed goes on the Opening Balances sheet. Old Debit Notes are not re-created, so the same premium is never counted twice."]
    for i, t in enumerate(lines, start=1):
        ws.cell(i, 1, t)
    ws["A1"].font = Font(bold=True, size=14); ws.column_dimensions["A"].width = 130
    examples = {
        "parties": [["C-0001", "Acme Ltd", "Insured", "Company", "accounts@acme.example", "08030000000", "12345678-0001", "RC123456", None, None, "12 Marina, Lagos", None],
                    ["S-0001", "AXA Mansard", "Insurer", "Company", None, None, None, None, None, "INS/001", None, None]],
        "policies": [["MOT/2026/0001", "Acme Ltd", "Motor", date(2026, 1, 1), date(2026, 12, 31), 5000000, 150000, "AXA Mansard", 100, 10, None, None, None, None, None, None, "AXA/778", "Active", "NGN", "Direct", None, None]],
        "risks": [["MOT/2026/0001", "Toyota Hilux", "LND-123-AA", "Toyota Hilux", 2022, "JTFHX00000", "1KD0000", None, 5000000, 150000]],
        "claims": [["CLM/2026/0007", "MOT/2026/0001", date(2026, 5, 3), date(2026, 5, 4), 800000, 600000, 0, None, "Open", "Accident", "Rear-end collision", "AXA/C/55", None, None]],
        "balances": [["Acme Ltd", 150000, "Premium outstanding at cut-over"]]}
    fill, bold = PatternFill("solid", fgColor="E8EEF7"), Font(bold=True)
    for key, spec in SHEETS.items():
        s = wb.create_sheet(spec["title"])
        for c, f in enumerate(spec["fields"], start=1):
            h = s.cell(1, c, f["label"] + (" *" if f["required"] else "")); h.font, h.fill = bold, fill; h.alignment = Alignment(wrap_text=True, vertical="top")
            s.column_dimensions[get_column_letter(c)].width = max(16, min(34, len(f["label"]) + 6))
            if f["help"]:
                from openpyxl.comments import Comment
                h.comment = Comment(f["help"], "Broker")
        for r, row in enumerate(examples[key], start=2):
            for c, v in enumerate(row, start=1):
                s.cell(r, c, v)
        s.freeze_panes = "A2"
    wb.save(path)


# ---------------------------------------------------------------- reconciling references (no database)

def cross_check(mapped: Dict[str, dict], existing: Dict[str, Iterable[str]]) -> List[Tuple[str, int, str]]:
    """Problems with references between sheets. `existing` has the names/references already in the system: parties, policies."""
    problems: List[Tuple[str, int, str]] = []
    party_keys = {norm(x) for x in existing.get("parties", [])}
    for n, r in mapped.get("parties", {}).get("records", []):
        party_keys.add(norm(r["party_name"]))
        if r.get("legacy_ref"):
            party_keys.add(norm(r["legacy_ref"]))
    policy_keys = {norm(x) for x in existing.get("policies", [])}
    for n, r in mapped.get("policies", {}).get("records", []):
        policy_keys.add(norm(r["legacy_ref"]))
    for n, r in mapped.get("policies", {}).get("records", []):
        if norm(r["insured"]) not in party_keys:
            problems.append(("policies", n, f"Insured '{r['insured']}' is not on the Parties sheet or in the system"))
        for sh in r["insurers"]:
            if norm(sh["insurer"]) not in party_keys:
                problems.append(("policies", n, f"Insurer '{sh['insurer']}' is not on the Parties sheet or in the system"))
        if r.get("agent") and norm(r["agent"]) not in party_keys:
            problems.append(("policies", n, f"Agent '{r['agent']}' is not on the Parties sheet or in the system"))
    for sheet in ("risks", "claims"):
        for n, r in mapped.get(sheet, {}).get("records", []):
            if norm(r["policy"]) not in policy_keys:
                problems.append((sheet, n, f"Policy '{r['policy']}' is not on the Policies sheet or in the system"))
    for n, r in mapped.get("balances", {}).get("records", []):
        if norm(r["party"]) not in party_keys:
            problems.append(("balances", n, f"'{r['party']}' is not on the Parties sheet or in the system"))
    seen: Dict[Tuple[str, str], int] = {}
    for sheet, key in (("policies", "legacy_ref"), ("claims", "legacy_ref"), ("parties", "party_name")):
        for n, r in mapped.get(sheet, {}).get("records", []):
            k = (sheet, norm(r[key]))
            if k in seen:
                problems.append((sheet, n, f"'{r[key]}' appears twice (also on row {seen[k]})"))
            seen[k] = n
    return problems


def opening_lines(rows: List[dict], resolve, receivable: str, payable: str, equity: str) -> List[dict]:
    """Voucher lines for the opening entry. `resolve(name)` returns (is_customer, party code).
    A positive amount means the party owes the firm (debit); a negative one means the firm owes the party (credit). The balancing line goes to equity."""
    lines, net = [], Decimal(0)
    for r in rows:
        is_customer, pcode = resolve(r["party"])
        amt = Decimal(str(r["amount"]))
        lines.append({"account": receivable if is_customer else payable, "debit": str(amt) if amt > 0 else "0", "credit": str(-amt) if amt < 0 else "0",
                      "party_type": "Customer" if is_customer else "Supplier", "party": pcode, "line_description": r.get("narration") or "Opening balance"})
        net += amt
    if net:
        lines.append({"account": equity, "debit": str(-net) if net < 0 else "0", "credit": str(net) if net > 0 else "0", "line_description": "Opening balance offset"})
    return lines
