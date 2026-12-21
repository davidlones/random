import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import early
import native

class Rehearsal(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        change=patch.object(early,"HOME",Path(temp.name))
        change.start()
        self.addCleanup(change.stop)

    def test_no_authority(self):
        self.assertFalse(early.prepare("river")["authorized"])
        self.assertEqual(early.prepare(early.load()["contacts"]["river"],True)["source"],"number")
        for target in ("unlisted","911","*86",early.load()["contacts"]["river"]+";9"):
            with self.assertRaises(ValueError):
                early.prepare(target)

    def test_replay(self):
        first=early.perform("demo")
        self.assertEqual(first["states"],["ringing","human_greeting"])
        self.assertEqual(first,early.perform("demo"))
        self.assertEqual(early.perform("takeover",revision=1)["control"],"owner")
        with self.assertRaises(ValueError):
            early.perform("end",revision=1)
        self.assertEqual(early.perform("status")["revision"],2)
        self.assertEqual(early.perform("end",revision=2)["control"],"ended")
        with self.assertRaises(ValueError):
            early.perform("resume",revision=3)

    def test_isolation(self):
        early.perform("demo","one")
        early.perform("hold","one",1)
        self.assertEqual(early.perform("demo","two")["control"],"assisted")
        self.assertEqual(early.perform("status","one")["control"],"paused")

    def test_mail(self):
        self.assertEqual(early.recognize(early.load()["voicemail"][0])[0],"recording_opportunity")
        self.assertEqual(early.recognize(dict(speech="mailbox full"))[0],"mailbox_full")
        self.assertFalse(early.Simulation([]).transmit(b"test")["transmissionVerified"])

    def test_bridge(self):
        frame=dict(version="1.2.0",observers=1,peers=0,sampledAt=int(native.time.time()*1000),focused=True,visible=True,idle=True,panel="closed")
        self.assertEqual(native.clean(frame)["observation"],"idle")
        self.assertEqual(native.clean(dict(frame,observers=2))["observation"],"unobservable")
        self.assertEqual(native.clean(dict(frame,focused=False))["observation"],"inactive")
        self.assertEqual(native.clean(dict(frame,sampledAt=0))["observation"],"unobservable")
        stats=dict(state="connected",audioIn=5,audioOut=6,txLevel=0,rxLevel=0,bytesIn=31,bytesOut=36)
        self.assertEqual(native.clean(dict(frame,rtc=stats))["rtc"]["bytesIn"],31)

    def test_contract(self):
        manifest=json.loads((early.ROOT/"extension/manifest.json").read_text())
        self.assertEqual(manifest["permissions"],["nativeMessaging"])
        self.assertEqual(manifest["manifest_version"],3)
        for script in manifest["content_scripts"]:
            for path in script["js"]:
                self.assertTrue((early.ROOT/"extension"/path).is_file())
        for tool in json.loads((early.ROOT/"schemas/simulation.json").read_text()):
            self.assertFalse(tool["inputSchema"]["additionalProperties"])
