from velora import Document, throw, get_doc, get_list
from broker.engine.legs import producer_statement_posting
from broker.engine.money import ValidationError
from broker.engine.premium import PartyRef
from broker.velora_binding import approval, documents as D, posting_sources as P, producers as PR
from broker.broker_module.doctype.debit_note.debit_note import _settings, _rules

LINKED = ("Debit Note", "Return Premium")


def _collect(producer, start, end):
    pols = {p["name"]: p for p in get_list("Policy", filters={"producer": producer}, fields=["name", "producer", "producer_rate", "class_code"], limit=100000, ignore_permissions=True)}
    docs = []
    if pols:
        period = [["docstatus", "=", 1], ["posting_date", ">=", start], ["posting_date", "<=", end], ["producer_statement", "is", "not set"]]
        for d in get_list("Debit Note", filters=period + [["policy", "in", list(pols)]], fields=["name", "policy", "posting_date", "gross_premium", "commission_total"], limit=100000, ignore_permissions=True):
            docs.append({"doctype": "Debit Note", "name": d["name"], "policy": d["policy"], "posting_date": d["posting_date"], "gross": d["gross_premium"], "commission": d["commission_total"]})
        for r in get_list("Return Premium", filters=period, fields=["name", "debit_note", "posting_date", "return_gross", "commission_returned"], limit=100000, ignore_permissions=True):
            dn = get_doc("Debit Note", r["debit_note"], ignore_permissions=True)
            if dn.policy in pols:
                docs.append({"doctype": "Return Premium", "name": r["name"], "policy": dn.policy, "posting_date": r["posting_date"], "rate_date": dn.posting_date,
                             "gross": r["return_gross"], "commission": r["commission_returned"]})
    agreements = get_list("Producer Agreement", filters={"producer": producer}, fields=["name", "producer", "class_code", "basis", "rate", "withholding_pct", "valid_from", "valid_to", "active"], limit=1000, ignore_permissions=True)
    return pols, docs, agreements


class ProducerStatement(Document):
    def validate(self):
        party = get_doc("Insurance Party", self.producer, ignore_permissions=True)
        from broker.velora_binding import parties
        parties.erp_id(self.producer, "supplier", "agent")   # the producer is paid through an ERP Supplier, made now if it does not exist yet
        if self.period_end < self.period_start:
            throw("The period must end after it starts.")
        if self.load_documents and self.docstatus == 0:
            pols, docs, agreements = _collect(self.producer, self.period_start, self.period_end)
            lines, skipped = PR.statement_lines(self.producer, docs, pols, agreements)
            self.lines = []
            for l in lines:
                self.append("lines", {**l, "basis_amount": float(l["basis_amount"]), "rate": float(l["rate"]), "commission": float(l["commission"])})
            self.skipped = "\n".join(skipped)
            ag = PR.resolve_agreement(agreements, self.producer, None, self.period_end) or next((a for a in agreements if a.get("active")), None)
            self.withholding_pct = float(ag["withholding_pct"]) if ag else 0
        self.load_documents = 0
        t = PR.totals([{"commission": l.commission} for l in self.lines or []], self.withholding_pct)
        self.gross_commission, self.withholding_amount, self.net_payable = float(t["gross"]), float(t["withholding"]), float(t["net"])
        approval.check_transition(self)

    def before_submit(self):
        approval.require_approved(self)
        problems = PR.ready_to_submit(self.gross_commission, self.net_payable)
        if problems:
            throw(" ".join(problems))
        for l in self.lines:
            held = get_doc(l.doc_type, l.document, ignore_permissions=True).producer_statement
            if held and held != self.name:
                throw(f"{l.document} is already paid on {held}. Load the documents again.")
        s = _settings()
        ready = P.finance_readiness(D.role_map_from_settings(s), _rules(s), D.options_from_settings(s), uses_co_brokers=False, uses_claims=False, uses_producers=True)
        if not ready["ready"]:
            throw(ready["message"])

    def on_submit(self):
        s = _settings()
        roles = D.role_map_from_settings(s)
        from broker.velora_binding import parties
        supplier = parties.erp_id(self.producer, "supplier", "agent")
        try:
            posting = producer_statement_posting(self.name, self.posting_date, self.currency, PartyRef("supplier", supplier),
                                                 D._d(self.gross_commission, "commission"), D._d(self.withholding_amount, "tax withheld"))
            batch = P.submit_to_ledger(self, P.BrokerPostingAdapter(lambda src: posting, lambda: roles))
        except ValidationError as exc:
            throw(str(exc))
        P.persist(self, posting_batch=batch.name)
        for l in self.lines:
            P.persist(get_doc(l.doc_type, l.document, ignore_permissions=True), producer_statement=self.name)

    def cancel(self, ignore_permissions=False, reason=None):
        """Cancelling frees the Debit Notes and Return Premiums so the next statement picks them up."""
        from velora import db
        with db.transaction():
            for l in self.lines:
                P.persist(get_doc(l.doc_type, l.document, ignore_permissions=True), producer_statement=None)
        return super().cancel(ignore_permissions=ignore_permissions, reason=reason)
