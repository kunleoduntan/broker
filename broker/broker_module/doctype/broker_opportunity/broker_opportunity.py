from datetime import date

from velora import Document, throw
from broker.velora_binding import service as SV


class BrokerOpportunity(Document):
    def validate(self):
        if self.prospect and not (self.prospect_name or "").strip():
            from velora import get_doc
            self.prospect_name = get_doc("Insurance Party", self.prospect, ignore_permissions=True).party_name
        self.prospect_label = (self.prospect_name or self.prospect or "").strip()
        if not self.opened_on:
            self.opened_on = date.today()
        if self.stage == "Won" and not self.won_on:
            self.won_on = date.today()
        problems = SV.check_opportunity(self._facts())
        if problems:
            throw(" ".join(problems))
        self.probability = SV.probability_for(self.stage, self.probability)
        amounts = SV.pipeline_amounts(self.expected_premium, self.expected_commission_rate, self.probability)
        self.expected_commission, self.weighted_premium, self.weighted_commission = (amounts["expected_commission"], amounts["weighted_premium"], amounts["weighted_commission"])
        if self.stage != "Lost":
            self.lost_reason = None

    def _facts(self):
        return {k: getattr(self, k, None) for k in ("stage", "prospect", "prospect_name", "probability", "expected_premium", "expected_commission_rate",
                                                   "lost_reason", "won_on", "next_step_date", "opened_on", "expected_close")}
