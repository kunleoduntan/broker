from velora import Document, throw
from broker.engine.legs import credit_note_posting, flip
from broker.engine.money import ValidationError
from broker.engine.premium import PartyRef
from broker.velora_binding import documents as D, posting_sources as P
from broker.broker_module.doctype.debit_note.debit_note import _settings


class CreditNote(Document):
    def on_submit(self):
        s = _settings()
        roles = D.role_map_from_settings(s)
        try:
            posting = credit_note_posting(self.name, self.posting_date, self.currency, PartyRef("supplier", self.payee),
                                          self.amount, clearing_role=self.clearing_role)
            if self.kind == "Return":
                posting = flip(posting, "Credit Note", self.name)  # recover from the payee what was credited to them
            batch = P.submit_to_ledger(self, P.BrokerPostingAdapter(lambda src: posting, lambda: roles))
        except ValidationError as exc:
            throw(str(exc))
        P.persist(self, posting_batch=batch.name)
