#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")"
dest="${1:-$HOME/.local/opt/sol-early-demo}"
case "$dest" in /*) ;; *) echo 'Absolute install path required' >&2; exit 2;; esac
case "$dest" in *[!a-zA-Z0-9_./-]*) echo 'Use a simple install path' >&2; exit 2;; esac
mkdir -p "$(dirname "$dest")"
mkdir "$dest"
cp -R early.py core.py native.py examples extension schemas "$dest/"
python3 -m venv --without-pip "$dest/venv"
printf '#!/bin/sh\nexec "%s/venv/bin/python" "%s/early.py" "$@"\n' "$dest" "$dest" > "$dest/sol-early"
chmod 700 "$dest/sol-early"
for file in templates/*; do
 sed "s|@ROOT@|$dest|g" "$file" > "$dest/${file##*/}"
done
"$dest/sol-early" doctor
