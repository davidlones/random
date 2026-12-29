import os, tempfile, unittest, sqlite3
from unittest.mock import patch, MagicMock
import support as s

class TestSupport(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env=patch.dict(os.environ,SOL_SUPPORT_DB=tmp.name+"/test.db")
        env.start()
        self.addCleanup(env.stop)
    def visit(self,**changes):
        env=dict(PATH_INFO="/go/paypal",REQUEST_METHOD="GET",HTTP_SEC_FETCH_MODE="navigate",
                 HTTP_SEC_FETCH_USER="?1",HTTP_USER_AGENT="Browser",QUERY_STRING="url=https://invalid.example")
        env.update(changes)
        out=[]
        s.application(env,lambda status,headers:out.extend([status,dict(headers)]))
        self.assertEqual(out[0],"303 See Other")
        self.assertEqual(out[1]["Location"],s.PAYPAL)
        return out[1].get("Set-Cookie","").split(";")[0]
    def test_flow(self):
        cookie=self.visit()
        self.assertTrue(cookie)
        self.assertFalse(self.visit(HTTP_COOKIE=cookie))
        self.visit()
        sent=[]
        for _ in range(2):
            s.dispatch(lambda ref:sent.append(ref) or "receipt")
        self.assertEqual(len(sent),1)
        with s.ledger() as db:
            self.assertEqual(db.execute("select state from events order by rowid").fetchall(),[("ack",),("queued",)])
            other=db.execute("select ref from events where state='queued'").fetchone()[0]
        s.match(sent[0],"TEST-123")
        with self.assertRaises(sqlite3.IntegrityError):
            s.match(other,"TEST-123")
        with self.assertRaises(ValueError):
            s.match(sent[0],"TEST-456")
    def test_filters(self):
        for changes in [dict(REQUEST_METHOD="HEAD"),dict(HTTP_SEC_PURPOSE="prefetch"),dict(HTTP_SEC_FETCH_USER=""),dict(HTTP_USER_AGENT="scanner")]:
            self.assertFalse(self.visit(**changes))
        with s.ledger() as db:
            self.assertEqual(db.execute("select count(*) from events").fetchone()[0],0)
    def test_wire(self):
        mock=MagicMock()
        mock.open.return_value.__enter__.return_value.read.return_value=b'{"result":{"type":"ack","ok":true,"id":"R1"}}'
        with patch.object(s,"build_opener",return_value=mock):
            self.assertEqual(s.notify("1234567890ABCDEF"),"R1")
            req=mock.open.call_args.args[0]
            self.assertEqual(req.full_url,s.ESP)
            data=s.json.loads(req.data)
            self.assertLessEqual(len(data["payload"]["body"]),50)
            self.assertNotIn("paypal_tx",str(data))
    def test_offline(self):
        with patch.object(s.logging,"exception"):
            with patch.object(s,"record",side_effect=OSError):
                self.assertFalse(self.visit())
            self.visit()
            s.dispatch(lambda ref:1/0)
        with s.ledger() as db:
            self.assertEqual(db.execute("select state from events").fetchone()[0],"unknown")
