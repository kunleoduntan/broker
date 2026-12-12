from velora import Document, throw, get_doc
from broker.velora_binding import policies as PO, insight as IN, ai as AI, posting_sources as P


class Renewal(Document):
    def validate(self):
        try:
            PO.validate_renewal(self)
        except ValueError as exc:
            throw(str(exc))
        if self.stage == "Renewed" and not self.new_policy:
            self.new_policy = PO.create_next_term(get_doc("Policy", self.policy, ignore_permissions=True))

    def on_update(self):
        if self.stage == "Renewed":
            old = get_doc("Policy", self.policy, ignore_permissions=True)
            if old.status != "Renewed":
                old.status = "Renewed"
                old.save(ignore_permissions=True)
        if self.draft_notice:
            self._write_notice()

    def _write_notice(self):
        from broker.broker_module.doctype.debit_note.debit_note import _settings
        s = _settings()
        pol = get_doc("Policy", self.policy, ignore_permissions=True)
        insured = get_doc("Insurance Party", pol.insured, ignore_permissions=True).party_name
        klass = get_doc("Insurance Class", pol.class_code, ignore_permissions=True).class_name
        broker = s.get("broker_name") or "Your broker"
        facts = (klass, self.due_date, float(self.expected_premium or pol.gross_premium or 0), pol.currency)
        text = IN.renewal_notice("[INSURED]", "[BROKER]", *facts)             # the model sees placeholders, never the real names
        if AI.available(s):
            polished, _ = AI.ask_text("broker.renewals", "Improve the wording of this renewal notice:\n\n" + text)
            if polished and "[INSURED]" in polished and "[BROKER]" in polished:
                text = polished
        P.persist(self, notice_text=text.replace("[INSURED]", insured).replace("[BROKER]", broker), draft_notice=0)
