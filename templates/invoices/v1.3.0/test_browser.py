"""Run with python3 -B test_browser.py. All requests terminate in the route handler."""
import json
import os
import re
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright
from render import FIELD, render

SOL = "https://sol.system42.one"
API = SOL + "/unified-clock/esp/api/messages"
PAY = "https://www.paypal.com/donate/?business=6FTJ4V47X4G8N&no_recurring=0&currency_code=USD&source=qr"
URL = SOL + "/.unlisted/sites/private-path/invoice?secret=hidden#fragment"
ROOT = Path(__file__).resolve().parent
ROWS = "JSON.parse(sessionStorage.getItem('sol37.paypalClicks') || '[]')"
FIELDS = dict.fromkeys(FIELD.findall((ROOT / "Web.html").read_text()), "PRIVATE" + "x"*90)


def test_browser(browser):
    html = render("Web", FIELDS)
    assert html != render("Web", FIELDS) and not FIELD.search(html)
    assert "__SOL_CLICK_SCOPE__" not in html
    requests, errors, logs = [], [], []
    status, reply = 503, {"accepted": True, "submissionId": "mock-123"}
    pages = {URL.split("#")[0]: html, SOL + "/.unlisted/file-share/second": render("Web", FIELDS),
             "https://sol.system42.one.invalid/example": html, SOL + "/blocked": html}

    def intercept(route):
        req = route.request
        requests.append((req.url, req.method, req.all_headers(), req.post_data))
        if req.url == API:
            route.fulfill(status=status, content_type="application/json", body=json.dumps(reply))
        elif req.url in pages:
            headers = {"Content-Security-Policy": "script-src 'none'"} if req.url.endswith("/blocked") else {}
            route.fulfill(content_type="text/html", body=pages[req.url], headers=headers)
        elif req.url in (PAY, SOL + "/services"):
            route.fulfill(content_type="text/html", body="Mock destination")
        else:
            errors.append(req.url)
            route.abort()

    ctx = browser.new_context(service_workers="block", is_mobile=True, has_touch=True,
                              viewport={"width": 320, "height": 640})
    ctx.route("**/*", intercept)
    ctx.add_cookies([{"name": "dummy", "value": "PRIVATE", "url": SOL}])
    page = ctx.new_page()
    page.set_default_timeout(5000)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: logs.append(m.text) if m.type == "info" else None)
    donate = page.locator("#sol-donate")

    def posts():
        return [r for r in requests if r[1] == "POST"]

    def navigate(action):
        action()
        page.wait_for_url(PAY)
        assert page.url == PAY and "referer" not in [r for r in requests if r[0] == PAY][-1][2]

    def stay():
        # Allow the anchor listener to run first, then retain the page to inspect receipts.
        page.evaluate("""() => {
          document.addEventListener('click', e => e.preventDefault());
          const send = window.fetch;
          window.fetch = (url, opts) => {
            try { window.snapshot = [opts, sessionStorage.getItem('sol37.paypalClicks')]; } catch {}
            return send(url, opts);
          };
        }""")

    page.goto(URL)
    assert page.locator('a[href*="paypal.com"]').count() == 1
    assert donate.get_attribute("href") == PAY and set(donate.get_attribute("rel").split()) == {"noreferrer", "noopener"}
    assert page.locator('meta[name="referrer"]').get_attribute("content") == "no-referrer"
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert donate.bounding_box()["height"] >= 44 and not posts()
    stay()
    donate.evaluate("a => a.click()")
    assert not posts()
    donate.tap()
    page.wait_for_function(ROWS + ".at(-1)?.status === 'accepted'")
    opts, pending = page.evaluate("snapshot")
    row = page.evaluate(ROWS)[0]
    assert row["receipt"] == "mock-123" and json.loads(pending)[0]["status"] == "pending"
    assert opts["keepalive"] and opts["mode"] == "same-origin" and opts["credentials"] == "omit"
    assert opts["redirect"] == "error" and opts["referrerPolicy"] == "strict-origin"
    assert logs == [f"PayPal click {row['ref']} unverified"]
    assert page.evaluate("localStorage.length === 0 && sessionStorage.length === 1")
    assert not re.search("PRIVATE|secret|private-path|https", page.evaluate("JSON.stringify(sessionStorage)"))
    page.reload()
    navigate(lambda: donate.press("Enter"))
    assert len(posts()) == 1

    page.goto(SOL + "/.unlisted/file-share/second")
    navigate(donate.click)
    assert len(posts()) == 2
    page.goto(URL)
    stay()
    for number, (status, reply, expected) in enumerate([
        (200, {"accepted": False}, "failed"), (200, {}, "unknown"),
        (502, {"accepted": True, "delivery": {"status": "rejected"}}, "accepted-rejected"),
        (202, {"accepted": True, "delivery": {"status": "pending"}}, "accepted"),
        (429, {"error": "rate_limited"}, "failed"),
        (201, {"accepted": True, "delivery": {"status": "acknowledged",
          "firmwareAck": {"type": "ack", "ok": True, "id": "cmd-123"}}}, "firmware-ack")
    ], 3):
        page.evaluate("() => { const t = Date.now()+5000; Date.now = () => t }")
        donate.press("Enter")
        page.wait_for_function(ROWS + f".at(-1)?.status === '{expected}'")
        assert len(posts()) == number

    page.evaluate("Object.defineProperty(window, 'sessionStorage', {get(){throw Error()}}); void 0")
    page.evaluate("() => { const t = Date.now()+5000; Date.now = () => t }")
    with page.expect_request(API):
        donate.click()
    donate.click()
    assert len(posts()) == 9
    for url, setup in [
        ("https://sol.system42.one.invalid/example", ""), (SOL + "/blocked", ""),
        (URL, "Object.defineProperty(navigator, 'onLine', {value:false})"),
        (URL, "crypto.getRandomValues = () => { throw Error() }"),
        (URL, "window.fetch = () => { throw Error() }")
    ]:
        page.goto(url)
        if setup:
            page.evaluate("() => { Date.now = () => 2100000000000; " + setup + " }")
        navigate(donate.click)
    page.goto(URL)
    page.locator('a[href$="/services"]').click()
    page.wait_for_url(SOL + "/services")
    assert len(posts()) == 9 and not errors, errors
    refs = set()
    for url, method, headers, data in posts():
        assert url == API and headers["content-type"] == "application/json"
        assert headers["origin"] == SOL and headers.get("referer") in (None, SOL + "/")
        assert "cookie" not in headers and "PRIVATE" not in str(headers)
        body = json.loads(data)
        ref = re.fullmatch(r"PayPal click ([0-9A-F]{20}) unverified", body["message"])[1]
        assert body == dict(sender="SOL37", message=f"PayPal click {ref} unverified",
                            severity="info", duration=20, ack=False) and ref not in refs
        refs.add(ref)
    ctx.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(TMPDIR=tmp, XDG_CONFIG_HOME=tmp, XDG_RUNTIME_DIR=tmp)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(chromium_sandbox=True, executable_path=os.getenv("CHROME"),
                                         args=["--host-resolver-rules=MAP * ~NOTFOUND", "--no-proxy-server"])
            test_browser(browser)
            browser.close()
            print("Chromium offline checks passed")
            browser = pw.webkit.launch()
            test_browser(browser)
            browser.close()
            print("WebKit offline checks passed")
