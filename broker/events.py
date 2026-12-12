"""Every document event Broker listens to, in one readable place.

hooks.py points at this module. Each handler is a short function that says what it does and
hands the real work to a named helper, so the list below is the whole map of "what happens when".

    Document            Event       What Broker does
    ------------------  ----------  --------------------------------------------------------------
    Customer            on_update   keep the Insurance Party that owns it in step
    Supplier            on_update   keep the Insurance Party that owns it in step
    Insurance Party     on_update   (own controller) keep its Customer and Supplier in step

The documents Broker owns (Debit Note, Credit Note, Premium Receipt, ...) run their own steps in
their controllers, in order, as small named methods: validate, then on_submit's numbered steps.
"""
from broker.velora_binding import parties


def customer_saved(doc):
    """An ERP Customer was edited: if an Insurance Party uses it, copy name, tax number, email, phone and disabled across."""
    parties.pull_from_erp(doc, "customer")


def supplier_saved(doc):
    """An ERP Supplier was edited: if an Insurance Party uses it, copy name, tax number, email, phone and disabled across."""
    parties.pull_from_erp(doc, "supplier")
