"""Writes a checked import file into the broker app. See ``standard`` for the layout and the rules."""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional

from velora import get_list, new_doc

from broker.migration import standard as S
from broker.migration.standard import norm


def _names(doctype: str, fields: List[str]) -> List[dict]:
    return get_list(doctype, fields=["name"] + fields, limit=200000, ignore_permissions=True)


class Loader:
    def __init__(self):
        from broker.broker_module.doctype.debit_note.debit_note import _settings
        from broker.velora_binding import documents as D
        self.settings = _settings()
        self.roles = D.role_map_from_settings(self.settings)
        self.parties: Dict[str, str] = {}        # normalised name or reference -> Insurance Party name
        self.party_flags: Dict[str, dict] = {}
        for p in _names("Insurance Party", ["party_name", "legacy_ref", "customer", "supplier", "is_agent"]):
            for k in (p["party_name"], p.get("legacy_ref")):
                if k:
                    self.parties[norm(k)] = p["name"]
            self.party_flags[p["name"]] = p
        self.policies: Dict[str, str] = {}
        for p in _names("Policy", ["legacy_ref"]):
            if p.get("legacy_ref"):
                self.policies[norm(p["legacy_ref"])] = p["name"]
        self.claims = {norm(c["legacy_ref"]) for c in _names("Claim", ["legacy_ref"]) if c.get("legacy_ref")}
        self.classes = {c["name"] for c in _names("Insurance Class", [])}

    # -- the accounting master records every party needs
    def _group(self, doctype: str, code: str, name: str) -> str:
        found = get_list(doctype, filters={"group_name": name}, fields=["name"], limit=1, ignore_permissions=True)
        if found:
            return found[0]["name"]
        return new_doc(doctype, group_code=code, group_name=name, is_group=0).insert(ignore_permissions=True).name

    def _erp_party(self, kind: str, name: str, entity: str) -> str:
        label = "Customer" if kind == "customer" else "Supplier"
        found = get_list(label, filters={f"{kind}_name": name}, fields=["name"], limit=1, ignore_permissions=True)
        if found:
            return found[0]["name"]
        control = self.roles.get("receivable_control" if kind == "customer" else "payable_control")
        if not control:
            raise ValueError(f"Map the {'receivable' if kind == 'customer' else 'payable'} control account in Broker Settings first")
        grp = self._group(f"{label} Group", "INS-C" if kind == "customer" else "INS-S", "Insureds" if kind == "customer" else "Insurers and Agents")
        n = len(get_list(label, fields=["name"], limit=200000, ignore_permissions=True)) + 1
        return new_doc(label, **{f"{kind}_code": f"{'C' if kind == 'customer' else 'S'}-{n:05d}", f"{kind}_name": name, f"{kind}_group": grp,
                                 f"{kind}_type": "Individual" if entity == "Individual" else "Company", "control_account": control}).insert(ignore_permissions=True).name

    def party(self, key: str) -> str:
        return self.parties[norm(key)]

    def make_party(self, r: dict) -> str:
        flags = {f: 1 for f in r["role_flags"]}
        values = dict(party_name=r["party_name"], party_type=r["entity"], legacy_ref=r.get("legacy_ref"), email=r.get("email"), phone=r.get("phone"), tax_id=r.get("tax_id"),
                      registration_no=r.get("registration_no"), date_of_birth=r.get("date_of_birth"), licence_no=r.get("licence_no"),
                      notes="\n".join(x for x in (f"Address: {r['address']}" if r.get("address") else "", r.get("notes") or "") if x) or None, **flags)
        if flags.get("is_insured") or flags.get("is_cedant"):
            values["customer"] = self._erp_party("customer", r["party_name"], r["entity"])
        if any(flags.get(k) for k in ("is_insurer", "is_co_broker", "is_reinsurer", "is_agent")):
            values["supplier"] = self._erp_party("supplier", r["party_name"], r["entity"])
        doc = new_doc("Insurance Party", **{k: v for k, v in values.items() if v not in (None, "")}).insert(ignore_permissions=True)
        for k in (r["party_name"], r.get("legacy_ref")):
            if k:
                self.parties[norm(k)] = doc.name
        return doc.name

    def ensure_class(self, name: str) -> str:
        c = S.code(name)
        if c not in self.classes:
            new_doc("Insurance Class", class_code=c, class_name=name, business_type=S.business_type(name),
                    tail="Long" if S.business_type(name) == "Life" else "Short").insert(ignore_permissions=True)
            self.classes.add(c)
        return c


def run(path: Path, sheet: Optional[str] = None, dry_run: bool = True, partial: bool = False, opening_date: Optional[date] = None,
        reference: str = "BROKER-IMPORT-OPENING") -> Dict[str, Any]:
    """Check a file and, unless dry_run, load it. Needs a Velora site and session. With partial, rows that fail are skipped and the rest load."""
    tables = S.read_table(Path(path), sheet)
    mapped = {k: S.map_sheet(k, t) for k, t in tables.items()}
    L = Loader()
    existing = {"parties": list(L.parties), "policies": list(L.policies)}
    problems = S.cross_check(mapped, {k: v for k, v in existing.items()})
    errors = [{"sheet": s, "row": n, "message": m} for s, d in mapped.items() for n, m in d["errors"]] + [{"sheet": s, "row": n, "message": m} for s, n, m in problems]
    notes = [x for d in mapped.values() for x in d["notes"]]
    bad = {(e["sheet"], e["row"]) for e in errors}
    # a policy that failed takes its risk items and claims with it
    failed_policies = {norm(r["legacy_ref"]) for n, r in mapped.get("policies", {}).get("records", []) if ("policies", n) in bad}
    for sh in ("risks", "claims"):
        for n, r in mapped.get(sh, {}).get("records", []):
            if norm(r["policy"]) in failed_policies and (sh, n) not in bad:
                errors.append({"sheet": sh, "row": n, "message": f"Policy '{r['policy']}' has a problem on the Policies sheet"}); bad.add((sh, n))
    out = {"dry_run": dry_run, "created": defaultdict(int), "skipped": defaultdict(int), "errors": errors, "notes": notes, "written": False}
    if errors and not partial:
        out["notes"].append("Nothing was loaded because of the problems listed. Fix them, or load the good rows only with --partial.")
        return _plain(out)
    good = {s: [(n, r) for n, r in d["records"] if (s, n) not in bad] for s, d in mapped.items()}
    if dry_run:
        for s, rows in good.items():
            for n, r in rows:
                key = {"parties": r.get("party_name"), "policies": r.get("legacy_ref"), "claims": r.get("legacy_ref")}.get(s)
                known = {"parties": L.parties, "policies": L.policies}.get(s)
                if s == "claims":
                    out["skipped" if norm(key) in L.claims else "created"][s] += 1
                elif known is not None and norm(key) in known:
                    out["skipped"][s] += 1
                else:
                    out["created"][s] += 1
        return _plain(out)

    def fail(sheet, n, e):
        errors.append({"sheet": sheet, "row": n, "message": str(e)})

    for n, r in good.get("parties", []):
        if norm(r["party_name"]) in L.parties or (r.get("legacy_ref") and norm(r["legacy_ref"]) in L.parties):
            out["skipped"]["parties"] += 1; continue
        try:
            L.make_party(r); out["created"]["parties"] += 1
        except Exception as e:
            fail("parties", n, e)
    risks = defaultdict(list)
    for n, r in good.get("risks", []):
        risks[norm(r["policy"])].append(r)
    loaded_policy_keys = {norm(r["legacy_ref"]) for _, r in good.get("policies", [])}
    out["skipped"]["risks"] += sum(len(v) for k, v in risks.items() if k not in loaded_policy_keys)   # items for policies already in the system are left alone
    for n, r in good.get("policies", []):
        key = norm(r["legacy_ref"])
        if key in L.policies:
            out["skipped"]["policies"] += 1; out["skipped"]["risks"] += len(risks.get(key, [])); continue
        try:
            items = []
            for k in risks.get(key, []):
                typ = "Vehicle" if (k.get("reference_no") or k.get("chassis_no")) else "Other"
                items.append({"item_type": typ, "description": k["description"], "reference_no": k.get("reference_no"), "make_model": k.get("make_model"), "year": k.get("year"),
                              "chassis_no": k.get("chassis_no"), "engine_no": k.get("engine_no"), "location": k.get("location"), "sum_insured": k.get("sum_insured"), "premium": k.get("premium")})
            agent = L.party(r["agent"]) if r.get("agent") else None
            values = dict(insured=L.party(r["insured"]), class_code=L.ensure_class(r["class_name"]), legacy_ref=r["legacy_ref"], insurer_policy_no=r.get("insurer_policy_no"),
                          status=r["status"], start_date=r["start_date"], end_date=r["end_date"], sum_insured=r.get("sum_insured"), gross_premium=r["gross_premium"],
                          currency=r.get("currency") or _currency(), jurisdiction="NG", business_source=r["business_source"], notes=r.get("notes"),
                          insurers=[{"insurer": L.party(i["insurer"]), "proportion": float(i["proportion"]), "commission_rate": float(i["commission_rate"])} for i in r["insurers"]],
                          risk_items=items)
            if agent:
                values.update(producer=agent, source_party=agent)
            doc = new_doc("Policy", **{k: v for k, v in values.items() if v not in (None, "", [])}).insert(ignore_permissions=True)
            L.policies[key] = doc.name; out["created"]["policies"] += 1; out["created"]["risks"] += len(items)
        except Exception as e:
            fail("policies", n, e)
    from velora import get_doc
    for n, r in good.get("claims", []):
        if norm(r["legacy_ref"]) in L.claims:
            out["skipped"]["claims"] += 1; continue
        try:
            pol = get_doc("Policy", L.policies[norm(r["policy"])], ignore_permissions=True)
            insurer = L.party(r["insurer"]) if r.get("insurer") else pol.insurers[0].insurer
            paid = r.get("settled_amount") or 0
            assessed = r.get("assessed_amount") or (paid or None)
            values = dict(policy=pol.name, insurer=insurer, legacy_ref=r["legacy_ref"], status=r["status"], loss_date=r["loss_date"], notified_date=r.get("notified_date") or r["loss_date"],
                          claimed_amount=r.get("claimed_amount"), reserve=r.get("reserve"), assessed_amount=assessed, settled_amount=paid or None, cause_of_loss=r.get("cause_of_loss") or "",
                          description=r.get("description"), insurer_claim_no=r.get("insurer_claim_no"), adjuster=r.get("adjuster"),
                          repudiation_reason="Not recorded in the previous system" if r["status"] == "Repudiated" else None)
            new_doc("Claim", **{k: v for k, v in values.items() if v not in (None, "")}).insert(ignore_permissions=True)
            L.claims.add(norm(r["legacy_ref"])); out["created"]["claims"] += 1
        except Exception as e:
            fail("claims", n, e)
    if good.get("balances"):
        try:
            _opening(L, [r for _, r in good["balances"]], opening_date or date.today(), reference, out)
        except Exception as e:
            errors.append({"sheet": "balances", "row": 0, "message": str(e)})
    out["written"] = True
    return _plain(out)


def _currency() -> str:
    from broker.velora_binding.insight_data import base_currency
    return base_currency()


def _opening(L: Loader, rows: List[dict], opening_date: date, reference: str, out: dict) -> None:
    if get_list("Opening Balance Entry", filters={"migration_reference": reference}, fields=["name"], limit=1, ignore_permissions=True):
        out["skipped"]["balances"] += len(rows); return
    need = [r for r in ("receivable_control", "payable_control", "opening_balance_equity") if not L.roles.get(r)]
    if need:
        raise ValueError(f"Map these accounts in Broker Settings before loading opening balances: {', '.join(need)}")

    def resolve(name):
        doc = get_list("Insurance Party", filters={"name": L.party(name)}, fields=["customer", "supplier"], limit=1, ignore_permissions=True)[0]
        return (True, doc["customer"]) if doc.get("customer") else (False, doc["supplier"])
    lines = S.opening_lines(rows, resolve, L.roles["receivable_control"], L.roles["payable_control"], L.roles["opening_balance_equity"])
    new_doc("Opening Balance Entry", opening_date=opening_date, migration_reference=reference, narration="Opening balances loaded with the broker data import", lines=lines).insert(ignore_permissions=True)
    out["created"]["balances"] += len(rows)


def _plain(out: dict) -> dict:
    out["created"], out["skipped"] = dict(out["created"]), dict(out["skipped"])
    return out
