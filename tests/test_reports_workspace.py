import json, glob
from decimal import Decimal
from broker.velora_binding.reports import premium_control_rows
from broker import setup as S

ACC = {"premium_clearing": "2100", "due_to_co_brokers": "2200"}

def test_premium_control_rows():
    rows = premium_control_rows([
        {"account": "2100", "party": "AXA", "owed": "600.50"},
        {"account": "2100", "party": "ARM", "owed": "0"},
        {"account": "2200", "party": "BRK", "owed": "99.50"},
        {"account": "9999", "party": "X", "owed": "5"}], ACC)
    assert [r["payee"] for r in rows] == ["AXA", "BRK", "Total"]
    assert rows[-1]["owed"] == Decimal("700.00")

def test_empty_has_no_total():
    assert premium_control_rows([], ACC) == []

def test_workspace_within_limit_and_unique():
    w = S.workspace_widgets()
    assert len(w) <= 30 and len({x["title"] for x in w}) == len(w)
    assert all(x["route"].startswith("#/") for x in w if x["type"] == "shortcut")


def _all_groups():
    return S.group_workspaces()


def test_every_group_fits_is_unique_and_routes_are_valid():
    import re
    names = [n for n, _, _ in _all_groups()]
    assert names[0] == "Insurance" and len(set(names)) == len(names) and len(names) == 12
    for name, desc, widgets in _all_groups():
        assert desc and 0 < len(widgets) <= 30 and len({w["title"] for w in widgets}) == len(widgets), name
        for w in widgets:
            assert w["width"] in (1, 2, 3, 4)
            if w["type"] == "shortcut":
                assert re.fullmatch(r"#/(?:app/[A-Za-z0-9 _.-]+|report/[A-Za-z0-9 &'()-]+|settings/company-setup)", w["route"]), w["route"]


def test_every_shortcut_points_at_something_that_exists():
    docs = {json.load(open(f))["name"]: json.load(open(f)) for f in glob.glob("broker/broker_module/doctype/*/*.json") + glob.glob("broker/insurance_module/doctype/*/*.json")}
    reports = {json.load(open(f))["name"] for f in glob.glob("broker/broker_module/report/*/*.json") + glob.glob("broker/insurance_module/report/*/*.json")}
    for _, _, widgets in _all_groups():
        for w in widgets:
            if w["type"] == "shortcut" and w["route"].startswith("#/app/"):
                assert w["route"][6:] in docs, w["route"]
            if w["type"] == "shortcut" and w["route"].startswith("#/report/"):
                assert w["route"][9:] in reports, w["route"]
            if w["type"] in ("number", "group_by"):
                meta = docs[w["doctype"]]
                fields = {f["fieldname"] for f in meta["fields"]} | {"docstatus", "name"}
                used = set(w["filters"]) if isinstance(w["filters"], dict) else {f[0] for f in w["filters"]}
                assert used <= fields and (w["type"] != "group_by" or w["field"] in fields), w["title"]


def test_every_working_document_and_report_is_reachable_from_the_hub():
    docs = [json.load(open(f)) for f in glob.glob("broker/broker_module/doctype/*/*.json") + glob.glob("broker/insurance_module/doctype/*/*.json")]
    top = {d["name"] for d in docs if not d.get("istable")}
    reports = {json.load(open(f))["name"] for f in glob.glob("broker/broker_module/report/*/*.json") + glob.glob("broker/insurance_module/report/*/*.json")}
    routes = {w["route"] for _, _, ws in _all_groups() for w in ws if w["type"] == "shortcut"}
    assert {t for t in top if f"#/app/{t}" not in routes} == set()
    assert {r for r in reports if f"#/report/{r}" not in routes} == set()


def test_publishing_replaces_ours_and_keeps_theirs(monkeypatch):
    import sys, types
    store = {}
    mod = types.ModuleType("velora.application_workspaces")
    mod.listing = lambda: [{"scope": "company", "name": n, "id": n, "layout": l} for n, l in store.items()]
    mod.save = lambda payload, scope: store.__setitem__(payload["name"], payload["widgets"])
    monkeypatch.setitem(sys.modules, "velora.application_workspaces", mod)
    store["Insurance"] = [{"type": "shortcut", "title": "Policies", "route": "#/app/Policy", "width": 2}, {"type": "shortcut", "title": "My Own Link", "route": "#/app/Policy", "width": 2},
                          {"type": "number", "title": "Old Tile", "doctype": "Policy", "filters": {}, "width": 1}]
    S.ensure_workspace()
    titles = [w["title"] for w in store["Insurance"]]
    assert titles.count("Policies") == 1 and "My Own Link" in titles and "Old Tile" in titles and titles[0] == "Submissions awaiting quotes"
    assert set(store) >= {n for n, _, _ in _all_groups()}

def test_report_definitions_valid():
    files = glob.glob("broker/broker_module/report/*/*.json") + glob.glob("broker/insurance_module/report/*/*.json")
    assert len(files) == 44
    for f in files:
        d = json.load(open(f)); assert d["type"] == "script" and d["filters"]


def test_browser_scripts_and_reports_ship_with_the_package():
    import tomllib
    pkg = tomllib.load(open("pyproject.toml", "rb"))["tool"]["setuptools"]["package-data"]
    data = pkg.get("broker") or pkg["*"]       # nested folders (DocTypes, reports, chart packs, print formats) need the recursive form
    assert any(p.endswith("*.js") for p in data) and any(p.endswith("*.json") for p in data) and any(p.endswith("*.html") for p in data)
    assert glob.glob("broker/broker_module/doctype/*/*.js")


def test_visualisation_hub_is_valid_and_names_only_things_the_app_ships():
    import glob, json
    from broker.hub import HUBS
    try:
        from velora.app_hubs import validate_hubs
    except ImportError:
        validate_hubs = None
    docs = {json.load(open(f))["name"] for f in glob.glob("broker/broker_module/doctype/*/*.json") + glob.glob("broker/insurance_module/doctype/*/*.json")}
    reports = {json.load(open(f))["name"] for f in glob.glob("broker/broker_module/report/*/*.json") + glob.glob("broker/insurance_module/report/*/*.json")}
    for hub in HUBS:
        for g in hub["groups"]:
            assert set(g["doctypes"]) <= docs and set(g["reports"]) <= reports, g["name"]
        assert len(hub["overview"]) <= 16
    if validate_hubs:
        assert validate_hubs("broker", HUBS)
