"""Render locally from a private JSON object. No network requests or mail delivery."""
import argparse, html, json, re, sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
FIELD = re.compile(r"\{\{([^{}]+)\}\}")
LINK = "Unlisted invoice URL"

def render(kind, values):
    template = (ROOT / (kind + ".html")).read_text(encoding="utf-8")
    def substitute(match):
        key = match[1]
        if key not in values:
            raise ValueError("Missing field: " + key)
        raw = str(values[key])
        value = html.escape(raw)
        if key == LINK:
            u = urlsplit(raw)
            if (not raw.startswith("https://sol.system42.one/") or
                    u.netloc != "sol.system42.one" or not u.path.startswith("/.unlisted/file-share/")
                    or not u.path.split("/.unlisted/file-share/",1)[1].strip("/")
                    or any(c.isspace() or ord(c)<32 for c in raw)
                    or any(c in raw for c in "\\{}") or re.search(r"(?i)%2e|%5c",u.path)
                    or any(part in (".","..") for part in u.path.split("/"))):
                raise ValueError("Supply an existing SOL-37 unlisted file-share URL")
            return f'<a style="color:#096458" rel="noreferrer" href="{value}">Open invoice</a>'
        return value
    return FIELD.sub(substitute, template)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=["Web","Email"])
    args = parser.parse_args()
    sys.stdout.write(render(args.kind, json.load(sys.stdin)))
