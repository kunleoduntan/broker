from velora import Document, throw, get_doc
from broker.engine import ValidationError, PartyRef, reinsurance_recovery_posting
from broker.velora_binding import approval, treaties as T, treaty_store as S, documents as D, posting_sources as P
from broker.velora_binding.documents import _d
from broker.broker_module.doctype.debit_note.debit_note import _settings, _rules, _resolve


class ReinsuranceRecovery(Document):
    def _sources(self):
        if bool(self.treaty) == bool(self.fac_placement):
            throw("Choose a treaty or a facultative placement, not both and not neither.")
        treaty = get_doc("Reinsurance Treaty", self.treaty, ignore_permissions=True) if self.treaty else None
        fac = get_doc("Facultative Placement", self.fac_placement, ignore_permissions=True) if self.fac_placement else None
        owner = (treaty or fac).cedant
        if owner != self.cedant:
            throw(f"The cedant must be {owner}, the cedant on the {'treaty' if treaty else 'slip'}.")
        return treaty, fac

    def validate(self):
        treaty, fac = self._sources()
        if treaty is not None and not (treaty.period_start <= self.loss_date <= treaty.period_end) and treaty.basis == "Losses Occurring":
            throw("The date of loss is outside the treaty period.")
        if fac is not None and not (fac.period_start <= self.loss_date <= fac.period_end):
            throw("The date of loss is outside the cover period of the slip.")
        if fac is not None and fac.status != "Bound":
            throw("The facultative placement is not bound.")
        if treaty is not None and treaty.status not in ("Bound", "Expired"):
            throw("The treaty is not bound.")
        prior = S.prior_recovered_by_layer(self.treaty, exclude=self.name) if treaty is not None and treaty.treaty_type == "Excess of Loss" else None
        try:
            res = T.compute_recovery(self, treaty, fac, prior)
        except ValidationError as exc:
            throw(str(exc))
        self.layers = []
        for l in res["layers"]:
            self.append("layers", {k: (float(v) if not isinstance(v, int) else v) for k, v in l.items()})
        self.reinsurers = []
        for s in res["shares"]:
            self.append("reinsurers", {"reinsurer": s["reinsurer"], "layer_no": s["layer_no"], "amount": float(s["amount"])})
        self.recovery_total, self.cedant_share = float(res["recovery_total"]), float(res["cedant_share"])
        self.reinstatement_premium = float(res["reinstatement_premium"])
        approval.check_transition(self)

    def before_submit(self):
        approval.require_approved(self)
        if self.settlement_method == "Cash Call":
            s = _settings()
            ready = P.finance_readiness(D.role_map_from_settings(s), _rules(s), D.options_from_settings(s), uses_co_brokers=False, uses_claims=True, uses_reinsurance=False)
            if not ready["ready"]:
                throw(ready["message"])

    def on_submit(self):
        if self.settlement_method != "Cash Call":
            return
        s = _settings()
        roles = D.role_map_from_settings(s)
        try:
            shares = {}
            for r in self.reinsurers:
                shares[r.reinsurer] = shares.get(r.reinsurer, 0) + _d(r.amount, "share")
            posting = reinsurance_recovery_posting(
                self.name, PartyRef("customer", _resolve(self.cedant, "customer")),
                [(PartyRef("supplier", _resolve(k, "supplier")), v) for k, v in shares.items()], self.posting_date, self.currency)
            batch = P.submit_to_ledger(self, P.BrokerPostingAdapter(lambda src: posting, lambda: roles))
        except ValidationError as exc:
            throw(str(exc))
        P.persist(self, posting_batch=batch.name)
