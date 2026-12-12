from datetime import date

from velora import Document, throw


class InsuranceParty(Document):
    def validate(self):
        """A party can be saved with nothing but a name. Roles and ERP links are learned from use, not demanded up front."""
        self._create_erp_records()
        owners = sum(float(o.ownership_pct or 0) for o in self.beneficial_owners or [] if o.relationship in ("Shareholder", "Beneficial Owner"))
        if owners > 100.0001:
            throw(f"Ownership adds up to {owners:g}%, which is more than 100%.")
        for table, label in (("contacts", "contact"), ("addresses", "address"), ("bank_accounts", "bank account")):
            flag = "is_default" if table == "bank_accounts" else "is_primary"
            if sum(1 for r in self.get(table) or [] if r.get(flag)) > 1:
                throw(f"Only one {label} can be marked {'default' if flag == 'is_default' else 'primary'}.")
        for ident in self.identifications or []:
            if ident.verified and not ident.verified_on:
                ident.verified_on = date.today()
            if ident.issue_date and ident.expiry_date and ident.expiry_date <= ident.issue_date:
                throw(f"{ident.id_type} {ident.id_number}: the expiry date must be after the issue date.")
        for bank in self.bank_accounts or []:
            if (self.country_of_residence or "NG") == "NG" and (bank.currency in (None, "", "NGN")) and not (bank.account_number.isdigit() and len(bank.account_number) == 10):
                throw(f"{bank.bank_name}: a Nigerian bank account number has 10 digits.")
        if self.referred_by and self.referred_by == self.name:
            throw("A party cannot refer itself.")

    def on_update(self):
        """Saved: bring the linked ERP Customer and Supplier up to date (the ERP side pulls back through broker.events)."""
        from broker.velora_binding import parties
        parties.push_to_erp(self)

    def _create_erp_records(self):
        """Ticked roles call for an ERP Customer and/or Supplier. Create and link whichever is missing, in this same save."""
        from broker.velora_binding import parties
        for side in parties.sides_needed(self):
            parties.ensure_erp(self, side)
