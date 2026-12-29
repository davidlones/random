"""Publish one reviewed HTML snapshot with Listing the Unlisted. Run as the SOL user."""
import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import secrets
import signal
import sqlite3
import sys
import threading
import time

from reconcile import sync

SHARE = Path.home() / ".codex/skills/local-file-share/scripts"
SOURCE = Path.home() / ".local/state/sol_unified_clock/public-esp-messages.sqlite"


class Page(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Never log request targets or access links.

    def do_HEAD(self):
        root = "/" + self.server.token + "/"
        if (self.path not in {root, root + "index.html"}
                or self.headers.get("X-Sol-Public-Transfer") != self.server.token):
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(self.server.page)))
        self.end_headers()
        if self.command == "GET":
            self.wfile.write(self.server.page)

    do_GET = do_HEAD


def refresh(ledger, stop):
    # Import accepted activations independently of browser lifetime. Never send.
    last = None
    while not stop.is_set():
        try:
            version = SOURCE.stat().st_mtime_ns
            if version != last or not ledger.exists():
                sync(ledger, SOURCE)
                last = version
        except (OSError, sqlite3.Error, ValueError):
            print("Ledger sync unavailable. Check private paths and retry sync.", file=sys.stderr)
        stop.wait(10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("html", type=Path)
    parser.add_argument("--private-state", type=Path, required=True)
    parser.add_argument("--seconds", type=int, required=True)
    parser.add_argument("--ledger", type=Path, help="Optional private click ledger across all hosted invoices")
    args = parser.parse_args()
    if args.seconds <= 0 or not args.html.is_file() or args.html.suffix.lower() != ".html":
        parser.error("Supply a reviewed HTML file and positive lifetime")
    sys.path.insert(0, str(SHARE))
    from public_share import PublicShare
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    with HTTPServer(("127.0.0.1", 0), Page) as server:
        server.page = args.html.read_bytes()
        server.site_root = args.html.resolve().parent
        server.token = secrets.token_urlsafe(24)
        expires = time.time() + args.seconds
        with args.private_state.open("x", encoding="utf-8") as out:
            share = PublicShare(server, expires_at=expires)
            try:
                json.dump(dict(url=share.url, expires=expires,
                               sha256=hashlib.sha256(server.page).hexdigest()), out)
                out.flush()
                if args.ledger:
                    threading.Thread(target=refresh, args=(args.ledger, stop), daemon=True).start()
                server.timeout = 0.5
                while not stop.is_set() and time.time() < expires and share.path.exists():
                    server.handle_request()
            finally:
                share.revoke()


if __name__ == "__main__":
    os.umask(0o077)
    main()
