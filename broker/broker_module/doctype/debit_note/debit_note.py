from velora import Document, throw, get_doc, new_doc
from broker.velora_binding import approval
from broker.engine.legs import credit_note_postings
from broker.engine.money import ValidationError
from broker.core.rulepacks.nigeria import nigeria_rules
from broker.velora_binding import documents as D, posting_sources as P


def _settings():
    from velora import get_list
    rows = get_list("Broker Settings", fields=["name"], limit=1, ignore_permissions=True)
    if not rows:
        throw("Complete Broker Settings before creating a Debit Note.")
    return get_doc("Broker Settings", rows[0]["name"], ignore_permissions=True)


def _rules(settings):
    return nigeria_rules()  # rule packs for other jurisdictions are registered here


from broker.velora_binding.parties import resolve as _resolve   # ERP Customer/Supplier for an Insurance Party; created on first use


class DebitNote(Document):
    def validate(self):
        if self.policy:
            from broker.velora_binding import policies as PO
            PO.fill_debit_note(self, get_doc("Policy", self.policy, ignore_permissions=True))
        self._settle_period_and_insurer()
        cls = get_doc("Insurance Class", self.class_code, ignore_permissions=True)
        if cls.get("disabled"):
            throw(f"Insurance Class {self.class_code} is disabled.")
        s = _settings()
        try:
            _, posting = D.compute_debit_note(self, _rules(s), D.options_from_settings(s), _resolve)
        except ValidationError as exc:
            throw(str(exc))
        self._show_entries(posting, D.options_from_settings(s), D.role_map_from_settings(s))
        self.kyc_warning = self._kyc_message(s)
        self.rate_warning = self._rate_message()
        if self.docstatus == 0:
            from broker.velora_binding import receipts as R
            days = get_doc("Policy", self.policy, ignore_permissions=True).credit_days if self.policy else 0
            self.due_date = R.due_date(self.posting_date, days)
        approval.check_transition(self)

    def _settle_period_and_insurer(self):
        """Work out the end date from the days (or the days from the end date), and the insurer rows from the one insurer on the form."""
        from broker.velora_binding import policies as PO
        from broker.velora_binding.periods import apply_period
        try:
            apply_period(self, "policy_start", "policy_end")
            PO.resolve_insurers(self)
        except ValueError as exc:
            throw(str(exc))

    def _show_entries(self, posting, opts, roles):
        """Fill the read-only Accounting Entries and Revenue Release Schedule so the entries can be read on the form before anything posts."""
        from broker.velora_binding.releases import plan_releases, schedule_rows
        self.accounting_entries = []
        for row in D.entry_rows(posting, roles):
            self.append("accounting_entries", row)
        self.release_schedule = []
        for row in schedule_rows(plan_releases(posting.deferrals, opts.release_method, opts.currency_precision)):
            self.append("release_schedule", {**row, "debit_account": roles.get("commission_deferred", ""), "credit_account": roles.get("commission_income", "")})

    def _rate_message(self):
        from velora import get_list
        from broker.velora_binding.insight import rate_outlier
        if not self.policy:
            return ""
        pol = get_doc("Policy", self.policy, ignore_permissions=True)
        if not float(pol.sum_insured or 0):
            return ""
        past = get_list("Policy", filters={"class_code": pol.class_code}, fields=["name", "gross_premium", "sum_insured"], limit=5000, ignore_permissions=True)
        rates = [float(r["gross_premium"]) / float(r["sum_insured"]) for r in past if r["name"] != pol.name and float(r["sum_insured"] or 0) > 0]
        return rate_outlier(float(self.gross_premium or pol.gross_premium) / float(pol.sum_insured), rates)

    def _kyc_message(self, settings):
        from broker.core.engine.kyc import ready_to_deal
        mode = settings.get("kyc_enforcement") or "Warn"
        status = get_doc("Insurance Party", self.insured, ignore_permissions=True).get("kyc_status")
        return ready_to_deal(status, mode) or ""

    def before_submit(self):
        approval.require_approved(self)
        s = _settings()
        if (s.get("kyc_enforcement") or "Warn") == "Block" and self._kyc_message(s):
            throw(self._kyc_message(s) + " Complete a KYC Review for the insured before billing, or change this rule in Broker Settings.")
        ready = P.finance_readiness(D.role_map_from_settings(s), _rules(s), D.options_from_settings(s), uses_reinsurance=False, uses_claims=False)
        if not ready["ready"]:
            throw(ready["message"])

    def on_submit(self):
        """Submitting a Debit Note does these five things, in this order. Each is its own method below."""
        s = _settings()
        opts, roles = D.options_from_settings(s), D.role_map_from_settings(s)
        try:
            result, posting = D.compute_debit_note(self, _rules(s), opts, _resolve)
        except ValidationError as exc:
            throw(str(exc))
        self._record_party_roles()                             # 1. the insured, insurers and co-brokers are what this document says they are
        self._post_to_ledger(posting, roles)                   # 2. Dr insured; Cr insurers, commission, co-brokers, VAT, levies
        self._activate_policy()                                # 3. the Policy becomes Active
        self._plan_commission_release(posting, opts, s)        # 4. deferred commission and admin fee released over the cover
        self._raise_credit_notes(result)                       # 5. one Credit Note per insurer and per co-broker

    def _record_party_roles(self):
        uses = [(self.insured, "insured")]
        uses += [(r.insurer, "insurer") for r in self.insurers or []]
        uses += [(r.co_broker, "co_broker") for r in self.co_brokers or []]
        from broker.velora_binding import parties
        parties.record_roles(uses)

    def _post_to_ledger(self, posting, roles):
        try:
            batch = P.submit_to_ledger(self, P.BrokerPostingAdapter(lambda src: posting, lambda: roles))
        except ValidationError as exc:
            throw(str(exc))
        P.persist(self, posting_batch=batch.name)

    def _activate_policy(self):
        if not self.policy:
            return
        policy = get_doc("Policy", self.policy, ignore_permissions=True)
        if not policy.debit_note:
            policy.debit_note = self.name
        policy.status = "Active"
        policy.save(ignore_permissions=True)

    def _plan_commission_release(self, posting, opts, settings):
        """Create the Commission Release schedule. With 'Raise All Release Entries On Submit' on, post every line now, each on its own date."""
        from broker.velora_binding.releases import plan_releases
        made = []
        for plan in plan_releases(posting.deferrals, opts.release_method, opts.currency_precision):
            release = new_doc("Commission Release", debit_note=self.name, from_role=plan["from_role"], to_role=plan["to_role"],
                              currency=self.currency, total=plan["total"],
                              lines=[{"release_date": l["release_date"], "amount": l["amount"], "original_amount": l["amount"], "status": "Pending"} for l in plan["lines"]])
            release.insert(ignore_permissions=True)
            made.append(release.name)
        if settings.get("release_in_advance") and made:
            from broker.jobs import post_release_lines
            from datetime import date
            post_release_lines(made, today=date.max, roles=D.role_map_from_settings(settings), only_open_periods=True)

    def _raise_credit_notes(self, result):
        for payee, p in credit_note_postings(self.name, result, self.posting_date, self.currency).items():
            role = p.legs[0].role
            note = new_doc("Credit Note", debit_note=self.name, payee=payee, clearing_role=role,
                           posting_date=self.posting_date, currency=self.currency, amount=p.legs[0].amount)
            note.insert(ignore_permissions=True)
            note.submit(ignore_permissions=True)

    def cancel(self, ignore_permissions=False, reason=None):
        """Cancelling a Debit Note cancels everything created from it: Return Premiums, Claim Settlement Notes, Credit Notes and the commission schedule."""
        from velora import get_list
        from broker.velora_binding.producers import guard_cancel
        guard_cancel(self)
        from broker.velora_binding.receipts import guard_cancel as guard_receipts
        guard_receipts(self)
        why = reason or "Debit Note cancelled"
        for doctype in ("Return Premium", "Claim Settlement Note", "Credit Note"):
            for row in get_list(doctype, filters={"debit_note": self.name, "docstatus": 1}, fields=["name"], limit=5000, ignore_permissions=True):
                get_doc(doctype, row["name"], ignore_permissions=True).cancel(ignore_permissions=True, reason=why)
        for row in get_list("Commission Release", filters={"debit_note": self.name}, fields=["name"], limit=1000, ignore_permissions=True):
            cr = get_doc("Commission Release", row["name"], ignore_permissions=True)
            for line in cr.lines:
                line.status = "Cancelled"
            cr.save(ignore_permissions=True)
        result = super().cancel(ignore_permissions=ignore_permissions, reason=reason)
        if self.policy:
            policy = get_doc("Policy", self.policy, ignore_permissions=True)
            if policy.debit_note == self.name:
                policy.debit_note, policy.status = None, "Draft"
                policy.save(ignore_permissions=True)
        return result

    def before_delete(self):
        if self.docstatus == 1:
            throw("A submitted Debit Note cannot be deleted.")
