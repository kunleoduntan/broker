from datetime import date

from velora import Document, throw, get_doc, get_list
from broker.velora_binding import claims as CL, insight as IN, ai as AI, posting_sources as P, coclaims as CO


class Claim(Document):
    def validate(self):
        policy = get_doc("Policy", self.policy, ignore_permissions=True)
        try:
            if not self.insurer:  # the claim is led by the policy's lead insurer unless told otherwise
                CO.ensure_lead(policy.insurers)
                self.insurer = next((r.insurer for r in policy.insurers or [] if int(getattr(r, "is_lead", 0) or 0)), None)
            CL.validate_claim(self, policy)
        except ValueError as exc:
            throw(str(exc))
        from broker.engine import ValidationError
        try:
            CO.sync_claim(self, policy)
        except ValidationError as exc:
            throw(str(exc))
        if self.create_settlements and not any(float(r.outstanding or 0) > 0 for r in self.insurer_shares or []):
            throw("No insurer owes anything on this claim yet. Enter the assessed amount first, or every share is already settled.")
        if self.is_new() and not self.documents:
            for name in CL.default_documents(policy.class_code):
                self.append("documents", {"document_name": name})
        others = get_list("Claim", filters={"policy": self.policy}, fields=["name", "loss_date", "cause_of_loss"], limit=1000, ignore_permissions=True)
        self.check_notes = "\n".join(IN.claim_flags(
            {"name": self.name, "loss_date": self.loss_date, "notified_date": self.notified_date, "claimed_amount": self.claimed_amount,
             "cause_of_loss": self.cause_of_loss, "third_party_involved": self.third_party_involved, "subrogation": self.subrogation},
            {"start_date": policy.start_date, "sum_insured": policy.sum_insured}, others))

    def on_update(self):
        if self.create_settlements:
            CO.create_settlements(self, date.today())
            P.persist(self, create_settlements=0)
        if not self.request_ai_review:
            return
        from broker.broker_module.doctype.debit_note.debit_note import _settings
        if not AI.available(_settings()):
            P.persist(self, request_ai_review=0, ai_summary="AI is switched off in Broker Settings.")
            return
        answer, why = AI.ask_text("broker.claims", "Summarise this claim and list what to check next.", "Claim", self.name)
        P.persist(self, request_ai_review=0, ai_summary=(answer if answer else f"AI could not review this claim: {why}"))
