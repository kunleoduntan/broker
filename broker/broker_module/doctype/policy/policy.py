from velora import Document, throw
from broker.velora_binding import policies as PO


class Policy(Document):
    def validate(self):
        if self.producer:
            from broker.velora_binding import parties
            parties.erp_id(self.producer, "supplier", "agent")   # the producer is an agent because this policy says so
            if self.producer_rate is not None and not 0 <= float(self.producer_rate) <= 100:
                throw("The producer rate must be between 0 and 100.")
        try:
            from broker.velora_binding.periods import apply_period
            apply_period(self, "start_date", "end_date")
            PO.resolve_insurers(self, with_lead=True, required=False)
            PO.validate_policy(self)
        except ValueError as exc:
            throw(str(exc))
