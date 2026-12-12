from velora import Document, throw, get_doc
from broker.engine.money import ValidationError
from broker.velora_binding import policies as PO, posting_sources as P


class Endorsement(Document):
    def validate(self):
        policy = get_doc("Policy", self.policy, ignore_permissions=True)
        try:
            PO.validate_endorsement(self, policy)
        except ValueError as exc:
            throw(str(exc))

    def on_submit(self):
        policy = get_doc("Policy", self.policy, ignore_permissions=True)
        P.persist(self, previous_end_date=policy.end_date, previous_sum_insured=policy.sum_insured)
        if self.endorsement_type == "Extension of Period":
            policy.end_date, policy.tenure_days = self.new_end_date, None   # days follow the new end date
        if self.new_sum_insured:
            policy.sum_insured = self.new_sum_insured
        if self.endorsement_type in ("Extension of Period", "Change of Details"):
            policy.save(ignore_permissions=True)
        if self.endorsement_type in ("Additional Premium", "Return Premium"):
            doctype, name = PO.raise_premium_document(self, policy)
            P.persist(self, follow_on_doctype=doctype, follow_on_name=name)

    def on_cancel(self):
        policy = get_doc("Policy", self.policy, ignore_permissions=True)
        if self.endorsement_type == "Extension of Period" and self.previous_end_date:
            policy.end_date, policy.tenure_days = self.previous_end_date, None
        if self.previous_sum_insured is not None and self.new_sum_insured:
            policy.sum_insured = self.previous_sum_insured
        if self.endorsement_type in ("Extension of Period", "Change of Details"):
            policy.save(ignore_permissions=True)
        PO.withdraw_follow_on(self)
