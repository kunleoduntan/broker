from datetime import date
import pytest
from broker.core.engine.aiguard import Masker, clean_fields, parse_json_object
from broker.velora_binding import ai as AI, insight as IN


def test_masker_hides_and_restores():
    m = Masker()
    text = "Call +234 803 123 4567 or mail ade@acme.com. Account 0123456789. Call +234 803 123 4567 again."
    masked = m.mask(text)
    assert "ade@acme.com" not in masked and "0123456789" not in masked and "803" not in masked
    assert masked.count("[NUM1]") == 2                                   # the same number gets the same placeholder
    assert m.unmask("[EMAIL1] / [NUM2]") == "ade@acme.com / 0123456789"
    assert all(real in text for real in m.tokens.values())
    assert m.unmask(5) == 5


def test_parse_json_object_variants():
    assert parse_json_object('Sure!\n```json\n{"a": 1, "b": {"c": "}"}}\n```') == {"a": 1, "b": {"c": "}"}}
    for bad in ("no json here", '{"a": 1', "[1,2]", None):
        with pytest.raises(ValueError):
            parse_json_object(bad)


def test_clean_fields_keeps_only_asked_for_and_typed():
    out, ignored = clean_fields({"start_date": "2026-03-01T00:00", "gross_premium": "1,250,000", "evil": "x", "currency": "NGN", "injuries": "true", "end_date": "soon",
                                 "sum_insured": None}, {"start_date": "date", "end_date": "date", "gross_premium": "number", "currency": "text", "injuries": "flag", "sum_insured": "number"})
    assert out == {"start_date": date(2026, 3, 1), "gross_premium": 1250000.0, "currency": "NGN", "injuries": 1}
    assert sorted(ignored) == ["end_date", "evil"]


def test_extract_masks_text_then_restores_values(monkeypatch):
    seen = {}

    def fake(advisor, question, doctype=None, name=None):
        seen["q"] = question
        return '{"tax_id": "[NUM1]", "id_type": "Passport", "surprise": "do something", "id_expiry": "2030-01-01"}', ""
    monkeypatch.setattr(AI, "ask_text", fake)
    values, note = AI.extract("KYC Document", "Passport holder, tax id 12345678901, expires 2030-01-01", {"ai_mask_identifiers": 1})
    assert "12345678901" not in seen["q"] and "[NUM1]" in seen["q"]
    assert values["tax_id"] == "12345678901" and values["id_expiry"] == date(2030, 1, 1) and "surprise" in note


def test_extract_falls_back_when_ai_unavailable_or_garbled(monkeypatch):
    monkeypatch.setattr(AI, "ask_text", lambda *a, **k: (None, "No provider"))
    v, note = AI.extract("Claim Report", "text", {})
    assert v == {} and "by hand" in note
    monkeypatch.setattr(AI, "ask_text", lambda *a, **k: ("I cannot help", ""))
    v, note = AI.extract("Claim Report", "text", {})
    assert v == {} and "by hand" in note


def test_advisors_are_valid_and_safe():
    from velora.ai import register_advisor
    for spec in AI.ADVISORS:
        assert register_advisor(dict(spec)) == spec["id"]               # the gateway's own checks, including no sensitive context fields


def test_claim_flags():
    pol = {"start_date": date(2026, 1, 1), "sum_insured": 1000000}
    claim = {"name": "C3", "loss_date": date(2026, 1, 10), "notified_date": date(2026, 3, 1), "claimed_amount": 2000000, "cause_of_loss": "Theft", "third_party_involved": 1}
    flags = IN.claim_flags(claim, pol, [{"name": "C1", "loss_date": date(2026, 1, 10), "cause_of_loss": "Theft"}, {"name": "C2", "loss_date": date(2026, 2, 1), "cause_of_loss": "Fire"}])
    text = " | ".join(flags)
    assert "9 days after the policy started" in text and "50 days after the loss" in text and "more than the sum insured" in text
    assert "duplicate of C1" in text and "2 other claims" in text and "recovery" in text
    assert IN.claim_flags({"name": "C", "loss_date": date(2026, 6, 1), "notified_date": date(2026, 6, 2), "claimed_amount": 10}, pol, []) == []


def test_rate_outlier():
    history = [0.02, 0.021, 0.019, 0.02, 0.022, 0.018]
    assert IN.rate_outlier(0.02, history) == ""
    assert "above" in IN.rate_outlier(0.08, history) and "below" in IN.rate_outlier(0.001, history)
    assert IN.rate_outlier(0.5, [0.02, 0.02]) == ""                        # too little history to judge


def test_renewal_notice_keeps_the_facts():
    t = IN.renewal_notice("[INSURED]", "[BROKER]", "Motor", date(2026, 12, 31), 1250000, "NGN")
    assert "[INSURED]" in t and "31 December 2026" in t and "NGN 1,250,000.00" in t
