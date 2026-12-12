from velora import Document, throw, get_doc, get_list
from broker.velora_binding import approval
from broker.engine.money import ValidationError
from broker.engine.reinsurance import compute_reinsurance_account, reinsurance_account_posting
from broker.velora_binding import documents as D, posting_sources as P
from broker.broker_module.doctype.debit_note.debit_note import _settings, _rules, _resolve


class ReinsuranceAccount(Document):
    def _fill_from_treaty(self):
        from broker.velora_binding import treaty_store as TS
        treaty = get_doc("Reinsurance Treaty", self.treaty, ignore_permissions=True)
        figs = TS.account_figures_for(self)
        self.cedant = treaty.cedant
        self.placement_id = self.treaty if not int(self.layer_no or 0) else f"{self.treaty}-L{int(self.layer_no)}"
        self.premium, self.return_premium, self.claims_paid = float(figs["premium"]), float(figs["return_premium"]), float(figs["claims_paid"])
        self.ceding_commission_rate = float(figs["ceding_commission_rate"])
        self.reinsurers = []
        for r in figs["reinsurers"]:
            self.append("reinsurers", dict(r))

    def validate(self):
        if self.treaty and self.fill_from_treaty and self.docstatus == 0:
            try:
                self._fill_from_treaty()
            except ValidationError as exc:
                throw(str(exc))
        s = _settings()
        opts = D.options_from_settings(s)
        earlier = get_list("Reinsurance Account", filters={"cedant": self.cedant, "placement_id": self.placement_id, "docstatus": 1},
                           fields=["name", "period_start", "period_end"], limit=1000, ignore_permissions=True)
        try:
            D.validate_account_period(opts.reinsurance_settlement_basis, self.period_start, self.period_end,
                                      [(r["period_start"], r["period_end"]) for r in earlier if r["name"] != self.name])
            inp = D.reinsurance_input_from(self, _resolve)
            result = compute_reinsurance_account(inp, opts)
        except ValidationError as exc:
            throw(str(exc))
        self.cedant_balance, self.brokerage_total = result.cedant_balance, result.brokerage_total
        for row, bal in zip(self.reinsurers, result.reinsurers):
            row.net = bal.net
        approval.check_transition(self)

    def before_submit(self):
        approval.require_approved(self)
        s = _settings()
        ready = P.finance_readiness(D.role_map_from_settings(s), _rules(s), D.options_from_settings(s), uses_co_brokers=False, uses_claims=False)
        if not ready["ready"]:
            throw(ready["message"])

    def on_submit(self):
        s = _settings()
        opts, roles = D.options_from_settings(s), D.role_map_from_settings(s)
        try:
            inp = D.reinsurance_input_from(self, _resolve)
            posting = reinsurance_account_posting(self.name, inp, compute_reinsurance_account(inp, opts), self.posting_date, self.currency)
            batch = P.submit_to_ledger(self, P.BrokerPostingAdapter(lambda src: posting, lambda: roles))
        except ValidationError as exc:
            throw(str(exc))
        P.persist(self, posting_batch=batch.name)
