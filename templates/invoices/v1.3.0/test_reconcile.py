import json
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("reconcile.py")
REF = "0123456789ABCDEF0123"
OTHER = "A" * 20
TX = "9AB12345CD678901E"
ATTEST = "--verified-completed-donation"
PAYLOAD = dict(sender="SOL37", message=f"PayPal click {REF} unverified",
               severity="info", duration=20, ack=False, extra="private sentinel")


class Reconciliation(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=SCRIPT.parent)
        self.addCleanup(folder.cleanup)
        self.source = Path(folder.name, "esp ?#.sqlite")
        self.ledger = Path(folder.name, "ledger ?#.sqlite")
        self.db = sqlite3.connect(self.source)
        self.addCleanup(self.db.close)
        self.db.execute("""CREATE TABLE messages (
            seq INTEGER PRIMARY KEY, id TEXT, node TEXT, source TEXT,
            accepted REAL, payload TEXT, delivery TEXT, duplicate_of TEXT)""")

    def add(self, **changes):
        values = dict(id="event-1", node="sol-dongle-f2339c", source="private sentinel",
                      accepted=123.5, payload=json.dumps(PAYLOAD), delivery=None,
                      duplicate_of=None)
        self.db.execute("""INSERT INTO messages VALUES
            (NULL, :id, :node, :source, :accepted, :payload, :delivery, :duplicate_of)""",
                        values | changes)

    def run_cli(self, *args, data="", ok=True):
        result = subprocess.run([sys.executable, "-B", SCRIPT, "--ledger", self.ledger, *args],
                                input=data, text=True, capture_output=True, timeout=10)
        output = result.stdout + result.stderr
        self.assertNotIn(TX, output)
        self.assertNotIn("private sentinel", output)
        self.assertNotIn("Traceback", output)
        self.assertEqual(result.returncode == 0, ok, output)
        return result.stdout

    def sync(self):
        self.db.commit()
        before = self.source.read_bytes()
        self.run_cli("sync", "--source", self.source)
        self.assertEqual(before, self.source.read_bytes())
        return json.loads(self.run_cli("list"))

    def test_filter(self):
        for changes in [dict(node="wrong"), dict(accepted=0), dict(accepted=-1),
                        dict(accepted=float("inf")), dict(accepted="bad"), dict(id=None),
                        dict(id="bad id"), dict(duplicate_of="event-0")]:
            self.add(**changes)
        for raw in [None, "{", "[]", "null", '{"ack":true,' + json.dumps(PAYLOAD)[1:],
                    json.dumps(PAYLOAD | dict(extra=float("nan")))]:
            self.add(payload=raw)
        for changes in [dict(sender="sol37"), dict(severity="warn"), dict(duration="20"),
                        dict(duration=21), dict(ack=0), dict(ack=None), dict(message=[])]:
            self.add(payload=json.dumps(PAYLOAD | changes))
        for bad in [REF.lower(), REF[1:], REF + "F", "Z" * 20]:
            self.add(payload=json.dumps(PAYLOAD).replace(REF, bad))
        self.add(payload=json.dumps(PAYLOAD | dict(message=PAYLOAD["message"] + "\n")))
        self.add(payload=json.dumps({k: v for k, v in PAYLOAD.items() if k != "ack"}))
        self.assertEqual(self.sync(), [])

    def test_sync_privacy_and_collisions(self):
        self.add(delivery='{"status":"pending"}')
        self.add(id="other", accepted=789, delivery='{"status":"failed"}')
        self.add(payload=json.dumps(PAYLOAD).replace(REF, OTHER))
        initial = [dict(ref=REF, submitted_at=123.5, submissionId="event-1",
                        delivery_status="pending", firmware_ack_id=None, linked=False)]
        self.assertEqual(self.sync(), initial)
        self.assertEqual(self.sync(), initial)
        self.assertEqual(stat.S_IMODE(self.ledger.stat().st_mode), 0o600)
        self.db.execute("UPDATE messages SET delivery=? WHERE seq=1",
                        ('{"status":"delivered","firmwareAck":{"id":42,"x":"private sentinel"}}',))
        final = [initial[0] | dict(delivery_status="delivered", firmware_ack_id=42)]
        self.assertEqual(self.sync(), final)
        self.db.execute("""UPDATE messages SET delivery='{"status":"pending"}'""")
        self.assertEqual(self.sync(), final)
        for secret in [b"private sentinel", b"PayPal click", b"sol-dongle"]:
            self.assertNotIn(secret, self.ledger.read_bytes())

    def test_bad_delivery(self):
        self.add()
        for raw in ["{", "[]", '{"status":[],"firmwareAck":true}',
                    '{"status":"private sentinel","firmwareAck":{"id":false}}']:
            self.db.execute("UPDATE messages SET delivery=?", (raw,))
            row, = self.sync()
            self.assertIsNone(row["delivery_status"])
            self.assertIsNone(row["firmware_ack_id"])

    def test_manual_link(self):
        self.add()
        self.add(id="event-2", payload=json.dumps(PAYLOAD).replace(REF, OTHER))
        rows = self.sync()
        self.run_cli("link", REF, data=TX, ok=False)
        self.run_cli("link", REF, "--verified", data=TX, ok=False)
        self.run_cli("link", REF, ATTEST, TX, ok=False)
        for bad in ["", "invalid", TX + "\n" + TX]:
            self.run_cli("link", REF, ATTEST, data=bad, ok=False)
        self.run_cli("link", "B" * 20, ATTEST, data=TX, ok=False)
        self.run_cli("link", REF, ATTEST, data=TX + "\n")
        for ref, tx in [(REF, TX), (OTHER, TX), (REF, "X" * 17)]:
            self.run_cli("link", ref, ATTEST, data=tx, ok=False)
        self.db.execute("""UPDATE messages SET delivery='{"status":"sent","firmwareAck":{"id":"ok-1"}}'""")
        rows[0]["linked"] = True
        rows[1].update(delivery_status="sent", firmware_ack_id="ok-1")
        self.assertEqual(self.sync(), rows)

    def test_unrelated_database(self):
        other = sqlite3.connect(self.ledger)
        self.addCleanup(other.close)
        self.ledger.chmod(0o600)
        other.execute("CREATE TABLE unrelated (id INTEGER)")
        before = self.ledger.read_bytes()
        self.run_cli("sync", "--source", self.source, ok=False)
        self.assertEqual(self.ledger.read_bytes(), before)

    def test_file_safety(self):
        self.run_cli("sync", "--source", self.ledger, ok=False)
        self.assertFalse(self.ledger.exists())
        self.ledger.symlink_to(self.source)
        self.run_cli("sync", "--source", self.source, ok=False)
        self.ledger.unlink()
        self.ledger.touch()
        self.ledger.chmod(0o644)
        self.run_cli("sync", "--source", self.source, ok=False)
        self.assertEqual(self.ledger.stat().st_size, 0)


if __name__ == "__main__":
    unittest.main()
