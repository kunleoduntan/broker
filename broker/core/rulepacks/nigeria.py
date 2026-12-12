"""Nigeria rule pack (first pack, not special code).

Values come from the current app's settings and from the NIIRA 2025 text.
The caps match section 62 of that text (group life 9, motor 12.5, workmen's
compensation 15, other non-life 20, annuity 3). Confirm them against the
gazetted Act and any later NAICOM circular before go-live. They ship in
``warn`` mode so the firm decides whether a breach blocks.
"""
from datetime import date
from decimal import Decimal

from ..engine.rules import CapRule, LevyRule, RuleSet, TaxRule

NG = "NG"
START = date(2020, 1, 1)


def nigeria_rules() -> RuleSet:
    return RuleSet(
        taxes=[TaxRule(effective_from=START, code="VAT", rate=Decimal("7.5"), jurisdiction=NG)],
        levies=[LevyRule(effective_from=START, code="NAICOM", rate=Decimal("1"), basis="commission",
                         bearer="broker", jurisdiction=NG)],
        caps=[
            CapRule(effective_from=START, max_rate=Decimal("20"), mode="warn", jurisdiction=NG),
            CapRule(effective_from=START, max_rate=Decimal("12.5"), mode="warn", jurisdiction=NG, class_code="motor"),
            CapRule(effective_from=START, max_rate=Decimal("15"), mode="warn", jurisdiction=NG, class_code="workmen_comp"),
            CapRule(effective_from=START, max_rate=Decimal("9"), mode="warn", jurisdiction=NG, class_code="group_life"),
            CapRule(effective_from=START, max_rate=Decimal("3"), mode="warn", jurisdiction=NG, class_code="annuity"),
        ],
    )
