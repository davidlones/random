"""Build an editable ticket draft and render a validated USD invoice."""
import html
import re
import secrets
from decimal import Context, Decimal, ROUND_HALF_UP, localcontext

from render import FIELD, LINK, render, template_for


_FIELDS = {
    "Number": 80, "Business name": 160, "Contact email": 254, "Phone": 64,
    "First name": 160, "Project": 240, "Service period": 120, "Due date": 64,
    "Client name": 160, "Company": 160, "Billing address": 500,
    "Client email": 254, "Issue date": 64, "Terms": 500,
    "Project or PO number": 120, "Discount": 16, "Tax rate": 16, "Paid": 16,
    "Other payment instructions": 1000, "Service notes and agreed terms": 4000,
}
_ITEM = {"service": 240, "details": 1500, "date": 64, "qty": 16, "unit": 48, "rate": 16}
_CENT = Decimal("0.01")
_LIMIT = Decimal("999999999.99")
_INVALID = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]")


def _text(value, limit):
    if type(value) is not str or len(value) > limit or _INVALID.search(value):
        raise ValueError("Check the text and length of each entry.")
    return value.strip()


def _record(data, limits):
    if type(data) is not dict or data.keys() != limits.keys():
        raise ValueError("Check for missing or unexpected invoice fields.")
    return {key: _text(data[key], limit) for key, limit in limits.items()}


def start(ticket: dict) -> dict:
    """Copy only basic contact and service information into a zero charge draft."""
    if type(ticket) is not dict:
        raise ValueError("Select a valid service ticket.")
    reference = _text(ticket.get("requestId", ""), 64)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", reference):
        reference = secrets.token_hex(6).upper()
    name = _text(ticket.get("fullName", ""), 160)
    service = _text(ticket.get("serviceCategory", ""), 240) or "IT services"
    fields = dict.fromkeys(_FIELDS, "")
    fields.update({
        "Number": "INV-" + reference, "Business name": "SOL-37",
        "First name": name.split(maxsplit=1)[0] if name else "",
        "Client name": name, "Client email": _text(ticket.get("email", ""), 254),
        "Project": service,
    })
    item = dict(service=service, details="", date="", qty="1", unit="", rate="0.00")
    return {"fields": fields, "items": [item]}


def _number(value, maximum, places=2):
    if not re.fullmatch(rf"(?:[0-9]+|[0-9]*\.[0-9]{{1,{places}}})", value):
        raise ValueError("Check decimal places and use nonnegative numbers only.")
    amount = Decimal(value)
    if amount > maximum:
        raise ValueError("Check the amounts, quantities and tax percentage.")
    return amount


def _money(value):
    return format(value, ".2f")


def _preview(values, rows):
    for index, row in enumerate(rows, 1):
        for key, value in row.items():
            values[f"{key.title()} {index}"] = value
    return render("Web", values, item_count=len(rows))


def for_email(page: str | bytes, url: str) -> str:
    """Render an approved build result or its stored UTF-8 bytes as an unsent fragment."""
    invalid = "Use the original approved ticket invoice snapshot."
    if type(page) is bytes:
        page = page.decode("utf-8")
    if type(page) is not str or _INVALID.search(page):
        raise ValueError(invalid)

    # The table has a heading and six totals in addition to the service rows.
    count = page.count("<tr>") - 7
    template = template_for("Web", count)
    parts = FIELD.split(template.replace("__SOL_CLICK_SCOPE__", "{{scope}}"))
    # Match every literal, including the web script. Capture only text slots.
    # Qty and Unit share a cell and are separated by a single space.
    pattern = [re.escape(parts[0])]
    keys = parts[1::2]
    for key, literal in zip(keys, parts[2::2]):
        if key == "scope":
            pattern.append(r"([0-9a-f]{32})")
        elif key.startswith("Qty "):
            pattern.append(r"([0-9.]{1,16})")
        else:
            pattern.append(r"([^<]*)")
        pattern.append(re.escape(literal))
    match = re.fullmatch("".join(pattern), page)
    if not match:
        raise ValueError(invalid)

    # Re-escape through Email.html. No snapshot markup or script is copied.
    values = {LINK: url}
    for key, encoded in zip(keys, match.groups()):
        if key == "scope":
            continue
        value = html.unescape(encoded)
        if html.escape(value).replace("@", "&#64;") != encoded:
            raise ValueError(invalid)
        if values.setdefault(key, value) != value:
            raise ValueError(invalid)
    return render("Email", values, item_count=count)


def build(fields: dict, items: list) -> tuple[str, dict]:
    """Round each line and the tax to cents. Tax rate is a percentage."""
    values = _record(fields, _FIELDS)
    if not values["Number"] or not fields["Number"].isprintable():
        raise ValueError("Enter an invoice number without control characters.")
    if type(items) is not list or not 1 <= len(items) <= 20:
        raise ValueError("Include between 1 and 20 services.")

    with localcontext(Context(prec=28, rounding=ROUND_HALF_UP)):
        rows = []
        subtotal = Decimal(0)
        for item in items:
            row = _record(item, _ITEM)
            qty = _number(row["qty"], 1_000_000, 4)
            rate = _number(row["rate"], 1_000_000)
            if not row["service"] or not qty:
                raise ValueError("Enter a service and a positive quantity for every row.")
            line = (qty * rate).quantize(_CENT)
            subtotal += line
            row.update(rate=_money(rate), line=_money(line))
            rows.append(row)

        discount = _number(values["Discount"] or "0", _LIMIT)
        paid = _number(values["Paid"] or "0", _LIMIT)
        percent = _number(values["Tax rate"] or "0", 100, 4)
        if discount > subtotal:
            raise ValueError("Discount cannot exceed the subtotal.")
        taxable = subtotal - discount
        tax = (taxable * percent / 100).quantize(_CENT)
        total = taxable + tax
        if max(subtotal, total) > _LIMIT:
            raise ValueError("Reduce the invoice amount.")
        if paid > total:
            raise ValueError("Payments cannot exceed the invoice total.")
        totals = {"Subtotal": _money(subtotal), "Tax": _money(tax),
                  "Total": _money(total), "Balance": _money(total - paid)}
        values.update(totals)
        values.update({"Discount": _money(discount), "Paid": _money(paid),
                       "Tax rate": format(percent, "f")})
    return _preview(values, rows), totals
