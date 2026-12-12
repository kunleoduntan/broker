"""Reinsurance placement and recovery rules that sit between the DocTypes and the engine.

Everything here works on plain objects (a document or a stand-in with the same
fields), so it is tested without a database.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Dict, Iterable, List, Optional, Sequence

from broker.engine import (
    FacLine, Layer, ValidationError, facultative_terms, programme_event, proportional_recovery, sign_down,
    split_by_line, stop_loss_recovery, surplus_cession,
)
from broker.engine.treaty import HUNDRED, ZERO
from .documents import _d

PROPORTIONAL = ("Quota Share", "Surplus")
SECURITY_OK_STATUS = "Approved"


# --- panels ---------------------------------------------------------------

def parse_reinstatements(text) -> List[Decimal]:
    """'100, 100' -> [100, 100]. Blank means no reinstatement."""
    if text in (None, ""):
        return []
    out = []
    for part in str(text).replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            v = Decimal(part)
        except Exception:
            raise ValidationError(f"reinstatement rates must be numbers, got {part!r}")
        if not (0 <= v <= 100):
            raise ValidationError("a reinstatement rate must be between 0 and 100")
        out.append(v)
    return out


def layer_premium(row) -> Decimal:
    """Layer premium: the amount typed, else rate on line x limit."""
    if _d(getattr(row, "premium", 0), "layer premium") > 0:
        return _d(row.premium, "layer premium")
    rol = _d(getattr(row, "rate_on_line", 0), "rate on line")
    return (_d(row.limit, "limit") * rol / HUNDRED).quantize(Decimal("0.01"))


def layers_of(treaty) -> List[Layer]:
    rows = sorted(treaty.layers or [], key=lambda r: int(r.layer_no))
    return [Layer(_d(r.excess, "excess"), _d(r.limit, "limit"), layer_premium(r), tuple(parse_reinstatements(r.reinstatements))) for r in rows]


def sign_panel(rows: Iterable) -> Dict[int, Decimal]:
    """Set ``signed_line`` on every panel row and return the placed percent for each layer.

    Rows are grouped by ``layer_no`` (0 for a treaty without layers or a line
    on the whole treaty). Declined rows carry no line.
    """
    groups: Dict[int, list] = {}
    for r in rows:
        groups.setdefault(int(getattr(r, "layer_no", 0) or 0), []).append(r)
    placed: Dict[int, Decimal] = {}
    for g, members in groups.items():
        live = [r for r in members if r.status != "Declined"]
        for r in members:
            if r.status == "Declined":
                r.signed_line = 0
        if not live:
            placed[g] = ZERO
            continue
        res = sign_down([_d(r.written_line, "written line") for r in live])
        for r, s in zip(live, res.signed):
            r.signed_line = float(s)
        placed[g] = min(HUNDRED, res.written_total)
    return placed


def placed_percent(treaty, placed: Dict[int, Decimal]) -> Decimal:
    """How much of the treaty is placed: the weakest layer for a layered treaty."""
    layers = sorted({int(r.layer_no) for r in (treaty.layers or [])})
    if layers:
        return min((placed.get(n, ZERO) for n in layers), default=ZERO)
    return placed.get(0, ZERO)


def check_treaty_terms(t) -> None:
    kind = t.treaty_type
    if t.period_end < t.period_start:
        raise ValidationError("period end is before period start")
    if kind == "Quota Share":
        if not (0 < _d(t.cession_percent, "cession percent") <= 100):
            raise ValidationError("a quota share needs a cession percent above 0 and up to 100")
    elif kind == "Surplus":
        if _d(t.retention, "retention") <= 0 or _d(t.surplus_lines, "lines") <= 0:
            raise ValidationError("a surplus treaty needs a retention and a number of lines")
    elif kind == "Excess of Loss":
        if not (t.layers or []):
            raise ValidationError("an excess of loss treaty needs at least one layer")
        numbers = [int(r.layer_no) for r in t.layers]
        if len(set(numbers)) != len(numbers) or any(n < 1 for n in numbers):
            raise ValidationError("layer numbers must be 1, 2, 3 and so on, each used once")
        layers_of(t)
        programme_event(layers_of(t), 0)   # checks the layers do not overlap
    elif kind == "Stop Loss":
        if _d(t.stop_loss_limit, "stop loss limit") <= 0:
            raise ValidationError("a stop loss needs an attachment and a limit (as percent of subject premium)")
    if kind != "Excess of Loss" and (t.layers or []):
        raise ValidationError("layers belong to an excess of loss treaty only")
    for r in t.reinsurers or []:
        n = int(r.layer_no or 0)
        if kind == "Excess of Loss" and n not in {int(x.layer_no) for x in t.layers}:
            raise ValidationError(f"{r.reinsurer}: layer {n} is not one of the treaty's layers")
        if kind != "Excess of Loss" and n != 0:
            raise ValidationError("a reinsurer's layer number is used on excess of loss treaties only; leave it at 0")
        if _d(r.written_line, "written line") <= 0:
            raise ValidationError(f"{r.reinsurer}: the written line must be above zero")
        if not (0 <= _d(r.brokerage_rate, "brokerage") <= 100):
            raise ValidationError("brokerage must be between 0 and 100")
    seen = set()
    for r in t.reinsurers or []:
        key = (r.reinsurer, int(r.layer_no or 0))
        if key in seen:
            raise ValidationError(f"{r.reinsurer} appears twice on the same panel")
        seen.add(key)


# --- security ---------------------------------------------------------------

def security_message(record: Optional[dict], today: date, mode: str, line: Decimal = ZERO) -> str:
    """Why a reinsurer should not be placed with, or empty when it is fine (or the rule is Off)."""
    if (mode or "Warn") == "Off":
        return ""
    if not record:
        return "has no Reinsurer Security record"
    if record.get("status") != SECURITY_OK_STATUS:
        return f"security status is {record.get('status')}"
    until = record.get("approved_until")
    if until and until < today:
        return f"approval expired on {until}"
    cap = _d(record.get("maximum_line") or 0, "maximum line")
    if cap and line > cap:
        return f"line {line}% is above its maximum line of {cap}%"
    return ""


def panel_security_problems(rows: Iterable, records: Dict[str, dict], today: date, mode: str) -> List[str]:
    out = []
    for r in rows:
        if r.status == "Declined":
            continue
        msg = security_message(records.get(r.reinsurer), today, mode, _d(r.signed_line, "signed line"))
        if msg:
            out.append(f"{r.reinsurer} {msg}")
    return out


# --- facultative ------------------------------------------------------------

def compute_facultative(p, precision: int = 2, mode: str = "half_up") -> dict:
    """Totals for a facultative placement and one set of figures per panel row.

    A part-placed slip is priced on the share actually placed, so the figures
    are what the broker has committed to, not what it hopes for.
    """
    rows = [r for r in (p.reinsurers or []) if r.status != "Declined"]
    placed_by = sign_panel(p.reinsurers or [])
    placed = placed_by.get(0, ZERO)
    zero = {"ceded_sum_insured": 0, "ceded_premium": 0, "ceding_commission": 0, "brokerage_total": 0, "net_due_from_cedant": 0,
            "placed_percent": float(placed), "unplaced_percent": float(HUNDRED - placed), "rows": []}
    if not rows or placed <= 0:
        return zero
    signed = [_d(r.signed_line, "signed line") for r in rows]
    from broker.engine import to_decimal
    effective = _d(p.ceded_percent, "ceded percent") * placed / HUNDRED
    from broker.engine.money import allocate
    lines = allocate(HUNDRED, signed, 4)
    terms = facultative_terms(_d(p.sum_insured, "sum insured"), _d(p.premium, "premium"), effective,
                              _d(p.ceding_commission_rate, "ceding commission"),
                              [FacLine(l, _d(r.brokerage_rate, "brokerage")) for l, r in zip(lines, rows)], precision, mode)
    out_rows = [{"premium": t.premium, "ceding_commission": t.ceding_commission, "brokerage": t.brokerage, "net": t.net,
                 "sum_reinsured": t.sum_reinsured} for t in terms.reinsurers]
    return {"ceded_sum_insured": terms.ceded_sum_insured, "ceded_premium": terms.ceded_premium, "ceding_commission": terms.ceding_commission,
            "brokerage_total": terms.brokerage_total, "net_due_from_cedant": terms.net_due_from_cedant,
            "placed_percent": float(placed), "unplaced_percent": float(HUNDRED - placed), "rows": out_rows, "row_objects": rows}


# --- recoveries ------------------------------------------------------------

def compute_recovery(rec, treaty=None, fac=None, prior_by_layer: Optional[Dict[int, Decimal]] = None) -> dict:
    """What a loss recovers, by layer and by reinsurer.

    Returns recovery_total, reinstatement_premium, cedant_share, layer rows and
    reinsurer rows. Proportional work uses the treaty's cession or the slip's
    ceded percent; excess of loss uses the layers and what each has paid.
    """
    loss = _d(rec.gross_loss, "gross loss")
    if loss <= 0:
        raise ValidationError("the gross loss must be above zero")
    layer_rows: List[dict] = []
    shares: List[dict] = []
    reinstatement = ZERO
    if fac is not None:
        placed = sign_panel(fac.reinsurers or []).get(0, ZERO)
        live = [r for r in fac.reinsurers if r.status != "Declined"]
        if not live:
            raise ValidationError("the facultative placement has no reinsurers")
        eff = _d(fac.ceded_percent, "ceded percent") * placed / HUNDRED
        res = proportional_recovery(loss, eff, [_d(r.signed_line, "signed line") for r in live])
        for r, s in zip(live, res.reinsurer_shares):
            shares.append({"reinsurer": r.reinsurer, "layer_no": 0, "amount": s})
        total, cedant = res.gross, res.cedant_share
    else:
        t = treaty
        if t is None:
            raise ValidationError("choose a treaty or a facultative placement")
        sign_panel(t.reinsurers or [])
        if t.treaty_type in PROPORTIONAL:
            if t.treaty_type == "Quota Share":
                cession = _d(t.cession_percent, "cession percent")
            else:
                si = _d(rec.risk_sum_insured, "risk sum insured")
                if si <= 0:
                    raise ValidationError("a surplus recovery needs the sum insured of the risk")
                cession = surplus_cession(si, _d(t.retention, "retention"), _d(t.surplus_lines, "lines")).cession_percent
            live = [r for r in t.reinsurers if r.status != "Declined" and int(r.layer_no or 0) == 0]
            if not live:
                raise ValidationError("the treaty has no reinsurers")
            res = proportional_recovery(loss, cession, [_d(r.signed_line, "signed line") for r in live])
            for r, s in zip(live, res.reinsurer_shares):
                shares.append({"reinsurer": r.reinsurer, "layer_no": 0, "amount": s})
            total, cedant = res.gross, res.cedant_share
        elif t.treaty_type == "Excess of Loss":
            layers = layers_of(t)
            numbers = sorted(int(r.layer_no) for r in t.layers)
            prior = [(prior_by_layer or {}).get(n, ZERO) for n in numbers]
            prog = programme_event(layers, loss, prior)
            for n, lr in zip(numbers, prog.layers):
                layer_rows.append({"layer_no": n, "loss_to_layer": lr.loss_to_layer, "recovery": lr.recovery,
                                   "reinstatement_premium": lr.reinstatement_premium})
                if lr.recovery > 0:
                    live = [r for r in t.reinsurers if r.status != "Declined" and int(r.layer_no) == n]
                    if not live:
                        raise ValidationError(f"layer {n} has no reinsurers")
                    parts = split_by_line(lr.recovery, [_d(r.signed_line, "signed line") for r in live])
                    for r, s in zip(live, parts):
                        shares.append({"reinsurer": r.reinsurer, "layer_no": n, "amount": s})
            total, cedant, reinstatement = prog.total_recovery, prog.retained_by_cedant, prog.total_reinstatement_premium
        else:  # Stop Loss
            spi = _d(t.estimated_subject_premium, "subject premium")
            total = stop_loss_recovery(spi, loss, _d(t.stop_loss_attachment, "attachment"), _d(t.stop_loss_limit, "limit"))
            cedant = loss - total
            live = [r for r in t.reinsurers if r.status != "Declined"]
            if total > 0:
                if not live:
                    raise ValidationError("the treaty has no reinsurers")
                for r, s in zip(live, split_by_line(total, [_d(r.signed_line, "signed line") for r in live])):
                    shares.append({"reinsurer": r.reinsurer, "layer_no": 0, "amount": s})
    return {"recovery_total": total, "reinstatement_premium": reinstatement, "cedant_share": cedant,
            "layers": layer_rows, "shares": shares}


# --- treaty figures for a reinsurance account -----------------------------------

def account_figures(treaty, layer_no: int, bordereaux: Sequence[dict], recoveries: Sequence[dict],
                    precision: int = 2) -> dict:
    """Premium, returns, claims and panel for one account period, from final bordereaux and recoveries.

    ``bordereaux`` rows: {kind, ceded_premium, ceded_return, ceded_paid}; ``recoveries``: {recovery_total, reinstatement_premium}.
    Proportional treaties take premium and claims from the bordereaux. Excess of loss premium is entered by hand
    on the account; only reinstatement premium and recoveries are fetched.
    """
    prem = sum((_d(b.get("ceded_premium"), "premium") for b in bordereaux if b["kind"] == "Premium"), ZERO)
    ret = sum((_d(b.get("ceded_return"), "return") for b in bordereaux if b["kind"] == "Premium"), ZERO)
    paid = sum((_d(b.get("ceded_paid"), "paid") for b in bordereaux if b["kind"] == "Claims"), ZERO)
    paid += sum((_d(r.get("recovery_total"), "recovery") for r in recoveries), ZERO)
    reinst = sum((_d(r.get("reinstatement_premium"), "reinstatement") for r in recoveries), ZERO)
    if treaty.treaty_type == "Excess of Loss":
        prem = reinst
        ret = ZERO
        rate = ZERO
    else:
        rate = _d(treaty.ceding_commission_rate, "ceding commission")
    sign_panel(treaty.reinsurers or [])
    live = [r for r in treaty.reinsurers if r.status != "Declined" and int(r.layer_no or 0) == int(layer_no or 0)]
    return {"premium": prem, "return_premium": ret, "claims_paid": paid, "ceding_commission_rate": rate,
            "reinsurers": [{"reinsurer": r.reinsurer, "signed_line": r.signed_line, "brokerage_rate": r.brokerage_rate} for r in live]}


# --- bordereau lines ---------------------------------------------------------

def bordereau_line_figures(treaty, line, precision: int = 2) -> dict:
    """Ceded share of one bordereau line under the treaty."""
    from broker.engine import proportional_cession
    out = {"ceded_premium": ZERO, "ceded_return": ZERO, "ceded_paid": ZERO, "cession_percent": ZERO}
    if treaty.treaty_type == "Quota Share":
        c = _d(treaty.cession_percent, "cession percent")
    elif treaty.treaty_type == "Surplus":
        si = _d(line.sum_insured, "sum insured")
        c = surplus_cession(si, _d(treaty.retention, "retention"), _d(treaty.surplus_lines, "lines")).cession_percent if si > 0 else ZERO
    else:   # non-proportional: the bordereau reports subject premium and losses, nothing is ceded line by line
        return out
    r = proportional_cession(_d(line.premium, "premium"), _d(line.paid, "paid"), c, 0, precision)
    out["ceded_premium"] = r.ceded_premium
    out["ceded_paid"] = r.ceded_loss
    out["ceded_return"] = proportional_cession(_d(line.return_premium, "return premium"), 0, c, 0, precision).ceded_premium
    out["cession_percent"] = c
    return out
