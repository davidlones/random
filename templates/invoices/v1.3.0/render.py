"""Render locally from a private JSON object. No network requests or mail delivery."""
import argparse, html, json, re, secrets, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FIELD = re.compile(r"\{\{([^{}]+)\}\}")
LINK = "HostedInvoiceURL"
_LEGACY_LINK = "Unlisted invoice URL"
_SHARE = re.compile(r"https://sol\.system42\.one/\.unlisted/file-share/[A-Za-z0-9_-]{24,80}/")


def template_for(kind, item_count=None):
    template = (ROOT / (kind + ".html")).read_text(encoding="utf-8")
    if item_count is None:
        return template

    # Expand the three sample rows before inserting any owner text.
    rows = re.findall(r"<tr>.*?</tr>", template, re.S)[1:4]
    block = "".join(rows)
    if (not 1 <= item_count <= 20 or len(rows) != 3 or template.count(block) != 1
            or any("{{Service %d}}" % i not in row for i, row in enumerate(rows, 1))):
        raise ValueError("Check the invoice template and service count.")

    def numbered_row(index):
        def renumber(match):
            name, _ = match[1].rsplit(" ", 1)
            return "{{%s %d}}" % (name, index + 1)
        return FIELD.sub(renumber, rows[index % 2])

    return template.replace(block, "".join(map(numbered_row, range(item_count))), 1)


def render(kind, values, *, item_count=None):
    template = template_for(kind, item_count)
    if kind == "Web":
        template = template.replace("__SOL_CLICK_SCOPE__", secrets.token_hex(16))
    elif kind == "Email":
        url = values.get(LINK, values.get(_LEGACY_LINK))
        if not isinstance(url, str) or not _SHARE.fullmatch(url):
            raise ValueError("Supply an existing SOL-37 unlisted file-share URL")
        values = {**values, LINK: url}

    def substitute(match):
        key = match[1]
        if key not in values:
            raise ValueError("Missing field " + key)
        value = html.escape(str(values[key]))
        # Preserve self-contained email text through the public HTML delivery path.
        if kind == "Web":
            value = value.replace("@", "&#64;")
        return value

    return FIELD.sub(substitute, template)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=["Web","Email"])
    args = parser.parse_args()
    sys.stdout.write(render(args.kind, json.load(sys.stdin)))
