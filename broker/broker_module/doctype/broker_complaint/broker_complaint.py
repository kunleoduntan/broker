from datetime import date

from velora import Document, get_list, throw
from broker.velora_binding import service as SV


def clock_days():
    rows = get_list("Broker Settings", fields=["complaint_acknowledge_days", "complaint_resolve_days"], limit=1, ignore_permissions=True)
    row = rows[0] if rows else {}
    return int(row.get("complaint_acknowledge_days") or SV.DEFAULT_ACK_DAYS), int(row.get("complaint_resolve_days") or SV.DEFAULT_RESOLVE_DAYS)


class BrokerComplaint(Document):
    def validate(self):
        facts = {k: getattr(self, k, None) for k in ("received_on", "acknowledged_on", "resolved_on", "status", "resolution", "root_cause", "complainant_satisfied",
                                                    "escalated_to_regulator", "regulator_reference", "assigned_to")}
        if self.received_on and self.received_on > date.today():
            throw("A complaint cannot be received in the future.")
        if self.acknowledged_on and self.status == "Open":
            self.status = "Acknowledged"
            facts["status"] = "Acknowledged"
        if self.escalated_to_regulator and self.status in ("Open", "Acknowledged", "Investigating"):
            self.status = "Escalated"
            facts["status"] = "Escalated"
        if self.status in SV.COMPLAINT_CLOSED and not self.resolved_on:
            self.resolved_on = date.today()
            facts["resolved_on"] = self.resolved_on
        problems = SV.check_complaint(facts)
        if problems:
            throw(" ".join(problems))
        ack_days, resolve_days = clock_days()
        clock = SV.complaint_clock(self.received_on, self.acknowledged_on, self.resolved_on, self.status, date.today(), ack_days, resolve_days)
        self.acknowledge_due, self.resolve_due, self.days_open = clock["acknowledge_due"], clock["resolve_due"], clock["days_open"]
        self.overdue = 1 if clock["resolve_overdue"] else 0
