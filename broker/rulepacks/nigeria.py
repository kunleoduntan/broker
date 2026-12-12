"""Nigeria pack: shared rules from broker.core plus broker policy defaults."""
from broker.core.rulepacks.nigeria import nigeria_rules, NG  # noqa

from ..engine.policy import PolicyOptions


def nigeria_options() -> PolicyOptions:
    return PolicyOptions()  # deferred commission, VAT retained from premium, 2 decimals
