from velora import Document, throw, get_doc, get_list, new_doc
from broker.velora_binding import ai as AI, posting_sources as P
from broker.broker_module.doctype.debit_note.debit_note import _settings

FORWARD = {"New": ("Extracted", "Reviewed", "Discarded"), "Extracted": ("Reviewed", "Discarded"), "Reviewed": ("Applied", "Discarded"), "Applied": (), "Discarded": ()}


def _like(doctype, field, value):
    rows = get_list(doctype, fields=["name", field], limit=100000, ignore_permissions=True)
    hits = [r["name"] for r in rows if str(r[field] or "").strip().lower() == str(value or "").strip().lower()]
    return hits[0] if len(hits) == 1 else None


class AIIntake(Document):
    def validate(self):
        old = (getattr(self, "_old", None) or {}).get("stage", "New") if not self.is_new() else "New"
        if self.stage == "Applied" and old != "Reviewed":
            throw("Check the values and mark the intake Reviewed before applying it.")
        if self.stage != old and self.stage not in FORWARD.get(old, ()) + (old,):
            throw(f"An intake that is {old.lower()} cannot move to {self.stage}.")
        allowed = AI.FIELDS[self.kind]
        for row in self.fields or []:
            if row.field_name not in allowed:
                throw(f"{row.field_name} is not a field this document type can fill.")
        wanted = self.stage == "New" and not self.fields and self.origin != "Public form"
        if wanted or (self.run_ai and self.stage == "New" and not self.fields):
            s = _settings()
            if AI.available(s):
                values, note = AI.extract(self.kind, self.source_text, s)
            else:
                values, note = {}, "AI is switched off in Broker Settings. Enter the values by hand."
            for k, v in values.items():
                self.append("fields", {"field_name": k, "value": str(v)})
            self.extraction_note = note
            if values:
                self.stage = "Extracted"
        self.run_ai = 0

    def on_update(self):
        old = (getattr(self, "_old", None) or {}).get("stage")
        if self.stage == "Applied" and old != "Applied":
            vals = {r.field_name: r.value for r in self.fields or [] if r.value not in (None, "")}
            made = {"Proposal Form": self._proposal, "KYC Document": self._kyc, "Claim Report": self._claim}[self.kind](vals)
            P.persist(self, applied_doctype=made[0], applied_name=made[1])

    def _proposal(self, v):
        from datetime import date
        insured = _like("Insurance Party", "party_name", v.get("insured_name"))
        if not insured:
            throw(f"No insurance party named '{v.get('insured_name')}'. Create the party first, or correct the name.")
        klass = _like("Insurance Class", "class_code", v.get("class_hint")) or _like("Insurance Class", "class_name", v.get("class_hint"))
        if not klass:
            throw(f"No class of business matches '{v.get('class_hint')}'. Correct it to a class code or name.")
        if not (v.get("currency") and get_list("Currency", filters={"name": v["currency"].upper()}, fields=["name"], ignore_permissions=True)):
            throw("Enter a valid currency code, such as NGN.")
        for need in ("start_date", "end_date", "gross_premium"):
            if not v.get(need):
                throw(f"The proposal needs {need.replace('_', ' ')}.")
        d = lambda x: date.fromisoformat(str(x)[:10])
        pol = new_doc("Policy", insured=insured, class_code=klass, currency=v["currency"].upper(), jurisdiction="NG", start_date=d(v["start_date"]), end_date=d(v["end_date"]),
                      sum_insured=float(v.get("sum_insured") or 0), gross_premium=float(v["gross_premium"]), interest=v.get("interest"), territory=v.get("territory"),
                      previous_insurer=v.get("previous_insurer"), previous_policy_no=v.get("previous_policy_no"), policy_type="Transfer In" if v.get("previous_insurer") else "New",
                      notes="Created from AI Intake " + self.name)
        if v.get("risk_description"):
            pol.append("risk_items", {"item_type": "Other", "description": v["risk_description"], "reference_no": v.get("risk_reference_no"), "sum_insured": float(v.get("sum_insured") or 0)})
        pol.insert(ignore_permissions=True)
        return "Policy", pol.name

    def _kyc(self, v):
        party = get_doc("Insurance Party", self.party, ignore_permissions=True)
        for field in ("registration_no", "tax_id", "date_of_birth", "incorporation_date", "occupation", "industry"):
            if v.get(field) and not party.get(field):          # never overwrite what a person already recorded
                party.set(field, v[field])
        nat = (v.get("nationality") or "").strip()
        if len(nat) == 2 and nat.isalpha() and not party.nationality:
            party.nationality = nat.upper()
        if v.get("address_line1"):
            party.append("addresses", {"address_type": "Business", "line1": v["address_line1"], "city": v.get("address_city")})
        if v.get("id_number"):
            idt = v.get("id_type") if v.get("id_type") in AI.ID_TYPES else "Other"
            party.append("identifications", {"id_type": idt, "id_number": v["id_number"], "expiry_date": v.get("id_expiry") or None, "verified": 0})
        party.save(ignore_permissions=True)                       # identification stays unverified until a person verifies it
        return "Insurance Party", party.name

    def _claim(self, v):
        from datetime import date
        if not self.policy:
            throw("Choose the policy this loss is under. Website requests do not say which policy it is.")
        pol = get_doc("Policy", self.policy, ignore_permissions=True)
        insurer = self.insurer or (pol.insurers[0].insurer if pol.insurers else None)
        if not insurer:
            throw("Choose the insurer, since the policy lists none.")
        if not v.get("loss_date"):
            throw("The report needs the date of loss.")
        cause = v.get("cause_of_loss") if v.get("cause_of_loss") in AI.CAUSES else "Other"
        flag = lambda k: 1 if str(v.get(k, "")).lower() in ("1", "true", "yes") else 0
        claim = new_doc("Claim", policy=pol.name, insurer=insurer, loss_date=date.fromisoformat(str(v["loss_date"])[:10]), notified_date=date.today(),
                        cause_of_loss=cause, loss_location=v.get("loss_location"), description=v.get("description"),
                        claimed_amount=float(v.get("claimed_amount") or 0), third_party_involved=flag("third_party_involved"), injuries=flag("injuries"),
                        police_report_no=v.get("police_report_no"))
        claim.insert(ignore_permissions=True)
        return "Claim", claim.name
