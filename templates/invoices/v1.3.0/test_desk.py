"""Offline integration checks for Desk and the private owner panel.

Run with python3 -B -m unittest test_desk from this directory.
The clock, Desk upstream and public registry are local stand-ins.
"""
from contextlib import closing
from hashlib import sha256
import http.client
import importlib.util
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import invoice_panel


TICKET = "SR-20261229-TEST000001"
OWNER = "Bearer synthetic-owner"
ORIGIN = "https://sol.system42.one"
PREFIX = ORIGIN + "/.unlisted/file-share/"
LOOPBACK = "127.0.0.1"


def load_service(directory):
    """Replace the share import before the service can look for installed code."""
    class PrivateShare:
        def __init__(self, server, *, token, expires_at):
            self.url = PREFIX + token + "/"
            self.path = directory / token
            self.path.write_text(json.dumps(dict(port=server.server_port,
                                                 key=server.token, expires=expires_at)))

        def revoke(self):
            self.path.unlink(missing_ok=True)

    spec = importlib.util.spec_from_file_location(
        "offline_desk", Path(__file__).with_name("desk_service.py"))
    service = importlib.util.module_from_spec(spec)
    modules = dict(public_share=SimpleNamespace(PublicShare=PrivateShare),
                   publish=SimpleNamespace(SHARE=directory, refresh=None))
    with patch.dict(sys.modules, modules), patch.object(sys, "path", sys.path.copy()):
        spec.loader.exec_module(service)
    return service


class DeskTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(dir=".")
        self.addCleanup(tmp.cleanup)
        # Keep the AF_UNIX address short even in deep checkout paths.
        home = Path(tmp.name).resolve().relative_to(Path.cwd())
        self.folder = home / ".local/state/sol37-invoices"
        self.folder.mkdir(parents=True)
        self.public = home / "registry"
        self.public.mkdir(mode=0o700)
        paths = patch.object(invoice_panel, "Path", SimpleNamespace(home=lambda: home))
        paths.start()
        self.addCleanup(paths.stop)
        self.now = 1800000000
        self.ticket = dict(requestId=TICKET, fullName="Avery Example", updatedAt="version1",
                           email="avery@example.invalid", serviceCategory="Setup",
                           internalNotes="private fixture")
        self.calls = []
        self.ticket_status = 200
        service = self.service = load_service(self.public)
        service.ROOT = self.folder
        service.time = SimpleNamespace(time=lambda: self.now)
        service.http = SimpleNamespace(client=SimpleNamespace(
            HTTPConnection=self.upstream, HTTPException=http.client.HTTPException))
        self.pages = service.ThreadingHTTPServer((LOOPBACK, 0), service.Snapshot)
        self.admin = service.ThreadingHTTPServer((LOOPBACK, 0), service.Admin)
        owner = service.ThreadingUnixStreamServer(str(self.folder / "owner.sock"), service.Admin)
        self.servers = self.pages, self.admin, owner
        self.open_registry()
        self.addCleanup(lambda: self.registry.db.close())
        for server in self.servers:
            self.addCleanup(server.server_close)
            thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
            thread.start()
            self.addCleanup(thread.join)
            self.addCleanup(server.shutdown)

    def open_registry(self):
        self.registry = self.service.Registry(self.pages.server_port, self.folder)
        for server in self.servers:
            server.registry = self.registry

    def restart(self, *, clean=True):
        if clean:
            self.registry.close()
        else:
            self.registry.db.close()
        self.open_registry()

    def upstream(self, host, port, timeout):
        """Exercise desk() including its status mapping without any outbound connection."""
        response = SimpleNamespace()

        def request(method, path, headers):
            auth = headers["Authorization"]
            self.calls.append((method, path, headers))
            if path == "/api/service-requests/admin/config":
                response.status = 401 if auth == "Bearer unknown" else 200
                role = "owner" if auth in {OWNER, "Bearer second", "Bearer no-it"} else "guest"
                data = dict(operator=dict(role=role), capabilities=dict(it=auth != "Bearer no-it"))
            elif path == "/api/service-requests/admin/requests/" + TICKET:
                response.status = self.ticket_status
                data = dict(request=self.ticket)
            else:
                response.status, data = 404, {}
            response.read = lambda: json.dumps(data).encode()

        return SimpleNamespace(request=request, getresponse=lambda: response, close=lambda: None)

    def call(self, op, body=None, *, status=200, auth=OWNER, origin=ORIGIN,
             mime="application/json", panel=False):
        headers = {"Content-Type": mime}
        if panel:
            conn = invoice_panel._OwnerConnection("localhost", timeout=3)
        else:
            conn = http.client.HTTPConnection(LOOPBACK, self.admin.server_port, timeout=3)
            if auth is not None:
                headers["Authorization"] = auth
            if origin is not None:
                headers["Origin"] = origin
        if body is not None and not isinstance(body, bytes):
            body = json.dumps(body).encode()
        with closing(conn):
            conn.request("GET" if body is None else "POST", "/api/desk-invoices/" + op,
                         body, headers)
            response = conn.getresponse()
            data = json.loads(response.read())
            allowed = status if isinstance(status, tuple) else (status,)
            self.assertIn(response.status, allowed, (op, data.get("error")))
            self.assertEqual(response.getheader("Cache-Control"), "private, no-store")
            self.assertEqual(response.getheader("CDN-Cache-Control"), "no-store")
            return data

    def draft(self):
        draft = self.call("start", {"ticketId": TICKET})
        return dict(draft, ticketId=TICKET)

    def review(self, draft=None, days=2):
        draft = self.draft() if draft is None else draft
        preview = self.call("preview", draft)
        self.assertEqual(sha256(preview["html"].encode()).hexdigest(), preview["digest"])
        return dict(draft, digest=preview["digest"], days=days), preview["html"].encode()

    def publish(self, request):
        return self.call("publish", request)["share"]

    def entry(self, share):
        self.assertRegex(share["url"],
                         r"^https://sol\.system42\.one/\.unlisted/file-share/[A-Za-z0-9_-]{24,80}/$")
        return self.public / share["url"].removeprefix(PREFIX).rstrip("/")

    def check_listing(self, *shares):
        self.assertEqual(self.call("shares"), {"shares": list(shares)})
        panel = invoice_panel._load_shares()
        self.assertEqual(set(panel), {s["id"] for s in shares})
        self.assertEqual(set(self.public.iterdir()), {self.entry(s) for s in shares})
        for share in shares:
            item = panel[share["id"]]
            self.assertEqual((item.url, item.ticket, item.number, item.expires),
                             (share["url"], TICKET, share["number"], share["expires"]))

    def snapshot(self, route, status, *, suffix="", key=None, method="GET"):
        self.assertEqual(route["port"], self.pages.server_port)
        with closing(http.client.HTTPConnection(LOOPBACK, self.pages.server_port, timeout=3)) as conn:
            token = route["key"]
            header = {"X-Sol-Public-Transfer": token if key is None else key}
            conn.request(method, f"/{token}/{suffix}", headers=header)
            response = conn.getresponse()
            self.assertEqual(response.status, status)
            self.assertEqual(response.getheader("Cache-Control"), "private, no-store")
            if status == 200:
                self.assertEqual(response.getheader("Content-Type"), "text/html; charset=utf-8")
            return response.read()

    def test_owner_access(self):
        self.assertEqual(self.draft()["fields"]["Client name"], "Avery Example")
        headers = {"Authorization": OWNER, "Origin": ORIGIN}
        self.assertEqual(self.calls, [
            ("GET", "/api/service-requests/admin/config", headers),
            ("GET", "/api/service-requests/admin/requests/" + TICKET, headers)])
        for auth, status in [(None, 401), ("Basic invalid", 401), ("Bearer unknown", 401),
                             ("Bearer guest", 403), ("Bearer no-it", 403)]:
            for op in ("shares", "start", "preview", "publish", "revoke", "email"):
                with self.subTest(auth=auth, op=op):
                    self.call(op, None if op == "shares" else {}, status=status, auth=auth)
        self.assertTrue(all(path.endswith("/config") for _, path, _ in self.calls[2:]))
        self.check_listing()

    def test_origin_and_private_control(self):
        for op in ("shares", "start", "preview", "publish", "revoke", "email"):
            body = None if op == "shares" else {}
            self.call(op, body, status=403, origin=ORIGIN + ".invalid")
            if body is not None:
                self.call(op, body, status=403, origin=None)
            if op in ("start", "preview", "publish", "email"):
                self.call(op, body, status=403, panel=True)
        self.assertEqual(self.calls, [])
        self.check_listing()

    def test_ticket_availability(self):
        request, _ = self.review()
        for upstream, code in [(401, 401), (403, 403), (404, 404), (500, 503)]:
            with self.subTest(upstream=upstream):
                self.ticket_status = upstream
                self.call("publish", request, status=code)
        self.ticket_status = 200
        self.ticket["requestId"] = TICKET[:-1] + "2"
        self.call("publish", request, status=409)
        self.check_listing()

    def test_registry_unavailable_then_retry(self):
        request, _ = self.review()
        with patch.object(self.service, "PublicShare", side_effect=OSError("offline")):
            self.call("publish", request, status=503)
        self.check_listing()
        share = self.publish(request)
        self.check_listing(share)

    def test_panel_compatible_number(self):
        # Reject an unsupported number or keep every published link manageable.
        request, _ = self.review()
        existing = self.publish(request)
        draft = self.draft()
        draft["fields"]["Number"] = "TEST\t37"
        preview = self.call("preview", draft, status=(200, 400))
        expected = [existing]
        if "error" not in preview:
            request = dict(draft, days=2, digest=preview["digest"])
            result = self.call("publish", request, status=(200, 400))
            if "error" not in result:
                expected.insert(0, result["share"])
        try:
            self.check_listing(*expected)
        except ValueError as exc:
            raise self.failureException(
                f"Panel rejected the full owner list after a tab in Number ({exc})") from None

    def test_reject_invalid_requests(self):
        for body in (b"{", b" " * 131073, [], {}, {"ticketId": "../config"},
                     {"ticketId": TICKET + "\n"}, {"ticketId": 1}):
            self.call("start", body, status=400)
        self.call("start", {"ticketId": TICKET}, mime="text/plain", status=400)
        self.call("publish", status=404)
        self.call("shares", {}, status=404)
        draft = self.draft()
        for field in ({"items": []}, {"items": draft["items"] * 21},
                      {"fields": dict(draft["fields"], Total="0.01")},
                      {"items": [dict(draft["items"][0], rate="NaN")]}):
            self.call("preview", {**draft, **field}, status=400)
        self.check_listing()

    def test_stale_or_unreviewed(self):
        draft = self.draft()
        self.call("publish", dict(draft, digest="0" * 64, days=1), status=409)
        request, _ = self.review(draft)
        for days in (0, 31, True, 2.0, "2"):
            self.call("publish", dict(request, days=days), status=400)
        self.call("publish", dict(request, fields=dict(draft["fields"], Project="Edit")), status=409)
        self.call("publish", dict(request, items=[dict(draft["items"][0], rate="5")]), status=409)
        self.call("publish", request, status=409, auth="Bearer second")
        self.ticket["updatedAt"] = "version2"
        self.call("publish", request, status=409)
        request, _ = self.review()
        self.now += 900
        self.call("publish", request, status=409)
        request, _ = self.review()
        self.restart()
        self.call("publish", request, status=409)
        self.check_listing()

    def test_reviewed_content_dates_and_repeat_publish(self):
        draft = self.draft()
        self.assertNotIn("private fixture", str(draft))
        self.assertEqual(draft["items"][0]["rate"], "0.00")
        attack = "<script>bad()</script> & {{Number}}"
        draft["fields"].update({"Issue date": "2028-02-29", "Due date": "2028-03-12",
                                "Company": attack})
        row = draft["items"][0]
        row.update(qty="2", rate="7.50", date="2028-02-28")
        draft["items"].append(dict(row, service="Repair", details=attack, qty="1", rate="4.99"))
        request, html = self.review(draft, days=30)
        self.assertNotIn(attack.encode(), html)
        self.assertEqual(html.count(b"&lt;script&gt;bad()&lt;/script&gt; &amp; {{Number}}"), 2)
        for text in (b"Issued</b> &nbsp; 2028-02-29", b"Due 2028-03-12",
                     b"<br>2028-02-28</td>", b"<b>Repair</b>", b"$19.99"):
            self.assertIn(text, html)
        self.check_listing()
        share = self.publish(request)
        self.assertEqual(share["expires"], self.now + 30 * 86400)
        self.assertEqual(share["number"], draft["fields"]["Number"])
        self.assertEqual(self.publish(request), share)
        self.call("publish", dict(request, days=1), status=409)
        self.check_listing(share)
        route = json.loads(self.entry(share).read_text())
        self.assertEqual(route["expires"], share["expires"])
        self.assertEqual(self.snapshot(route, 200), html)
        self.assertEqual(self.snapshot(route, 200, suffix="index.html"), html)
        self.assertEqual(self.snapshot(route, 200, method="HEAD"), b"")
        self.snapshot(route, 404, key="")
        self.snapshot(route, 404, key="wrong")
        self.snapshot(route, 404, suffix="../config")

    def test_restart_then_revoke_from_each_dashboard(self):
        for panel in (True, False):
            with self.subTest(panel=panel):
                request, html = self.review()
                share = self.publish(request)
                path = self.entry(share)
                original = json.loads(path.read_text())
                self.restart()
                self.check_listing(share)
                self.assertEqual(self.publish(request), share)
                current = json.loads(path.read_text())
                self.snapshot(original, 404)
                self.assertEqual(self.snapshot(current, 200), html)
                if panel:
                    result = invoice_panel._request(share["id"])
                else:
                    result = self.call("revoke", {"id": share["id"]})
                self.assertEqual(result, {"ok": True})
                self.snapshot(current, 404)
                self.check_listing()
                self.restart()
                self.check_listing()
                self.call("revoke", {"id": share["id"]}, status=404)
                self.call("publish", request, status=409)
                self.check_listing()

    def test_issued_email(self):
        request, _ = self.review()
        share = self.publish(request)
        body = {"id": share["id"], "url": "https://other.invalid/"}
        html = self.call("email", body)["html"]
        self.assertEqual(html.count(share["url"]), 1)
        self.assertIn("View hosted invoice", html)
        self.assertIn(share["number"], html)
        self.assertNotIn("other.invalid", html)
        self.assertNotIn("<script", html)
        self.call("revoke", body)
        self.call("email", body, status=404)

    def test_exact_expiry(self):
        request, html = self.review(days=1)
        share = self.publish(request)
        route = json.loads(self.entry(share).read_text())
        self.now += 86400 - 1
        self.check_listing(share)
        self.assertEqual(self.snapshot(route, 200), html)
        self.now += 1
        self.snapshot(route, 404)
        self.check_listing()
        self.restart()
        self.check_listing()
        self.call("publish", request, status=409)

    def test_expired_while_stopped(self):
        request, _ = self.review(days=1)
        self.publish(request)
        self.now += 86400
        self.restart()
        self.check_listing()

    def test_external_revoke_followed_by_sweep(self):
        request, _ = self.review()
        share = self.publish(request)
        self.entry(share).unlink()
        self.registry.sweep()
        self.check_listing()
        self.restart()
        self.check_listing()

    def test_external_revoke_before_restart_without_sweep(self):
        request, _ = self.review()
        share = self.publish(request)
        path = self.entry(share)
        path.unlink()
        # A crash between registry deletion and the next sweep must not undo revocation.
        self.restart(clean=False)
        self.assertFalse(path.exists(), "Restart recreated the revoked share at the same URL")
        self.check_listing()


if __name__ == "__main__":
    unittest.main()
