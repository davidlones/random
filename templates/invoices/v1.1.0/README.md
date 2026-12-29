# SOL-37 invoice email v1.1.0 | December 29, 2026

Repository: https://github.com/davidlones/random/tree/templates/sol37-invoice-v1/templates/invoices/v1.1.0

## Email
SOL-37-Invoice-v1.1.0.html is the Gmail-safe version. One Donate via PayPal button links directly to PayPal, with the SOL-37 Services text link in the footer. No tracking is active. The second button and separate commercial URL placeholder are removed. Enter invoice payment instructions separately. Replace all double-brace fields, remove unused rows and check totals manually. Subject: Invoice #{{Number}} — {{Project}} | David Lones. Never publish populated invoices or ledger files.

SOL-37-Invoice-v1.1.0-hybrid.html is staged for AFTER deployment only. The same button goes to https://sol.system42.one/go/paypal and discloses the log, public display history and short-lived cookie below it. There is no JavaScript in either email. Earlier sent messages are unaffected.

## Server installation
This branch does not deploy the live site. Run python -m unittest -v in this directory with Python 3.10+ first. Use an unprivileged service account, umask 077 and a private writable directory outside all static files. Set SOL_SUPPORT_DB to an absolute SQLite path in that directory for both processes. Mount support:application with a production WSGI server (for example gunicorn --bind 127.0.0.1:8796 support:application). Forward exactly /go/paypal via HTTPS to that listener preserving the complete path and browser headers. Disable caching and access logs for the route, rate-limit at the edge, and supervise one separate python support.py worker with restart on failure. Keep the database private and apply a retention policy. The commercial invoice balance never changes automatically.

## Behavior
GET and HEAD redirect to a fixed PayPal destination via HTTP 303. Query parameters cannot override it. Only user-activated browser navigations with Sec-Fetch-User: ?1 and Sec-Fetch-Mode: navigate qualify for logging. Known previews, HEAD and missing signals skip notifications. Some email webviews omit these headers. These filters reduce false alarms but cannot prove human intent.
Eligible requests store random references, times and delivery status. A Secure, HttpOnly, SameSite=Lax cookie scoped to /go/paypal suppresses repeats for 120 seconds when the browser returns it. No donor identity, address or invoice identifier is put in the event. Public device history can expose the reference and timing.
The worker posts a fixed SOL37 notification via /unified-clock/esp/api/command to sol-dongle-f2339c. At most one attempt every 21 seconds. Queued events expire after 120 seconds. Unknown outcomes are not silently retried. An ack records firmware acknowledgment only. PayPal navigation proceeds even on a log or display failure.

## Acceptance and rollback
Before switching Gmail to the hybrid file, check the HTTPS redirect with HEAD and verify no event. Perform one disclosed browser test from a phone, check the private ledger, firmware receipt and physical display, and verify PayPal opens without paying. Confirm a repeat within two minutes does not create another alert. Revert to the direct template if needed. Keep the redirect available for previously sent hybrid mail.

## Reconciliation
Read ref, created, state, receipt, paypal_tx and matched from the private events table. Timestamps use Unix seconds. Only after checking the completed transaction, recipient, amount and currency in PayPal and independently establishing the link, run python support.py --match REF VERIFIED_TX locally. A transaction may be matched only once. Never match by timing alone. This does not apply funds to invoices. The direct donation URL has no verified reference passthrough. Automatic reconciliation and a hosted status page are not enabled.
