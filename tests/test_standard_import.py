from datetime import date
from decimal import Decimal

import pytest
from broker.migration import standard as S


def test_dates_amounts_and_percentages_from_messy_exports():
    assert S.to_date("03/04/2026") == date(2026, 4, 3)            # day first
    assert S.to_date("2026-04-03") == date(2026, 4, 3) and S.to_date("3-Apr-26") == date(2026, 4, 3)
    assert S.to_date(46115) == date(2026, 4, 3) and S.to_date("") is None
    with pytest.raises(ValueError):
        S.to_date("soon")
    assert S.to_money("₦1,250,000.50") == Decimal("1250000.50") and S.to_money("(500)") == Decimal("-500") and S.to_money("-") is None
    assert S.to_pct("12.5%") == Decimal("12.5") and S.to_pct(0.125) == Decimal("12.5") and S.to_pct(10) == Decimal(10)


def test_headings_are_matched_loosely_and_unknown_ones_are_reported():
    found, missing, unknown = S.match_headers("policies", ["POLICY NO.", "Assured", "Line of Business", "Inception", "Expiry Date", "Premium", "Underwriter", "Weird Column"])
    assert {f["key"] for f in found.values()} == {"legacy_ref", "insured", "class_name", "start_date", "end_date", "gross_premium", "insurer"}
    assert missing == [] and unknown == ["Weird Column"]
    _, missing, _ = S.match_headers("policies", ["Policy No", "Assured"])
    assert "Class" in missing and "Gross Premium" in missing


def table(sheet, rows):
    spec = S.SHEETS[sheet]["fields"]
    return rows


def test_policy_rows_are_cleaned_and_checked():
    t = [["Policy No", "Client", "Class of Business", "Inception", "Expiry", "Sum Assured", "Premium", "Underwriter", "Commission", "Status"],
         ["P1", "Acme", "Motor", "01/01/2026", "31/12/2026", "5,000,000", "150,000", "AXA", "10%", "In force"],
         ["P2", "Acme", "Fire", "01/01/2026", "01/01/2026", "1", "1", "AXA", None, None],
         ["P3", "Acme", "Fire", "01/06/2024", "31/05/2025", "1", "100", "AXA", None, None],
         ["P4", "Acme", "Fire", "01/01/2026", "31/12/2026", "1", "100", "AXA", None, "Mystery"]]
    m = S.map_sheet("policies", t)
    ok = {r["legacy_ref"]: r for _, r in m["records"]}
    assert ok["P1"]["gross_premium"] == Decimal("150000") and ok["P1"]["status"] == "Active" and ok["P1"]["insurers"][0]["proportion"] == 100
    assert ok["P1"]["insurers"][0]["commission_rate"] == 10 and ok["P3"]["status"] == "Expired"
    assert sorted(n for n, _ in m["errors"]) == [3, 5] and "End Date" in m["errors"][0][1] and "Mystery" in m["errors"][1][1]


def test_several_insurers_must_share_to_one_hundred():
    head = ["Policy No", "Client", "Class", "From", "To", "Premium", "Insurer", "Share", "Insurer 2", "Insurer 2 Share"]
    good = S.map_sheet("policies", [head, ["P1", "A", "Fire", "01/01/2026", "31/12/2026", "100", "AXA", "60", "Leadway", "40"]])
    assert [(i["insurer"], i["proportion"]) for i in good["records"][0][1]["insurers"]] == [("AXA", 60), ("Leadway", 40)]
    bad = S.map_sheet("policies", [head, ["P1", "A", "Fire", "01/01/2026", "31/12/2026", "100", "AXA", "60", "Leadway", "30"]])
    assert "100%" in bad["errors"][0][1]
    nosplit = S.map_sheet("policies", [head, ["P1", "A", "Fire", "01/01/2026", "31/12/2026", "100", "AXA", None, "Leadway", None]])
    assert "share" in nosplit["errors"][0][1]


def test_party_types_become_roles():
    m = S.map_sheet("parties", [["Client Name", "Category", "Phone"], ["Acme", "Client", "0803"], ["AXA Mansard", "Underwriter", None], ["Bola", "Agent / Co-broker", None], ["X", "Landlord", None]])
    roles = {r["party_name"]: r["role_flags"] for _, r in m["records"]}
    assert roles == {"Acme": ["is_insured"], "AXA Mansard": ["is_insurer"], "Bola": ["is_agent", "is_co_broker"]}
    assert "Landlord" in m["errors"][0][1]


def test_claim_status_and_dates():
    m = S.map_sheet("claims", [["Claim No", "Policy No", "Date of Loss", "Reported", "Claimed", "Paid", "Cause"],
                                ["C1", "P1", "10/05/2026", "01/05/2026", "800,000", "800,000", "Collision"], ["C2", "P1", "10/05/2026", None, "5", None, None]])
    a, b = (r for _, r in m["records"])
    assert a["status"] == "Settled" and a["notified_date"] == a["loss_date"] and a["cause_of_loss"] == "Accident" and b["status"] == "Notified"


def test_references_between_sheets_are_checked():
    mapped = {"parties": S.map_sheet("parties", [["Name", "Type"], ["Acme", "Insured"], ["AXA", "Insurer"]]),
              "policies": S.map_sheet("policies", [["Policy No", "Client", "Class", "From", "To", "Premium", "Insurer"], ["P1", "Acme", "Fire", "01/01/2026", "31/12/2026", "1", "AXA"],
                                                    ["P2", "Nobody", "Fire", "01/01/2026", "31/12/2026", "1", "AXA"], ["P1", "Acme", "Fire", "01/01/2026", "31/12/2026", "1", "AXA"]]),
              "claims": S.map_sheet("claims", [["Claim No", "Policy No", "Date of Loss"], ["C1", "P9", "01/02/2026"]])}
    msgs = [m for _, _, m in S.cross_check(mapped, {})]
    assert any("Nobody" in m for m in msgs) and any("P9" in m for m in msgs) and any("appears twice" in m for m in msgs)
    assert not any("Acme" in m for m in msgs)


def test_opening_lines_balance_with_an_equity_line():
    lines = S.opening_lines([{"party": "Acme", "amount": Decimal("150000")}, {"party": "AXA", "amount": Decimal("-90000")}],
                            lambda n: (n == "Acme", "C-1" if n == "Acme" else "S-1"), "1100", "2100", "3000")
    assert sum(Decimal(l["debit"]) for l in lines) == sum(Decimal(l["credit"]) for l in lines)
    assert lines[0]["account"] == "1100" and lines[1]["account"] == "2100" and lines[-1]["account"] == "3000" and lines[-1]["credit"] == "60000"


def test_template_workbook_reads_back_cleanly(tmp_path):
    p = tmp_path / "t.xlsx"; S.write_template(p)
    tables = S.read_table(p)
    assert set(tables) == set(S.SHEETS)
    mapped = {k: S.map_sheet(k, t) for k, t in tables.items()}
    assert all(not m["errors"] for m in mapped.values()), {k: m["errors"] for k, m in mapped.items() if m["errors"]}
    assert S.cross_check(mapped, {}) == []


def test_command_line_writes_the_template(tmp_path):
    from broker.migration import run
    assert run.main(["template", str(tmp_path / "x.xlsx")]) == 0 and (tmp_path / "x.xlsx").exists()


def test_starter_plan_only_fills_gaps():
    from broker import starter
    need = ["receivable_control", "payable_control", "premium_clearing", "commission_deferred", "commission_income"]
    first = starter.plan(need, {}, include_optional=False)
    assert [p["role"] for p in first] == ["receivable_control", "payable_control", "premium_clearing", "commission_deferred", "commission_income"]
    assert starter.plan(need, {"receivable_control": "1100", "premium_clearing": "2110"}, include_optional=False)[0]["role"] == "payable_control"
    assert starter.plan(need, {r: "x" for r in need}, include_optional=False) == []
    assert "opening_balance_equity" in [p["role"] for p in starter.plan(need, {}, include_optional=True)]
