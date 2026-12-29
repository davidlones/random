"""SOL-37 optional support redirect. Mount application at /go/paypal."""
import argparse, contextlib, json, logging, os, re, secrets, sqlite3, time
from http.cookies import SimpleCookie
from urllib.request import Request, build_opener, HTTPRedirectHandler

PAYPAL = "https://www.paypal.com/donate/?business=6FTJ4V47X4G8N&no_recurring=0&currency_code=USD&source=qr"
ESP = "https://sol.system42.one/unified-clock/esp/api/command"

@contextlib.contextmanager
def ledger():
    with contextlib.closing(sqlite3.connect(os.environ["SOL_SUPPORT_DB"], timeout=.25)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS events (
            ref TEXT PRIMARY KEY, created INTEGER, state TEXT, attempted INTEGER,
            receipt TEXT, paypal_tx TEXT UNIQUE, matched INTEGER)""")
        db.execute("BEGIN IMMEDIATE")
        yield db

def record(env):
    jar = SimpleCookie()
    jar.load(env.get("HTTP_COOKIE",""))
    prev = jar.get("__Secure-sol_open")
    now = int(time.time())
    with ledger() as db:
        if prev and db.execute("SELECT 1 FROM events WHERE ref=? AND created>?",(prev.value, now-120)).fetchone():
            return None
        ref = secrets.token_hex(8).upper()
        db.execute("INSERT INTO events(ref,created,state) VALUES (?,?,'queued')",(ref,now))
        return ref

def application(env, start):
    headers = [("Cache-Control","private, no-store"),("Referrer-Policy","no-referrer"),
               ("X-Robots-Tag","noindex, nofollow")]
    if env.get("PATH_INFO") != "/go/paypal":
        start("404 Not Found", headers)
        return [b""]
    if env.get("REQUEST_METHOD") not in ("GET","HEAD"):
        start("405 Method Not Allowed", headers+[("Allow","GET, HEAD")])
        return [b""]
    purpose = " ".join(env.get(k,"") for k in ("HTTP_PURPOSE","HTTP_SEC_PURPOSE","HTTP_X_PURPOSE"))
    agent = env.get("HTTP_USER_AGENT","")
    if (env["REQUEST_METHOD"]=="GET" and env.get("HTTP_SEC_FETCH_USER")=="?1"
        and env.get("HTTP_SEC_FETCH_MODE")=="navigate" and agent
        and not re.search("preview|prefetch|prerender",purpose,re.I)
        and not re.search("bot|crawler|spider|scanner|preview",agent,re.I)):
        try:
            ref = record(env)
            if ref:
                headers.append(("Set-Cookie",f"__Secure-sol_open={ref}; Path=/go/paypal; Max-Age=120; Secure; HttpOnly; SameSite=Lax"))
        except Exception:
            logging.exception("Support log unavailable")
    start("303 See Other",headers+[("Location",PAYPAL)])
    return [b""]

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None

def notify(ref):
    data = {"deviceId":"sol-dongle-f2339c","command":"notification",
            "payload":{"sender":"SOL37","body":f"Link {ref} | payment unconfirmed",
                       "timeout":10,"severity":"info","ack":False}}
    req = Request(ESP,json.dumps(data).encode(),{"Content-Type":"application/json"})
    with build_opener(NoRedirect).open(req,timeout=8) as resp:
        result = json.load(resp)["result"]
        if result.get("type")=="ack" and result.get("ok") is True and result.get("id"):
            return str(result["id"])
    return None

def dispatch(send=notify):
    now = int(time.time())
    with ledger() as db:
        db.execute("UPDATE events SET state='expired' WHERE state='queued' AND created<?",(now-120,))
        db.execute("UPDATE events SET state='unknown' WHERE state='sending' AND attempted<?",(now-60,))
        if db.execute("SELECT 1 FROM events WHERE attempted>?",(now-21,)).fetchone():
            return
        row = db.execute("SELECT ref FROM events WHERE state='queued' ORDER BY created,rowid LIMIT 1").fetchone()
        if not row:
            return
        ref = row[0]
        db.execute("UPDATE events SET state='sending',attempted=? WHERE ref=?",(now,ref))
    try:
        receipt = send(ref)
    except Exception:
        logging.exception("ESP attempt failed")
        receipt = None
    with ledger() as db:
        db.execute("UPDATE events SET state=?,receipt=? WHERE ref=?",("ack" if receipt else "unknown",receipt,ref))

def match(ref,tx):
    if not re.fullmatch("[A-Za-z0-9-]{5,64}",tx):
        raise ValueError("Invalid transaction reference")
    with ledger() as db:
        if db.execute("UPDATE events SET paypal_tx=?,matched=? WHERE ref=? AND paypal_tx IS NULL",
                      (tx,int(time.time()),ref)).rowcount!=1:
            raise ValueError("Unknown or already matched reference")

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--match",nargs=2,metavar=("REF","VERIFIED_TX"))
    args=parser.parse_args()
    if args.match:
        match(*args.match)
    else:
        while True:
            try:
                dispatch()
            except Exception:
                logging.exception("Queue unavailable")
            time.sleep(1)
