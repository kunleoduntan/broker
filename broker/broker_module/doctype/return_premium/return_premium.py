from velora import Document, throw, get_doc, get_list, new_doc
from broker.core.rulepacks.nigeria import nigeria_rules
from broker.velora_binding import approval
from broker.engine.legs import return_premium_posting
from broker.engine.money import ValidationError
from broker.velora_binding import documents as D, posting_sources as P
from broker.broker_module.doctype.debit_note.debit_note import _settings, _rules, _resolve


def _prior_returns(debit_note, exclude):
    rows = get_list("Return Premium", filters={"debit_note": debit_note, "docstatus": 1},
                    fields=["name", "return_gross"], limit=1000, ignore_permissions=True)
    return sum(float(r["return_gross"] or 0) for r in rows if r["name"] != exclude)


class ReturnPremium(Document):
    def _dn(self):
        dn = get_doc("Debit Note", self.debit_note, ignore_permissions=True)
        if int(dn.docstatus or 0) != 1:
            throw("Choose a submitted Debit Note.")
        return dn

    def validate(self):
        dn, s = self._dn(), _settings()
        opts = D.options_from_settings(s)
        policy_choice = get_doc("Policy", dn.policy, ignore_permissions=True).get("commission_on_returns") if dn.get("policy") else None
        self.commission_clawback = D.clawback_mode(self.commission_clawback, policy_choice, s.get("commission_on_returns"))
        try:
            base = D.net_premium_of(D.premium_input_from(dn, _resolve), _rules(s), opts) if self.commission_clawback == "none" else None
            self.return_gross = D.return_gross_for(dn, self.return_mode, self.effective_date, self.fixed_amount,
                                                   _prior_returns(self.debit_note, self.name), opts.currency_precision, opts.rounding, base=base)
        except ValidationError as exc:
            throw(str(exc))
        self._figures(dn, s, opts)
        approval.check_transition(self)

    def _figures(self, dn, s, opts):
        try:
            _, _, result = return_premium_posting(self.name or "NEW", D.premium_input_from(dn, _resolve), self.return_gross,
                                                  self.posting_date, _rules(s), opts, dn.currency, commission_clawback=self.commission_clawback)
        except ValidationError as exc:
            throw(str(exc))
        self.commission_returned, self.tax_returned = result.commission, result.tax_on_commission

    def before_submit(self):
        approval.require_approved(self)
        s = _settings()
        ready = P.finance_readiness(D.role_map_from_settings(s), _rules(s), D.options_from_settings(s), uses_reinsurance=False, uses_claims=False)
        if not ready["ready"]:
            throw(ready["message"])

    def on_submit(self):
        dn, s = self._dn(), _settings()
        opts, roles = D.options_from_settings(s), D.role_map_from_settings(s)
        try:
            original = D.premium_input_from(dn, _resolve)
            refund, recoveries, result = return_premium_posting(
                self.name, original, self.return_gross, self.posting_date, _rules(s), opts, dn.currency,
                commission_clawback=self.commission_clawback)
            batch = P.submit_to_ledger(self, P.BrokerPostingAdapter(lambda src: refund, lambda: roles))
        except ValidationError as exc:
            throw(str(exc))
        P.persist(self, posting_batch=batch.name, refund_total=result.receivable_total)
        self._reduce_releases(refund, roles, dn.currency)
        for payee, posting in recoveries.items():
            first = posting.legs[0]
            cn = new_doc("Credit Note", kind="Return", return_premium=self.name, debit_note=self.debit_note, payee=payee,
                         clearing_role=next(l.role for l in posting.legs if l.role in ("premium_clearing", "due_to_co_brokers")),
                         posting_date=self.posting_date, currency=dn.currency,
                         amount=max(l.amount for l in posting.legs))
            cn.insert(ignore_permissions=True)
            cn.submit(ignore_permissions=True)

    def _reduce_releases(self, refund, roles, currency, post_excess=True):
        """The returned commission is no longer to be earned: take it off the unreleased lines; if some was already released, reverse that income."""
        from decimal import Decimal
        from broker.engine.legs import deferred_reversals, transfer_posting
        from broker.velora_binding.releases import apply_return
        from broker.core.binding.posting import post_part
        for role, amount in deferred_reversals(refund).items():
            for row in get_list("Commission Release", filters={"debit_note": self.debit_note, "from_role": role}, fields=["name"], ignore_permissions=True):
                cr = get_doc("Commission Release", row["name"], ignore_permissions=True)
                lines = [{"status": l.status, "amount": Decimal(str(l.amount))} for l in cr.lines]
                lines, excess = apply_return(lines, amount)
                for l, new in zip(cr.lines, lines):
                    if l.status == "Pending":
                        l.amount = new["amount"]
                cr.save(ignore_permissions=True)
                if excess > 0 and post_excess:
                    back = transfer_posting("Return Premium", self.name, self.posting_date, currency, cr.to_role, cr.from_role, excess,
                                            "income already released, reversed on return")
                    post_part(self, back, roles, app="broker", part=f"excess-{cr.name}")
                break

    def cancel(self, ignore_permissions=False, reason=None):
        """Cancelling a Return Premium cancels its Credit Notes and puts the unreleased commission back as it was before this return."""
        from broker.velora_binding.producers import guard_cancel
        guard_cancel(self)
        for row in get_list("Credit Note", filters={"return_premium": self.name, "docstatus": 1}, fields=["name"], limit=1000, ignore_permissions=True):
            get_doc("Credit Note", row["name"], ignore_permissions=True).cancel(ignore_permissions=True, reason=reason or "Return Premium cancelled")
        super().cancel(ignore_permissions=ignore_permissions, reason=reason)
        self._restore_releases()
        return self

    def _restore_releases(self):
        dn, s = self._dn(), _settings()
        opts, roles = D.options_from_settings(s), D.role_map_from_settings(s)
        for row in get_list("Commission Release", filters={"debit_note": self.debit_note}, fields=["name"], limit=1000, ignore_permissions=True):
            cr = get_doc("Commission Release", row["name"], ignore_permissions=True)
            for l in cr.lines:
                if l.status == "Pending" and l.original_amount is not None:
                    l.amount = l.original_amount
            cr.save(ignore_permissions=True)
        for other in get_list("Return Premium", filters={"debit_note": self.debit_note, "docstatus": 1}, fields=["name"], order_by="creation asc", limit=1000, ignore_permissions=True):
            rp = get_doc("Return Premium", other["name"], ignore_permissions=True)
            refund, _, _ = return_premium_posting(rp.name, D.premium_input_from(dn, _resolve), rp.return_gross, rp.posting_date,
                                                  _rules(s), opts, dn.currency, commission_clawback=rp.commission_clawback)
            rp._reduce_releases(refund, roles, dn.currency, post_excess=False)

    def before_delete(self):
        if self.docstatus == 1:
            throw("A submitted Return Premium cannot be deleted.")
