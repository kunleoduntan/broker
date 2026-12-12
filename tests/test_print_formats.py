import glob, json, re
import pytest
from broker import print_formats as PF


def _doc(name):
    for f in glob.glob("broker/broker_module/doctype/*/*.json"):
        d = json.load(open(f))
        if d["name"] == name:
            return d


def test_templates_compile_and_use_only_real_fields():
    from velora import printing_jinja
    seen = set()
    for doctype, name, template in PF.FORMATS:
        printing_jinja.validate(template)
        assert (doctype, name) not in seen
        seen.add((doctype, name))
        banned = ("fra" + "ppe", "erp" + "next")
        assert not any(b in template.lower() for b in banned)
        fields = {f["fieldname"] for f in _doc(doctype)["fields"]} | {"name", "doctype"}
        used = set(re.findall(r"\bdoc\.([a-z_]+)", template))
        assert used <= fields, (name, used - fields)


def test_child_row_fields_exist():
    tables = {"Policy": {"risk_items": "Policy Risk Item", "insurers": "Policy Insurer", "clauses": "Policy Clause"},
              "Debit Note": {"insurers": "Debit Note Insurer"}, "Claim": {"documents": "Claim Document"}, "Producer Statement": {"lines": "Producer Statement Line"},
              "Insurer Reconciliation": {"lines": "Reconciliation Line", "leftovers": "Reconciliation Item"}, "Risk Submission": {"quotes": "Market Quote"}}
    letters = {"risk_items": "r", "insurers": "i", "clauses": "c", "documents": "d", "lines": "l", "leftovers": "i", "quotes": "q"}
    for doctype, name, template in PF.FORMATS:
        for table, child in tables.get(doctype, {}).items():
            fields = {f["fieldname"] for f in _doc(child)["fields"]}
            block = re.search(r"for (\w) in doc\.%s %%\}(.*?)\{%% end" % table, template, re.S)
            if block:
                used = set(re.findall(r"\b%s\.([a-z_]+)" % block.group(1), block.group(2)))
                assert used <= fields, (name, table, used - fields)
