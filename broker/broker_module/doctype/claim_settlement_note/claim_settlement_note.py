from velora import Document, throw, get_doc, get_list
from broker.velora_binding import approval
from broker.engine.legs import claim_settlement_posting
from broker.engine.money import ValidationError, to_decimal
from broker.engine.premium import PartyRef
from broker.velora_binding import documents as D, posting_sources as P, coclaims as CO
from broker.broker_module.doctype.debit_note.debit_note import _settings, _rules, _resolve


class ClaimSettlementNote(Document):
    def validate(self):
        if self.claim:
            claim = get_doc("Claim", self.claim, ignore_permissions=True)
            policy = get_doc("Policy", claim.policy, ignore_permissions=True)
            self.insured = self.insured or policy.insured
            self.insurer = self.insurer or claim.insurer
            self.debit_note = self.debit_note or policy.debit_note
            self.currency = self.currency or policy.currency
            self.claim_reference = self.claim_reference or claim.name
            line = CO.line_for(claim, self.insurer, exclude_note=self.name or "")
            if not float(self.amount or 0):
                self.amount = float(line.outstanding) if line else float(claim.assessed_amount or 0) - float(claim.settled_amount or 0)
            if line is None and claim.insurer_shares:
                throw("This insurer is not on the claim's share of risk. Choose one of the insurers listed on the Claim.")
            if line is not None:
                from broker.engine import check_settlement
                try:
                    check_settlement(line, D._d(self.amount, "amount"))
                except ValidationError as exc:
                    throw(str(exc))
        for field, label in (("insured", "insured"), ("insurer", "insurer"), ("currency", "currency")):
            if not self.get(field):
                throw(f"Choose the {label}, or a Claim to take it from.")
        if not float(self.amount or 0) > 0:
            throw("Enter the amount to settle.")
        approval.check_transition(self)

    def before_submit(self):
        approval.require_approved(self)
        s = _settings()
        ready = P.finance_readiness(D.role_map_from_settings(s), _rules(s), D.options_from_settings(s), uses_co_brokers=False, uses_reinsurance=False)
        if not ready["ready"]:
            throw(ready["message"])

    def on_submit(self):
        s = _settings()
        roles = D.role_map_from_settings(s)
        try:
            posting = claim_settlement_posting(self.name, self.posting_date, self.currency,
                                               PartyRef("customer", _resolve(self.insured, "customer")),
                                               PartyRef("supplier", _resolve(self.insurer, "supplier")), to_decimal(self.amount, "amount"))
            batch = P.submit_to_ledger(self, P.BrokerPostingAdapter(lambda src: posting, lambda: roles))
        except ValidationError as exc:
            throw(str(exc))
        P.persist(self, posting_batch=batch.name)
        self._refresh_claim()

    def on_cancel(self):
        self._refresh_claim()

    def _refresh_claim(self):
        """Keep the Claim's share-of-risk table, settled amount and status in step with its submitted settlement notes."""
        if not self.claim:
            return
        from broker.engine import rollup
        claim = get_doc("Claim", self.claim, ignore_permissions=True)
        policy = get_doc("Policy", claim.policy, ignore_permissions=True)
        lines = CO.sync_claim(claim, policy)
        status = rollup(lines).status
        if float(claim.settled_amount or 0) > 0 and status in ("Settled", "Part Settled"):
            claim.status = status
        elif status != "Repudiated" and claim.status in ("Part Settled", "Settled"):
            claim.status = "Assessed"
        claim.save(ignore_permissions=True)
