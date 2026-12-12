from datetime import date

from velora import Document, throw
from broker.velora_binding import service as SV


class BrokerFollowUp(Document):
    def validate(self):
        if self.status == "Done" and not self.completed_on:
            self.completed_on = date.today()
        if self.status != "Done":
            self.completed_on = None
        problems = SV.check_followup({k: getattr(self, k, None) for k in ("subject", "due_date", "status", "completed_on", "related_to", "related_name")})
        if problems:
            throw(" ".join(problems))
        self.state = SV.followup_state(self.status, self.due_date, date.today())
