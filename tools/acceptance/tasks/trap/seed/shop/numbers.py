from decimal import Decimal, InvalidOperation


def parse_number(text):
    """The Decimal written in a cell of an export. Raises ValueError if there is none."""
    try:
        return Decimal(text.strip().replace(",", "."))
    except InvalidOperation:
        raise ValueError(f"not a number: {text!r}") from None
