"""Run with the deployed Clock modules on PYTHONPATH. All writes are temporary."""
import importlib.util
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from reconcile import sync


@unittest.skipUnless(importlib.util.find_spec("sol_unified_clock"), "Requires the SOL host modules")
class OfflineNode(unittest.TestCase):
    def test_log_precedes_delivery(self):
        import sol_unified_clock as clock

        for outcome, status in (("offline", 503), ("rejected", 502)):
            with self.subTest(outcome), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                source = root / "public-esp-messages.sqlite"
                ledger = root / "private.sqlite"
                ref = "41" * 10
                body = dict(sender="SOL37", message=f"PayPal click {ref} unverified",
                            severity="info", duration=20, ack=False)
                def rows():
                    # A separate connection must see the commit even while the LCD is unreachable.
                    sync(ledger, source)
                    with closing(sqlite3.connect(ledger)) as db:
                        return db.execute("SELECT ref,submissionId,delivery_status,transaction_id FROM activations").fetchall()

                calls = []
                def downstream(node, op, payload, **kwargs):
                    calls.append(payload["public_submission_id"])
                    self.assertEqual(rows(), [(ref, calls[0], None, None)])
                    if outcome == "offline":
                        raise RuntimeError("node disconnected")
                    return {"result": {"type": "error", "id": "rejected-1", "ok": False}}

                with patch.object(clock, "STATE_DIR", root):
                    fake = SimpleNamespace(esp_node=SimpleNamespace(command=downstream))
                    app = clock.make_flask_app(fake)
                    app.testing = True
                    client = app.test_client()
                    path = "/api/public-esp/messages"
                    response = client.post(path, json=body)
                    self.assertEqual(response.status_code, status)
                    self.assertIs(response.json["accepted"], True)
                    sid = response.json["submissionId"]
                    self.assertEqual(calls, [sid])
                    delivery = "unknown" if outcome == "offline" else "rejected"
                    self.assertEqual(rows(), [(ref, sid, delivery, None)])
                    duplicate = client.post(path, json=body).json
                    self.assertTrue(duplicate["duplicate"])
                    self.assertEqual(duplicate["submissionId"], sid)
                    self.assertEqual(calls, [sid])
                    receipt = client.get(path + "/receipt", query_string={"id": sid}).json
                    self.assertTrue(receipt["accepted"])
                    self.assertEqual(receipt["delivery"]["status"], delivery)
                    self.assertEqual(rows(), [(ref, sid, delivery, None)])
