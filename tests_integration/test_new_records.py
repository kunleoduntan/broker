"""Real-database check of the 0.30.0 records: pipeline, complaints and follow-up, with the reports run on them."""
import tempfile
from datetime import date, timedelta
from pathlib import Path

import pytest

velora = pytest.importorskip("velora")
pytest.importorskip("velora_erp")


@pytest.fixture()
def site():
    with tempfile.TemporaryDirectory() as tmp:
        velora.init(velora.configure(db_url="sqlite:///" + str(Path(tmp) / "n.db"), apps=["velora_erp", "velora_projectone", "broker"]))
        velora.migrate()
        with velora.session_as(velora.Session("Administrator", roles=["System Manager"])):
            yield
        velora.shutdown()


def rows(result):
    """The data rows of a report, as dictionaries keyed by column fieldname."""
    return [r.values for r in result.rows if r.type == "data"]


def party(name="Acme Ltd"):
    return velora.new_doc("Insurance Party", party_name=name, party_type="Company").insert(ignore_permissions=True)


def test_opportunity_lifecycle_and_reports(site):
    from broker.broker_module.report.pipeline_summary.pipeline_summary import execute as pipeline
    from broker.broker_module.report.win_and_loss_analysis.win_and_loss_analysis import execute as winloss
    p = party()
    o = velora.new_doc("Broker Opportunity", prospect=p.name, class_code=None, stage="Quoting", expected_premium=2000000, expected_commission_rate=10, next_step_date=date.today()).insert(ignore_permissions=True)
    assert o.prospect_label == "Acme Ltd" and o.probability == 50 and str(o.weighted_premium) in ("1000000.0", "1000000.00") and float(o.expected_commission) == 200000
    with pytest.raises(Exception, match="why the business was lost"):
        o.stage = "Lost"; o.save(ignore_permissions=True)
    o = velora.get_doc("Broker Opportunity", o.name)
    o.stage = "Lost"; o.lost_reason = "Price"; o.save(ignore_permissions=True)
    assert o.probability == 0 and float(o.weighted_premium) == 0
    won = velora.new_doc("Broker Opportunity", prospect_name="Walk-in Co", stage="Won", expected_premium=500000, source="Referral").insert(ignore_permissions=True)
    assert won.won_on == date.today() and won.probability == 100
    out = pipeline({})
    assert {"Lead", "Quoting"} <= {r["stage"] for r in rows(out)}
    assert rows(winloss({"group_by": "source"}))
    assert [r["group"] for r in rows(winloss({"group_by": "lost_reason"}))] == ["Price"]


def test_complaint_clock_rules_and_reports(site):
    from broker.broker_module.report.complaints_ageing.complaints_ageing import execute as ageing
    from broker.broker_module.report.complaints_register.complaints_register import execute as register
    p = party()
    c = velora.new_doc("Broker Complaint", subject="Claim delay", complainant=p.name, received_on=date.today() - timedelta(days=12), severity="High",
                       description="Nothing for two weeks.").insert(ignore_permissions=True)
    assert c.complainant_name == "Acme Ltd" and c.resolve_due == c.received_on + timedelta(days=10) and c.overdue == 1 and c.days_open == 12
    with pytest.raises(Exception, match="acknowledged"):
        c.status = "Investigating"; c.save(ignore_permissions=True)
    c = velora.get_doc("Broker Complaint", c.name)
    c.acknowledged_on = date.today() - timedelta(days=11)
    c.save(ignore_permissions=True)
    assert c.status == "Acknowledged"
    c.escalated_to_regulator = 1
    with pytest.raises(Exception, match="regulator's reference"):
        c.save(ignore_permissions=True)
    c = velora.get_doc("Broker Complaint", c.name)
    c.status = "Closed"; c.resolution = "Paid"; c.root_cause = "Slow adjuster"
    with pytest.raises(Exception, match="satisfied"):
        c.save(ignore_permissions=True)
    c = velora.get_doc("Broker Complaint", c.name)
    c.status = "Closed"; c.resolution = "Paid"; c.root_cause = "Slow adjuster"; c.complainant_satisfied = "Yes"; c.save(ignore_permissions=True)
    assert c.resolved_on == date.today() and c.overdue == 1
    reg = register({})
    assert rows(reg)[0]["clock"] == "Past resolve date"
    assert sum(r["total"] for r in rows(ageing({}))) == 0               # closed complaints are not in the ageing


def test_follow_up_and_due_report(site):
    from broker.broker_module.report.follow_ups_due.follow_ups_due import execute as due
    f = velora.new_doc("Broker Follow-up", subject="Chase documents", due_date=date.today() - timedelta(days=2), related_to="Policy", related_name="POL-1").insert(ignore_permissions=True)
    assert f.state == "Overdue"
    velora.new_doc("Broker Follow-up", subject="Later", due_date=date.today() + timedelta(days=60)).insert(ignore_permissions=True)
    assert [r["subject"] for r in rows(due({}))] == ["Chase documents"]               # the later one is outside the 14-day window
    f.status = "Done"; f.save(ignore_permissions=True)
    assert f.completed_on == date.today() and f.state == "Done" and rows(due({})) == []
    with pytest.raises(Exception, match="Name the record"):
        velora.new_doc("Broker Follow-up", subject="x", due_date=date.today(), related_to="Claim").insert(ignore_permissions=True)


def test_settings_targets_change_the_clock(site):
    velora.new_doc("Broker Settings", settings_name="Default", complaint_acknowledge_days=5, complaint_resolve_days=30).insert(ignore_permissions=True)
    p = party()
    c = velora.new_doc("Broker Complaint", subject="x", complainant=p.name, received_on=date.today() - timedelta(days=12), description="d").insert(ignore_permissions=True)
    assert c.resolve_due == c.received_on + timedelta(days=30) and c.overdue == 0
