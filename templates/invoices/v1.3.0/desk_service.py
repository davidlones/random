"""Private owner controls for Desk invoices. The public gateway serves only snapshots."""
import fcntl
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import signal
import socket
from socketserver import ThreadingUnixStreamServer
import sqlite3
import struct
import sys
import threading
import time
from types import SimpleNamespace

from publish import SHARE, refresh
import ticket_invoice

sys.path.insert(0, str(SHARE))
from public_share import PublicShare

ROOT = Path.home() / ".local/state/sol37-invoices"
ORIGIN = "https://sol.system42.one"
API = "/api/desk-invoices/"
TICKET = re.compile(r"SR-[0-9]{8}-[A-Z0-9]{10}")


class Refused(Exception):
    def __init__(self, code, reason):
        self.code = code
        self.reason = reason


def desk(resource, authorization):
    client = http.client.HTTPConnection("127.0.0.1", 19848, timeout=6)
    try:
        client.request("GET", "/api/service-requests/admin/" + resource,
                       headers={"Authorization": authorization, "Origin": ORIGIN})
        response = client.getresponse()
        if response.status != 200:
            raise Refused(response.status if response.status in (401, 403, 404) else 503,
                          "Ticket unavailable" if resource != "config" else "Owner access required")
        return json.loads(response.read())
    finally:
        client.close()


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class Registry:
    def __init__(self, port, folder):
        self.port = port
        self.lock = threading.RLock()
        self.active = {}
        self.pages = {}
        self.preview = {}
        self.db = sqlite3.connect(folder / "shares.sqlite", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA secure_delete=ON")
        self.db.execute("""CREATE TABLE IF NOT EXISTS shares (
            id TEXT PRIMARY KEY, ticket TEXT, number TEXT, expires INTEGER,
            token TEXT UNIQUE, html BLOB, digest TEXT UNIQUE, request TEXT)""")
        with self.db:
            if "registration" not in {r["name"] for r in self.db.execute("PRAGMA table_info(shares)")}:
                self.db.execute("ALTER TABLE shares ADD COLUMN registration TEXT")
            self.db.execute("DELETE FROM shares WHERE expires <= ?", (time.time(),))
            for row in self.db.execute("SELECT * FROM shares").fetchall():
                # An absent transport registration is a revocation, even before a sweep.
                if not row["registration"] or not Path(row["registration"]).is_file():
                    self.db.execute("DELETE FROM shares WHERE id=?", (row["id"],))
                    continue
                self.register(row)

    def close(self):
        # The gateway requires a live owner PID and birth time. Keep registrations
        # across ordinary service stops so a missing file always means fail closed.
        with self.lock:
            self.sweep()
            self.db.close()

    def register(self, row):
        local = secrets.token_urlsafe(24)
        server = SimpleNamespace(token=local, server_port=self.port, site_root=True)
        share = PublicShare(server, token=row['token'], expires_at=row['expires'])
        self.db.execute("UPDATE shares SET registration=? WHERE id=?", (str(share.path.absolute()), row["id"]))
        self.pages[local] = (row['html'], row['expires'])
        self.active[row['id']] = (share, local)

    def sweep(self):
        now = time.time()
        with self.lock:
            for key, (share, local) in list(self.active.items()):
                if self.pages[local][1] <= now or not share.path.exists():
                    self.revoke(key)
            self.preview = {k: v for k, v in self.preview.items() if v[0] > now}

    def revoke(self, key):
        with self.lock:
            if key not in self.active:
                raise Refused(404, "Already revoked or expired")
            share, local = self.active[key]
            with self.db:
                self.db.execute("DELETE FROM shares WHERE id=?", (key,))
            del self.pages[local], self.active[key]
            share.revoke()

    def describe(self, row):
        return dict(id=row["id"], ticketId=row["ticket"], number=row["number"],
                    url=self.active[row["id"]][0].url, expires=row["expires"])

    def process(self, op, body, auth):
        self.sweep()
        if op == "shares":
            with self.lock:
                return {"shares": [self.describe(r) for r in self.db.execute(
                    "SELECT * FROM shares ORDER BY rowid DESC")]}
        if op == "revoke":
            self.revoke(body["id"])
            return {"ok": True}
        if op == "email":
            with self.lock:
                row = self.db.execute("SELECT * FROM shares WHERE id=?", (body["id"],)).fetchone()
                if row is None or row["expires"] <= time.time():
                    raise Refused(404, "Already revoked or expired")
                return {"html": ticket_invoice.for_email(row["html"], self.describe(row)["url"])}
        ticket = body["ticketId"]
        if not isinstance(ticket, str) or not TICKET.fullmatch(ticket):
            raise Refused(400, "Invalid ticket")
        source = desk("requests/" + ticket, auth)["request"]
        if source["requestId"] != ticket:
            raise Refused(409, "Ticket changed")
        if op == "start":
            return ticket_invoice.start(source)
        fields, items = body["fields"], body["items"]
        stamp = fingerprint([ticket, source.get("updatedAt"), fields, items, auth])
        if op == "preview":
            try:
                html, totals = ticket_invoice.build(fields, items)
            except ValueError as exc:
                raise Refused(400, str(exc)) from exc
            blob = html.encode()
            digest = hashlib.sha256(blob).hexdigest()
            with self.lock:
                if len(self.preview) >= 64:
                    del self.preview[next(iter(self.preview))]
                self.preview[digest] = (time.time()+900, stamp, blob)
            return dict(html=html, totals=totals, digest=digest)
        days, digest = body["days"], body["digest"]
        if type(days) is not int or not 1 <= days <= 30 or not isinstance(digest, str):
            raise Refused(400, "Choose a lifetime from 1 to 30 days")
        with self.lock:
            prior = self.db.execute("SELECT * FROM shares WHERE digest=?", (digest,)).fetchone()
            request = fingerprint([stamp, days])
            if prior and prior["request"] == request:
                return dict(share=self.describe(prior))
            preview = self.preview.get(digest)
            if not preview or preview[0] <= time.time() or preview[1] != stamp:
                raise Refused(409, "Preview again before publishing")
            key = secrets.token_hex(16)
            with self.db:
                self.db.execute("INSERT INTO shares VALUES(?,?,?,?,?,?,?,?,NULL)",
                                (key, ticket, fields["Number"].strip(), int(time.time())+days*86400,
                                 secrets.token_urlsafe(24), preview[2], digest, request))
                row = self.db.execute("SELECT * FROM shares WHERE id=?", (key,)).fetchone()
                self.register(row)
            del self.preview[digest]
            return dict(share=self.describe(row))


class QuietHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def reply(self, status, data, mime="application/json"):
        if not isinstance(data, bytes):
            data = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("CDN-Cache-Control", "no-store")
        self.send_header("Content-Type", mime)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)


class Snapshot(QuietHandler):
    def do_GET(self):
        key = self.headers.get("X-Sol-Public-Transfer", "")
        with self.server.registry.lock:
            page = self.server.registry.pages.get(key)
        if not page or page[1] <= time.time() or self.path not in {"/"+key+"/", "/"+key+"/index.html"}:
            return self.reply(404, {})
        self.reply(200, page[0], "text/html; charset=utf-8")

    do_HEAD = do_GET


class Admin(QuietHandler):
    def authorize(self, op):
        if self.connection.family == socket.AF_UNIX:
            creds = self.connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
            if struct.unpack("3i", creds)[1] != os.getuid() or op not in ("shares", "revoke"):
                raise Refused(403, "Private control unavailable")
            return None
        if self.headers.get("Origin", ORIGIN if self.command == "GET" else "") != ORIGIN:
            raise Refused(403, "Use the SOL Desk")
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer ") or len(auth) > 1024:
            raise Refused(401, "Owner access required")
        principal = desk("config", auth)
        if principal.get("operator", {}).get("role") != "owner" or not principal["capabilities"]["it"]:
            raise Refused(403, "Owner access required")
        return auth

    def do_GET(self):
        op = self.path.removeprefix(API)
        if (not self.path.startswith(API) or op not in {"shares","start","preview","publish","revoke","email"}
                or (op == "shares") != (self.command == "GET")):
            return self.reply(404, {})
        try:
            auth = self.authorize(op)
            body = {}
            if self.command == "POST":
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 131072 or self.headers.get_content_type() != "application/json":
                    raise Refused(400, "Expected a JSON invoice request")
                body = json.loads(self.rfile.read(size))
                if not isinstance(body, dict):
                    raise Refused(400, "Invalid invoice request")
            result = self.server.registry.process(op, body, auth)
        except Refused as exc:
            return self.reply(exc.code, {"error": exc.reason})
        except (KeyError, ValueError, TypeError, RecursionError):
            return self.reply(400, {"error": "Check the invoice fields"})
        except (OSError, sqlite3.Error, http.client.HTTPException):
            return self.reply(503, {"error": "Invoice service unavailable"})
        self.reply(200, result)

    do_POST = do_GET


def main():
    os.umask(0o077)
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = (ROOT/"instance.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    sock = ROOT/"owner.sock"
    sock.unlink(missing_ok=True)
    with ThreadingHTTPServer(("127.0.0.1", 0), Snapshot) as pages, \
            ThreadingHTTPServer(("127.0.0.1", 18937), Admin) as api, \
            ThreadingUnixStreamServer(str(sock), Admin) as owner:
        registry = Registry(pages.server_port, ROOT)
        owner.daemon_threads = True
        for server in (pages, api, owner):
            server.registry = registry
            threading.Thread(target=server.serve_forever, daemon=True).start()
        threading.Thread(target=refresh, args=(ROOT/"activations.sqlite", stop), daemon=True).start()
        while not stop.wait(10):
            registry.sweep()
        api.shutdown()
        owner.shutdown()
        pages.shutdown()
        registry.close()
        sock.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
