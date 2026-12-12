"""Real-database check: apply the Broker chart pack, then map the standard accounts from Broker Settings.

Needs VeloraERP and ProjectOne importable (SQLite is used, no server)."""
import tempfile
from pathlib import Path

import pytest

velora = pytest.importorskip("velora")
pytest.importorskip("velora_erp")


def test_pack_then_settings_maps_accounts_without_duplicates(monkeypatch):
    monkeypatch.delenv("VELORA_CHART", raising=False)   # needs the standard chart, whatever the shell sets
    from velora_erp.finance import chart_packs
    from velora_erp.finance.standard_chart import seed
    from velora_erp.setup import ensure_account_types, ensure_currencies

    with tempfile.TemporaryDirectory() as tmp:
        cfg = velora.configure(db_url="sqlite:///" + str(Path(tmp) / "b.db"), apps=["velora_erp", "velora_projectone", "broker"])
        velora.init(cfg)
        velora.migrate()
        with velora.session_as(velora.Session("Administrator", roles=["System Manager"])):
            ensure_account_types(); ensure_currencies()
            assert not seed()["skipped"]
            assert "broker" in {c["id"] for c in chart_packs.list_packs()["packs"]}
            result = chart_packs.apply("broker", confirm=True)
            assert not result["failed"] and result["after"]["new"] == 0

            names_before = sorted(a["account_name"] for a in velora.get_list("Account", fields=["account_name"], limit=100000, ignore_permissions=True))
            settings = velora.new_doc("Broker Settings", settings_name="Default", apply_starter_accounts=1)
            settings.insert(ignore_permissions=True)
            mapped = {r.role: r.account for r in settings.role_accounts}
            assert {"premium_clearing", "commission_income", "commission_deferred", "claims_payable_to_insured"} <= set(mapped)
            assert settings.apply_starter_accounts == 0 and "reused" in (settings.account_setup_note or "")
            # nothing was created twice: the pack's accounts were matched by name
            names_after = sorted(a["account_name"] for a in velora.get_list("Account", fields=["account_name"], limit=100000, ignore_permissions=True))
            created = [n for n in names_after if n not in names_before]
            assert not any(n in names_before for n in created)
            assert "Premium clearing (insurers)" not in [n for n in names_after if names_after.count(n) > 1]

            again = velora.get_doc("Broker Settings", settings.name)
            again.apply_starter_accounts = 1
            again.save(ignore_permissions=True)
            assert {r.role: r.account for r in again.role_accounts} == mapped


def test_starter_masters_are_added_once_and_never_overwrite():
    from broker.starter_masters import CLASSES, seed_masters

    with tempfile.TemporaryDirectory() as tmp:
        cfg = velora.configure(db_url="sqlite:///" + str(Path(tmp) / "m.db"), apps=["velora_erp", "velora_projectone", "broker"])
        velora.init(cfg)
        velora.migrate()
        with velora.session_as(velora.Session("Administrator", roles=["System Manager"])):
            velora.new_doc("Insurance Class", class_code="motor", class_name="My own motor name", business_type="General").insert(ignore_permissions=True)
            first = seed_masters()
            assert first["classes"] == len(CLASSES) - 1 and first["settings"] == 1
            assert velora.get_doc("Insurance Class", "motor").class_name == "My own motor name"
            velora.get_doc("Insurance Class", "aviation").delete()
            assert seed_masters()["skipped"] is True
            assert not velora.get_list("Insurance Class", filters={"class_code": "aviation"}, fields=["name"], ignore_permissions=True)
