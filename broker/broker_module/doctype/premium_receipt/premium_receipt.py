from datetime import date

from velora import Document, throw, get_doc, get_list
from broker.engine.legs import premium_receipt_posting, BANK_RECEIPT, RECEIVABLE
from broker.engine.money import ValidationError
from broker.engine.premium import PartyRef
from broker.velora_binding import documents as D, posting_sources as P, receipts as R
from broker.broker_module.doctype.debit_note.debit_note import _settings


def due_of(dn) -> date:
    """When a Debit Note is due: the stored date, or posting date plus the policy's credit days for older notes."""
    if dn.get("due_date"):
        return dn["due_date"]
    days = 0
    if dn.get("policy"):
        rows = get_list("Policy", filters={"name": dn["policy"]}, fields=["credit_days"], limit=1, ignore_permissions=True)
        days = rows[0]["credit_days"] if rows else 0
    return R.due_date(dn["posting_date"], days)


def open_items(insured, currency):
    """Submitted Debit Notes of an insured that still owe money, in one currency."""
    rows = get_list("Debit Note", filters={"insured": insured, "docstatus": 1, "currency": currency}, fields=["name", "policy", "posting_date", "due_date", "receivable_total", "amount_received"],
                    order_by="posting_date", limit=5000, ignore_permissions=True)
    out = []
    for r in rows:
        o = R.outstanding(r["receivable_total"], r["amount_received"])
        if o > 0:
            out.append({"name": r["name"], "outstanding": o, "due_date": due_of(r)})
    return out


def _apply(doc, sign):
    """Add (sign 1) or take back (sign -1) what this receipt paid on each Debit Note."""
    for l in doc.lines:
        dn = get_doc("Debit Note", l.debit_note, ignore_permissions=True)
        got = max(R._d(dn.amount_received) + sign * R._d(l.amount), 0)
        P.persist(dn, amount_received=float(got), payment_status=R.status(dn.receivable_total, got))


class PremiumReceipt(Document):
    def validate(self):
        party = get_doc("Insurance Party", self.insured, ignore_permissions=True)
        from broker.velora_binding import parties
        parties.erp_id(self.insured, "customer", "insured")   # the money goes to the insured's ERP Customer, made now if it does not exist yet
        if float(self.amount or 0) <= 0:
            throw("Enter the amount received.")
        try:
            self.bank_account = D.resolve_receipt_account([{"method": r.method, "account": r.account, "is_default": r.is_default} for r in _settings().receipt_accounts or []],
                                                          self.payment_method, self.bank_account)
        except ValueError as exc:
            throw(str(exc))
        if self.posting_date > date.today():
            throw("The date received cannot be in the future.")
        notes = []
        if self.suggest_allocation and self.docstatus == 0:
            got = R.suggest(self.amount, open_items(self.insured, self.currency), f"{self.reference or ''} {self.narration or ''}")
            self.lines = []
            for l in got["lines"]:
                self.append("lines", {"debit_note": l["debit_note"], "amount": float(l["amount"]), "outstanding": 0})
            if not got["lines"]:
                notes.append("This insured has no open Debit Notes in this currency, so the whole amount stays on account.")
        self.suggest_allocation = 0
        owed = {i["name"]: i for i in open_items(self.insured, self.currency)}
        if self.docstatus == 1:
            owed = {}
        rows = []
        for l in self.lines or []:
            dn = get_doc("Debit Note", l.debit_note, ignore_permissions=True)
            if dn.docstatus != 1 or dn.insured != self.insured:
                throw(f"{l.debit_note} is not a submitted Debit Note of {party.party_name}.")
            if dn.currency != self.currency:
                throw(f"{l.debit_note} is in {dn.currency}; this receipt is in {self.currency}.")
            l.outstanding = float(owed.get(l.debit_note, {"outstanding": R._d(l.amount)})["outstanding"])
            rows.append({"debit_note": l.debit_note, "amount": l.amount, "outstanding": l.outstanding})
        if self.docstatus == 0:
            problems = R.check_allocations(self.amount, rows)
            if problems:
                throw(" ".join(problems))
        total = sum(R._d(l.amount) for l in self.lines or [])
        self.allocated_total, self.on_account = float(total), float(R._d(self.amount) - total)
        if self.on_account > 0:
            notes.append(f"{self.on_account:,.2f} is not allocated and stays as credit on the insured's account.")
        self.check_notes = "\n".join(notes)

    def before_submit(self):
        mate = get_list("Premium Receipt", filters={"insured": self.insured, "docstatus": 1}, fields=["name", "insured", "reference", "amount"], limit=5000, ignore_permissions=True)
        twin = R.duplicate_of({"name": self.name, "insured": self.insured, "reference": self.reference, "amount": self.amount}, mate)
        if twin:
            throw(f"{twin} already records this amount with the same reference. If it is a different payment, change the reference.")
        s = _settings()
        roles = {**D.role_map_from_settings(s), BANK_RECEIPT: self.bank_account}
        ready = P.core.readiness(roles, [RECEIVABLE, BANK_RECEIPT])
        if not ready["ready"]:
            throw(ready["message"])

    def on_submit(self):
        s = _settings()
        roles = {**D.role_map_from_settings(s), BANK_RECEIPT: self.bank_account}
        from broker.velora_binding import parties
        customer = parties.erp_id(self.insured, "customer", "insured")
        try:
            posting = premium_receipt_posting(self.name, self.posting_date, self.currency, PartyRef("customer", customer), D._d(self.amount, "amount"))
            batch = P.submit_to_ledger(self, P.BrokerPostingAdapter(lambda src: posting, lambda: roles))
        except ValidationError as exc:
            throw(str(exc))
        P.persist(self, posting_batch=batch.name)
        _apply(self, 1)

    def cancel(self, ignore_permissions=False, reason=None):
        """Cancelling reverses the posting and puts the Debit Notes back as unpaid by this amount."""
        from velora import db
        with db.transaction():
            _apply(self, -1)
        return super().cancel(ignore_permissions=ignore_permissions, reason=reason)

    def before_delete(self):
        if self.docstatus == 1:
            throw("A submitted receipt cannot be deleted. Cancel it instead.")
