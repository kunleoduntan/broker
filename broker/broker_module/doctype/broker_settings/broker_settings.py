from velora import Document, throw, get_doc
from broker.core.binding.posting import PARTY_ROLES

PARTY_TRACKED = PARTY_ROLES


class BrokerSettings(Document):
    def validate(self):
        if self.get("apply_starter_accounts"):
            self.apply_starter_accounts = 0
            from broker.starter import install_starter_accounts
            report = install_starter_accounts(include_optional=bool(self.get("starter_include_optional", 1)), settings=self, save=False)
            made, reused = len(report["created"]), len(report["reused"])
            self.account_setup_note = (f"{made} account(s) created, {reused} reused, {len(report['kept'])} already mapped and left alone."
                                       + ("\n" + "\n".join(report["created"] + report["reused"]) if made or reused else ""))
        seen = set()
        for row in self.role_accounts or []:
            if row.role in seen:
                throw(f"{row.role} is mapped twice.")
            seen.add(row.role)
            account = get_doc("Account", row.account, ignore_permissions=True)
            if account.disabled or account.is_group:
                throw(f"{row.role}: choose an active posting account, not a group or a disabled one.")
            if row.role in PARTY_TRACKED and not account.requires_party:
                throw(f"{row.role} carries insureds, insurers or co-brokers, so its account must be party-tracked.")

        methods, defaults = set(), 0
        for row in self.receipt_accounts or []:
            if row.method in methods:
                throw(f"{row.method} has more than one receiving account. Keep one, and mark one account as the default for the rest.")
            methods.add(row.method)
            defaults += int(row.is_default or 0)
            account = get_doc("Account", row.account, ignore_permissions=True)
            if account.disabled or account.is_group or account.account_type not in ("BANK", "CASH"):
                throw(f"{row.method}: choose an active Bank or Cash account.")
        if defaults > 1:
            throw("Only one receiving account can be the default.")
