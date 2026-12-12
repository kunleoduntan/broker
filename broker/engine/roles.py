"""Account roles the engine uses, and the readiness check the binding runs.

``finance_readiness()`` in the Velora binding calls ``missing_roles`` with the
company's role-to-ERP-item mapping. Go-live is blocked until it returns [].
"""
from __future__ import annotations

from typing import Iterable, List, Mapping

from . import legs as L
from .reinsurance import REINSURANCE_BROKERAGE
from .rules import PolicyOptions, RuleSet


def required_roles(rules: RuleSet, opts: PolicyOptions, uses_co_brokers: bool = True, uses_reinsurance: bool = True,
                   uses_claims: bool = True, uses_producers: bool = False) -> List[str]:
    roles = {L.RECEIVABLE, L.PAYABLE, L.PREMIUM_CLEARING}
    roles.add(L.COMMISSION_DEFERRED if opts.commission_recognition == "deferred" else L.COMMISSION_INCOME)
    if opts.commission_recognition == "deferred" or opts.admin_fee_recognition == "deferred":
        roles.add(L.COMMISSION_INCOME)  # target of every release
    if opts.vat_treatment == "retained_from_premium":
        roles.add(L.OUTPUT_TAX_COMMISSION)
    if uses_co_brokers:
        roles.add(L.DUE_TO_CO_BROKERS)
        roles.add(L.ADMIN_FEE_DEFERRED if opts.admin_fee_recognition == "deferred" else L.ADMIN_FEE_INCOME)
        if opts.admin_fee_recognition == "deferred":
            roles.add(L.ADMIN_FEE_INCOME)
        if opts.vat_treatment == "retained_from_premium":
            roles.add(L.OUTPUT_TAX_ADMIN_FEE)
    for code in {l.code for l in rules.levies}:
        roles.add(L.levy_payable(code))
        if any(l.code == code and l.bearer == "broker" for l in rules.levies):
            roles.add(L.levy_expense(code))
    if uses_reinsurance:
        roles.add(REINSURANCE_BROKERAGE)
    if uses_claims:
        roles.update({L.CLAIMS_DUE, L.CLAIMS_PAYABLE})
    if uses_producers:
        roles.update({L.PRODUCER_EXPENSE, L.WITHHOLDING_PAYABLE})
    return sorted(roles)


def missing_roles(role_map: Mapping[str, str], rules: RuleSet, opts: PolicyOptions, **kw) -> List[str]:
    return [r for r in required_roles(rules, opts, **kw) if not role_map.get(r)]
