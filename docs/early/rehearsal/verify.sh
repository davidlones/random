#!/bin/sh
set -eu
cd "$(dirname "$0")"
umask 077
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export EARLY_DEMO_HOME="$tmp/state"
sh install.sh "$tmp/app"
"$tmp/app/venv/bin/python" -m unittest -v
demo="$tmp/app/sol-early"
"$demo" demo
"$demo" prepare --target river --immediate
"$demo" takeover --revision 1
if "$demo" end --revision 1; then exit 1; fi
mkdir "$tmp/restored"
cp "$tmp/state/demo.sqlite3" "$tmp/restored/"
EARLY_DEMO_HOME="$tmp/restored" "$demo" status | grep -q '"revision": 2'
echo 'Rehearsal restored'
