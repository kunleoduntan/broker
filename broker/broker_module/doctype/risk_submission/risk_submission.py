from velora import Document, throw, get_doc
from broker.velora_binding import quotes as Q


def _rows(doc):
    return [{"insurer": q.insurer, "status": q.status, "premium": q.premium, "commission_rate": q.commission_rate, "excess": q.excess, "valid_until": q.valid_until,
             "share_pct": q.share_pct, "quote_ref": q.quote_ref, "requested_on": q.requested_on, "quoted_on": q.quoted_on, "decline_reason": q.decline_reason}
            for q in doc.quotes or []]


class RiskSubmission(Document):
    def validate(self):
        from broker.velora_binding.periods import apply_period
        try:
            apply_period(self, "start_date", "end_date")
        except ValueError as exc:
            throw(str(exc))
        for q in self.quotes or []:
            from broker.velora_binding import parties
            parties.erp_id(q.insurer, "supplier", "insurer")   # quoting makes it an insurer for us
        rows = _rows(self)
        try:
            Q.validate_quotes(rows)
        except ValueError as exc:
            throw(str(exc))
        ranks = Q.rank_quotes(rows)
        for q in self.quotes or []:
            q.rank = ranks.get(q.insurer, 0)
        self.comparison = "\n".join(Q.comparison_notes(rows))
        if self.status == "Lost" and not self.lost_reason:
            throw("Say why the business was lost.")
        if self.status in ("Quotes Received", "Placed") and not any(r["status"] in Q.LIVE for r in rows):
            throw("There is no live quote yet.")
        self._accepted = None
        if self.status == "Placed" and not self.policy:
            try:
                self._accepted = Q.check_placement(rows)
            except ValueError as exc:
                throw(str(exc))

    def on_update(self):
        from broker.velora_binding import posting_sources as P
        if self.status == "Placed" and not self.policy and self._accepted:
            policy, slip = self._place()
            P.persist(self, policy=policy, slip=slip)
        if self.request_ai_comparison:
            P.persist(self, request_ai_comparison=0, ai_comparison=self._ask_ai())

    def _place(self):
        from velora import new_doc
        accepted = self._accepted
        terms = Q.placement_terms(accepted)
        insured = get_doc("Insurance Party", self.insured, ignore_permissions=True).party_name
        klass = get_doc("Insurance Class", self.class_code, ignore_permissions=True).class_name
        keys = ("item_type", "description", "reference_no", "make_model", "year", "chassis_no", "engine_no", "usage", "location",
                "construction", "voyage", "insured_person", "sum_insured", "premium")
        pol = new_doc("Policy", insured=self.insured, class_code=self.class_code, currency=self.currency, jurisdiction="NG",
                      start_date=self.start_date, end_date=self.end_date, sum_insured=float(self.sum_insured or 0),
                      gross_premium=terms["gross_premium"], risk_submission=self.name, insurers=terms["insurers"],
                      risk_items=[{k: getattr(r, k, None) for k in keys} for r in self.risk_items or []],
                      interest=self.description, notes="Placed from Risk Submission " + self.name)
        pol.insert(ignore_permissions=True)
        slip = Q.slip_text(insured, klass, self.start_date, self.end_date, self.currency, self.sum_insured, accepted, terms["gross_premium"])
        return pol.name, slip

    def _ask_ai(self):
        from broker.velora_binding import ai as AI
        from broker.broker_module.doctype.debit_note.debit_note import _settings
        if not AI.available(_settings()):
            return "AI is switched off in Broker Settings."
        table = "\n".join(f"{q.insurer}: {q.status}, premium {q.premium}, commission {q.commission_rate}%, excess {q.excess}, valid until {q.valid_until}, terms: {(q.terms or '')[:300]}"
                          for q in self.quotes or [])
        answer, why = AI.ask_text("broker.quotes", "Compare these insurer quotes for the same risk. Point out differences in cover, excess, terms and validity.\n\n" + table)
        return answer or f"AI could not summarise the quotes: {why}"
