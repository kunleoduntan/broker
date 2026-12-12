from decimal import Decimal

from velora import Document, throw, new_doc, get_doc, get_list
from broker.engine.legs import opening_commission_posting, OPENING_EQUITY, COMMISSION_DEFERRED, COMMISSION_INCOME, ADMIN_FEE_DEFERRED, ADMIN_FEE_INCOME
from broker.engine.money import ValidationError
from broker.velora_binding import approval, documents as D, posting_sources as P, opening as O
from broker.broker_module.doctype.debit_note.debit_note import _settings

POST = "Post the opening balance"
ROLES = {"Commission": (COMMISSION_DEFERRED, COMMISSION_INCOME), "Admin fee": (ADMIN_FEE_DEFERRED, ADMIN_FEE_INCOME)}


def _lines(doc):
    return [{"policy_ref": l.policy_ref, "insured": l.insured, "insurer": l.insurer, "kind": l.kind, "start_date": l.start_date, "expiry_date": l.expiry_date,
             "original_amount": l.original_amount, "unearned_amount": l.unearned_amount} for l in doc.lines or []]


class OpeningCommissionBalance(Document):
    def validate(self):
        if self.load_lines and self.docstatus == 0:
            lines, problems = O.parse_lines(self.import_text)
            if problems:
                throw("The pasted list could not be read. " + " ".join(problems[:6]))
            self.lines = []
            for l in lines:
                self.append("lines", {**l, "original_amount": float(l["original_amount"]) if l["original_amount"] is not None else None, "unearned_amount": float(l["unearned_amount"])})
        self.load_lines = 0
        if not self.lines:
            throw("Add at least one line, or paste the list and tick Load Rows Into Lines.")
        for row in self.lines:
            exp = O.expected_unearned(row.original_amount, row.start_date, row.expiry_date, self.cutover_date)
            row.expected = float(exp) if exp is not None else None
        errors, notes = O.check_lines(_lines(self), self.cutover_date)
        t = O.totals(_lines(self))
        self.total_commission, self.total_admin_fee = float(t["commission"]), float(t["admin_fee"])
        if self.control_total and abs(O._d(self.control_total) - (t["commission"] + t["admin_fee"])) > Decimal("0.01"):
            errors.append(f"The lines add up to {t['commission'] + t['admin_fee']:,.2f} but the old system total is {O._d(self.control_total):,.2f}.")
        self.check_notes = "\n".join(errors + notes)
        self._errors = errors
        approval.check_transition(self)

    def before_submit(self):
        approval.require_approved(self)
        if self._errors:
            throw("Fix these before submitting. " + " ".join(self._errors[:5]))
        s = _settings()
        roles = D.role_map_from_settings(s)
        need = set()
        for k in {l.kind for l in self.lines}:
            need.update(ROLES[k])
        if self.mode == POST:
            need.add(OPENING_EQUITY)
        missing = sorted(r for r in need if not roles.get(r))
        if missing:
            throw("Map these roles to ERP accounts in Broker Settings: " + ", ".join(missing))

    def on_submit(self):
        s = _settings()
        roles, method = D.role_map_from_settings(s), (s.release_method or "daily")
        if self.mode == POST:
            try:
                posting = opening_commission_posting(self.name, self.cutover_date, self.currency, D._d(self.total_commission, "commission"), D._d(self.total_admin_fee, "admin fee"))
                batch = P.submit_to_ledger(self, P.BrokerPostingAdapter(lambda src: posting, lambda: roles))
            except ValidationError as exc:
                throw(str(exc))
            P.persist(self, posting_batch=batch.name)
        for kind, rows in O.plan(_lines(self), self.cutover_date, method).items():
            frm, to = ROLES[kind]
            new_doc("Commission Release", opening_balance=self.name, from_role=frm, to_role=to, currency=self.currency, total=float(sum(r["amount"] for r in rows)),
                    lines=[{"release_date": r["release_date"], "amount": float(r["amount"]), "original_amount": float(r["amount"]), "status": "Pending"} for r in rows]
                    ).insert(ignore_permissions=True)

    def cancel(self, ignore_permissions=False, reason=None):
        """Cancelling stops the schedule; what has already been released is reversed with the rest of this document's postings."""
        for row in get_list("Commission Release", filters={"opening_balance": self.name}, fields=["name"], limit=100, ignore_permissions=True):
            cr = get_doc("Commission Release", row["name"], ignore_permissions=True)
            for line in cr.lines:
                line.status = "Cancelled"
            cr.save(ignore_permissions=True)
        return super().cancel(ignore_permissions=ignore_permissions, reason=reason)
