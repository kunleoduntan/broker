import re
from broker import portal_service as PS


def test_public_forms_fit_what_the_framework_accepts():
    for key, fields in PS.PUBLIC_FORMS.items():
        assert re.fullmatch(r"[a-z][a-z0-9_-]{1,79}", key) and 0 < len(fields) <= 40
        for name, spec in fields.items():
            assert re.fullmatch(r"[a-z][a-z0-9_]{0,59}", name)
            assert spec.get("type", "text") in ("text", "email", "textarea", "number", "boolean")
            assert 1 <= spec.get("max_length", 500) <= 5000
    assert set(PS.FORM_KIND) == set(PS.PUBLIC_FORMS) and set(PS.FORM_KIND.values()) <= {"Proposal Form", "Claim Report"}


def test_every_form_field_has_a_label_for_the_team_to_read():
    for fields in PS.PUBLIC_FORMS.values():
        assert set(fields) <= set(PS.LABELS)


def test_provider_keys_are_valid_and_unique():
    keys = [k for k, _ in PS.RESOURCES + PS.ACTIONS]
    assert len(keys) == len(set(keys)) and all(re.fullmatch(r"[a-z][a-z0-9_.-]{1,79}", k) for k in keys)
    assert all(callable(f) for _, f in PS.RESOURCES + PS.ACTIONS)


def test_register_is_repeatable():
    PS.register(); PS.register()
