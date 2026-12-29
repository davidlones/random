"""Manage only the Desk invoice control path in the current SOL Caddy configuration."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.request import Request, urlopen

PATH = "/config/apps/http/servers/srv0/routes"
ID = "sol-invoice-owner-v1"
ROUTE = {"@id": ID, "match": [{"expression": '{http.request.host} == "sol.system42.one"', "path": ["/api/desk-invoices/*"]}],
         "handle": [{"handler": "vars", "skip_log": True},
                    {"handler": "reverse_proxy", "upstreams": [{"dial": "127.0.0.1:18937"}]}],
         "terminal": True}


def admin(path=PATH, method="GET", data=None):
    req = Request("http://127.0.0.1:2019"+path, method=method,
                  data=json.dumps(data).encode() if data else None,
                  headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=15) as response:
        raw = response.read()
        return json.loads(raw) if raw else None


def apply(action):
    cfg = admin("/config/")
    routes = cfg["apps"]["http"]["servers"]["srv0"]["routes"]
    linked = [r for r in routes if r.get("@id") == ID]
    if linked and linked != [ROUTE]:
        raise RuntimeError("Existing invoice route has changed")
    if action == "remove":
        if linked:
            admin("/id/" + ID, "DELETE")
            routes.remove(ROUTE)
    elif action in ("install", "validate"):
        if not linked:
            before = routes[:]
            pos = 1 if routes and routes[0].get("@id") == "sol-owner28" else 0
            routes.insert(pos, ROUTE)
            with tempfile.NamedTemporaryFile(suffix=".json") as out:
                out.write(json.dumps(cfg).encode())
                out.flush()
                subprocess.run([Path.home()/".local/bin/caddy", "validate", "--config", out.name],
                               check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if action == "validate":
                return
            if admin() != before:
                raise RuntimeError("Concurrent route change")
            admin(PATH+"/"+str(pos), "PUT", ROUTE)
    else:
        raise ValueError("Use validate, install or remove")
    if admin() != routes:
        raise RuntimeError("Check active routing state")


if __name__ == "__main__":
    os.umask(0o077)
    with (Path.home()/".local/state/sol37-development/deploy.lock").open("a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        apply(sys.argv[1])
