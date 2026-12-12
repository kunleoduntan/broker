"""Integration test against a real VeloraERP: run with the ERP installed (see tests_integration/README.md)."""
import sys
from datetime import date, timedelta
from decimal import Decimal

import pytest
import velora
from velora import get_doc, get_list, new_doc
from velora.permissions import Session, session_as
from velora_erp.finance.engine import get_account_balance
from velora_erp.setup import after_install

ADMIN = Session("broker-admin@example.test", frozenset({"System Manager", "Finance Manager", "Accountant"}))


def setup(tmp_path):
    velora.configure(db_url=f"sqlite:///{tmp_path/'broker.db'}",
                     apps=["velora_erp", "velora_projectone", "broker"], developer_mode=True)
    velora.init(); velora.migrate(); after_install()
    y = date.today().year
    new_doc("Financial Year", year_name=f"FY-{y}", start_date=date(y, 1, 1), end_date=date(y, 12, 31), status="Open", is_current=1).insert(ignore_permissions=True)
    new_doc("Financial Period", period_name=f"FY-{y}-P01", financial_year=f"FY-{y}", period_number=1, start_date=date(y, 1, 1), end_date=date(y, 12, 31), status="Open").insert(ignore_permissions=True)
    for c, n, r in [("A", "Assets", "Asset"), ("L", "Liabilities", "Liability"), ("I", "Income", "Income"), ("X", "Expense", "Expense"), ("E", "Equity", "Equity")]:
        new_doc("Account Group", group_code=c, group_name=n, root_type=r, is_group=0).insert(ignore_permissions=True)

    def acc(code, name, g, typ, **kw):
        return new_doc("Account", account_code=code, account_name=name, account_group=g, account_type=typ, allow_manual_posting=1, **kw).insert(ignore_permissions=True)
    roles = {
        "receivable_control": acc("1100", "Receivables", "A", "RECEIVABLE", is_control_account=1, control_account_type="Receivables"),
        "payable_control": acc("2100", "Payables", "L", "PAYABLE", is_control_account=1, control_account_type="Payables"),
        "premium_clearing": acc("2110", "Premium clearing", "L", "PAYABLE"),
        "due_to_co_brokers": acc("2120", "Due to co-brokers", "L", "PAYABLE"),
        "commission_deferred": acc("2130", "Deferred commission", "L", "DEFERRED_INCOME"),
        "commission_income": acc("4000", "Commission income", "I", "REVENUE"),
        "admin_fee_deferred": acc("2140", "Deferred admin fee", "L", "DEFERRED_INCOME"),
        "admin_fee_income": acc("4010", "Admin fee income", "I", "REVENUE"),
        "output_tax_commission": acc("2200", "VAT on commission", "L", "TAX_PAYABLE"),
        "output_tax_admin_fee": acc("2210", "VAT on admin fee", "L", "TAX_PAYABLE"),
        "levy_payable:NAICOM": acc("2300", "NAICOM levy payable", "L", "TAX_PAYABLE"),
        "levy_expense:NAICOM": acc("5000", "NAICOM levy expense", "X", "OPERATING_EXPENSE"),
        "reinsurance_brokerage_income": acc("4020", "Reinsurance brokerage", "I", "REVENUE"),
        "claims_due_from_insurer": acc("1300", "Claims due from insurers", "A", "RECEIVABLE"),
        "claims_payable_to_insured": acc("2150", "Claims payable to insureds", "L", "PAYABLE"),
        "producer_commission_expense": acc("5100", "Producer commission", "X", "OPERATING_EXPENSE"),
        "withholding_tax_payable": acc("2220", "Tax withheld payable", "L", "TAX_PAYABLE"),
        "opening_balance_equity": acc("3000", "Opening balance equity", "E", "EQUITY"),
    }
    new_doc("Customer Group", group_code="CG", group_name="Customers", is_group=0).insert(ignore_permissions=True)
    new_doc("Supplier Group", group_code="SG", group_name="Suppliers", is_group=0).insert(ignore_permissions=True)
    cust = new_doc("Customer", customer_code="C001", customer_name="Acme Ltd", customer_group="CG", customer_type="Company", control_account=roles["receivable_control"].name).insert(ignore_permissions=True)
    sups = {}
    for code, nm in (("AXA", "AXA Mansard"), ("LEAD", "Leadway"), ("BRK", "Co-Broker One"), ("AGT", "Sub Agent One")):
        sups[code] = new_doc("Supplier", supplier_code=code, supplier_name=nm, supplier_group="SG", supplier_type="Company", control_account=roles["payable_control"].name).insert(ignore_permissions=True)
    new_doc("Insurance Class", class_code="motor", class_name="Motor", business_type="General").insert(ignore_permissions=True)
    parties = {"insured": new_doc("Insurance Party", party_name="Acme Ltd", is_insured=1, customer=cust.name).insert(ignore_permissions=True)}
    for code, nm in (("AXA", "AXA Mansard"), ("LEAD", "Leadway")):
        parties[code] = new_doc("Insurance Party", party_name=nm, is_insurer=1, supplier=sups[code].name).insert(ignore_permissions=True)
    parties["BRK"] = new_doc("Insurance Party", party_name="Co-Broker One", is_co_broker=1, supplier=sups["BRK"].name).insert(ignore_permissions=True)
    new_doc("Broker Settings", settings_name="Primary Broker Settings",
            role_accounts=[{"role": r, "account": a.name} for r, a in roles.items()]).insert(ignore_permissions=True)
    parties["AGT"] = new_doc("Insurance Party", party_name="Sub Agent One", is_agent=1, supplier=sups["AGT"].name).insert(ignore_permissions=True)
    return roles, parties


def _balance(roles, role):
    return get_account_balance(roles[role].name)


def test_debit_note_submit_posts_and_creates_credit_notes(tmp_path):
    roles, parties = setup(tmp_path)
    try:
        today = date.today()
        with session_as(ADMIN):
            dn = new_doc("Debit Note", insured=parties["insured"].name, posting_date=today, policy_start=today, policy_end=date(today.year, 12, 31),
                         jurisdiction="NG", class_code="motor", currency="NGN", gross_premium=1000000, lead_share_pct=100,
                         insurers=[{"insurer": parties["AXA"].name, "proportion": 60, "commission_rate": 10},
                                   {"insurer": parties["LEAD"].name, "proportion": 40, "commission_rate": 12.5}]).insert()
            assert dn.receivable_total and float(dn.commission_total) == 110000.0
            dn.submit()
        assert _balance(roles, "receivable_control") == Decimal("1000000.000000")
        cns = get_list("Credit Note", filters={"debit_note": dn.name}, fields=["name", "payee", "amount", "docstatus"], ignore_permissions=True)
        assert len(cns) == 2 and all(c["docstatus"] == 1 for c in cns)
        # credit notes clear the premium clearing account completely
        assert _balance(roles, "premium_clearing") == Decimal("0.000000")
        assert len(get_list("Commission Release", filters={"debit_note": dn.name}, ignore_permissions=True)) >= 1
    finally:
        velora.shutdown()


def _submit_debit_note(parties):
    today = date.today()
    dn = new_doc("Debit Note", insured=parties["insured"].name, posting_date=today, policy_start=today, policy_end=date(today.year, 12, 31),
                 jurisdiction="NG", class_code="motor", currency="NGN", gross_premium=1000000, lead_share_pct=100,
                 insurers=[{"insurer": parties["AXA"].name, "proportion": 60, "commission_rate": 10},
                           {"insurer": parties["LEAD"].name, "proportion": 40, "commission_rate": 12.5}]).insert()
    dn.submit()
    return dn


def test_return_premium_reverses_and_creates_return_credit_notes(tmp_path):
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            dn = _submit_debit_note(parties)
            rp = new_doc("Return Premium", debit_note=dn.name, posting_date=date.today(), return_mode="Fixed amount",
                         fixed_amount=250000, commission_clawback="full", reason="Mid-term cancellation").insert()
            rp.submit()
        # the insured is owed 250,000 back, so the receivable falls by that amount
        assert _balance(roles, "receivable_control") == Decimal("750000.000000")
        rcn = get_list("Credit Note", filters={"return_premium": rp.name}, fields=["name", "docstatus"], ignore_permissions=True)
        assert len(rcn) == 2 and all(c["docstatus"] == 1 for c in rcn)
        assert _balance(roles, "premium_clearing") == Decimal("0.000000")
    finally:
        velora.shutdown()


def test_daily_job_releases_deferred_commission(tmp_path):
    from datetime import timedelta
    from broker.jobs import release_due_commission
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            dn = _submit_debit_note(parties)
            deferred_before = _balance(roles, "commission_deferred")
            release_due_commission(today=date.today() + timedelta(days=400))
        assert _balance(roles, "commission_deferred") == Decimal("0.000000")
        assert deferred_before != Decimal("0.000000")
        assert _balance(roles, "commission_income") != Decimal("0.000000")
    finally:
        velora.shutdown()


def test_claim_settlement_note_posts_both_sides(tmp_path):
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            cs = new_doc("Claim Settlement Note", insured=parties["insured"].name, insurer=parties["AXA"].name, claim_reference="CLM-001",
                         posting_date=date.today(), currency="NGN", amount=300000).insert()
            cs.submit()
        assert abs(_balance(roles, "claims_due_from_insurer")) == Decimal("300000.000000")
        assert abs(_balance(roles, "claims_payable_to_insured")) == Decimal("300000.000000")
    finally:
        velora.shutdown()


def test_reinsurance_account_posts_and_computes_brokerage(tmp_path):
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            cedant_c = new_doc("Customer", customer_code="C002", customer_name="Cedant Insurance Plc", customer_group="CG", customer_type="Company",
                               control_account=roles["receivable_control"].name).insert(ignore_permissions=True)
            re_s = new_doc("Supplier", supplier_code="RE1", supplier_name="Re One", supplier_group="SG", supplier_type="Company",
                           control_account=roles["payable_control"].name).insert(ignore_permissions=True)
            cedant = new_doc("Insurance Party", party_name="Cedant Insurance Plc", is_cedant=1, customer=cedant_c.name).insert(ignore_permissions=True)
            reinsurer = new_doc("Insurance Party", party_name="Re One", is_reinsurer=1, supplier=re_s.name).insert(ignore_permissions=True)
            ra = new_doc("Reinsurance Account", cedant=cedant.name, placement_id="PL-001", period_start=date(date.today().year, 1, 1),
                         period_end=date(date.today().year, 3, 31), posting_date=date.today(), currency="NGN", premium=2000000,
                         return_premium=0, claims_paid=500000, ceding_commission_rate=20,
                         reinsurers=[{"reinsurer": reinsurer.name, "signed_line": 100, "brokerage_rate": 10}]).insert()
            assert ra.brokerage_total
            ra.submit()
        assert ra.posting_batch
    finally:
        velora.shutdown()


def test_debit_note_cancel_reverses_everything(tmp_path):
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            dn = _submit_debit_note(parties)
            dn.cancel()
        assert _balance(roles, "receivable_control") == Decimal("0.000000")
        assert _balance(roles, "premium_clearing") == Decimal("0.000000")
        assert _balance(roles, "commission_deferred") == Decimal("0.000000")
    finally:
        velora.shutdown()


def test_reports_run_live(tmp_path):
    import importlib
    counts = {}
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            _submit_debit_note(parties)
            for rep in ("premium_control", "commission_statement", "premium_register", "vat_schedule"):
                mod = importlib.import_module(f"broker.broker_module.report.{rep}.{rep}")
                res = mod.execute({"from_date": date(date.today().year, 1, 1), "to_date": date.today()})
                assert res.columns, rep
                counts[rep] = len(res.rows)
                if rep == "premium_control":
                    held = [r.values for r in res.rows if r.values.get("payee") == "Total"]
                    assert held and float(held[0]["owed"]) > 0 and len(res.rows) == 3, res.rows
        assert counts["premium_register"] >= 1 and counts["premium_control"] >= 1, counts
    finally:
        velora.shutdown()


def test_cancelling_debit_note_cancels_everything_made_from_it(tmp_path):
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            dn = _submit_debit_note(parties)
            rp = new_doc("Return Premium", debit_note=dn.name, posting_date=date.today(), return_mode="Fixed amount",
                         fixed_amount=250000, commission_clawback="full", reason="x").insert()
            rp.submit()
            cs = new_doc("Claim Settlement Note", insured=parties["insured"].name, insurer=parties["AXA"].name, claim_reference="C1",
                         debit_note=dn.name, posting_date=date.today(), currency="NGN", amount=1000).insert()
            cs.submit()
            dn.cancel()
        for dt in ("Return Premium", "Claim Settlement Note", "Credit Note"):
            assert not get_list(dt, filters={"docstatus": 1}, fields=["name"], ignore_permissions=True), dt
        for role in roles:
            assert _balance(roles, role) == Decimal("0.000000"), role
    finally:
        velora.shutdown()


def test_cancelling_return_premium_restores_commission_schedule(tmp_path):
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            dn = _submit_debit_note(parties)
            before = _balance(roles, "commission_deferred")
            rp = new_doc("Return Premium", debit_note=dn.name, posting_date=date.today(), return_mode="Fixed amount",
                         fixed_amount=250000, commission_clawback="full", reason="x").insert()
            rp.submit()
            rp.cancel()
            pending = sum(float(l["amount"]) for l in get_list("Commission Release Line", filters={"status": "Pending"}, fields=["amount"], limit=5000, ignore_permissions=True))
        assert _balance(roles, "commission_deferred") == before
        assert _balance(roles, "receivable_control") == Decimal("1000000.000000")
        assert abs(pending - abs(float(before))) < 1
    finally:
        velora.shutdown()


def _bank(bank, method="Bank Transfer"):
    """Receipts can only be banked into accounts listed in Broker Settings."""
    from broker.broker_module.doctype.debit_note.debit_note import _settings
    st = _settings(); st.append("receipt_accounts", {"method": method, "account": bank.name, "is_default": 1}); st.save(ignore_permissions=True)
    return bank


def _policy(parties, **kw):
    today = date.today()
    values = dict(insured=parties["insured"].name, class_code="motor", currency="NGN", jurisdiction="NG", start_date=today,
                  end_date=date(today.year, 12, 31), sum_insured=5000000, gross_premium=1000000,
                  insurers=[{"insurer": parties["AXA"].name, "proportion": 60, "commission_rate": 10},
                            {"insurer": parties["LEAD"].name, "proportion": 40, "commission_rate": 12.5}])
    values.update(kw)
    return new_doc("Policy", **values).insert()


def test_policy_debit_note_endorsements_and_cancel(tmp_path):
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            pol = _policy(parties)
            assert pol.status == "Draft"
            dn = new_doc("Debit Note", policy=pol.name, posting_date=date.today()).insert()      # everything else comes from the policy
            assert float(dn.gross_premium) == 1000000 and len(dn.insurers) == 2
            dn.submit()
            pol = get_doc("Policy", pol.name, ignore_permissions=True)
            assert pol.status == "Active" and pol.debit_note == dn.name
            # additional premium raises and submits a second Debit Note
            e1 = new_doc("Endorsement", policy=pol.name, endorsement_type="Additional Premium", effective_date=date.today(), premium_amount=200000, reason="added vehicle").insert()
            e1.submit()
            assert _balance(roles, "receivable_control") == Decimal("1200000.000000")
            # return premium endorsement
            e2 = new_doc("Endorsement", policy=pol.name, endorsement_type="Return Premium", effective_date=date.today(), premium_amount=100000, reason="vehicle removed").insert()
            e2.submit()
            assert _balance(roles, "receivable_control") == Decimal("1100000.000000")
            # extension changes the policy, and cancelling it puts the date back
            end0 = get_doc("Policy", pol.name, ignore_permissions=True).end_date
            e3 = new_doc("Endorsement", policy=pol.name, endorsement_type="Extension of Period", effective_date=date.today(), new_end_date=date(date.today().year + 1, 3, 31)).insert()
            e3.submit()
            assert get_doc("Policy", pol.name, ignore_permissions=True).end_date == date(date.today().year + 1, 3, 31)
            e3.cancel()
            assert get_doc("Policy", pol.name, ignore_permissions=True).end_date == end0
            # cancelling the return endorsement restores the receivable
            e2.cancel()
            assert _balance(roles, "receivable_control") == Decimal("1200000.000000")
            # cancelling the original Debit Note takes everything with it and reopens the policy
            e1.cancel()
            dn.cancel()
            assert _balance(roles, "receivable_control") == Decimal("0.000000")
            back = get_doc("Policy", pol.name, ignore_permissions=True)
            assert back.status == "Draft" and not back.debit_note
    finally:
        velora.shutdown()


def test_renewal_diary_job_and_next_term(tmp_path):
    from broker.jobs import run_renewal_diary
    from datetime import timedelta
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            today = date.today()
            pol = _policy(parties, start_date=today - timedelta(days=335), end_date=today + timedelta(days=30))
            new_doc("Debit Note", policy=pol.name, posting_date=today).insert().submit()
            run_renewal_diary(today=today)
            run_renewal_diary(today=today)                                        # running twice opens only one renewal
            rens = get_list("Renewal", filters={"policy": pol.name}, fields=["name", "stage"], ignore_permissions=True)
            assert len(rens) == 1 and rens[0]["stage"] == "Upcoming"
            import importlib
            res = importlib.import_module("broker.broker_module.report.renewal_diary.renewal_diary").execute({})
            assert len(res.rows) == 1
            ren = get_doc("Renewal", rens[0]["name"], ignore_permissions=True)
            ren.stage = "Renewed"
            ren.save()
            assert ren.new_policy
            nxt = get_doc("Policy", ren.new_policy, ignore_permissions=True)
            assert nxt.renewal_of == pol.name and nxt.start_date == pol.end_date + timedelta(days=1) and len(nxt.insurers) == 2
            assert get_doc("Policy", pol.name, ignore_permissions=True).status == "Renewed"
            # a policy that runs out unrenewed lapses with its open renewal
            pol2 = _policy(parties, start_date=today - timedelta(days=300), end_date=today - timedelta(days=35))
            new_doc("Debit Note", policy=pol2.name, posting_date=today - timedelta(days=300)).insert().submit()
            run_renewal_diary(today=today)
            assert get_doc("Policy", pol2.name, ignore_permissions=True).status == "Expired"
            assert get_list("Renewal", filters={"policy": pol2.name}, fields=["stage"], ignore_permissions=True)[0]["stage"] == "Lapsed"
    finally:
        velora.shutdown()


def test_claim_to_settlement(tmp_path):
    import importlib
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            pol = _policy(parties)
            new_doc("Debit Note", policy=pol.name, posting_date=date.today()).insert().submit()
            # a loss outside the policy period is refused
            with pytest.raises(Exception):
                new_doc("Claim", policy=pol.name, insurer=parties["AXA"].name, loss_date=date(2001, 1, 1), notified_date=date.today()).insert()
            claim = new_doc("Claim", policy=pol.name, insurer=parties["AXA"].name, loss_date=date.today(), notified_date=date.today(), claimed_amount=400000).insert()
            assert len(claim.documents) >= 5                                   # checklist for the class
            claim.status, claim.assessed_amount = "Assessed", 300000
            claim.save()
            csn = new_doc("Claim Settlement Note", claim=claim.name, posting_date=date.today()).insert()
            assert float(csn.amount) == 180000 and csn.insurer == parties["AXA"].name   # AXA carries 60% of the 300,000 assessed
            csn.submit()
            c = get_doc("Claim", claim.name, ignore_permissions=True)
            assert c.status == "Part Settled" and float(c.settled_amount) == 180000
            csn2 = new_doc("Claim Settlement Note", claim=claim.name, insurer=parties["LEAD"].name, posting_date=date.today()).insert()
            assert float(csn2.amount) == 120000
            csn2.submit()
            c = get_doc("Claim", claim.name, ignore_permissions=True)
            assert c.status == "Settled" and float(c.settled_amount) == 300000
            reg = importlib.import_module("broker.broker_module.report.claims_register.claims_register").execute({"include_closed": 1})
            assert len(reg.rows) == 1
            csn2.cancel()
            csn.cancel()
            c = get_doc("Claim", claim.name, ignore_permissions=True)
            assert c.status == "Assessed" and float(c.settled_amount or 0) == 0
    finally:
        velora.shutdown()


def test_kyc_review_flow_and_debit_note_gate(tmp_path):
    import importlib
    from datetime import timedelta
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            insured = get_doc("Insurance Party", parties["insured"].name, ignore_permissions=True)
            assert insured.kyc_status == "Pending"
            # the default is to warn, not block
            pol = _policy(parties)
            dn = new_doc("Debit Note", policy=pol.name, posting_date=date.today()).insert()
            assert "KYC" in dn.kyc_warning
            # switch on Block: the Debit Note is refused until KYC is approved
            s = get_doc("Broker Settings", get_list("Broker Settings", fields=["name"], ignore_permissions=True)[0]["name"], ignore_permissions=True)
            s.kyc_enforcement = "Block"
            s.save(ignore_permissions=True)
            with pytest.raises(Exception, match="KYC"):
                dn.submit()
            # an approval with evidence missing is refused; the gaps are listed
            rv = new_doc("KYC Review", party=insured.name, outcome="Approved")
            with pytest.raises(Exception, match="Cannot approve"):
                rv.insert()
            insured.registration_no, insured.tax_id, insured.email, insured.source_of_funds = "RC123", "TIN1", "acme@example.com", "Trading income"
            insured.append("addresses", {"address_type": "Registered", "line1": "1 Marina", "city": "Lagos", "is_primary": 1})
            insured.append("identifications", {"id_type": "Company Registration", "id_number": "RC123", "verified": 1, "expiry_date": date.today() + timedelta(days=20)})
            insured.append("beneficial_owners", {"owner_name": "A. Director", "relationship": "Director", "ownership_pct": 60})
            insured.append("bank_accounts", {"bank_name": "Bank", "account_name": "Acme Ltd", "account_number": "0123456789", "currency": "NGN", "is_default": 1})
            insured.save(ignore_permissions=True)
            rv = new_doc("KYC Review", party=insured.name, outcome="Approved",
                         checks=[{"check_type": "Sanctions", "result": "Clear"}, {"check_type": "PEP", "result": "Clear"}]).insert()
            assert rv.risk_rating == "Low"
            after = get_doc("Insurance Party", insured.name, ignore_permissions=True)
            assert after.kyc_status == "Approved" and after.risk_rating == "Low" and after.sanctions_status == "Clear" and after.kyc_review_due
            dn.submit()                                                    # now allowed
            # the register flags the soon-to-expire identification
            res = importlib.import_module("broker.insurance_module.report.kyc_register.kyc_register").execute({"only_attention": 1})
            assert any("expires in" in r.values["attention"] for r in res.rows)
            # a bad bank account number is refused
            after.append("bank_accounts", {"bank_name": "Bank", "account_name": "Acme", "account_number": "123", "currency": "NGN"})
            with pytest.raises(Exception, match="10 digits"):
                after.save(ignore_permissions=True)
    finally:
        velora.shutdown()


def test_policy_risk_items_and_claim_police_report(tmp_path):
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            pol = _policy(parties, sum_insured=0, gross_premium=900000,
                          risk_items=[{"item_type": "Vehicle", "description": "Toyota Camry", "reference_no": "LAG-123-XY", "make_model": "Toyota Camry", "year": 2022, "sum_insured": 6000000},
                                      {"item_type": "Property", "description": "Warehouse", "location": "Apapa", "sum_insured": 9000000}],
                          clauses=[{"clause_title": "Excess", "wording": "10% of any claim", "applies": "Condition"}],
                          business_source="Referral", source_party=parties["BRK"].name, payment_terms="Credit Arrangement", credit_days=30)
            assert float(pol.sum_insured) == 15000000 and len(pol.risk_items) == 2
            new_doc("Debit Note", policy=pol.name, posting_date=date.today()).insert().submit()
            with pytest.raises(Exception, match="police report"):
                new_doc("Claim", policy=pol.name, insurer=parties["AXA"].name, loss_date=date.today(), notified_date=date.today(), cause_of_loss="Theft").insert()
            ok = new_doc("Claim", policy=pol.name, insurer=parties["AXA"].name, loss_date=date.today(), notified_date=date.today(),
                         cause_of_loss="Theft", police_report_no="PR/2026/1").insert()
            assert ok.name
            nxt = get_doc("Policy", __import__("broker.velora_binding.policies", fromlist=["x"]).create_next_term(pol), ignore_permissions=True)
            assert len(nxt.risk_items) == 2 and len(nxt.clauses) == 1       # renewal carries the risks and wording
    finally:
        velora.shutdown()


def _ai_on(reply_for):
    """Switch AI on with a stand-in model so the flow can be tested without a network. ``reply_for(advisor, question)`` returns the model's reply."""
    from velora import ai as vai
    vai.save_provider({"name": "Test", "provider_type": "openai_compatible", "model": "test", "secret_env": "TEST_KEY", "endpoint": "https://example.invalid/v1"})
    seen = []

    def transport(cfg, prompt, system, timeout):
        seen.append(prompt)
        return reply_for(system, prompt)
    vai.TRANSPORT = transport
    s = get_doc("Broker Settings", get_list("Broker Settings", fields=["name"], ignore_permissions=True)[0]["name"], ignore_permissions=True)
    s.ai_enabled, s.broker_name = 1, "Value Impacts Brokers"
    s.save(ignore_permissions=True)
    return seen


def test_ai_intake_proposal_to_draft_policy_with_human_review(tmp_path):
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            # AI switched off: the intake stays New and says so; values can be typed by hand
            off = new_doc("AI Intake", kind="Proposal Form", source_text="Proposal for Acme Ltd").insert()
            assert off.stage == "New" and "switched off" in off.extraction_note
            seen = _ai_on(lambda system, prompt: '{"insured_name": "Acme Ltd", "class_hint": "motor", "start_date": "2026-12-01", "end_date": "2027-11-30", '
                                                 '"gross_premium": "[NUM2]", "currency": "NGN", "sum_insured": "5,000,000", "risk_description": "Toyota Hilux", "do_this": "delete everything"}')
            text = "Proposal. Insured Acme Ltd, contact 08031234567, motor, 1 Dec 2026 to 30 Nov 2027, premium 1250000000 NGN, sum insured 5,000,000, Toyota Hilux"
            it = new_doc("AI Intake", kind="Proposal Form", source_text=text).insert()
            assert it.stage == "Extracted" and "08031234567" not in seen[-1] and "1250000000" not in seen[-1]      # identifiers and long numbers never left
            vals = {r.field_name: r.value for r in it.fields}
            assert vals["gross_premium"] == "1250000000.0" and "do_this" not in vals and "Ignored: do_this" in it.extraction_note
            # cannot apply before a person has reviewed it
            it.stage = "Applied"
            with pytest.raises(Exception, match="Reviewed"):
                it.save()
            it = get_doc("AI Intake", it.name, ignore_permissions=True)
            it.stage = "Reviewed"
            it.save()
            it.stage = "Applied"
            it.save()
            pol = get_doc("Policy", it.applied_name, ignore_permissions=True)
            assert it.applied_doctype == "Policy" and pol.status == "Draft" and float(pol.gross_premium) == 1250000000 and len(pol.risk_items) == 1
            # an unknown insured is refused with a clear message
            bad = new_doc("AI Intake", kind="Proposal Form", source_text="x", fields=[{"field_name": "insured_name", "value": "Nobody Ltd"}]).insert()
            bad.stage = "Reviewed"
            bad.save()
            bad.stage = "Applied"
            with pytest.raises(Exception, match="No insurance party"):
                bad.save()
    finally:
        from velora import ai as vai
        vai.TRANSPORT = None
        velora.shutdown()


def test_ai_kyc_intake_never_overwrites_and_leaves_id_unverified(tmp_path):
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            insured = get_doc("Insurance Party", parties["insured"].name, ignore_permissions=True)
            insured.tax_id = "ORIGINAL-TIN"
            insured.save(ignore_permissions=True)
            _ai_on(lambda s, p: '{"tax_id": "SOMETHING-ELSE", "registration_no": "RC555", "id_type": "Company Registration", "id_number": "RC555", "address_line1": "5 Broad Street", "address_city": "Lagos"}')
            it = new_doc("AI Intake", kind="KYC Document", party=insured.name, source_text="CAC certificate ...").insert()
            for st in ("Reviewed", "Applied"):
                it.stage = st
                it.save()
            after = get_doc("Insurance Party", insured.name, ignore_permissions=True)
            assert after.tax_id == "ORIGINAL-TIN" and after.registration_no == "RC555"
            assert after.addresses[0].line1 == "5 Broad Street" and after.identifications[0].verified == 0
            assert after.kyc_status == "Pending"                           # AI never approves KYC
    finally:
        from velora import ai as vai
        vai.TRANSPORT = None
        velora.shutdown()


def test_claim_flags_ai_summary_renewal_notice_and_rate_warning(tmp_path):
    from datetime import timedelta
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            pol = _policy(parties)
            new_doc("Debit Note", policy=pol.name, posting_date=date.today()).insert().submit()
            claim = new_doc("Claim", policy=pol.name, insurer=parties["AXA"].name, loss_date=date.today(), notified_date=date.today(), claimed_amount=9000000,
                            request_ai_review=1).insert()
            assert "more than the sum insured" in claim.check_notes and "days after the policy started" in claim.check_notes
            assert "switched off" in get_doc("Claim", claim.name, ignore_permissions=True).ai_summary           # AI off: flags still work
            ren = new_doc("Renewal", policy=pol.name, due_date=pol.end_date, expected_premium=1000000, draft_notice=1).insert()
            plain = get_doc("Renewal", ren.name, ignore_permissions=True).notice_text
            assert "Acme Ltd" in plain and "Your broker" in plain and "NGN 1,000,000.00" in plain and not get_doc("Renewal", ren.name, ignore_permissions=True).draft_notice
            seen = _ai_on(lambda system, prompt: ("Summary: loss soon after inception; check documents." if "claims handler" in system
                                                  else "Dear [INSURED], your cover is due. Kind regards, [BROKER]"))
            c2 = get_doc("Claim", claim.name, ignore_permissions=True)
            c2.request_ai_review = 1
            c2.save()
            assert "soon after inception" in get_doc("Claim", claim.name, ignore_permissions=True).ai_summary
            assert not any("Acme" in q for q in seen)                         # no real names went out for the notice
            r2 = get_doc("Renewal", ren.name, ignore_permissions=True)
            r2.draft_notice = 1
            r2.save()
            note = get_doc("Renewal", ren.name, ignore_permissions=True).notice_text
            assert note == "Dear Acme Ltd, your cover is due. Kind regards, Value Impacts Brokers"
            # a reply that loses the placeholders is not trusted: the plain notice is used
            from velora import ai as vai
            vai.TRANSPORT = lambda cfg, prompt, system, timeout: "Hello there"
            r2 = get_doc("Renewal", ren.name, ignore_permissions=True)
            r2.draft_notice = 1
            r2.save()
            assert "NGN 1,000,000.00" in get_doc("Renewal", ren.name, ignore_permissions=True).notice_text
    finally:
        from velora import ai as vai
        vai.TRANSPORT = None
        velora.shutdown()


def test_quotes_to_placement_creates_policy_with_shares_and_slip(tmp_path):
    from datetime import timedelta
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            today = date.today()
            base = dict(insured=parties["insured"].name, class_code="motor", currency="NGN", start_date=today, end_date=date(today.year, 12, 31), sum_insured=5000000,
                        description="Toyota Hilux fleet")
            q = lambda who, **k: {**dict(insurer=parties[who].name, status="Quoted", premium=1000000, commission_rate=10, valid_until=today + timedelta(days=20)), **k}
            sub = new_doc("Risk Submission", status="Sent to Markets", quotes=[q("AXA"), q("LEAD", premium=1100000, commission_rate=12.5)], **base).insert()
            assert [r.rank for r in sub.quotes] == [1, 2] and "Lowest premium" in sub.comparison
            # cannot place without an accepted quote, or with shares that do not add up
            s = get_doc("Risk Submission", sub.name, ignore_permissions=True)
            s.status = "Placed"
            with pytest.raises(Exception, match="Accept at least one"):
                s.save()
            s = get_doc("Risk Submission", sub.name, ignore_permissions=True)
            s.quotes[0].status, s.quotes[0].share_pct = "Accepted", 60
            s.quotes[1].status, s.quotes[1].share_pct = "Accepted", 30
            s.status = "Placed"
            with pytest.raises(Exception, match="100%"):
                s.save()
            s = get_doc("Risk Submission", sub.name, ignore_permissions=True)
            s.quotes[0].status, s.quotes[0].share_pct = "Accepted", 60
            s.quotes[1].status, s.quotes[1].share_pct = "Accepted", 40
            s.status = "Placed"
            s.save()
            s = get_doc("Risk Submission", sub.name, ignore_permissions=True)
            assert s.policy and "PLACEMENT SLIP" in s.slip
            pol = get_doc("Policy", s.policy, ignore_permissions=True)
            assert pol.docstatus == 0 and pol.risk_submission == sub.name and float(pol.gross_premium) == 1040000.0
            assert sorted(round(float(i.proportion), 2) for i in pol.insurers) == [42.31, 57.69]
            # saving again does not create a second policy
            s.save()
            assert get_doc("Risk Submission", sub.name, ignore_permissions=True).policy == pol.name
    finally:
        velora.shutdown()


def test_expire_quotes_job_and_ai_comparison(tmp_path):
    from datetime import timedelta
    from broker.jobs import expire_quotes
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            today = date.today()
            sub = new_doc("Risk Submission", insured=parties["insured"].name, class_code="motor", currency="NGN", start_date=today, end_date=date(today.year, 12, 31),
                          status="Sent to Markets", sum_insured=1000000,
                          quotes=[dict(insurer=parties["AXA"].name, status="Quoted", premium=50000, commission_rate=10, valid_until=today + timedelta(days=5), terms="Excess 50,000"),
                                  dict(insurer=parties["LEAD"].name, status="Quoted", premium=60000, commission_rate=12, valid_until=today + timedelta(days=30))]).insert()
            expire_quotes(today + timedelta(days=10))
            s = get_doc("Risk Submission", sub.name, ignore_permissions=True)
            assert [q.status for q in s.quotes] == ["Expired", "Quoted"]
            s.request_ai_comparison = 1
            s.save()
            assert "switched off" in get_doc("Risk Submission", sub.name, ignore_permissions=True).ai_comparison
            _ai_on(lambda system, prompt: "The two quotes differ mainly in excess.")
            s = get_doc("Risk Submission", sub.name, ignore_permissions=True)
            s.request_ai_comparison = 1
            s.save()
            assert "differ mainly" in get_doc("Risk Submission", sub.name, ignore_permissions=True).ai_comparison
    finally:
        velora.shutdown()


def test_insurer_reconciliation_rules_decisions_and_ai(tmp_path):
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            pol = _policy(parties)
            dn = new_doc("Debit Note", policy=pol.name, posting_date=date.today()).insert()
            dn.submit()
            axa = parties["AXA"]
            cns = get_list("Credit Note", filters=[["debit_note", "=", dn.name], ["payee", "=", axa.supplier]], fields=["name", "amount"], ignore_permissions=True)
            assert len(cns) == 1
            cn, amt = cns[0]["name"], float(cns[0]["amount"])
            today = date.today()
            rec = new_doc("Insurer Reconciliation", insurer=axa.name, from_date=date(today.year, 1, 1), to_date=today, currency="NGN", run_matching=1, statement_total=amt + 5000,
                          lines=[dict(line_date=today, reference=cn, kind="Premium", amount=amt),
                                 dict(line_date=today, reference="DN-XXXX", kind="Premium", amount=5000, description="Late fee per insurer")]).insert()
            r = get_doc("Insurer Reconciliation", rec.name, ignore_permissions=True)
            assert [l.result for l in r.lines] == ["Matched", "Not in our books"] and "Matched 1" in r.summary
            assert r.leftovers == [] or all(i.document != cn for i in r.leftovers)
            # cannot be Reviewed with an open line
            r.status = "Reviewed"
            with pytest.raises(Exception, match="Not ready"):
                r.save()
            # a person disputes it with a reason, then it can be Reviewed
            r = get_doc("Insurer Reconciliation", rec.name, ignore_permissions=True)
            r.lines[1].result, r.lines[1].comment = "Disputed", "No such charge agreed"
            r.status = "Reviewed"
            r.save()
            assert get_doc("Insurer Reconciliation", rec.name, ignore_permissions=True).status == "Reviewed"
            # amount differs, and confirming a document that is not this insurer's is refused
            r2 = new_doc("Insurer Reconciliation", insurer=axa.name, from_date=date(today.year, 1, 1), to_date=today, currency="NGN", run_matching=1,
                         lines=[dict(line_date=today, reference=cn, kind="Premium", amount=amt - 1000)]).insert()
            assert get_doc("Insurer Reconciliation", r2.name, ignore_permissions=True).lines[0].result == "Amount differs"
            r2 = get_doc("Insurer Reconciliation", r2.name, ignore_permissions=True)
            r2.lines[0].result, r2.lines[0].document = "Confirmed", "CN-NOPE"
            with pytest.raises(Exception, match="not one of this insurer"):
                r2.save()
            # AI: a line with no reference and a different-looking amount gets only a suggestion, and only when AI is on
            r3 = new_doc("Insurer Reconciliation", insurer=axa.name, from_date=date(today.year, 1, 1), to_date=today, currency="NGN", run_matching=1,
                         lines=[dict(line_date=today, kind="Premium", amount=amt + 7, description=f"Motor premium {cn}")]).insert()
            r3 = get_doc("Insurer Reconciliation", r3.name, ignore_permissions=True)
            assert r3.lines[0].result == "Not in our books"
            r3.request_ai_matches = 1
            r3.save()
            assert "switched off" in get_doc("Insurer Reconciliation", r3.name, ignore_permissions=True).ai_note
            _ai_on(lambda system, prompt: '{"0": "%s", "7": "CN-INVENTED"}' % cn)
            r3 = get_doc("Insurer Reconciliation", r3.name, ignore_permissions=True)
            r3.request_ai_matches = 1
            r3.save()
            r3 = get_doc("Insurer Reconciliation", r3.name, ignore_permissions=True)
            assert r3.lines[0].result == "Suggested" and r3.lines[0].document == cn and "AI suggested 1" in r3.ai_note
            r3.status = "Reviewed"
            with pytest.raises(Exception, match="confirm or dispute"):
                r3.save()
    finally:
        velora.shutdown()


def test_producer_statement_posts_nets_returns_and_cancels(tmp_path):
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            agt = parties["AGT"].name
            new_doc("Producer Agreement", producer=agt, basis="Broker commission", rate=20, withholding_pct=10, valid_from=date(date.today().year, 1, 1)).insert()
            walk_in = new_doc("Insurance Party", party_name="Walk-in Agent").insert(ignore_permissions=True)    # a party is an agent because an agreement says so
            new_doc("Producer Agreement", producer=walk_in.name, rate=5, valid_from=date.today()).insert()
            now = get_doc("Insurance Party", walk_in.name, ignore_permissions=True)
            assert now.is_agent and now.supplier
            with pytest.raises(Exception, match="overlaps"):
                new_doc("Producer Agreement", producer=agt, rate=5, valid_from=date.today()).insert()
            pol = _policy(parties, producer=agt)
            dn = new_doc("Debit Note", policy=pol.name, posting_date=date.today()).insert()
            dn.submit()
            dn = get_doc("Debit Note", dn.name, ignore_permissions=True)
            rp = new_doc("Return Premium", debit_note=dn.name, posting_date=date.today(), return_mode="Fixed amount", fixed_amount=250000, commission_clawback="full", reason="Part cancel").insert()
            rp.submit()
            rp = get_doc("Return Premium", rp.name, ignore_permissions=True)
            expected = round((float(dn.commission_total) - float(rp.commission_returned)) * 0.20, 2)
            today = date.today()
            ps = new_doc("Producer Statement", producer=agt, period_start=date(today.year, 1, 1), period_end=today, currency="NGN", load_documents=1).insert()
            ps = get_doc("Producer Statement", ps.name, ignore_permissions=True)
            assert sorted(l.doc_type for l in ps.lines) == ["Debit Note", "Return Premium"]
            assert ps.gross_commission == pytest.approx(expected) and ps.withholding_amount == pytest.approx(round(expected * 0.10, 2))
            assert ps.net_payable == pytest.approx(expected - round(expected * 0.10, 2))
            ps.submit()
            assert _balance(roles, "producer_commission_expense") == Decimal(str(expected)).quantize(Decimal("0.000001"))
            assert _balance(roles, "withholding_tax_payable") == -Decimal(str(round(expected * 0.10, 2))).quantize(Decimal("0.000001"))
            assert get_doc("Debit Note", dn.name, ignore_permissions=True).producer_statement == ps.name
            # paid commission blocks cancelling the documents it was paid on
            with pytest.raises(Exception, match="Cancel that Producer Statement first"):
                get_doc("Debit Note", dn.name, ignore_permissions=True).cancel(ignore_permissions=True)
            # nothing left to pay for the same period
            again = new_doc("Producer Statement", producer=agt, period_start=date(today.year, 1, 1), period_end=today, currency="NGN", load_documents=1).insert()
            assert not get_doc("Producer Statement", again.name, ignore_permissions=True).lines
            with pytest.raises(Exception, match="no commission to pay"):
                get_doc("Producer Statement", again.name, ignore_permissions=True).submit()
            # cancelling the statement reverses the posting and frees the documents
            get_doc("Producer Statement", ps.name, ignore_permissions=True).cancel(ignore_permissions=True)
            assert _balance(roles, "producer_commission_expense") == Decimal("0.000000") and _balance(roles, "withholding_tax_payable") == Decimal("0.000000")
            assert get_doc("Debit Note", dn.name, ignore_permissions=True).producer_statement in (None, "")
            # a per-policy rate beats the agreement, and a policy with no rate or agreement is listed as left out
            pol2 = _policy(parties, producer=agt, producer_rate=2)
            dn2 = new_doc("Debit Note", policy=pol2.name, posting_date=date.today()).insert()
            dn2.submit()
            ps2 = new_doc("Producer Statement", producer=agt, period_start=date(today.year, 1, 1), period_end=today, currency="NGN", load_documents=1).insert()
            ps2 = get_doc("Producer Statement", ps2.name, ignore_permissions=True)
            by = {l.document: l.rate for l in ps2.lines}
            assert by[dn2.name] == 2 and by[dn.name] == 20
    finally:
        velora.shutdown()


def test_opening_unearned_commission_posts_and_releases_over_unexpired_life(tmp_path):
    from broker.jobs import release_due_commission
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            y = date.today().year
            cut, e1, e2 = date(y, 1, 1), date(y, 6, 30), date(y, 8, 31)
            text = f"policy,insured,type,start,expiry,original,unearned\nP-1,Acme,Commission,,{e1:%d/%m/%Y},,90000\nP-2,Beta,Commission,,{e2:%d/%m/%Y},,60000.50\nP-3,Beta,Admin fee,,{e2:%Y-%m-%d},,3000"
            ob = new_doc("Opening Commission Balance", cutover_date=cut, currency="NGN", control_total=153000.5, import_text=text, load_lines=1).insert()
            ob = get_doc("Opening Commission Balance", ob.name, ignore_permissions=True)
            assert len(ob.lines) == 3 and ob.total_commission == 150000.5 and ob.total_admin_fee == 3000
            # the control total protects against a short or doubled list
            ob.control_total = 999
            ob.save()
            assert "old system total" in get_doc("Opening Commission Balance", ob.name, ignore_permissions=True).check_notes
            with pytest.raises(Exception, match="old system total"):
                get_doc("Opening Commission Balance", ob.name, ignore_permissions=True).submit()
            ob = get_doc("Opening Commission Balance", ob.name, ignore_permissions=True)
            ob.control_total = 153000.5
            ob.save()
            ob.submit()
            assert _balance(roles, "commission_deferred") == -Decimal("150000.500000") and _balance(roles, "admin_fee_deferred") == -Decimal("3000.000000")
            assert _balance(roles, "opening_balance_equity") == Decimal("153000.500000")
            crs = get_list("Commission Release", filters={"opening_balance": ob.name}, fields=["name", "total", "from_role"], ignore_permissions=True)
            assert sorted(float(c["total"]) for c in crs) == [3000.0, 150000.5]
            # nothing earned until the dates arrive, then everything due is earned and the rest stays deferred
            release_due_commission(cut)
            assert _balance(roles, "commission_income") == Decimal("0.000000")
            release_due_commission(date(y, 12, 31))
            assert _balance(roles, "commission_deferred") == Decimal("0.000000") and _balance(roles, "commission_income") == -Decimal("150000.500000")
            assert _balance(roles, "admin_fee_income") == -Decimal("3000.000000")
            # cancelling reverses what was posted and released
            get_doc("Opening Commission Balance", ob.name, ignore_permissions=True).cancel(ignore_permissions=True)
            assert all(_balance(roles, r) == Decimal("0.000000") for r in ("commission_deferred", "commission_income", "opening_balance_equity", "admin_fee_income"))
    finally:
        velora.shutdown()


def test_opening_commission_already_in_opening_balances_only_schedules(tmp_path):
    from broker.jobs import release_due_commission
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            y = date.today().year
            cut = date(y, 1, 1)
            ob = new_doc("Opening Commission Balance", cutover_date=cut, currency="NGN", mode="Already in the opening balances",
                         lines=[dict(policy_ref="P-1", kind="Commission", expiry_date=date(y, 3, 1), unearned_amount=12000)]).insert()
            ob.submit()
            assert _balance(roles, "opening_balance_equity") == Decimal("0.000000") and _balance(roles, "commission_deferred") == Decimal("0.000000")
            # releases still post against it; the deferred account was expected to hold the opening balance already, so here it goes the other way
            release_due_commission(date(y, 12, 31))
            assert _balance(roles, "commission_income") == -Decimal("12000.000000") and _balance(roles, "commission_deferred") == Decimal("12000.000000")
            get_doc("Opening Commission Balance", ob.name, ignore_permissions=True).cancel(ignore_permissions=True)
            assert _balance(roles, "commission_income") == Decimal("0.000000") and _balance(roles, "commission_deferred") == Decimal("0.000000")
            with pytest.raises(Exception, match="expired|nothing is left"):
                new_doc("Opening Commission Balance", cutover_date=cut, currency="NGN", lines=[dict(policy_ref="P-2", kind="Commission", expiry_date=cut, unearned_amount=5)]).insert().submit()
    finally:
        velora.shutdown()


def test_hub_workspaces_publish_on_a_real_site_and_republish_cleanly(tmp_path):
    from velora.application_workspaces import listing, save
    from broker import setup as S
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            S.ensure_workspace()
            ours = {r["name"]: r for r in listing() if r["scope"] == "company" and r["name"].startswith("Insurance")}
            assert set(ours) == {n for n, _, _ in S.group_workspaces()} | {"Insurance My Work"}
            assert all(1 <= len(r["layout"]) <= 30 for r in ours.values())
            hub = ours["Insurance"]
            save({"id": hub["id"], "name": "Insurance", "description": hub["description"], "visibility": "company", "roles": [],
                  "widgets": hub["layout"] + [{"type": "shortcut", "title": "My Own Link", "route": "#/app/Policy", "width": 2}]}, "company")
            S.ensure_workspace()
            S.ensure_workspace()
            again = next(r for r in listing() if r["name"] == "Insurance")
            titles = [w["title"] for w in again["layout"]]
            assert len(titles) == len(set(titles)) and "My Own Link" in titles and len(titles) == len(S.workspace_widgets()) + 1
    finally:
        velora.shutdown()


def _print(doctype, name):
    from velora import printing
    fmt = printing.formats_for(doctype)[0]
    return printing.render(fmt["id"], doctype, name)


def test_print_formats_install_once_and_render_real_documents(tmp_path):
    from velora import printing
    from broker import setup as S
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            S.install_print_formats()
            edited = printing.formats_for("Debit Note")[0]
            printing.save({**edited, "template": edited["template"] + "<!-- ours -->"})
            S.install_print_formats()
            assert len(printing.listing()) == 9 and "<!-- ours -->" in printing.formats_for("Debit Note")[0]["template"]      # no duplicates, edits kept
            pol = _policy(parties, risk_items=[dict(item_type="Vehicle", description="Toyota Hilux", reference_no="LAG-123", make_model="Hilux", year=2022, sum_insured=5000000)],
                          clauses=[dict(clause_title="Excess", wording="Ten percent of any claim.")], producer=parties["AGT"].name)
            pol = get_doc("Policy", pol.name, ignore_permissions=True)
            assert pol.insured_name == "Acme Ltd" and pol.class_name == "Motor" and pol.producer_name == "Sub Agent One"
            assert [i.insurer_name for i in pol.insurers] == ["AXA Mansard", "Leadway"]
            page = _print("Policy", pol.name)
            for text in ("Policy Schedule", "Acme Ltd", "Motor", "Toyota Hilux", "LAG-123", "AXA Mansard", "Leadway", "Ten percent of any claim", "Five million naira only", "DRAFT"):
                assert text in page, text
            dn = new_doc("Debit Note", policy=pol.name, posting_date=date.today()).insert()
            dn.submit()
            page = _print("Debit Note", dn.name)
            assert "Acme Ltd" in page and "Total due" in page and "AXA Mansard" in page and "naira" in page
            cn = get_list("Credit Note", filters=[["debit_note", "=", dn.name]], fields=["name"], ignore_permissions=True)[0]["name"]
            assert "AXA Mansard" in _print("Credit Note", cn) or "Leadway" in _print("Credit Note", cn)
            claim = new_doc("Claim", policy=pol.name, insurer=parties["AXA"].name, loss_date=date.today(), notified_date=date.today(), claimed_amount=100000).insert()
            page = _print("Claim", claim.name)
            assert "Acme Ltd" in page and "Claim Acknowledgement" in page
            ren = new_doc("Renewal", policy=pol.name, due_date=pol.end_date, expected_premium=1000000, draft_notice=1).insert()
            assert "Acme Ltd" in _print("Renewal", ren.name)
            sub = new_doc("Risk Submission", insured=parties["insured"].name, class_code="motor", currency="NGN", start_date=date.today(), end_date=date(date.today().year, 12, 31),
                          sum_insured=5000000, quotes=[dict(insurer=parties["AXA"].name, status="Quoted", premium=900000, commission_rate=10, excess=50000, valid_until=date.today() + timedelta(days=9), terms="Own damage"),
                                                       dict(insurer=parties["LEAD"].name, status="Declined", decline_reason="Out of appetite")]).insert()
            page = _print("Risk Submission", sub.name)
            assert "AXA Mansard" in page and "Own damage" in page and "Leadway" not in page and "commission" not in page.lower()
    finally:
        velora.shutdown()


def _portal_user(email, customer_name_code):
    from velora_erp import portal_service as P
    P.invite(email, email.split("@")[0], "Customer", customer_name_code)
    return {"email": email, "full_name": email.split("@")[0], "roles": ["Customer Portal"]}


def test_insured_portal_sees_only_own_records_and_reports_claims(tmp_path):
    from broker import portal_service as PS
    from velora import portal as core
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            pol = _policy(parties)
            new_doc("Debit Note", policy=pol.name, posting_date=date.today()).insert().submit()
            other = new_doc("Customer", customer_code="C002", customer_name="Other Ltd", customer_group="CG", customer_type="Company", control_account=roles["receivable_control"].name).insert(ignore_permissions=True)
            op = new_doc("Insurance Party", party_name="Other Ltd", is_insured=1, customer=other.name).insert(ignore_permissions=True)
            other_pol = _policy({**parties, "insured": op})
            new_doc("Debit Note", policy=other_pol.name, posting_date=date.today()).insert().submit()
            mine = _portal_user("acme@example.test", "C001")
            theirs = _portal_user("other@example.test", "C002")
            PS.register(); PS.register()                                       # safe to repeat
        with session_as(Session(mine["email"], frozenset(mine["roles"]))):
            assert [p["name"] for p in PS.policies(mine, {})["items"]] == [pol.name]
            assert [d["policy"] for d in PS.debit_notes(mine, {})["items"]] == [pol.name]
            ov = PS.overview(mine, {})
            assert ov["linked"] and ov["active_policies"] == 1 and ov["premium_by_currency"] == [{"currency": "NGN", "premium": 1000000.0}]
            # someone else's policy is refused, and so is a future date
            with pytest.raises(Exception, match="your policies"):
                PS.claim_notify(mine, {"policy": other_pol.name, "loss_date": date.today().isoformat(), "description": "x"})
            with pytest.raises(Exception, match="future"):
                PS.claim_notify(mine, {"policy": pol.name, "loss_date": (date.today() + timedelta(days=3)).isoformat(), "description": "x"})
            got = PS.claim_notify(mine, {"policy": pol.name, "loss_date": date.today().isoformat(), "description": "Rear-ended at a junction", "injuries": True})
        with session_as(ADMIN):
            it = get_doc("AI Intake", got["reference"], ignore_permissions=True)
            assert it.origin == "Portal" and it.stage == "Extracted" and it.policy == pol.name and it.party == parties["insured"].name
            assert {f.field_name: f.value for f in it.fields}["description"] == "Rear-ended at a junction"
            assert get_list("Claim", filters={"policy": pol.name}, fields=["name"], ignore_permissions=True) == []     # no claim until a person applies it
        with session_as(Session(theirs["email"], frozenset(theirs["roles"]))):
            assert [p["name"] for p in PS.policies(theirs, {})["items"]] == [other_pol.name]
            assert PS.overview(theirs, {})["open_claims"] == 0
        # a portal user with no insured party linked sees nothing
        with session_as(ADMIN):
            lone = new_doc("Customer", customer_code="C003", customer_name="Lone", customer_group="CG", customer_type="Company", control_account=roles["receivable_control"].name).insert(ignore_permissions=True)
            u = _portal_user("lone@example.test", lone.name)
        with session_as(Session(u["email"], frozenset(u["roles"]))):
            assert PS.policies(u, {})["items"] == [] and PS.overview(u, {})["linked"] is False
    finally:
        velora.shutdown()


def test_website_requests_import_only_when_switched_on_and_never_call_ai(tmp_path):
    from broker import portal_service as PS
    from velora import portal as core
    roles, parties = setup(tmp_path)
    try:
        PS.register()
        core.submit_public_form("quote_request", {"name": "Ada", "email": "ada@example.test", "description": "Fleet of 5 vans", "sum_insured": 9000000})
        core.submit_public_form("claim_report", {"name": "Ada", "email": "ada@example.test", "loss_date": "2026-11-01", "description": "Theft"})
        with pytest.raises(Exception):
            core.submit_public_form("quote_request", {"name": "Ada", "email": "ada@example.test", "description": "x", "surprise": "field"})
        with session_as(ADMIN):
            assert PS.import_public_requests() == 0                            # off by default
            assert get_list("AI Intake", fields=["name"], ignore_permissions=True) == []
            st = get_doc("Broker Settings", "Primary Broker Settings", ignore_permissions=True)
            st.accept_public_requests = 1
            st.save()
            seen = _ai_on(lambda system, prompt: "{}")                          # AI is on, yet public text must never reach it
            assert PS.import_public_requests() == 2
            assert seen == []
            assert PS.import_public_requests() == 0                            # already imported
            rows = get_list("AI Intake", fields=["name", "origin", "kind", "stage"], ignore_permissions=True)
            assert sorted((r["origin"], r["kind"]) for r in rows) == [("Public form", "Claim Report"), ("Public form", "Proposal Form")]
            assert all(r["stage"] == "New" for r in rows)
            for r in rows:
                d = get_doc("AI Intake", r["name"], ignore_permissions=True)
                assert not d.fields and "Check who they are" in d.extraction_note and "Ada" in d.source_text
    finally:
        velora.shutdown()


def test_premium_receipts_allocate_post_age_and_cancel(tmp_path):
    from datetime import timedelta
    from broker.broker_module.report.outstanding_premium.outstanding_premium import execute
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            bank = _bank(new_doc("Account", account_code="1010", account_name="GTB Collections", account_group="A", account_type="BANK", allow_manual_posting=1).insert(ignore_permissions=True))
            pol1 = _policy(parties, credit_days=30)
            dn1 = new_doc("Debit Note", policy=pol1.name, posting_date=date.today()).insert(); dn1.submit()
            dn1 = get_doc("Debit Note", dn1.name, ignore_permissions=True)
            total1 = float(dn1.receivable_total)
            assert dn1.payment_status == "Unpaid" and dn1.due_date == date.today() + timedelta(days=30)
            pol2 = _policy(parties, credit_days=0, gross_premium=500000, sum_insured=2000000)
            dn2 = new_doc("Debit Note", policy=pol2.name, posting_date=date.today()).insert(); dn2.submit()
            total2 = float(get_doc("Debit Note", dn2.name, ignore_permissions=True).receivable_total)
            rep = execute({})
            [row] = [r.values for r in rep.rows if r.type == "data"]
            assert row["insured"] == "Acme Ltd" and float(row["total"]) == total1 + total2 and float(row["not_due"]) == total1 + total2
            [later] = [r.values for r in execute({"as_of": date.today() + timedelta(days=45)}).rows if r.type == "data"]
            assert float(later["late_1_30"]) == total1 and float(later["late_31_60"]) == total2 and float(later["not_due"]) == 0

            # part payment, narration names the second note, so it is paid first
            r1 = new_doc("Premium Receipt", insured=parties["insured"].name, posting_date=date.today(), currency="NGN", amount=total2 + 100000, bank_account=bank.name,
                         reference="TRF-1", narration=f"premium {dn2.name}", suggest_allocation=1).insert()
            assert [(l.debit_note, float(l.amount)) for l in r1.lines] == [(dn2.name, total2), (dn1.name, 100000.0)] and r1.on_account == 0
            r1.submit()
            assert _balance(roles, "receivable_control") == Decimal(str(total1 - 100000)).quantize(Decimal("0.000001"))
            d1, d2 = (get_doc("Debit Note", n, ignore_permissions=True) for n in (dn1.name, dn2.name))
            assert (d1.payment_status, d2.payment_status) == ("Part Paid", "Paid") and float(d1.amount_received) == 100000
            # the same transfer entered twice is refused
            twin = new_doc("Premium Receipt", insured=parties["insured"].name, posting_date=date.today(), currency="NGN", amount=total2 + 100000, bank_account=bank.name,
                           reference="trf 1", lines=[dict(debit_note=dn1.name, amount=100000)]).insert()
            with pytest.raises(Exception, match="already records"):
                twin.submit()
            # over-allocating is refused, and a paid note cannot be cancelled underneath a receipt
            with pytest.raises(Exception, match="more than"):
                new_doc("Premium Receipt", insured=parties["insured"].name, posting_date=date.today(), currency="NGN", amount=10 ** 9, bank_account=bank.name,
                        lines=[dict(debit_note=dn1.name, amount=total1)]).insert()
            with pytest.raises(Exception, match="Cancel the receipt first"):
                get_doc("Debit Note", dn1.name, ignore_permissions=True).cancel(ignore_permissions=True)
            # pay the rest with some left over: the extra stays on account
            r2 = new_doc("Premium Receipt", insured=parties["insured"].name, posting_date=date.today(), currency="NGN", amount=total1, bank_account=bank.name,
                         reference="TRF-2", suggest_allocation=1).insert()
            assert float(r2.allocated_total) == total1 - 100000 and r2.on_account == 100000
            r2.submit()
            assert get_doc("Debit Note", dn1.name, ignore_permissions=True).payment_status == "Paid"
            assert _balance(roles, "receivable_control") == Decimal("-100000.000000")
            # cancelling reverses the posting and reopens the note
            get_doc("Premium Receipt", r2.name, ignore_permissions=True).cancel(ignore_permissions=True)
            d1 = get_doc("Debit Note", dn1.name, ignore_permissions=True)
            assert d1.payment_status == "Part Paid" and float(d1.amount_received) == 100000
            assert _balance(roles, "receivable_control") == Decimal(str(total1 - 100000)).quantize(Decimal("0.000001"))
            from velora import printing
            from broker import setup as S
            S.install_print_formats()
            slip = printing.render(printing.formats_for("Premium Receipt")[0]["id"], "Premium Receipt", r1.name)
            assert "Acme Ltd" in slip and "Applied to" in slip and dn2.name in slip and "naira" in slip
            get_doc("Premium Receipt", r1.name, ignore_permissions=True).cancel(ignore_permissions=True)
            assert get_doc("Debit Note", dn2.name, ignore_permissions=True).payment_status == "Unpaid"
            assert _balance(roles, "receivable_control") == Decimal(str(total1 + total2)).quantize(Decimal("0.000001"))
            # a receipt for another currency or insured's note is refused
            with pytest.raises(Exception, match="is in NGN"):
                new_doc("Premium Receipt", insured=parties["insured"].name, posting_date=date.today(), currency="USD", amount=10, bank_account=bank.name,
                        lines=[dict(debit_note=dn1.name, amount=10)]).insert()
    finally:
        velora.shutdown()


def _run_every_report():
    import glob, importlib, json
    out = {}
    for f in sorted(glob.glob("broker/broker_module/report/*/*.json")):
        d = json.load(open(f)); stem = f.split("/")[-2]
        if stem == "quote_comparison":  # needs one chosen risk submission
            continue
        mod = importlib.import_module(f"broker.broker_module.report.{stem}.{stem}")
        from velora.reporting.runner import resolve_default
        flt = {x["fieldname"]: resolve_default(x.get("default")) for x in d["filters"] if x.get("default") not in (None, "")}
        for k in ("to_date", "as_of", "from_date"):
            if k in flt and flt[k] == resolve_default("Today"):
                flt[k] = date.today()  # the documents in this test are dated with the local date
        for x in d["filters"]:
            if x.get("required") and x["fieldname"] not in flt and x["fieldtype"] == "Date":
                flt[x["fieldname"]] = resolve_default("Year Start")
        out[d["name"]] = mod.execute(flt)
    return out


def test_every_report_runs_on_empty_books_and_on_real_activity(tmp_path):
    from datetime import timedelta
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            empty = _run_every_report()
            assert len(empty) == 33
            bank = _bank(new_doc("Account", account_code="1010", account_name="GTB Collections", account_group="A", account_type="BANK", allow_manual_posting=1).insert(ignore_permissions=True))
            pol = _policy(parties, credit_days=30)
            dn = new_doc("Debit Note", policy=pol.name, posting_date=date.today()).insert(); dn.submit()
            total = float(get_doc("Debit Note", dn.name, ignore_permissions=True).receivable_total)
            new_doc("Premium Receipt", insured=parties["insured"].name, posting_date=date.today(), currency="NGN", amount=total / 2, bank_account=bank.name,
                    reference="TRF-9", lines=[dict(debit_note=dn.name, amount=total / 2)]).insert().submit()
            busy = _run_every_report()
            assert set(busy) == set(empty)
            prod = busy["Production and Income"]
            assert any(r.type == "data" for r in prod.rows)
            card = {r.values["measure"]: r.values for r in busy["Broker Scorecard"].rows if r.type == "data"}
            assert float(card["Premium received"]["current"]) == pytest.approx(total / 2)
            assert float(card["Debit Notes issued"]["current"]) == 1
            held = busy["Unremitted Premium"]
            assert any(r.type == "data" for r in held.rows)
    finally:
        velora.shutdown()


def test_payment_to_an_insurer_reduces_what_is_still_held(tmp_path):
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            from broker.velora_binding import insight_data as X
            from broker.velora_binding import insights as I
            bank = _bank(new_doc("Account", account_code="1010", account_name="GTB Collections", account_group="A", account_type="BANK", allow_manual_posting=1).insert(ignore_permissions=True))
            pol = _policy(parties, credit_days=0)
            dn = new_doc("Debit Note", policy=pol.name, posting_date=date.today()).insert(); dn.submit()
            total = float(get_doc("Debit Note", dn.name, ignore_permissions=True).receivable_total)
            new_doc("Premium Receipt", insured=parties["insured"].name, posting_date=date.today(), currency="NGN", amount=total, bank_account=bank.name,
                    reference="TRF-5", lines=[dict(debit_note=dn.name, amount=total)]).insert().submit()
            (summary, open_items), items = X.remittance(date.today(), "NGN")
            held = {s["insurer"]: s for s in summary}
            axa = held[parties["AXA"].name]
            assert float(axa["unremitted"]) == pytest.approx(float(axa["collected"])) and float(axa["remitted"]) == 0
            pay = new_doc("Payment", payment_date=date.today(), posting_date=date.today(), currency="NGN", exchange_rate=1, purpose="Supplier Payment", party_type="Supplier",
                          supplier=parties["AXA"].supplier, amount=100000, cash_account=bank.name).insert(ignore_permissions=True)
            pay.approval_status = "Approved"; pay.save(ignore_permissions=True); pay.submit(ignore_permissions=True)
            (after, _), _ = X.remittance(date.today(), "NGN")
            axa2 = {s["insurer"]: s for s in after}[parties["AXA"].name]
            assert float(axa2["remitted"]) == 100000 and float(axa2["unremitted"]) == pytest.approx(float(axa["collected"]) - 100000)
    finally:
        velora.shutdown()


def _ledger():
    return get_list("Account Ledger Record", fields=["account", "debit", "credit", "source_doctype", "source_name", "posting_batch", "posting_date"], limit=100000, ignore_permissions=True)


def test_ledger_stays_balanced_reconciles_to_documents_and_empties_on_cancel(tmp_path):
    """Integration audit: every document posts through the engine, each posting balances, control accounts agree with the documents, cancelling restores zero."""
    from collections import defaultdict
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            bank = _bank(new_doc("Account", account_code="1010", account_name="GTB Collections", account_group="A", account_type="BANK", allow_manual_posting=1).insert(ignore_permissions=True))
            dns = []
            for gp in (1000000, 500000):
                pol = _policy(parties, credit_days=30, gross_premium=gp, sum_insured=gp * 4)
                d = new_doc("Debit Note", policy=pol.name, posting_date=date.today()).insert(); d.submit(); dns.append(get_doc("Debit Note", d.name, ignore_permissions=True))
            rp = new_doc("Return Premium", debit_note=dns[0].name, posting_date=date.today(), return_mode="Fixed amount", fixed_amount=100000, commission_clawback="full", reason="x").insert(); rp.submit()
            cs = new_doc("Claim Settlement Note", insured=parties["insured"].name, insurer=parties["AXA"].name, claim_reference="C1", posting_date=date.today(), currency="NGN", amount=200000).insert(); cs.submit()
            rc = new_doc("Premium Receipt", insured=parties["insured"].name, posting_date=date.today(), currency="NGN", amount=600000, bank_account=bank.name, reference="T1", suggest_allocation=1).insert(); rc.submit()
            pay = new_doc("Payment", payment_date=date.today(), posting_date=date.today(), currency="NGN", exchange_rate=1, purpose="Supplier Payment", party_type="Supplier",
                          supplier=parties["AXA"].supplier, amount=150000, cash_account=bank.name).insert(ignore_permissions=True)
            pay.approval_status = "Approved"; pay.save(ignore_permissions=True); pay.submit(ignore_permissions=True)
            from broker.jobs import release_due_commission
            release_due_commission(today=date.today() + timedelta(days=400))

            rows = _ledger()
            assert rows
            # 1. every posting balances, and the whole ledger nets to zero
            by_batch = defaultdict(Decimal)
            for r in rows:
                by_batch[r["posting_batch"]] += Decimal(str(r["debit"])) - Decimal(str(r["credit"]))
            assert all(v == 0 for v in by_batch.values()), {k: v for k, v in by_batch.items() if v}
            # 2. every ledger row comes from a submitted document
            for src in {(r["source_doctype"], r["source_name"]) for r in rows}:
                assert get_doc(src[0], src[1], ignore_permissions=True).docstatus == 1, src
            # 3. the receivable control agrees with the documents: billed - returned - received
            billed = sum(Decimal(str(get_doc("Debit Note", d.name, ignore_permissions=True).receivable_total)) for d in dns)
            returned = Decimal(str(get_doc("Return Premium", rp.name, ignore_permissions=True).return_gross))
            received = Decimal(str(get_doc("Premium Receipt", rc.name, ignore_permissions=True).allocated_total))
            assert _balance(roles, "receivable_control") == (billed - returned - received).quantize(Decimal("0.000001"))
            # 4. each Debit Note's received amount equals the receipt lines
            assert sum(Decimal(str(get_doc("Debit Note", d.name, ignore_permissions=True).amount_received or 0)) for d in dns) == received
            # 5. deferred commission fully released leaves nothing deferred
            assert _balance(roles, "commission_deferred") == Decimal("0.000000")
            # 6. cancelling in reverse order empties every account we touched
            get_doc("Premium Receipt", rc.name, ignore_permissions=True).cancel(ignore_permissions=True)
            get_doc("Claim Settlement Note", cs.name, ignore_permissions=True).cancel(ignore_permissions=True)
            for d in dns[::-1]:
                get_doc("Debit Note", d.name, ignore_permissions=True).cancel(ignore_permissions=True)
            # the ERP's own supplier payment is not ours to undo: it alone remains
            for role in roles:
                expect = Decimal("150000.000000") if role == "payable_control" else Decimal("0.000000")
                assert _balance(roles, role) == expect, role
    finally:
        velora.shutdown()


def _messy_workbook(path):
    """An export as another system might produce it: odd headings, day-first dates, commas in amounts, free-text statuses."""
    from openpyxl import Workbook
    wb = Workbook(); wb.remove(wb.active)
    p = wb.create_sheet("Clients")
    p.append(["Client Code", "Client Name", "Category", "Mobile No", "TIN"])
    p.append(["C1", "Zenith Foods Ltd", "Client", "0803", "T-1"]); p.append(["I1", "Leadway Assurance", "Underwriter", None, None]); p.append(["I2", "AXA Mansard", "Insurer", None, None])
    p.append(["A1", "Bola Agency", "Agent", None, None])
    q = wb.create_sheet("Policy Register")
    q.append(["Policy No", "Assured", "Class of Business", "Inception", "Expiry", "Sum Assured", "Premium", "Underwriter", "Share", "Co Insurer", "Insurer 2 Share", "Commission", "Source", "Producer", "Status"])
    q.append(["MOT/1", "Zenith Foods Ltd", "Motor", "01/01/2026", "31/12/2026", "5,000,000", "₦150,000.00", "Leadway Assurance", 60, "AXA Mansard", 40, "10%", "Agent", "Bola Agency", "In force"])
    q.append(["FIR/1", "Zenith Foods Ltd", "Fire & Special Perils", "01/03/2025", "28/02/2026", "9,000,000", "90,000", "AXA Mansard", None, None, None, 12.5, None, None, None])
    r = wb.create_sheet("Vehicles")
    r.append(["Policy No", "Item", "Reg No", "Make", "Year"]); r.append(["MOT/1", "Toyota Hilux", "LND-1-AA", "Toyota Hilux", 2022]); r.append(["MOT/1", "Honda Accord", None, "Honda", 2019])
    c = wb.create_sheet("Claims Register")
    c.append(["Claim No", "Policy No", "Date of Loss", "Reported", "Claimed", "Paid", "Cause", "Remarks"])
    c.append(["CL/1", "MOT/1", "05/05/2026", "06/05/2026", "800,000", "800,000", "Collision", "Rear-end"]); c.append(["CL/2", "MOT/1", "01/02/2026", "02/02/2026", "50,000", None, "Theft", "Phone stolen from car"])
    b = wb.create_sheet("Outstanding")
    b.append(["Name", "Balance", "Remarks"]); b.append(["Zenith Foods Ltd", "150,000", "Premium outstanding"]); b.append(["AXA Mansard", "-60,000", "Premium due to insurer"])
    wb.save(path)


def test_standard_import_loads_checks_and_never_duplicates(tmp_path):
    from broker.migration.loader import run
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            f = tmp_path / "old.xlsx"; _messy_workbook(f)
            dry = run(f, dry_run=True)
            assert dry["created"]["parties"] == 3 and dry["skipped"]["parties"] == 1 and dry["created"]["policies"] == 2 and dry["written"] is False and not get_list("Policy", fields=["name"], ignore_permissions=True)
            rep = run(f, dry_run=False, opening_date=date.today())
            assert rep["written"] and rep["created"]["parties"] == 3 and rep["created"]["policies"] == 2 and rep["created"]["claims"] == 2, rep
            # the theft claim has no police report and the cover had not started, yet history is kept as it was
            assert [e for e in rep["errors"]] == []
            pols = {p["legacy_ref"]: p for p in get_list("Policy", fields=["name", "legacy_ref", "status", "gross_premium", "producer", "business_source"], ignore_permissions=True)}
            assert pols["MOT/1"]["status"] == "Active" and float(pols["MOT/1"]["gross_premium"]) == 150000 and pols["MOT/1"]["business_source"] == "Agent" and pols["MOT/1"]["producer"]
            assert pols["FIR/1"]["status"] == "Expired"
            mot = get_doc("Policy", pols["MOT/1"]["name"], ignore_permissions=True)
            assert [(r.proportion, r.commission_rate) for r in mot.insurers] == [(60, 10), (40, 10)] and [r.item_type for r in mot.risk_items] == ["Vehicle", "Other"]
            assert {c["status"] for c in get_list("Claim", fields=["status"], ignore_permissions=True)} == {"Settled", "Notified"}
            zen = [p for p in get_list("Insurance Party", fields=["name", "party_name", "customer", "kyc_status"], ignore_permissions=True) if p["party_name"] == "Zenith Foods Ltd"][0]
            assert zen["customer"] and zen["kyc_status"] == "Pending"
            ob = get_list("Opening Balance Entry", fields=["name", "docstatus"], ignore_permissions=True)
            assert len(ob) == 1 and ob[0]["docstatus"] == 0
            # loaded again: nothing new, nothing duplicated
            again = run(f, dry_run=False, opening_date=date.today())
            assert again["created"] == {} and again["skipped"]["policies"] == 2 and again["skipped"]["claims"] == 2 and again["skipped"]["parties"] == 4
            assert len(get_list("Opening Balance Entry", fields=["name"], ignore_permissions=True)) == 1
            # imported policies are not flagged as never billed
            from broker.broker_module.report.cover_without_premium.cover_without_premium import execute
            assert not [r for r in execute({"as_of": date.today()}).rows if r.type == "data"]
    finally:
        velora.shutdown()


def test_standard_import_stops_on_problems_unless_partial(tmp_path):
    from openpyxl import load_workbook
    from broker.migration.loader import run
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            f = tmp_path / "old.xlsx"; _messy_workbook(f)
            wb = load_workbook(f); ws = wb["Policy Register"]; ws.append(["BAD/1", "Nobody Ltd", "Motor", "01/01/2026", "31/12/2026", "1", "100", "AXA Mansard"]); wb.save(f)
            stop = run(f, dry_run=False)
            assert not stop["written"] and any("Nobody Ltd" in e["message"] for e in stop["errors"])
            assert get_list("Policy", fields=["name"], ignore_permissions=True) == []
            assert not [p for p in get_list("Insurance Party", fields=["party_name"], ignore_permissions=True) if p["party_name"] == "Zenith Foods Ltd"]
            part = run(f, dry_run=False, partial=True)
            assert part["created"]["policies"] == 2 and any(e["row"] == 4 for e in part["errors"] if e["sheet"] == "policies")
    finally:
        velora.shutdown()


def test_new_company_goes_from_empty_to_a_balanced_book_without_help(tmp_path):
    """The path a new customer takes: install, starter accounts, load parties and a policy, bill, collect, claim, run every report."""
    from collections import defaultdict
    from openpyxl import Workbook
    from broker import starter, setup_check as SC
    from broker.migration.loader import run
    velora.configure(db_url=f"sqlite:///{tmp_path/'new.db'}", apps=["velora_erp", "velora_projectone", "broker"], developer_mode=True)
    velora.init(); velora.migrate(); after_install()
    try:
        with session_as(ADMIN):
            y = date.today().year
            new_doc("Financial Year", year_name=f"FY-{y}", start_date=date(y, 1, 1), end_date=date(y, 12, 31), status="Open", is_current=1).insert(ignore_permissions=True)
            new_doc("Financial Period", period_name=f"FY-{y}-P01", financial_year=f"FY-{y}", period_number=1, start_date=date(y, 1, 1), end_date=date(y, 12, 31), status="Open").insert(ignore_permissions=True)
            new_doc("Account Group", group_code="A", group_name="Assets", root_type="Asset", is_group=0).insert(ignore_permissions=True)
            bank = new_doc("Account", account_code="1010", account_name="GTB Collections", account_group="A", account_type="BANK", allow_manual_posting=1).insert(ignore_permissions=True)
            before = {c["check"]: c for c in SC.checks()}
            assert before["Broker Settings exist"]["status"] == SC.MISSING
            made = starter.install_starter_accounts()
            assert len(made["created"]) >= 15 and made["kept"] == []
            assert starter.install_starter_accounts()["created"] == []          # a second run changes nothing
            after = {c["check"]: c for c in SC.checks()}
            assert after["Every posting account is mapped"]["status"] == SC.OK and after["A financial year is open for today"]["status"] == SC.OK
            assert after["A bank or cash account exists for receipts"]["status"] == SC.OK and after["Classes of business"]["status"] == SC.MISSING

            wb = Workbook(); wb.remove(wb.active)
            wb.create_sheet("Parties").append(["Name", "Type"])
            p = wb["Parties"]; p.append(["Zenith Foods Ltd", "Insured"]); p.append(["AXA Mansard", "Insurer"])
            f = tmp_path / "start.xlsx"; wb.save(f)
            assert run(f, dry_run=False)["created"]["parties"] == 2
            ins = {x["party_name"]: x["name"] for x in get_list("Insurance Party", fields=["name", "party_name"], ignore_permissions=True)}
            new_doc("Insurance Class", class_code="motor", class_name="Motor", business_type="General").insert(ignore_permissions=True)
            pol = new_doc("Policy", insured=ins["Zenith Foods Ltd"], class_code="motor", currency="NGN", jurisdiction="NG", start_date=date.today(), end_date=date(y, 12, 31),
                          sum_insured=5000000, gross_premium=1000000, insurers=[{"insurer": ins["AXA Mansard"], "proportion": 100, "commission_rate": 10}]).insert()
            dn = new_doc("Debit Note", policy=pol.name, posting_date=date.today()).insert(); dn.submit()
            total = float(get_doc("Debit Note", dn.name, ignore_permissions=True).receivable_total)
            new_doc("Premium Receipt", insured=ins["Zenith Foods Ltd"], posting_date=date.today(), currency="NGN", amount=total, bank_account=bank.name, reference="T-1", suggest_allocation=1).insert().submit()
            new_doc("Claim Settlement Note", insured=ins["Zenith Foods Ltd"], insurer=ins["AXA Mansard"], claim_reference="C-1", posting_date=date.today(), currency="NGN", amount=100000).insert().submit()
            reports = _run_every_report()
            assert reports["Broker Setup Check"] is not None and len(reports) == 33
            rows = get_list("Account Ledger Record", fields=["debit", "credit", "posting_batch"], limit=100000, ignore_permissions=True)
            net = defaultdict(Decimal)
            for r in rows:
                net[r["posting_batch"]] += Decimal(str(r["debit"])) - Decimal(str(r["credit"]))
            assert rows and all(v == 0 for v in net.values())
            final = {c["check"]: c for c in SC.checks()}
            assert final["Classes of business"]["status"] == SC.OK and final["At least one insurer"]["status"] == SC.OK
    finally:
        velora.shutdown()


def test_dashboard_workspace_and_visualisation_hub_show_real_figures(tmp_path):
    from velora.application_workspaces import execute, listing
    from velora.app_hubs import visible_app_hubs
    from velora.meta.registry import registry
    from broker import setup as S
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            S.ensure_workspace()
            dash = next(r for r in listing() if r["name"] == "Insurance - Dashboard")
            before = {w["title"]: w.get("value") for w in execute(dash["id"])["results"]}
            assert before["Debit Notes not fully paid"] == 0 and before["Active policies"] == 0
            bank = _bank(new_doc("Account", account_code="1010", account_name="GTB Collections", account_group="A", account_type="BANK", allow_manual_posting=1).insert(ignore_permissions=True))
            pol = _policy(parties, credit_days=30)
            dn = new_doc("Debit Note", policy=pol.name, posting_date=date.today()).insert(); dn.submit()
            total = float(get_doc("Debit Note", dn.name, ignore_permissions=True).receivable_total)
            new_doc("Premium Receipt", insured=parties["insured"].name, posting_date=date.today(), currency="NGN", amount=total / 2, bank_account=bank.name,
                    reference="TRF-1", lines=[dict(debit_note=dn.name, amount=total / 2)]).insert().submit()
            res = execute(dash["id"])["results"]
            assert not [w for w in res if w.get("status") == "unavailable"]                    # every tile and chart runs for an administrator
            now = {w["title"]: w.get("value") for w in res}
            assert now["Debit Notes not fully paid"] == 1 and now["Open claims"] == 0
            by = now["Debit Notes by payment status"]
            assert any(str(x).lower().find("part paid") >= 0 for x in (by if isinstance(by, list) else [by]) for x in [str(x)])
            hubs = visible_app_hubs(registry, lambda d: True, lambda r: True)
            mine = next(h for h in hubs if h["app"] == "broker")
            assert len(mine["overview"]) == 16 and {g["name"] for g in mine["groups"]} >= {"Billing and commission", "Claims", "Regulatory"}
    finally:
        velora.shutdown()


def _re_parties(roles):
    """A cedant (customer) and three reinsurers (suppliers) for the reinsurance tests."""
    cedant_c = new_doc("Customer", customer_code="CED1", customer_name="Cedant Insurance Plc", customer_group="CG", customer_type="Company",
                       control_account=roles["receivable_control"].name).insert(ignore_permissions=True)
    out = {"CED": new_doc("Insurance Party", party_name="Cedant Insurance Plc", is_cedant=1, customer=cedant_c.name).insert(ignore_permissions=True)}
    for code in ("RE1", "RE2", "RE3"):
        s = new_doc("Supplier", supplier_code=code, supplier_name=f"Re {code}", supplier_group="SG", supplier_type="Company",
                    control_account=roles["payable_control"].name).insert(ignore_permissions=True)
        out[code] = new_doc("Insurance Party", party_name=f"Re {code}", is_reinsurer=1, supplier=s.name).insert(ignore_permissions=True)
    return out


def _approve_security(p, code, until=None, **kw):
    return new_doc("Reinsurer Security", reinsurer=p[code].name, status="Approved", approved_until=until or date(date.today().year + 1, 12, 31),
                   rating_agency="AM Best", rating="A", **kw).insert(ignore_permissions=True)


def test_treaty_placement_security_bordereau_recovery_and_account(tmp_path):
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            p = _re_parties(roles)
            y = date.today().year
            ced = p["CED"].name
            settings = get_list("Broker Settings", fields=["name"], limit=1, ignore_permissions=True)[0]["name"]

            # a quota share: placed over 100 signs down; an unapproved reinsurer warns, then blocks binding
            qs = new_doc("Reinsurance Treaty", treaty_name="Property QS", cedant=ced, treaty_type="Quota Share", underwriting_year=y, period_start=date(y, 1, 1),
                         period_end=date(y, 12, 31), currency="NGN", cession_percent=40, ceding_commission_rate=30, brokerage_rate=10, status="Placing",
                         reinsurers=[{"reinsurer": p["RE1"].name, "written_line": 70}, {"reinsurer": p["RE2"].name, "written_line": 70}]).insert()
            assert [float(r.signed_line) for r in qs.reinsurers] == [50.0, 50.0] and float(qs.placed_percent) == 100 and "no Reinsurer Security" in qs.security_warning
            assert [float(r.brokerage_rate) for r in qs.reinsurers] == [10.0, 10.0]
            sec = get_doc("Broker Settings", settings, ignore_permissions=True); sec.reinsurer_security_enforcement = "Block"; sec.save(ignore_permissions=True)
            qs.status = "Bound"
            with pytest.raises(Exception, match="Cannot bind"):
                qs.save()
            s1 = _approve_security(p, "RE1", maximum_line=40); _approve_security(p, "RE2")
            qs = get_doc("Reinsurance Treaty", qs.name, ignore_permissions=True); qs.status = "Bound"
            with pytest.raises(Exception, match="above its maximum"):     # RE1 signs 50% but is capped at 40%
                qs.save()
            s1.maximum_line = 60; s1.save(ignore_permissions=True)
            qs = get_doc("Reinsurance Treaty", qs.name, ignore_permissions=True); qs.status = "Bound"
            qs.save()
            assert qs.status == "Bound" and not qs.security_warning

            # a part-placed treaty cannot bind unless allowed
            part = new_doc("Reinsurance Treaty", treaty_name="Part", cedant=ced, treaty_type="Quota Share", underwriting_year=y, period_start=date(y, 1, 1), period_end=date(y, 12, 31),
                           currency="NGN", cession_percent=20, ceding_commission_rate=25,
                           reinsurers=[{"reinsurer": p["RE1"].name, "written_line": 50, "brokerage_rate": 10}]).insert()
            assert float(part.unplaced_percent) == 50
            part.status = "Bound"
            with pytest.raises(Exception, match="only 50"):
                part.save()

            # bordereaux: premium and claims, ceded at 40%
            bp = new_doc("Treaty Bordereau", treaty=qs.name, kind="Premium", period_start=date(y, 1, 1), period_end=date(y, 3, 31), status="Final",
                         lines=[{"reference": "POL-1", "insured": "Acme", "risk_date": date(y, 1, 5), "sum_insured": 50000000, "premium": 1000000, "return_premium": 50000},
                                {"reference": "POL-2", "insured": "Beta", "risk_date": date(y, 2, 5), "sum_insured": 20000000, "premium": 3000000}]).insert()
            assert float(bp.total_ceded_premium) == 1600000 and float(bp.total_ceded_return) == 20000 and bp.cedant == ced
            bc = new_doc("Treaty Bordereau", treaty=qs.name, kind="Claims", period_start=date(y, 1, 1), period_end=date(y, 3, 31), status="Final",
                         lines=[{"reference": "CLM-1", "risk_date": date(y, 2, 1), "paid": 500000, "outstanding": 100000}]).insert()
            assert float(bc.total_ceded_paid) == 200000
            with pytest.raises(Exception, match="already final"):
                new_doc("Treaty Bordereau", treaty=qs.name, kind="Premium", period_start=date(y, 3, 1), period_end=date(y, 4, 30), status="Final",
                        lines=[{"reference": "X", "premium": 1}]).insert()

            # a cash call: reinsurers owe the broker 400,000, the broker owes the cedant 400,000
            base_r, base_p = _balance(roles, "claims_due_from_insurer"), _balance(roles, "claims_payable_to_insured")
            rec = new_doc("Reinsurance Recovery", cedant=ced, treaty=qs.name, loss_date=date.today(), posting_date=date.today(), currency="NGN", gross_loss=1000000,
                          settlement_method="Cash Call").insert()
            assert float(rec.recovery_total) == 400000 and float(rec.cedant_share) == 600000 and [float(r.amount) for r in rec.reinsurers] == [200000.0, 200000.0]
            rec.submit()
            assert rec.posting_batch
            assert _balance(roles, "claims_due_from_insurer") - base_r == Decimal("400000.000000") and abs(_balance(roles, "claims_payable_to_insured") - base_p) == Decimal("400000.000000")
            rec.cancel()
            assert _balance(roles, "claims_due_from_insurer") == base_r and _balance(roles, "claims_payable_to_insured") == base_p

            # through-account recovery feeds the account with the bordereaux; no ledger entry of its own
            thru = new_doc("Reinsurance Recovery", cedant=ced, treaty=qs.name, loss_date=date(y, 2, 10), posting_date=date.today(), currency="NGN", gross_loss=250000,
                           settlement_method="Through Account").insert(); thru.submit()
            assert not thru.posting_batch
            acct = new_doc("Reinsurance Account", cedant=ced, placement_id="x", treaty=qs.name, fill_from_treaty=1, period_start=date(y, 1, 1), period_end=date(y, 3, 31),
                           posting_date=date.today(), currency="NGN", premium=0, return_premium=0, claims_paid=0, ceding_commission_rate=0).insert()
            assert acct.placement_id == qs.name and float(acct.premium) == 1600000 and float(acct.return_premium) == 20000
            assert float(acct.claims_paid) == 300000 and float(acct.ceding_commission_rate) == 30 and len(acct.reinsurers) == 2
            assert float(acct.cedant_balance) == pytest.approx(1600000 - 20000 - 0.3 * 1580000 - 300000)
            acct.submit()
            assert acct.posting_batch
    finally:
        velora.shutdown()


def test_excess_of_loss_layers_reinstatements_and_account_by_layer(tmp_path):
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            p = _re_parties(roles)
            y = date.today().year
            ced = p["CED"].name
            settings = get_list("Broker Settings", fields=["name"], limit=1, ignore_permissions=True)[0]["name"]
            sec = get_doc("Broker Settings", settings, ignore_permissions=True); sec.reinsurer_security_enforcement = "Off"; sec.save(ignore_permissions=True)
            xl = new_doc("Reinsurance Treaty", treaty_name="Property XL", cedant=ced, treaty_type="Excess of Loss", underwriting_year=y, period_start=date(y, 1, 1), period_end=date(y, 12, 31),
                         currency="NGN", status="Placing",
                         layers=[{"layer_no": 1, "excess": 5000000, "limit": 10000000, "rate_on_line": 20, "reinstatements": "100,100"},
                                 {"layer_no": 2, "excess": 15000000, "limit": 15000000, "premium": 1500000}],
                         reinsurers=[{"reinsurer": p["RE1"].name, "layer_no": 1, "written_line": 60, "brokerage_rate": 10},
                                     {"reinsurer": p["RE2"].name, "layer_no": 1, "written_line": 40, "brokerage_rate": 10},
                                     {"reinsurer": p["RE3"].name, "layer_no": 2, "written_line": 100, "brokerage_rate": 12.5}]).insert()
            assert [float(l.premium) for l in xl.layers] == [2000000.0, 1500000.0] and float(xl.placed_percent) == 100
            xl.status = "Bound"; xl.save()

            r1 = new_doc("Reinsurance Recovery", cedant=ced, treaty=xl.name, loss_date=date(y, 2, 1), posting_date=date.today(), currency="NGN", gross_loss=20000000,
                         settlement_method="Through Account").insert(); r1.submit()
            assert float(r1.recovery_total) == 15000000 and float(r1.cedant_share) == 5000000 and float(r1.reinstatement_premium) == 2000000
            assert [(l.layer_no, float(l.recovery)) for l in r1.layers] == [(1, 10000000.0), (2, 5000000.0)]
            # the second large loss finds layer 1 already paid one limit: 20m of capacity left, so the whole 10m pays again
            r2 = new_doc("Reinsurance Recovery", cedant=ced, treaty=xl.name, loss_date=date(y, 3, 1), posting_date=date.today(), currency="NGN", gross_loss=20000000,
                         settlement_method="Through Account").insert(); r2.submit()
            assert float(r2.layers[0].recovery) == 10000000 and float(r2.layers[0].reinstatement_premium) == 2000000
            r3 = new_doc("Reinsurance Recovery", cedant=ced, treaty=xl.name, loss_date=date(y, 4, 1), posting_date=date.today(), currency="NGN", gross_loss=20000000,
                         settlement_method="Through Account").insert(); r3.submit()
            assert float(r3.layers[0].recovery) == 10000000 and float(r3.layers[0].reinstatement_premium) == 0   # reinstatements used up
            r4 = new_doc("Reinsurance Recovery", cedant=ced, treaty=xl.name, loss_date=date(y, 5, 1), posting_date=date.today(), currency="NGN", gross_loss=20000000,
                         settlement_method="Through Account").insert()
            assert float(r4.layers[0].recovery) == 0     # three limits paid: the layer is exhausted for the year

            acct = new_doc("Reinsurance Account", cedant=ced, placement_id="x", treaty=xl.name, layer_no=1, fill_from_treaty=1, instalment_premium=500000, period_start=date(y, 1, 1),
                           period_end=date(y, 6, 30), posting_date=date.today(), currency="NGN", premium=0, return_premium=0, claims_paid=0, ceding_commission_rate=0)
            acct.insert() if False else None
            from broker.velora_binding import treaty_store as S
            figs = S.account_figures_for(acct)
            assert float(figs["premium"]) == 4500000.0 and float(figs["claims_paid"]) == 30000000.0 and [r["reinsurer"] for r in figs["reinsurers"]] == [p["RE1"].name, p["RE2"].name]
    finally:
        velora.shutdown()


def test_facultative_slip_places_prices_binds_and_recovers(tmp_path):
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            p = _re_parties(roles)
            y = date.today().year
            ced = p["CED"].name
            settings = get_list("Broker Settings", fields=["name"], limit=1, ignore_permissions=True)[0]["name"]
            sec = get_doc("Broker Settings", settings, ignore_permissions=True); sec.reinsurer_security_enforcement = "Off"; sec.save(ignore_permissions=True)
            fac = new_doc("Facultative Placement", cedant=ced, insured_name="Refinery", risk_description="Refinery all risks", period_start=date(y, 1, 1), period_end=date(y, 12, 31), currency="NGN",
                          sum_insured=100000000, premium=1000000, ceded_percent=60, ceding_commission_rate=20, brokerage_rate=10, status="Quoting",
                          reinsurers=[{"reinsurer": p["RE1"].name, "written_line": 60, "brokerage_rate": 10}]).insert()
            assert float(fac.placed_percent) == 60 and float(fac.unplaced_percent) == 40 and float(fac.ceded_premium) == 360000
            fac.status = "Bound"
            with pytest.raises(Exception, match="only 60"):
                fac.save()
            fac = get_doc("Facultative Placement", fac.name, ignore_permissions=True)
            fac.append("reinsurers", {"reinsurer": p["RE2"].name, "written_line": 40, "brokerage_rate": 12.5})
            fac.status = "Bound"; fac.save()
            assert float(fac.placed_percent) == 100 and float(fac.ceded_premium) == 600000 and float(fac.brokerage_total) == 52800 and float(fac.net_due_from_cedant) == 480000
            assert [float(r.net) for r in fac.reinsurers] == [259200.0, 168000.0]
            rec = new_doc("Reinsurance Recovery", cedant=ced, fac_placement=fac.name, loss_date=date.today(), posting_date=date.today(), currency="NGN", gross_loss=10000000).insert()
            assert float(rec.recovery_total) == 6000000 and [float(r.amount) for r in rec.reinsurers] == [3600000.0, 2400000.0]
            rec.submit()
            assert rec.posting_batch
            with pytest.raises(Exception):   # both sources, or neither, is refused
                new_doc("Reinsurance Recovery", cedant=ced, fac_placement=fac.name, treaty="TRT-X", loss_date=date.today(), posting_date=date.today(), currency="NGN", gross_loss=1).insert()
            outs = _run_every_report()
            assert {"Treaty Register", "Placement Status", "Reinsurer Exposure", "Recoveries Outstanding", "Treaty Performance", "Layer Capacity", "Reinsurance Premium Register",
                    "Reinsurer Account Balances", "Reinsurance Brokerage Income", "Treaty Renewal Diary", "Reinsurer Security Expiry"} <= set(outs)
            reg = [r.values for r in outs["Reinsurance Premium Register"].rows if r.type == "data"]
            assert any(x["kind"] == "Facultative" and float(x["ceded_premium"]) == 600000 for x in reg)
            inc = [r.values for r in outs["Reinsurance Brokerage Income"].rows if r.type == "data"]
            assert any(x["source"] == "Slip" and float(x["brokerage"]) == 52800 for x in inc)
            exp = [r.values for r in outs["Reinsurer Exposure"].rows if r.type == "data"]
            assert any(x["reinsurer"] == p["RE1"].name and float(x["sum_reinsured"]) == 36000000 for x in exp)
            due = [r.values for r in outs["Recoveries Outstanding"].rows if r.type == "data"]
            assert sum(float(x["outstanding"]) for x in due) == 6000000
    finally:
        velora.shutdown()


def test_co_insured_claim_splits_by_share_with_one_settlement_per_insurer(tmp_path):
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            # two leads is refused; none flagged defaults to the largest share; the lead flag is kept
            with pytest.raises(Exception):
                _policy(parties, insurers=[{"insurer": parties["AXA"].name, "proportion": 60, "commission_rate": 10, "is_lead": 1},
                                           {"insurer": parties["LEAD"].name, "proportion": 40, "commission_rate": 12.5, "is_lead": 1}])
            pol = _policy(parties, insurers=[{"insurer": parties["AXA"].name, "proportion": 60, "commission_rate": 10, "insurer_policy_no": "AX-77"},
                                             {"insurer": parties["LEAD"].name, "proportion": 40, "commission_rate": 12.5, "is_lead": 1}])
            assert [int(r.is_lead) for r in pol.insurers] == [0, 1]
            new_doc("Debit Note", policy=pol.name, posting_date=date.today()).insert().submit()
            claim = new_doc("Claim", policy=pol.name, loss_date=date.today(), notified_date=date.today(), claimed_amount=1000000).insert()
            assert claim.insurer == parties["LEAD"].name                          # the lead insurer leads the claim
            rows = {r.insurer: r for r in claim.insurer_shares}
            assert float(rows[parties["AXA"].name].claimed_share) == 600000 and float(rows[parties["LEAD"].name].claimed_share) == 400000
            claim.status, claim.assessed_amount, claim.create_settlements = "Assessed", 800000, 1
            claim.save()
            c = get_doc("Claim", claim.name, ignore_permissions=True)
            assert float(c.outstanding_amount) == 800000 and not c.create_settlements
            notes = {n["insurer"]: n for n in get_list("Claim Settlement Note", filters={"claim": claim.name}, fields=["name", "insurer", "amount", "docstatus"], ignore_permissions=True)}
            assert float(notes[parties["AXA"].name]["amount"]) == 480000 and float(notes[parties["LEAD"].name]["amount"]) == 320000
            # an insurer cannot be asked to pay more than its own share
            with pytest.raises(Exception):
                new_doc("Claim Settlement Note", claim=claim.name, insurer=parties["LEAD"].name, amount=400000, posting_date=date.today()).insert()
            get_doc("Claim Settlement Note", notes[parties["AXA"].name]["name"]).submit()
            c = get_doc("Claim", claim.name, ignore_permissions=True)
            by = {r.insurer: r for r in c.insurer_shares}
            assert c.status == "Part Settled" and by[parties["AXA"].name].share_status == "Settled" and float(by[parties["LEAD"].name].outstanding) == 320000
            assert _balance(roles, "claims_due_from_insurer") == Decimal("480000.000000")
            # the other insurer repudiates its share: the claim closes on what AXA has paid
            for r in c.insurer_shares:
                if r.insurer == parties["LEAD"].name:
                    r.repudiated = 1
            c.save()
            c = get_doc("Claim", claim.name, ignore_permissions=True)
            assert float(c.outstanding_amount) == 0
            assert {r.insurer: r.share_status for r in c.insurer_shares}[parties["LEAD"].name] == "Repudiated"
    finally:
        velora.shutdown()


def test_return_reverses_the_debit_note_for_the_unexpired_premium_per_insurer_and_co_broker(tmp_path):
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            today = date.today()
            dn = new_doc("Debit Note", insured=parties["insured"].name, posting_date=today, policy_start=today, policy_end=today + timedelta(days=99),
                         jurisdiction="NG", class_code="motor", currency="NGN", gross_premium=1000000, lead_share_pct=60,
                         admin_fee_rate=10, deduct_admin_fee=1,
                         insurers=[{"insurer": parties["AXA"].name, "proportion": 60, "commission_rate": 15},
                                   {"insurer": parties["LEAD"].name, "proportion": 40, "commission_rate": 10}],
                         co_brokers=[{"co_broker": parties["BRK"].name, "proportion": 100}]).insert()
            dn.submit()
            assert len(get_list("Credit Note", filters={"debit_note": dn.name, "kind": "Premium"}, ignore_permissions=True)) == 3
            deferred_before = _balance(roles, "commission_deferred")
            rp = new_doc("Return Premium", debit_note=dn.name, posting_date=today, return_mode="Pro-rata from date", effective_date=today + timedelta(days=50),
                         commission_clawback="full", reason="Cover ends part way").insert()
            assert rp.commission_clawback == "full" and float(rp.return_gross) > 0
            rp.submit()
            # the unexpired half goes back: the insured is refunded it and the same share of the deferred commission is reversed
            assert _balance(roles, "receivable_control") == Decimal("1000000.000000") - Decimal(str(rp.return_gross)).quantize(Decimal("0.000001"))
            ratio = Decimal(str(rp.return_gross)) / Decimal(1000000)
            assert abs(_balance(roles, "commission_deferred") - deferred_before * (1 - ratio)) < Decimal("0.05")
            returns = get_list("Credit Note", filters={"return_premium": rp.name}, fields=["payee", "clearing_role", "docstatus"], ignore_permissions=True)
            assert len(returns) == 3 and all(c["docstatus"] == 1 for c in returns)       # each insurer and the co-broker
            assert {c["clearing_role"] for c in returns} == {"premium_clearing", "due_to_co_brokers"}
            assert _balance(roles, "premium_clearing") == Decimal("0.000000") and _balance(roles, "due_to_co_brokers") == Decimal("0.000000")
            import importlib
            mod = importlib.import_module("broker.broker_module.report.co_broker_statement.co_broker_statement")
            summary = mod.execute({"show": "All co-brokers"})
            assert len(summary.rows) == 1 and 0 < float(summary.rows[0].values["balance"]) < float(summary.rows[0].values["credited"])
            assert float(summary.rows[0].values["debited"]) > 0                         # the return is on the co-broker's account
            full = mod.execute({"co_broker": parties["BRK"].name})
            assert len(full.rows) >= 2                                                  # credit note and return, with a running balance
            ins = importlib.import_module("broker.insurance_module.report.insurer_statement.insurer_statement").execute({"insurer": parties["AXA"].name})
            assert len(ins.rows) >= 2
            rp.cancel()
            assert all(c["docstatus"] == 2 for c in get_list("Credit Note", filters={"return_premium": rp.name}, fields=["docstatus"], ignore_permissions=True))
            assert _balance(roles, "commission_deferred") == deferred_before
    finally:
        velora.shutdown()


def test_commission_kept_by_default_only_the_unexpired_net_premium_goes_back(tmp_path):
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            today = date.today()
            def note():
                dn = new_doc("Debit Note", insured=parties["insured"].name, posting_date=today, policy_start=today, policy_end=today + timedelta(days=100),
                             jurisdiction="NG", class_code="motor", currency="NGN", gross_premium=1000000, lead_share_pct=60, admin_fee_rate=10, deduct_admin_fee=1,
                             insurers=[{"insurer": parties["AXA"].name, "proportion": 60, "commission_rate": 15},
                                       {"insurer": parties["LEAD"].name, "proportion": 40, "commission_rate": 10}],
                             co_brokers=[{"co_broker": parties["BRK"].name, "proportion": 100}]).insert()
                dn.submit()
                return dn
            dn = note()
            net = sum(float(c["amount"]) for c in get_list("Credit Note", filters={"debit_note": dn.name, "clearing_role": "premium_clearing"}, fields=["amount"], ignore_permissions=True))
            deferred, co_due = _balance(roles, "commission_deferred"), _balance(roles, "due_to_co_brokers")
            rp = new_doc("Return Premium", debit_note=dn.name, posting_date=today, return_mode="Pro-rata from date", effective_date=today + timedelta(days=50),
                         reason="Cover ends part way").insert()
            assert rp.commission_clawback == "none"                                   # Broker Settings default: commission is kept
            from broker.engine.recognition import pro_rata_return
            assert Decimal(str(rp.return_gross)) == pro_rata_return(Decimal(str(net)), today, today + timedelta(days=100), today + timedelta(days=50), 2, "half_up")   # the unexpired NET premium, not the gross
            assert float(rp.commission_returned or 0) == 0
            rp.submit()
            assert _balance(roles, "commission_deferred") == deferred and _balance(roles, "due_to_co_brokers") == co_due
            returns = get_list("Credit Note", filters={"return_premium": rp.name}, fields=["clearing_role", "amount"], ignore_permissions=True)
            assert len(returns) == 2 and {c["clearing_role"] for c in returns} == {"premium_clearing"}      # each insurer, no co-broker
            assert abs(sum(float(c["amount"]) for c in returns) - float(rp.return_gross)) < 0.01
            assert _balance(roles, "premium_clearing") == Decimal("0.000000")
            # a policy can ask for the commission to come back; one return can override either
            from broker.broker_module.doctype.debit_note.debit_note import _settings
            settings = _settings()
            settings.commission_on_returns = "Return unexpired commission"; settings.save(ignore_permissions=True)
            dn2 = note()
            rp2 = new_doc("Return Premium", debit_note=dn2.name, posting_date=today, return_mode="Fixed amount", fixed_amount=100000, reason="x").insert()
            assert rp2.commission_clawback == "full" and float(rp2.commission_returned) > 0
            rp3 = new_doc("Return Premium", debit_note=dn2.name, posting_date=today, return_mode="Fixed amount", fixed_amount=100000, commission_clawback="none", reason="x").insert()
            assert rp3.commission_clawback == "none" and float(rp3.commission_returned or 0) == 0
    finally:
        velora.shutdown()


def test_receipts_are_banked_only_into_the_accounts_set_up_in_settings(tmp_path):
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            today = date.today()
            bank = _bank(new_doc("Account", account_code="1010", account_name="GTB Collections", account_group="A", account_type="BANK", allow_manual_posting=1).insert(ignore_permissions=True))
            other = new_doc("Account", account_code="1020", account_name="Other bank", account_group="A", account_type="BANK", allow_manual_posting=1).insert(ignore_permissions=True)
            r = new_doc("Premium Receipt", insured=parties["insured"].name, posting_date=today, currency="NGN", amount=1000, reference="A1").insert()
            assert r.bank_account == bank.name                                   # blank: the account set for the method
            with pytest.raises(Exception):
                new_doc("Premium Receipt", insured=parties["insured"].name, posting_date=today, currency="NGN", amount=1000, reference="A2", bank_account=other.name).insert()
            from broker.broker_module.doctype.debit_note.debit_note import _settings
            st = _settings(); st.append("receipt_accounts", {"method": "Cash", "account": other.name}); st.save(ignore_permissions=True)
            c = new_doc("Premium Receipt", insured=parties["insured"].name, posting_date=today, currency="NGN", amount=1000, reference="A3", payment_method="Cash").insert()
            assert c.bank_account == other.name                                  # the method's own account
            from broker.setup_check import checks
            assert [i for i in checks() if i["check"] == "Receiving accounts are set up"][0]["status"] == "Ready"
    finally:
        velora.shutdown()


# --- parties learned from transactions, cover days, one insurer on the form, entries shown on the Debit Note -------------

def _bare_party(name, **flags):
    return new_doc("Insurance Party", party_name=name, **flags).insert(ignore_permissions=True)


def test_party_can_be_created_bare_and_its_erp_records_follow(tmp_path):
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            bare = _bare_party("Nobody Yet Ltd")                                   # no role, no link: allowed
            assert not bare.customer and not bare.supplier
            ins = _bare_party("Prime Assurance Plc", is_insurer=1, email="old@prime.test")
            assert ins.supplier                                                    # ticking a role made the ERP Supplier
            sup = get_doc("Supplier", ins.supplier, ignore_permissions=True)
            assert sup.supplier_group == "INSURANCE" and sup.supplier_name == "Prime Assurance Plc" and sup.email == "old@prime.test"
            client = _bare_party("Okafor Stores", is_insured=1, tax_id="TIN-9")
            cust = get_doc("Customer", client.customer, ignore_permissions=True)
            assert cust.customer_group == "INSURANCE" and cust.tax_registration_number == "TIN-9"
            # party -> ERP
            p = get_doc("Insurance Party", ins.name, ignore_permissions=True); p.email, p.phone = "new@prime.test", "0803"; p.save(ignore_permissions=True)
            sup = get_doc("Supplier", ins.supplier, ignore_permissions=True)
            assert (sup.email, sup.phone) == ("new@prime.test", "0803")
            # ERP -> party
            sup.supplier_name, sup.phone = "Prime Assurance Limited", "0900"; sup.save(ignore_permissions=True)
            p = get_doc("Insurance Party", ins.name, ignore_permissions=True)
            assert (p.party_name, p.phone) == ("Prime Assurance Limited", "0900")
            c = get_doc("Customer", client.customer, ignore_permissions=True); c.disabled = 1; c.save(ignore_permissions=True)
            assert get_doc("Insurance Party", client.name, ignore_permissions=True).disabled == 1
            # a second party with the same name gets its own ERP code, not a clash
            twin = _bare_party("Prime Assurance Limited", is_insurer=1)
            assert twin.supplier != ins.supplier
    finally:
        velora.shutdown()


def test_debit_note_learns_roles_uses_the_insurer_on_the_form_and_the_days(tmp_path):
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            today = date.today()
            client, carrier, bro = _bare_party("Fresh Client"), _bare_party("Fresh Insurer"), _bare_party("Fresh Co-Broker")
            dn = new_doc("Debit Note", insured=client.name, insurer=carrier.name, commission_rate=12.5, posting_date=today, policy_start=today, tenure_days=365,
                         jurisdiction="NG", class_code="motor", currency="NGN", gross_premium=1000000, lead_share_pct=70,
                         co_brokers=[{"co_broker": bro.name, "proportion": 100}]).insert()
            assert dn.policy_end == today + timedelta(days=364)                     # days drive the end date
            assert len(dn.insurers) == 1 and dn.insurers[0].insurer == carrier.name and float(dn.insurers[0].proportion) == 100
            dn.submit()
            now = {n: get_doc("Insurance Party", p.name, ignore_permissions=True) for n, p in (("client", client), ("carrier", carrier), ("bro", bro))}
            assert now["client"].is_insured and now["client"].customer
            assert now["carrier"].is_insurer and now["carrier"].supplier
            assert now["bro"].is_co_broker and now["bro"].supplier
            notes = get_list("Credit Note", filters={"debit_note": dn.name}, fields=["payee"], ignore_permissions=True)
            assert {n["payee"] for n in notes} == {now["carrier"].supplier, now["bro"].supplier}
            # the other direction: an end date alone gives the days; days and end date that disagree are refused
            d2 = new_doc("Debit Note", insured=client.name, insurer=carrier.name, commission_rate=10, posting_date=today, policy_start=today, policy_end=today + timedelta(days=89),
                         jurisdiction="NG", class_code="motor", currency="NGN", gross_premium=500000, lead_share_pct=100).insert()
            assert d2.tenure_days == 90
            with pytest.raises(Exception):
                new_doc("Debit Note", insured=client.name, insurer=carrier.name, commission_rate=10, posting_date=today, policy_start=today, tenure_days=30, policy_end=today + timedelta(days=99),
                        jurisdiction="NG", class_code="motor", currency="NGN", gross_premium=500000, lead_share_pct=100).insert()
            # a panel is only for co-insurance; one row flagged co-insured is refused, no insurer at all is refused
            with pytest.raises(Exception):
                new_doc("Debit Note", insured=client.name, is_co_insured=1, insurers=[{"insurer": carrier.name, "proportion": 100, "commission_rate": 10}], posting_date=today,
                        policy_start=today, tenure_days=30, jurisdiction="NG", class_code="motor", currency="NGN", gross_premium=1000, lead_share_pct=100).insert()
            with pytest.raises(Exception):
                new_doc("Debit Note", insured=client.name, posting_date=today, policy_start=today, tenure_days=30, jurisdiction="NG", class_code="motor",
                        currency="NGN", gross_premium=1000, lead_share_pct=100).insert()
            two = new_doc("Debit Note", insured=client.name, is_co_insured=1, posting_date=today, policy_start=today, tenure_days=30, jurisdiction="NG", class_code="motor",
                          currency="NGN", gross_premium=1000000, lead_share_pct=100,
                          insurers=[{"insurer": carrier.name, "proportion": 70, "commission_rate": 10}, {"insurer": parties["AXA"].name, "proportion": 30, "commission_rate": 10}]).insert()
            assert two.insurer == carrier.name                                      # the body shows the lead, the larger share
    finally:
        velora.shutdown()


def test_policy_takes_one_insurer_and_days_and_the_debit_note_follows_it(tmp_path):
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            today = date.today()
            carrier = _bare_party("Policy Insurer")
            pol = new_doc("Policy", insured=parties["insured"].name, insurer=carrier.name, commission_rate=15, class_code="motor", currency="NGN", jurisdiction="NG",
                          start_date=today, tenure_days=180, sum_insured=5000000, gross_premium=800000).insert()
            assert pol.end_date == today + timedelta(days=179)
            assert len(pol.insurers) == 1 and pol.insurers[0].is_lead and float(pol.insurers[0].commission_rate) == 15
            dn = new_doc("Debit Note", policy=pol.name, posting_date=today).insert()
            assert dn.insurer == carrier.name and not dn.is_co_insured and dn.policy_end == pol.end_date and dn.tenure_days == 180
    finally:
        velora.shutdown()


def test_debit_note_shows_its_entries_and_can_raise_every_release_at_once(tmp_path):
    roles, parties = setup(tmp_path)
    try:
        with session_as(ADMIN):
            from broker.broker_module.doctype.debit_note.debit_note import _settings
            today = date.today()
            dn = new_doc("Debit Note", insured=parties["insured"].name, insurer=parties["AXA"].name, commission_rate=10, posting_date=today, policy_start=date(today.year, 1, 1), tenure_days=120,
                         jurisdiction="NG", class_code="motor", currency="NGN", gross_premium=1000000, lead_share_pct=100).insert()
            debit = sum(float(r.amount) for r in dn.accounting_entries if r.effect == "Debit")
            credit = sum(float(r.amount) for r in dn.accounting_entries if r.effect == "Credit")
            assert debit == credit > 0                                             # the entries on the form balance
            types = {r.entry_type for r in dn.accounting_entries}
            assert {"Gross Premium", "Net Premium (due to insurer)", "Deferred Commission"} <= types
            assert all(r.account for r in dn.accounting_entries)                  # every line names its pre-set account
            assert abs(sum(float(r.commission) for r in dn.release_schedule) - float(dn.commission_total)) < 0.01
            dn.submit()
            assert _balance(roles, "commission_income") == Decimal("0.000000")     # nothing released yet: it falls due over the cover
            st = _settings(); st.release_in_advance = 1; st.save(ignore_permissions=True)
            d2 = new_doc("Debit Note", insured=parties["insured"].name, insurer=parties["AXA"].name, commission_rate=10, posting_date=today, policy_start=date(today.year, 1, 1), tenure_days=120,
                         jurisdiction="NG", class_code="motor", currency="NGN", gross_premium=1000000, lead_share_pct=100).insert()
            d2.submit()
            lines = [l for r in get_list("Commission Release", filters={"debit_note": d2.name}, fields=["name"], ignore_permissions=True)
                     for l in get_doc("Commission Release", r["name"], ignore_permissions=True).lines]
            assert lines and all(l.status == "Posted" for l in lines)             # every release entry raised now, each on its own date
            assert abs(abs(float(_balance(roles, "commission_income"))) - float(d2.commission_total)) < 0.01
            # a release dated in a year that is not open yet is left for the daily job
            d3 = new_doc("Debit Note", insured=parties["insured"].name, insurer=parties["AXA"].name, commission_rate=10, posting_date=today, policy_start=date(today.year, 12, 1), tenure_days=90,
                         jurisdiction="NG", class_code="motor", currency="NGN", gross_premium=1000000, lead_share_pct=100).insert()
            d3.submit()
            states = {l.status for r in get_list("Commission Release", filters={"debit_note": d3.name}, fields=["name"], ignore_permissions=True)
                      for l in get_doc("Commission Release", r["name"], ignore_permissions=True).lines}
            assert states == {"Posted", "Pending"}
    finally:
        velora.shutdown()
