from velora import Document, throw, get_list
from broker.velora_binding.treaty_store import note_role


class ReinsurerSecurity(Document):
    def validate(self):
        note_role(self.reinsurer, "is_reinsurer", "reinsurer")
        others = get_list("Reinsurer Security", filters={"reinsurer": self.reinsurer}, fields=["name"], limit=10, ignore_permissions=True)
        if any(o["name"] != self.name for o in others):
            throw("This reinsurer already has a Reinsurer Security record. Edit that one.")
        if self.maximum_line is not None and not 0 <= float(self.maximum_line) <= 100:
            throw("The maximum line must be between 0 and 100.")
        if self.status == "Approved" and not self.approved_until:
            throw("Give the date the approval runs to, so it cannot stay approved forever by accident.")
