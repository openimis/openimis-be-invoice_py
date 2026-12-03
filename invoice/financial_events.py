"""
Financial events published by the invoice module.

Other modules (e.g. ledger) connect to these signals instead of binding to
invoice service internals. Receivers run inside the transaction that stores the
change: if a receiver raises, the change is rolled back. A receiver that must
never block the invoice (such as ledger posting) catches and records its own errors.
"""
from django.dispatch import Signal

# Sent once, when a generated invoice and its line items are saved.
# Keyword arguments:
#   invoice - the Invoice, with its totals saved
#   amount  - Decimal, the invoice total (invoice.amount_total)
#   user    - the core User who generated the invoice
invoice_issued = Signal()

# Sent once per invoice, when an accepted payment marks it PAID.
# Keyword arguments:
#   invoice - the Invoice, now PAID
#   payment - the PaymentInvoice that paid it
#   amount  - Decimal, the paid amount (the total of the invoice's line items)
#   date    - the payment date (payment.date_payment)
#   user    - the core User who recorded the payment
invoice_paid = Signal()
