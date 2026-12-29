# Offline reconciliation

A public activation can be forged or repeated. Neither a click nor a firmware acknowledgement proves a donation. This utility never contacts PayPal, sends or replays messages, or marks an invoice paid.

Use Python 3.10+ on Unix with the standard library and SQLite 3.24+. Keep the ledger in a trusted owner-only directory. Sync creates it with mode 0600. It contains unencrypted transaction IDs. Protect backups and the input file equally.

```sh
python3 reconcile.py --ledger ledger.sqlite sync --source esp.sqlite
python3 reconcile.py --ledger ledger.sqlite list
python3 reconcile.py --ledger ledger.sqlite link "$REF" --verified-completed-donation < transaction-id.txt
python3 -B -m unittest -v test_reconcile.py
```

Only the owner should link a reference. First independently confirm the completed donation in PayPal and verify its connection to that reference. The flag attests to both checks. The utility only checks format and uniqueness. Set `REF` to the 20 uppercase hex characters from the list. Supply one transaction ID on noninteractive standard input. This tool accepts 17 uppercase ASCII letters or digits with an optional trailing newline. Missing references, repeat links and reused IDs fail. Only `list` prints records, as a JSON array with a boolean `linked` in place of the transaction ID.

## ESP input

Sync reads the SQLite `messages` table with `mode=ro` in ascending `seq` order. It requires `node` equal to `sol-dongle-f2339c`, positive finite Unix seconds in `accepted`, and SQL NULL in `duplicate_of`. The `payload` JSON object must contain `sender` equal to `SOL37`, `severity` equal to `info`, numeric `duration` equal to 20, boolean `ack` equal to false and a `message` fully matching `PayPal click ([0-9A-F]{20}) unverified`.

The ledger keeps the captured `ref`, `accepted` as `submitted_at`, `id` as `submissionId`, and only `status` and `firmwareAck.id` from the optional `delivery` JSON object. Supply only nonpersonal machine identifiers and status codes. IDs match `[A-Za-z0-9][A-Za-z0-9._:-]{0,127}`. Firmware IDs may also be nonnegative signed 64-bit integers. Status codes match `[A-Za-z][A-Za-z0-9_-]{0,47}`. Invalid submissions are skipped and unavailable delivery fields become null.

The first match reserves both reference and submission ID. Resync can fill missing outcomes for that same pair and refresh pending, queued, accepted, sent, unknown or retrying status. Linked rows never change.
