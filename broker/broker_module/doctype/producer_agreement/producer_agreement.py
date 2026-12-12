from velora import Document, throw, get_doc, get_list
from broker.velora_binding import producers as PR


class ProducerAgreement(Document):
    def validate(self):
        from broker.velora_binding import parties
        parties.erp_id(self.producer, "supplier", "agent")   # an agreement makes the producer an agent
        others = get_list("Producer Agreement", filters={"producer": self.producer}, fields=["name", "producer", "class_code", "valid_from", "valid_to", "active"], limit=1000, ignore_permissions=True)
        try:
            PR.validate_agreement({"name": self.name, "producer": self.producer, "class_code": self.class_code, "rate": self.rate, "withholding_pct": self.withholding_pct,
                                   "basis": self.basis, "valid_from": self.valid_from, "valid_to": self.valid_to, "active": self.active}, others)
        except ValueError as exc:
            throw(str(exc))
