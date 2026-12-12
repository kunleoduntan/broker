"""Print formats shipped with the Broker app. They are added once and never overwritten, so a company can edit its own copy."""
from __future__ import annotations

CSS = ("<style>.bk h1{margin:0 0 4px;color:var(--brand,#1d4e89)}.bk h2{color:var(--brand,#1d4e89);font-size:15px}.bk .sub{color:#555;margin:0 0 14px}.bk .draft{border:2px solid #b3261e;color:#b3261e;padding:6px 10px;display:inline-block;margin:8px 0;font-weight:bold}"
       ".bk .num{text-align:right}.bk .note{color:#555;font-size:12px;margin-top:18px}.bk .total td,.bk .total th{font-weight:bold;background:#f6f7f9}</style>")


def row(label, expr, cond=None):
    r = f"<tr><th>{label}</th><td>{expr}</td></tr>"
    return "{% if " + cond + " %}" + r + "{% endif %}" if cond else r


POLICY_SCHEDULE = CSS + """<div class="bk"><h1>Policy Schedule</h1><p class="sub">Policy {{ doc.name }}</p>
{% if doc.status == 'Draft' %}<div class="draft">DRAFT: this cover is not yet in force</div>{% endif %}
{% if doc.status == 'Cancelled' %}<div class="draft">CANCELLED</div>{% endif %}
<table class="vp-head"><tbody>
<tr><th>Insured</th><td>{{ doc.insured_name }}</td></tr>
<tr><th>Class of business</th><td>{{ doc.class_name }}</td></tr>
{% if doc.insurer_policy_no %}<tr><th>Insurer's policy number</th><td>{{ doc.insurer_policy_no }}</td></tr>{% endif %}
<tr><th>Period of cover</th><td>{{ formatdate(doc.start_date) }} to {{ formatdate(doc.end_date) }}</td></tr>
{% if doc.interest %}<tr><th>Interest insured</th><td>{{ doc.interest }}</td></tr>{% endif %}
<tr><th>Sum insured</th><td>{{ fmt_money(doc.sum_insured, doc.currency) }}<br>{{ money_in_words(doc.sum_insured, doc.currency) }}</td></tr>
<tr><th>Premium</th><td>{{ fmt_money(doc.gross_premium, doc.currency) }}</td></tr>
{% if doc.deductible %}<tr><th>Deductible</th><td>{{ doc.deductible }}</td></tr>{% endif %}
{% if doc.territory %}<tr><th>Territory</th><td>{{ doc.territory }}</td></tr>{% endif %}
{% if doc.payment_terms %}<tr><th>Payment terms</th><td>{{ doc.payment_terms }}</td></tr>{% endif %}
</tbody></table>
{% if doc.risk_items %}<h2>Risk details</h2><table><thead><tr><th>Item</th><th>Description</th><th>Reference</th><th class="num">Sum insured</th></tr></thead><tbody>
{% for r in doc.risk_items %}<tr><td>{{ r.item_type }}</td><td>{{ r.description }}{% if r.location %}<br>{{ r.location }}{% endif %}</td><td>{{ r.reference_no }} {{ r.make_model }} {{ r.year }}</td><td class="num">{{ r.sum_insured|money }}</td></tr>{% endfor %}</tbody></table>{% endif %}
{% if doc.insurers %}<h2>Insurers</h2><table><thead><tr><th>Insurer</th><th class="num">Share %</th></tr></thead><tbody>
{% for i in doc.insurers %}<tr><td>{{ i.insurer_name }}</td><td class="num">{{ i.proportion }}</td></tr>{% endfor %}</tbody></table>{% endif %}
{% if doc.clauses %}<h2>Clauses and conditions</h2>{% for c in doc.clauses %}<p><b>{{ c.clause_title }}</b><br>{{ c.wording }}</p>{% endfor %}{% endif %}
<p class="note">This schedule summarises the cover placed through your broker. The insurer's policy document and its terms govern the cover.</p></div>"""

DEBIT_NOTE = CSS + """<div class="bk"><h1>Debit Note</h1><p class="sub">{{ doc.name }} &middot; {{ formatdate(doc.posting_date) }}</p>
<table class="vp-head"><tbody>
<tr><th>Insured</th><td>{{ doc.insured_name }}</td></tr>
{% if doc.policy %}<tr><th>Policy</th><td>{{ doc.policy }}</td></tr>{% endif %}
<tr><th>Class of business</th><td>{{ doc.class_name }}</td></tr>
<tr><th>Period of cover</th><td>{{ formatdate(doc.policy_start) }} to {{ formatdate(doc.policy_end) }}</td></tr>
</tbody></table>
<table><thead><tr><th>Description</th><th class="num">Amount ({{ doc.currency }})</th></tr></thead><tbody>
<tr><td>Premium</td><td class="num">{{ doc.gross_premium|money }}</td></tr>
{% if doc.admin_fee_total %}<tr><td>Administration fee</td><td class="num">{{ doc.admin_fee_total|money }}</td></tr>{% endif %}
{% if doc.tax_on_admin_fee %}<tr><td>Tax on administration fee</td><td class="num">{{ doc.tax_on_admin_fee|money }}</td></tr>{% endif %}
{% if doc.levy_total %}<tr><td>Levies</td><td class="num">{{ doc.levy_total|money }}</td></tr>{% endif %}
<tr class="total"><td>Total due</td><td class="num">{{ doc.receivable_total|money }}</td></tr></tbody></table>
<p>{{ money_in_words(doc.receivable_total, doc.currency) }}</p>
{% if doc.insurers %}<h2>Placed with</h2><table><thead><tr><th>Insurer</th><th class="num">Share %</th></tr></thead><tbody>
{% for i in doc.insurers %}<tr><td>{{ i.insurer_name }}</td><td class="num">{{ i.proportion }}</td></tr>{% endfor %}</tbody></table>{% endif %}</div>"""

CREDIT_NOTE = CSS + """<div class="bk"><h1>Credit Note</h1><p class="sub">{{ doc.name }} &middot; {{ formatdate(doc.posting_date) }}</p>
<table class="vp-head"><tbody>
<tr><th>To</th><td>{{ doc.payee_name }}</td></tr>
<tr><th>Kind</th><td>{{ 'Premium returned by you' if doc.kind == 'Return' else 'Premium due to you' }}</td></tr>
{% if doc.debit_note %}<tr><th>Debit Note</th><td>{{ doc.debit_note }}</td></tr>{% endif %}
<tr class="total"><th>Amount</th><td>{{ fmt_money(doc.amount, doc.currency) }}<br>{{ money_in_words(doc.amount, doc.currency) }}</td></tr>
</tbody></table></div>"""

CLAIM_ACK = CSS + """<div class="bk"><h1>Claim Acknowledgement</h1><p class="sub">Claim {{ doc.name }}</p>
<table class="vp-head"><tbody>
<tr><th>Insured</th><td>{{ doc.insured_name }}</td></tr><tr><th>Policy</th><td>{{ doc.policy }}</td></tr>
{% if doc.insurer_claim_no %}<tr><th>Insurer's claim number</th><td>{{ doc.insurer_claim_no }}</td></tr>{% endif %}
<tr><th>Date of loss</th><td>{{ formatdate(doc.loss_date) }}</td></tr><tr><th>Date notified</th><td>{{ formatdate(doc.notified_date) }}</td></tr>
{% if doc.cause_of_loss %}<tr><th>Cause of loss</th><td>{{ doc.cause_of_loss }}</td></tr>{% endif %}
{% if doc.loss_location %}<tr><th>Location</th><td>{{ doc.loss_location }}</td></tr>{% endif %}
<tr><th>Amount claimed</th><td>{{ doc.claimed_amount|money }}</td></tr><tr><th>Status</th><td>{{ doc.status }}</td></tr>
</tbody></table>
{% if doc.documents %}<h2>Documents</h2><table><thead><tr><th>Document</th><th>Status</th></tr></thead><tbody>
{% for d in doc.documents %}<tr><td>{{ d.document_name }}</td><td>{{ 'Received ' ~ formatdate(d.received_on) if d.received else 'Still needed' }}</td></tr>{% endfor %}</tbody></table>{% endif %}
<p class="note">We have recorded your claim and will tell you what the insurer decides. This is an acknowledgement, not a decision on cover.</p></div>"""

RENEWAL_NOTICE = CSS + """<div class="bk"><h1>Renewal Notice</h1><p class="sub">{{ doc.insured_name }} &middot; policy {{ doc.policy }} &middot; due {{ formatdate(doc.due_date) }}</p>
{% if doc.notice_text %}<div style="white-space:pre-wrap">{{ doc.notice_text }}</div>{% else %}<p>No notice has been drafted yet. Tick Draft Notice on the renewal and save.</p>{% endif %}</div>"""

PRODUCER_STATEMENT = CSS + """<div class="bk"><h1>Producer Commission Statement</h1><p class="sub">{{ doc.name }} &middot; {{ formatdate(doc.period_start) }} to {{ formatdate(doc.period_end) }}</p>
<table class="vp-head"><tbody><tr><th>Producer</th><td>{{ doc.producer_name }}</td></tr></tbody></table>
<table><thead><tr><th>Document</th><th>Date</th><th class="num">Basis</th><th class="num">Rate %</th><th class="num">Commission</th></tr></thead><tbody>
{% for l in doc.lines %}<tr><td>{{ l.doc_type }} {{ l.document }}</td><td>{{ formatdate(l.posting_date) }}</td><td class="num">{{ l.basis_amount|money }}</td><td class="num">{{ l.rate }}</td><td class="num">{{ l.commission|money }}</td></tr>{% endfor %}
<tr class="total"><td colspan="4">Commission</td><td class="num">{{ doc.gross_commission|money }}</td></tr>
{% if doc.withholding_amount %}<tr><td colspan="4">Tax withheld ({{ doc.withholding_pct }}%)</td><td class="num">{{ doc.withholding_amount|money }}</td></tr>{% endif %}
<tr class="total"><td colspan="4">Payable to you ({{ doc.currency }})</td><td class="num">{{ doc.net_payable|money }}</td></tr></tbody></table></div>"""

RECONCILIATION = CSS + """<div class="bk"><h1>Statement Reconciliation</h1><p class="sub">{{ doc.insurer_name }} &middot; {{ formatdate(doc.from_date) }} to {{ formatdate(doc.to_date) }}{% if doc.statement_ref %} &middot; statement {{ doc.statement_ref }}{% endif %}</p>
<table><thead><tr><th>Date</th><th>Reference</th><th>Kind</th><th class="num">Statement</th><th>Result</th><th class="num">Ours</th><th class="num">Difference</th></tr></thead><tbody>
{% for l in doc.lines %}<tr><td>{{ formatdate(l.line_date) }}</td><td>{{ l.reference }}</td><td>{{ l.kind }}</td><td class="num">{{ l.amount|money }}</td><td>{{ l.result }}{% if l.comment %}<br>{{ l.comment }}{% endif %}</td><td class="num">{{ l.our_amount|money }}</td><td class="num">{{ l.difference|money }}</td></tr>{% endfor %}</tbody></table>
{% if doc.leftovers %}<h2>In our books, not on your statement</h2><table><thead><tr><th>Document</th><th>Kind</th><th>Date</th><th class="num">Amount</th></tr></thead><tbody>
{% for i in doc.leftovers %}<tr><td>{{ i.document }}</td><td>{{ i.kind }}</td><td>{{ formatdate(i.item_date) }}</td><td class="num">{{ i.amount|money }}</td></tr>{% endfor %}</tbody></table>{% endif %}
<div style="white-space:pre-wrap">{{ doc.summary }}</div></div>"""

QUOTATION = CSS + """<div class="bk"><h1>Quotation Summary</h1><p class="sub">{{ doc.insured_name }} &middot; {{ doc.class_name }} &middot; {{ formatdate(doc.start_date) }} to {{ formatdate(doc.end_date) }}</p>
{% if doc.description %}<p>{{ doc.description }}</p>{% endif %}
<p>Sum insured: {{ fmt_money(doc.sum_insured, doc.currency) }}</p>
<table><thead><tr><th>Insurer</th><th class="num">Premium ({{ doc.currency }})</th><th class="num">Excess</th><th>Valid until</th><th>Terms</th></tr></thead><tbody>
{% for q in doc.quotes %}{% if q.status in ['Quoted', 'Accepted'] %}<tr><td>{{ q.insurer_name }}</td><td class="num">{{ q.premium|money }}</td><td class="num">{{ q.excess|money }}</td><td>{{ formatdate(q.valid_until) }}</td><td>{{ q.terms }}</td></tr>{% endif %}{% endfor %}</tbody></table>
<p class="note">Premiums are for the whole risk. Compare the cover, excess and terms as well as the price.</p></div>"""

PREMIUM_RECEIPT = CSS + """<div class="bk"><h1>Premium Receipt</h1><p class="sub">{{ doc.name }} &middot; {{ formatdate(doc.posting_date) }}</p>
<table class="vp-head"><tbody>
<tr><th>Received from</th><td>{{ doc.insured_name }}</td></tr>
<tr><th>Amount received</th><td>{{ fmt_money(doc.amount, doc.currency) }}<br>{{ money_in_words(doc.amount, doc.currency) }}</td></tr>
<tr><th>Method</th><td>{{ doc.payment_method }}{% if doc.reference %} &middot; {{ doc.reference }}{% endif %}</td></tr>
</tbody></table>
{% if doc.lines %}<h2>Applied to</h2><table><thead><tr><th>Debit Note</th><th class="num">Amount ({{ doc.currency }})</th></tr></thead><tbody>
{% for l in doc.lines %}<tr><td>{{ l.debit_note }}</td><td class="num">{{ l.amount|money }}</td></tr>{% endfor %}
<tr class="total"><td>Total applied</td><td class="num">{{ doc.allocated_total|money }}</td></tr></tbody></table>{% endif %}
{% if doc.on_account %}<p>Held on account for future billing: {{ fmt_money(doc.on_account, doc.currency) }}</p>{% endif %}
<p class="note">Thank you. This receipt acknowledges money received through your broker and applied to the Debit Notes shown.</p></div>"""

FORMATS = (("Policy", "Policy Schedule", POLICY_SCHEDULE), ("Debit Note", "Debit Note", DEBIT_NOTE), ("Credit Note", "Credit Note", CREDIT_NOTE),
           ("Claim", "Claim Acknowledgement", CLAIM_ACK), ("Renewal", "Renewal Notice", RENEWAL_NOTICE), ("Producer Statement", "Producer Commission Statement", PRODUCER_STATEMENT),
           ("Insurer Reconciliation", "Statement Reconciliation", RECONCILIATION), ("Risk Submission", "Quotation Summary", QUOTATION),
           ("Premium Receipt", "Premium Receipt", PREMIUM_RECEIPT))


def install_print_formats():
    """Add each format once. A company's edited copy is never replaced."""
    from velora import printing
    have = {(f["doctype"], f["name"]) for f in printing.listing()}
    for doctype, name, template in FORMATS:
        if (doctype, name) not in have:
            printing.save({"name": name, "doctype": doctype, "template": template, "settings": {"default": True}})
