
from velora import Document, throw, get_doc, get_list
from broker.velora_binding import reconcile as R, posting_sources as P


def _line_dicts(doc):
    return [{"id": str(i), "line_date": l.line_date, "reference": l.reference, "description": l.description, "kind": l.kind, "amount": l.amount or 0,
             "result": l.result or "", "document": l.document, "note": l.comment, "note_by_person": l.comment} for i, l in enumerate(doc.lines or [])]


def _items(insurer_party, supplier, start, end):
    cns = get_list("Credit Note", filters=[["payee", "=", supplier], ["docstatus", "=", 1], ["posting_date", ">=", start], ["posting_date", "<=", end]],
                   fields=["name", "amount", "kind", "debit_note", "return_premium", "posting_date"], limit=100000, ignore_permissions=True)
    dns = []
    for d in get_list("Debit Note", filters=[["docstatus", "=", 1], ["posting_date", ">=", start], ["posting_date", "<=", end]],
                      fields=["name"], limit=100000, ignore_permissions=True):
        full = get_doc("Debit Note", d["name"], ignore_permissions=True)
        for row in full.insurers or []:
            if row.insurer == insurer_party:
                dns.append({"name": full.name, "gross_premium": full.gross_premium, "proportion": row.proportion, "commission_rate": row.commission_rate,
                            "policy": full.policy, "posting_date": full.posting_date})
    return R.ledger_items(cns, dns)


class InsurerReconciliation(Document):
    def validate(self):
        if self.to_date < self.from_date:
            throw("The period must end after it starts.")
        party = get_doc("Insurance Party", self.insurer, ignore_permissions=True)
        from broker.velora_binding import parties
        supplier = parties.erp_id(self.insurer, "supplier", "insurer")
        self._items = _items(self.insurer, supplier, self.from_date, self.to_date)
        if self.run_matching or self.request_ai_matches:
            self._match()
        self.run_matching = 0
        lines = _line_dicts(self)
        known = {i["document"] for i in self._items}
        for n, l in enumerate(self.lines or [], 1):
            if l.result == R.CONFIRMED and l.document not in known:
                throw(f"Line {n}: {l.document or 'no document'} is not one of this insurer's items in the period.")
        if self.status == "Reviewed":
            if any(not l.result for l in self.lines or []):
                throw("Run the matching before marking this reconciliation Reviewed.")
            problems = R.ready_to_review(_line_dicts(self))
            if problems:
                throw("Not ready to review. " + " ".join(problems[:5]))

    def _match(self):
        lines = _line_dicts(self)
        res = R.match(lines, self._items, tolerance=self.tolerance or "0.01")
        for row, r in zip(self.lines or [], res["lines"]):
            row.result, row.document, row.note = r["result"], r["document"], r["note"]
            row.our_amount = float(r["our_amount"]) if r["our_amount"] is not None else None
            row.difference = float(r["difference"]) if r["difference"] is not None else None
        left = res["not_on_statement"]
        if self.request_ai_matches:
            self._ask_ai(left)
            left = [i for i in left if i["document"] not in {l.document for l in self.lines or [] if l.result == R.SUGGESTED}]
        self.leftovers = []
        for i in left:
            self.append("leftovers", {"document": i["document"], "doc_type": i["doc_type"], "kind": i["kind"], "item_date": i["date"], "amount": float(i["amount"])})
        s = R.summarise(_line_dicts(self), left, self.statement_total if self.statement_total else None)
        self.summary = R.summary_text(s)

    def _ask_ai(self, left):
        from broker.velora_binding import ai as AI
        from broker.broker_module.doctype.debit_note.debit_note import _settings
        self.request_ai_matches = 0
        settings = _settings()
        if not AI.available(settings):
            self.ai_note = "AI is switched off in Broker Settings."
            return
        open_lines = [l for l in _line_dicts(self) if l["result"] == R.MISSING]
        if not open_lines or not left:
            self.ai_note = "Nothing left for AI to look at."
            return
        pairs, why = AI.suggest_matches(open_lines, left, settings)
        by_doc = {i["document"]: i for i in left}
        for row_id, doc in pairs.items():
            row, item = self.lines[int(row_id)], by_doc[doc]
            if row.kind != item["kind"]:
                continue
            row.result, row.document, row.our_amount = R.SUGGESTED, doc, float(item["amount"])
            row.difference = float(R._d(row.amount) - item["amount"])
            row.note = "Suggested by AI from the wording. Check it against the statement before confirming."
        self.ai_note = why or f"AI suggested {len(pairs)} match(es). Each is marked Suggested for you to confirm or dispute."
