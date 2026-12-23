from decimal import Decimal


def totals(invoices, month):
    """{supplier: total} of the invoices dated in this month, given as "YYYY-MM"."""
    result = {}
    for invoice in invoices:
        if invoice.date.strftime("%Y-%m") == month:
            result[invoice.supplier] = result.get(invoice.supplier, Decimal(0)) + invoice.amount
    return result
