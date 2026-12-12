from datetime import date

from velora import Document, throw
from broker.engine import ValidationError, deposit_adjustment, sliding_scale_rate
from broker.velora_binding import treaties as T, treaty_store as S
from broker.velora_binding.documents import _d


class ReinsuranceTreaty(Document):
    def validate(self):
        S.note_role(self.cedant, "is_cedant", "cedant")
        try:
            T.check_treaty_terms(self)
            if self.treaty_type == "Excess of Loss":
                for row in self.layers:
                    row.premium = float(T.layer_premium(row))
            if self.use_sliding_scale:
                sliding_scale_rate(_d(self.provisional_loss_ratio, "provisional loss ratio"), _d(self.ceding_commission_rate, "ceding commission"),
                                   _d(self.provisional_loss_ratio, "provisional loss ratio"), _d(self.slide, "slide"),
                                   _d(self.min_commission, "minimum commission"), _d(self.max_commission, "maximum commission"))
            if self.treaty_type in ("Excess of Loss", "Stop Loss") and _d(self.rate_percent, "rate") > 0:
                adjusted, _ = deposit_adjustment(_d(self.rate_percent, "rate"), _d(self.estimated_subject_premium, "subject premium"),
                                                 _d(self.deposit_premium, "deposit premium"), _d(self.minimum_premium, "minimum premium"))
                self.adjusted_premium = float(adjusted)
            for row in self.reinsurers:
                S.note_role(row.reinsurer, "is_reinsurer", "reinsurer")
                if row.brokerage_rate in (None, "") and self.brokerage_rate is not None:
                    row.brokerage_rate = self.brokerage_rate
            placed = T.sign_panel(self.reinsurers)
        except ValidationError as exc:
            throw(str(exc))
        pp = T.placed_percent(self, placed)
        self.placed_percent, self.unplaced_percent = float(pp), float(100 - pp)
        binding = self.status == "Bound"
        S.check_panel_security(self, date.today(), binding)
        if binding and pp < 100 and not self.allow_part_placement:
            throw(f"Cannot bind: only {pp}% is placed. Place the rest, or tick Allow Binding Before Fully Placed.")
