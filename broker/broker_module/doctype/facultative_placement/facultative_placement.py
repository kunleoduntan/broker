from datetime import date

from velora import Document, throw
from broker.engine import ValidationError
from broker.velora_binding import treaties as T, treaty_store as S
from broker.velora_binding.documents import _d


class FacultativePlacement(Document):
    def validate(self):
        S.note_role(self.cedant, "is_cedant", "cedant")
        if self.period_end < self.period_start:
            throw("Cover ends before it starts.")
        if not 0 < float(self.ceded_percent or 0) <= 100:
            throw("The share ceded must be above 0 and up to 100.")
        for row in self.reinsurers:
            S.note_role(row.reinsurer, "is_reinsurer", "reinsurer")
            if row.brokerage_rate in (None, "") and self.brokerage_rate is not None:
                row.brokerage_rate = self.brokerage_rate
        if self.policy and not self.insured_name:
            from velora import get_doc
            self.insured_name = get_doc("Policy", self.policy, ignore_permissions=True).get("insured_name")
        try:
            r = T.compute_facultative(self)
        except ValidationError as exc:
            throw(str(exc))
        f = float
        self.placed_percent, self.unplaced_percent = r["placed_percent"], r["unplaced_percent"]
        self.ceded_sum_insured, self.ceded_premium = f(r["ceded_sum_insured"]), f(r["ceded_premium"])
        self.ceding_commission, self.brokerage_total = f(r["ceding_commission"]), f(r["brokerage_total"])
        self.net_due_from_cedant = f(r["net_due_from_cedant"])
        live = r.get("row_objects", [])
        for row in self.reinsurers:
            row.premium = row.ceding_commission = row.brokerage = row.net = row.sum_reinsured = 0
        for row, fig in zip(live, r["rows"]):
            row.premium, row.ceding_commission, row.brokerage = f(fig["premium"]), f(fig["ceding_commission"]), f(fig["brokerage"])
            row.net, row.sum_reinsured = f(fig["net"]), f(fig["sum_reinsured"])
        binding = self.status == "Bound"
        S.check_panel_security(self, date.today(), binding)
        if binding and r["placed_percent"] < 100 and not self.allow_part_placement:
            throw(f"Cannot bind: only {r['placed_percent']}% is placed. Place the rest, or tick Allow Binding Before Fully Placed.")
