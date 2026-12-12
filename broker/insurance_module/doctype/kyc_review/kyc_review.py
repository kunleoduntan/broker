from velora import Document, throw, get_doc
from broker.core.engine import kyc as K


def facts_from(party):
    """Plain facts about a party for the KYC rules."""
    g = party.get
    return {"party_type": g("party_type"), "is_pep": g("is_pep"), "sanctions_status": g("sanctions_status"), "nationality": g("nationality"),
            "country_of_residence": g("country_of_residence"), "source_of_funds": g("source_of_funds"), "email": g("email"), "phone": g("phone"),
            "date_of_birth": g("date_of_birth"), "registration_no": g("registration_no"), "tax_id": g("tax_id"),
            "addresses": [{"line1": a.line1} for a in party.addresses or []],
            "identifications": [{"verified": i.verified, "expiry_date": i.expiry_date} for i in party.identifications or []],
            "beneficial_owners": [{"name": o.owner_name} for o in party.beneficial_owners or []]}


def _high_risk_countries():
    from velora import get_list
    rows = get_list("Broker Settings", fields=["high_risk_countries"], limit=1, ignore_permissions=True) if _has("Broker Settings") else []
    return [c for c in (rows[0].get("high_risk_countries") or "").split(",")] if rows else []


def _has(doctype):
    try:
        from velora.meta import registry
        return registry.exists(doctype)
    except Exception:
        return False


class KYCReview(Document):
    def validate(self):
        party = get_doc("Insurance Party", self.party, ignore_permissions=True)
        facts, checks = facts_from(party), [{"check_type": c.check_type, "result": c.result} for c in self.checks or []]
        res = K.risk_rating(facts, checks, _high_risk_countries())
        self.risk_rating, self.risk_reasons = res["rating"], "; ".join(res["reasons"])
        self.missing = "; ".join(K.missing_evidence(facts, self.review_date))
        self.next_review = K.review_due(self.risk_rating, self.review_date)
        for c in self.checks or []:
            if c.result != "Not Done" and not c.checked_on:
                c.checked_on = self.review_date
        if self.outcome:
            try:
                self._status = K.decide(self.outcome, facts, checks, self.review_date)
            except ValueError as exc:
                throw(str(exc))

    def on_update(self):
        if not self.outcome:
            return
        party = get_doc("Insurance Party", self.party, ignore_permissions=True)
        party.kyc_status = self.outcome
        party.risk_rating = self.risk_rating
        party.kyc_review_due = self.next_review
        sanctions = [c for c in self.checks or [] if c.check_type == "Sanctions" and c.result != "Not Done"]
        if sanctions:
            party.sanctions_status = "Potential Match" if sanctions[-1].result == "Match" else "Clear"
        pep = [c for c in self.checks or [] if c.check_type == "PEP" and c.result == "Match"]
        if pep:
            party.is_pep = 1
        party.save(ignore_permissions=True)
