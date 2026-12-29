"""Private, offline ledger for unverified PayPal click references."""

import argparse
from contextlib import closing, contextmanager
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys

CLICK = re.compile(r"PayPal click ([0-9A-F]{20}) unverified")
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
SOURCE = """
    SELECT id, accepted, payload, delivery FROM messages
    WHERE node = 'sol-dongle-f2339c' AND duplicate_of IS NULL
      AND typeof(accepted) IN ('real', 'integer') AND accepted > 0
      AND typeof(id) = 'text' AND typeof(payload) = 'text'
    ORDER BY seq
"""
SCHEMA = """
    CREATE TABLE IF NOT EXISTS activations (
        ref TEXT PRIMARY KEY NOT NULL,
        submitted_at REAL NOT NULL,
        submissionId TEXT UNIQUE NOT NULL,
        delivery_status TEXT,
        firmware_ack_id,
        transaction_id TEXT UNIQUE
    )
"""
IMPORT = """
    INSERT OR IGNORE INTO activations (ref, submitted_at, submissionId, delivery_status, firmware_ack_id)
    VALUES (?, ?, ?, ?, ?)
    ON CONFLICT(ref) DO UPDATE SET
        delivery_status = CASE
            WHEN delivery_status IS NULL OR lower(delivery_status) IN
                 ('pending', 'queued', 'accepted', 'sent', 'unknown', 'retrying')
            THEN coalesce(excluded.delivery_status, delivery_status)
            ELSE delivery_status END,
        firmware_ack_id = coalesce(firmware_ack_id, excluded.firmware_ack_id)
    WHERE submissionId = excluded.submissionId AND transaction_id IS NULL
"""


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def invalid_number(value):
    raise ValueError


def json_object(raw):
    if isinstance(raw, str):
        try:
            value = json.loads(raw, object_pairs_hook=unique_keys, parse_constant=invalid_number)
            if isinstance(value, dict):
                return value
        except (ValueError, RecursionError):
            pass
    return {}


def records(rows):
    for submission, accepted, payload, delivery in rows:
        if not TOKEN.fullmatch(submission) or not math.isfinite(accepted):
            continue
        body = json_object(payload)
        message = body.get("message")
        if (body.get("sender") != "SOL37" or body.get("severity") != "info"
                or body.get("duration") != 20 or body.get("ack") is not False
                or not isinstance(message, str) or not (match := CLICK.fullmatch(message))):
            continue
        outcome = json_object(delivery)
        status = outcome.get("status")
        if not isinstance(status, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,47}", status):
            status = None
        ack = outcome.get("firmwareAck")
        key = ack.get("id") if isinstance(ack, dict) else None
        if not ((isinstance(key, str) and TOKEN.fullmatch(key))
                or (type(key) is int and 0 <= key < 2**63)):
            key = None
        yield match[1], accepted, submission, status, key


def connect(path, mode):
    return sqlite3.connect(path.absolute().as_uri() + "?mode=" + mode, uri=True)


@contextmanager
def ledger(path, command):
    if command == "sync":
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            pass
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
            or info.st_nlink != 1 or info.st_mode & 0o077):
        raise ValueError
    with closing(connect(path, "ro" if command == "list" else "rw")) as db, db:
        db.execute("PRAGMA trusted_schema = OFF")
        if db.execute("SELECT 1 FROM sqlite_master WHERE tbl_name != 'activations'").fetchone():
            raise ValueError
        yield db


def sync(path, source_path):
    if path.exists() and path.samefile(source_path):
        raise ValueError
    with closing(connect(source_path, "ro")) as source:
        source.execute("PRAGMA trusted_schema = OFF")
        source.text_factory = lambda data: data.decode("utf-8", errors="replace")
        rows = source.execute(SOURCE)
        with ledger(path, "sync") as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(SCHEMA)
            db.executemany(IMPORT, records(rows))


def list_records(db):
    db.row_factory = sqlite3.Row
    rows = db.execute("""
        SELECT ref, submitted_at, submissionId, delivery_status, firmware_ack_id,
               transaction_id IS NOT NULL AS linked
        FROM activations ORDER BY submitted_at, ref
    """)
    print(json.dumps([dict(row, linked=bool(row["linked"])) for row in rows]))


def link(db, ref):
    if not re.fullmatch(r"[0-9A-F]{20}", ref) or sys.stdin.isatty():
        raise ValueError
    transaction = sys.stdin.buffer.read(20)
    if not re.fullmatch(rb"[A-Z0-9]{17}(?:\r?\n)?", transaction):
        raise ValueError
    result = db.execute("""
        UPDATE activations SET transaction_id = ?
        WHERE ref = ? AND transaction_id IS NULL
    """, (transaction.decode("ascii").rstrip(), ref))
    if result.rowcount != 1:
        raise ValueError


class PrivateParser(argparse.ArgumentParser):
    def error(self, message):
        # Default diagnostics echo unexpected arguments, which may be private.
        super().error("Invalid arguments. See --help")


def main():
    parser = PrivateParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--ledger", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("sync").add_argument("--source", type=Path, required=True)
    commands.add_parser("list")
    owner = commands.add_parser("link", allow_abbrev=False,
                                description="Read one PayPal transaction ID from stdin")
    owner.add_argument("ref")
    owner.add_argument("--verified-completed-donation", action="store_true", required=True,
                       help="I independently verified this completed PayPal donation and match")
    args = parser.parse_args()
    try:
        if args.command == "sync":
            sync(args.ledger, args.source)
        else:
            with ledger(args.ledger, args.command) as db:
                if args.command == "list":
                    list_records(db)
                else:
                    link(db, args.ref)
    except (OSError, ValueError, sqlite3.Error):
        print("Request rejected. Check private file paths, input and link uniqueness.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(main())
