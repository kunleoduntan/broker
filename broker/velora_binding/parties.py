"""One Insurance Party, one ERP Customer and/or Supplier, always in step.

An Insurance Party is the insurance identity of a company or person. The *money* identity lives on
an ERP Customer (someone we bill) or an ERP Supplier (someone we pay). The same party can be both:
a reinsurer that is also a cedant, an insurer that is also a client.

Rules this module keeps, in plain words:

1. Nothing is constrained when a party is created. No role has to be ticked and nothing has to be linked.
2. The role is learned from the transaction. A Debit Note that bills the insured makes it a Customer;
   one that names an insurer, a co-broker or a reinsurer makes that party a Supplier. `erp_id()` is
   how every document asks for the ERP record, so it is created the first time it is needed and
   never twice.
3. Ticking a role on the party creates the matching ERP record straight away (group INSURANCE unless
   the group fields on the party say otherwise).
4. Changing the name, tax number, email, phone or disabled flag on either side changes the other.
   Both directions only write when a value really differs, so they settle after one round.

The functions at the top are pure (plain dicts, no database); the ones under "database" use Velora.
"""
from __future__ import annotations

import re

GROUP_CODE = "INSURANCE"
GROUP_NAME = "Insurance"

# Which ERP record each role needs.
ROLE_SIDE = {
    "is_insured": "customer",
    "is_cedant": "customer",
    "is_insurer": "supplier",
    "is_co_broker": "supplier",
    "is_reinsurer": "supplier",
    "is_agent": "supplier",
}
SIDES = ("customer", "supplier")

# The role a document is putting a party into, by the way it is used.
USED_AS = {"insured": "is_insured", "cedant": "is_cedant", "insurer": "is_insurer", "co_broker": "is_co_broker",
           "reinsurer": "is_reinsurer", "agent": "is_agent"}

_NAME_FIELD = {"customer": "customer_name", "supplier": "supplier_name"}
_TYPE_FIELD = {"customer": "customer_type", "supplier": "supplier_type"}
_GROUP_FIELD = {"customer": "customer_group", "supplier": "supplier_group"}
_CODE_FIELD = {"customer": "customer_code", "supplier": "supplier_code"}
_DOCTYPE = {"customer": "Customer", "supplier": "Supplier"}


# --- pure -----------------------------------------------------------------------------------------

def sides_needed(party) -> set:
    """The ERP records the ticked roles call for, as {'customer', 'supplier'}."""
    return {side for flag, side in ROLE_SIDE.items() if party.get(flag)}


def erp_values(party, side: str) -> dict:
    """What the ERP record should say, taken from the Insurance Party."""
    return {
        _NAME_FIELD[side]: party.get("party_name"),
        "tax_registration_number": party.get("tax_id") or None,
        "email": party.get("email") or None,
        "phone": party.get("phone") or None,
        "disabled": 1 if party.get("disabled") else 0,
    }


def party_values(erp, side: str) -> dict:
    """What the Insurance Party should say, taken from the ERP record."""
    return {
        "party_name": erp.get(_NAME_FIELD[side]),
        "tax_id": erp.get("tax_registration_number") or None,
        "email": erp.get("email") or None,
        "phone": erp.get("phone") or None,
        "disabled": 1 if erp.get("disabled") else 0,
    }


def differences(current, wanted: dict) -> dict:
    """Only the fields whose value really differs. Blank and missing count as the same."""
    out = {}
    for field, value in wanted.items():
        have = current.get(field)
        same = bool(have) == bool(value) if field == "disabled" else (have or "") == (value or "")
        if not same:
            out[field] = value
    return out


def code_from(name: str, taken=lambda code: False) -> str:
    """A short readable ERP code from a party name: 'Acme Insurance Plc' -> 'ACME-INSURANCE-PLC', then '-2', '-3' if used."""
    base = re.sub(r"[^A-Z0-9]+", "-", (name or "PARTY").upper()).strip("-")[:32] or "PARTY"
    code, n = base, 1
    while taken(code):
        n += 1
        code = f"{base[:36]}-{n}"
    return code


def erp_type(party) -> str:
    return "Individual" if party.get("party_type") == "Individual" else "Company"


# --- database -------------------------------------------------------------------------------------

def _exists(doctype: str, name: str) -> bool:
    from velora import get_list
    return bool(get_list(doctype, filters=[["name", "=", name]], fields=["name"], limit=1, ignore_permissions=True))


def ensure_group(side: str, code: str = GROUP_CODE) -> str:
    """The Customer Group or Supplier Group, created the first time it is asked for."""
    from velora import new_doc
    doctype = f"{_DOCTYPE[side]} Group"
    if not _exists(doctype, code):
        new_doc(doctype, group_code=code, group_name=GROUP_NAME if code == GROUP_CODE else code, is_group=0).insert(ignore_permissions=True)
    return code


def ensure_groups() -> None:
    """Called on install and migrate so the INSURANCE groups are there before anyone needs them."""
    for side in SIDES:
        ensure_group(side)


def control_account_for(side: str) -> str:
    """The control account a new ERP Customer or Supplier posts to, from the accounts pre-set in Broker Settings."""
    from velora import get_doc, get_list, throw
    from broker.velora_binding.documents import role_map_from_settings
    role = "receivable_control" if side == "customer" else "payable_control"
    rows = get_list("Broker Settings", fields=["name"], limit=1, ignore_permissions=True)
    account = role_map_from_settings(get_doc("Broker Settings", rows[0]["name"], ignore_permissions=True)).get(role) if rows else None
    if not account:
        throw(f"Set the '{role}' account in Broker Settings (Posting Accounts) first: new {_DOCTYPE[side]}s are created on it.")
    return account


def ensure_erp(party, side: str) -> str:
    """The ERP Customer or Supplier for this party; created and linked if the party has none yet. Returns its id."""
    from velora import new_doc
    if party.get(side):
        return party.get(side)
    group = ensure_group(side, party.get(_GROUP_FIELD[side]) or GROUP_CODE)
    values = {k: v for k, v in erp_values(party, side).items() if v is not None}
    values["control_account"] = control_account_for(side)
    code = code_from(party.get("party_name"), lambda c: _exists(_DOCTYPE[side], c))
    erp = new_doc(_DOCTYPE[side], **{_CODE_FIELD[side]: code, _GROUP_FIELD[side]: group, _TYPE_FIELD[side]: erp_type(party), **values})
    erp.insert(ignore_permissions=True)
    party.set(side, erp.name)
    party.set(_GROUP_FIELD[side], group)
    return erp.name


def erp_id(party_name: str, side: str, used_as: str = None) -> str:
    """Every document's way to ask 'which ERP Customer/Supplier carries this party's money?'.

    Creates and links the record on first use, and records the role the party is playing
    (``used_as``: 'insured', 'insurer', 'co_broker', 'reinsurer', 'cedant' or 'agent') so the party
    form always shows what it has actually been used for.
    """
    from velora import get_doc
    party = get_doc("Insurance Party", party_name, ignore_permissions=True)
    flag = USED_AS.get(used_as)
    dirty = False
    if flag and not party.get(flag):
        party.set(flag, 1)
        dirty = True
    before = party.get(side)
    erp = ensure_erp(party, side)
    if dirty or erp != before:
        party.save(ignore_permissions=True)
    return erp


def resolve(party_name: str, kind: str) -> str:
    """The `resolve(party, kind)` callable the premium and posting code expects: 'customer' or 'supplier' in, ERP id out."""
    return erp_id(party_name, "customer" if kind == "customer" else "supplier")


def record_roles(uses) -> None:
    """Note what each party was used as on a document: [(party, 'insured'), (party, 'insurer'), ...]. Ticks the role and makes sure its ERP record exists."""
    for party_name, used_as in uses:
        if party_name:
            erp_id(party_name, "customer" if used_as in ("insured", "cedant") else "supplier", used_as)


def look_up(party_name: str, side: str):
    """The linked ERP id, or None. Reports use this: reading a statement must never create records."""
    from velora import get_doc
    return get_doc("Insurance Party", party_name, ignore_permissions=True).get(side) or None


def push_to_erp(party) -> None:
    """Insurance Party saved: bring its ERP Customer and Supplier up to date."""
    from velora import get_doc
    for side in SIDES:
        if not party.get(side):
            continue
        erp = get_doc(_DOCTYPE[side], party.get(side), ignore_permissions=True)
        change = differences(erp, erp_values(party, side))
        if change:
            for k, v in change.items():
                erp.set(k, v)
            erp.save(ignore_permissions=True)


def pull_from_erp(erp, side: str) -> None:
    """ERP Customer or Supplier saved: bring the Insurance Party that owns it up to date."""
    from velora import get_doc, get_list
    for row in get_list("Insurance Party", filters=[[side, "=", erp.name]], fields=["name"], limit=5, ignore_permissions=True):
        party = get_doc("Insurance Party", row["name"], ignore_permissions=True)
        change = differences(party, party_values(erp, side))
        if change:
            for k, v in change.items():
                party.set(k, v)
            party.save(ignore_permissions=True)
