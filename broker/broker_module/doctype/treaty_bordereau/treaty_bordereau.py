from decimal import Decimal

from velora import Document, throw, get_doc, get_list
from broker.engine import ValidationError
from broker.velora_binding import treaties as T
from broker.velora_binding.documents import _d


class TreatyBordereau(Document):
    def validate(self):
        if self.period_end < self.period_start:
            throw("Period end is before period start.")
        treaty = get_doc("Reinsurance Treaty", self.treaty, ignore_permissions=True)
        self.cedant = treaty.cedant
        tp = tcp = tcr = tpd = tcpd = tos = Decimal(0)
        try:
            for line in self.lines:
                fig = T.bordereau_line_figures(treaty, line)
                line.cession_percent, line.ceded_premium = float(fig["cession_percent"]), float(fig["ceded_premium"])
                line.ceded_return, line.ceded_paid = float(fig["ceded_return"]), float(fig["ceded_paid"])
                tp += _d(line.premium, "premium"); tcp += fig["ceded_premium"]; tcr += fig["ceded_return"]
                tpd += _d(line.paid, "paid"); tcpd += fig["ceded_paid"]; tos += _d(line.outstanding, "outstanding")
        except ValidationError as exc:
            throw(str(exc))
        self.total_premium, self.total_ceded_premium, self.total_ceded_return = float(tp), float(tcp), float(tcr)
        self.total_paid, self.total_ceded_paid, self.total_outstanding = float(tpd), float(tcpd), float(tos)
        if self.status == "Final":
            if not self.lines:
                throw("A final bordereau needs at least one line.")
            for o in get_list("Treaty Bordereau", filters={"treaty": self.treaty, "kind": self.kind, "status": "Final"},
                              fields=["name", "period_start", "period_end"], limit=10000, ignore_permissions=True):
                if o["name"] != self.name and self.period_start <= o["period_end"] and self.period_end >= o["period_start"]:
                    throw(f"{o['name']} is already final for an overlapping period ({o['period_start']} to {o['period_end']}).")
