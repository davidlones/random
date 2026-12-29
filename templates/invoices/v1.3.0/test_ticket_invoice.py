"""Synthetic offline checks for the invoice draft and preview."""
import re
import unittest
from copy import deepcopy
from decimal import localcontext
from html.parser import HTMLParser
from pathlib import Path

from render import FIELD, render
from ticket_invoice import build, for_email, start


class InvoiceTest(unittest.TestCase):
    def setUp(self):
        self.ticket = dict(requestId="TEST-37", fullName="Alex Example",
                           serviceCategory="Setup", email="alex@example.invalid",
                           issue="private issue", internalNotes="private notes",
                           phone="private phone", address="private address")
        self.draft = start(self.ticket)
        self.fields = self.draft["fields"]
        self.row = self.draft["items"][0]

    def test_draft(self):
        self.assertEqual(set(self.draft), {"fields", "items"})
        self.assertEqual(len(self.fields), 20)
        self.assertEqual(self.fields["Number"], "INV-TEST-37")
        self.assertEqual(self.fields["First name"], "Alex")
        self.assertEqual(self.fields["Client name"], "Alex Example")
        self.assertEqual(self.fields["Client email"], self.ticket["email"])
        self.assertEqual(self.fields["Project"], "Setup")
        self.assertEqual(self.row["service"], "Setup")
        self.assertNotIn("private", str(self.draft))
        self.assertEqual(build(**start({}))[1]["Balance"], "0.00")

    def test_rows_and_scope(self):
        template = Path(__file__).with_name("Web.html").read_text(encoding="utf-8")
        scopes = set()
        for count in (1, 4, 7, 20):
            rows = [dict(self.row, service=f"Task {i}", rate="2") for i in range(count)]
            page, totals = build(self.fields, rows)
            self.assertEqual(re.findall(r"<b>Task (\d+)</b>", page), list(map(str, range(count))))
            self.assertEqual(page.count("<tr>"), count + 7)
            self.assertEqual(totals["Subtotal"], f"{2 * count}.00")
            self.assertNotIn("{{", page)
            scope, = re.findall(r'data-scope="([a-f0-9]{32})"', page)
            scopes.add(scope)
            for line in template.splitlines():
                if 'id="sol-donate"' in line or "This button opens" in line:
                    self.assertIn(line, page)
            self.assertIn('href="https://sol.system42.one/services"', page)
            self.assertEqual(page[page.index("<script"):],
                             template[template.index("<script"):].replace("__SOL_CLICK_SCOPE__", scope))
        self.assertEqual(len(scopes), 4)

    def test_escape_once(self):
        attack = """<img onerror='x'> & "x" @ {{service}} {{Number}} \\1"""
        self.fields["Company"] = attack
        self.row["details"] = attack
        before = deepcopy(self.draft)
        page, _ = build(**self.draft)
        self.assertEqual(self.draft, before)
        self.assertNotIn("<img", page)
        self.assertNotIn("@", page)
        self.assertIn("alex&#64;example.invalid", page)
        self.assertEqual(page.count("&lt;img onerror=&#x27;x&#x27;&gt; &amp; &quot;x&quot; "
                                    "&#64; {{service}} {{Number}} \\1"), 2)

    def test_round_lines_then_discount_tax_and_payment(self):
        self.fields.update({"Discount": "1", "Paid": "2.1", "Tax rate": "5"})
        rows = [dict(self.row, qty="0.5", rate="0.01") for _ in range(2)]
        rows.append(dict(self.row, rate="11.08"))
        with localcontext() as context:
            context.prec = 2
            page, totals = build(self.fields, rows)
        self.assertEqual(totals, {"Subtotal": "11.10", "Tax": "0.51",
                                  "Total": "10.61", "Balance": "8.51"})
        for amount in ("−$1.00", "−$2.10", "$8.51", "× $0.01"):
            self.assertIn(amount, page)
        self.fields["Paid"] = "10.61"
        self.assertEqual(build(self.fields, rows)[1]["Balance"], "0.00")

    def test_invalid_records(self):
        for fields in (None, {}, dict(self.fields, extra="x"), dict(self.fields, Number=" "),
                       dict(self.fields, Project=1), dict(self.fields, Company="x" * 1000)):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                build(fields, [self.row])
        for rows in ([], None, (self.row,), [self.row] * 21, [None], [{}],
                     [dict(self.row, line="1")], [dict(self.row, details="\ud800")],
                     [dict(self.row, service=" ")], [dict(self.row, unit=False)]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                build(self.fields, rows)

    def test_invalid_numbers(self):
        bad = ("-1", "NaN", "Infinity", "1e3", "0.00001", "1,000", 3, None, True, "9" * 100)
        for key in ("qty", "rate", "Discount", "Tax rate", "Paid"):
            for value in bad:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    if key in self.row:
                        build(self.fields, [dict(self.row, **{key: value})])
                    else:
                        build({**self.fields, key: value}, [self.row])
        for changes in ({"qty": "0"}, {"rate": ""}, {"rate": "1.001"},
                        {"qty": "1000000", "rate": "1000000"}):
            with self.assertRaises(ValueError):
                build(self.fields, [{**self.row, **changes}])
        for changes in ({"Tax rate": "100.01"}, {"Discount": ".01"}, {"Paid": ".01"}):
            with self.assertRaises(ValueError):
                build({**self.fields, **changes}, [self.row])
        with self.assertRaises(ValueError) as error:
            build(self.fields, [dict(self.row, qty="private")])
        self.assertNotIn("private", str(error.exception))


class Fragment(HTMLParser):
    def __init__(self, markup):
        super().__init__()
        self.tags = []
        self.text = []
        self.feed(markup)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, data):
        self.text.append(data)


class EmailTest(unittest.TestCase):
    base = "https://sol.system42.one/.unlisted/file-share/"
    url = base + "Share_01-Test-ABCdefghijklmnopqr/"
    paypal = ("https://www.paypal.com/donate/?business=6FTJ4V47X4G8N"
              "&no_recurring=0&currency_code=USD&source=qr")

    def setUp(self):
        draft = start(dict(requestId="TEST-37", fullName="Robin Example",
                           email="robin@example.invalid", serviceCategory="IT setup"))
        self.fields = draft["fields"]
        self.row = dict(draft["items"][0], qty="1.5", rate="18", unit="service hours")

    def test_snapshot_fields_items_and_links(self):
        self.fields.update({"Paid": "2", "Discount": "1", "Tax rate": "5",
                            "Service notes and agreed terms": "Keep A & B together."})
        for count in (1, 2, 3, 4, 20):
            with self.subTest(count=count):
                rows = [dict(self.row, service=f"Job {i}", details=f"Details {i}",
                             date=f"2026-12-{i+1:02d}") for i in range(count)]
                page, totals = build(self.fields, rows)
                fragment = for_email(page, self.url)
                self.assertEqual(for_email(page.encode(), self.url), fragment)
                self.assertEqual(fragment.count(self.url), 1)
                self.assertEqual(fragment.count("<tr>"), count + 7)
                self.assertEqual(fragment.count("1.5 service hours<br>× $18.00"), count)
                self.assertIn("robin@example.invalid", fragment)
                self.assertIn("Keep A &amp; B together.", fragment)
                self.assertEqual(page[page.index("<tr>"):page.index("</table>")],
                                 fragment[fragment.index("<tr>"):fragment.index("</table>")])
                self.assertIn("$" + totals["Balance"], fragment)
                self.assertNotIn("{{", fragment)
                self.assertIn("max-width:620px", fragment)
                self.assertIn("overflow-wrap:anywhere", fragment)
                self.assertIn('width="100%"', fragment)
                parsed = Fragment(fragment)
                links = [attrs["href"] for tag, attrs in parsed.tags if tag == "a"]
                self.assertEqual(links, [self.url, self.paypal, "https://sol.system42.one/services"])
                for label in ("View hosted invoice", "Donate via PayPal", "SOL-37 Services"):
                    self.assertEqual(parsed.text.count(label), 1)
                self.assertIn("This email button opens PayPal directly", fragment)
                self.assertIn("does not send a SOL-37 alert", fragment)
                self.assertIn("does not confirm payment", fragment)
                self.assertNotRegex(fragment.lower(), r"\bpaid\b|payment confirmed|data-scope|sol-donate")
                for tag, attrs in parsed.tags:
                    self.assertIn(tag, {"div", "p", "br", "b", "span", "a", "h2", "table", "tr", "td"})
                    self.assertLessEqual(set(attrs), {"style", "width", "align", "colspan", "bgcolor",
                                                      "cellspacing", "cellpadding", "rel", "href"})
                    self.assertNotRegex(attrs.get("style", ""), r"(?i)url\(|expression\(")

    def test_snapshot_text_stays_text(self):
        attack = """</a><script>alert(1)</script><img src=x onerror='1'> & " @ {{Unit 1}} &lt;"""
        self.fields["Company"] = attack
        page, _ = build(self.fields, [dict(self.row, details=attack)])
        fragment = for_email(page, self.url)
        self.assertNotIn("<script", fragment)
        self.assertNotIn("<img", fragment)
        self.assertEqual(Fragment(fragment).text.count(attack), 2)

    def test_reject_changed_markup_or_inconsistent_fields(self):
        page, _ = build(self.fields, [self.row])
        for changed in (None, b"\xff", "", page[:-20], page + "<script>bad()</script>",
                        page.replace("IT setup", "<svg onload=bad()>", 1),
                        page.replace("IT setup", "&#0;", 1),
                        page.replace("data-scope=", "data-scope=bad", 1),
                        page.replace("<div ", "<div onclick='bad()' ", 1),
                        page.replace("https://www.paypal.com", "https://example.invalid"),
                        page.replace("INV-TEST-37", "INV-OTHER", 1),
                        page.replace("$27.00", "$0.00", 1)):
            with self.assertRaises(ValueError):
                for_email(changed, self.url)

    def test_placeholder_and_legacy_json(self):
        template = Path(__file__).with_name("Email.html").read_text(encoding="utf-8")
        self.assertEqual(template.count("{{HostedInvoiceURL}}"), 1)
        self.assertNotIn("Unlisted invoice URL", template)
        values = dict.fromkeys(FIELD.findall(template), "Example")
        values["HostedInvoiceURL"] = self.url
        fragment = render("Email", values)
        self.assertIn(f'href="{self.url}">View hosted invoice</a>', fragment)
        values["Unlisted invoice URL"] = values.pop("HostedInvoiceURL")
        self.assertEqual(render("Email", values), fragment)
        values["HostedInvoiceURL"] = self.base + "z" * 32 + "/"
        self.assertNotIn(self.url, render("Email", values))
        values["HostedInvoiceURL"] = ""
        with self.assertRaises(ValueError):
            render("Email", values)

    def test_share_validation(self):
        page, _ = build(self.fields, [self.row])
        for size in (24, 80):
            url = self.base + "x" * size + "/"
            self.assertIn(f'href="{url}"', for_email(page, url))
        for url in (None, "", "{{HostedInvoiceURL}}", self.base, self.base + "x" * 23 + "/",
                    self.base + "x" * 81 + "/", self.url[:-1], self.url + "\n", self.url + "/",
                    self.url + "extra/", self.url + "#", self.url + "?query",
                    self.url.replace("https", "http"), self.url.replace(".one", ".one.evil"),
                    self.url.replace(".one", ".one:443"), self.url.replace("sol.", "test@sol."),
                    self.url.replace("Share", "%2e%2e"), self.url.replace("Share", "a/b"),
                    self.url.replace("Share", '" onclick="bad()'), self.url.replace("Share", "é")):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    for_email(page, url)
                for key in ("HostedInvoiceURL", "Unlisted invoice URL"):
                    with self.assertRaisesRegex(ValueError, "file-share"):
                        render("Email", {key: url})


if __name__ == "__main__":
    unittest.main()
