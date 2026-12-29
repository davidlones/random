# SOL-37 invoices 1.3.0

This release adds ticket-based creation to the [Services Desk](https://sol.system42.one/services/desk/) and shared management to Listing the Unlisted. It keeps the invoice design, text placeholders, PayPal destination and Services link from 1.2.0. The hosted invoice is one HTML file with inline styling and script. It needs no separate assets.

## Issue an invoice

1. Sign in as the Desk owner, open an IT service ticket and choose **Create invoice**. Check the contact and service fields. Private ticket notes and the full ticket description stay out of the draft.
2. Fill in the invoice details. Enter 1 to 20 services, quantities, rates and any applicable discount, tax percentage or verified previous payments. The editor calculates USD amounts using decimal arithmetic, rounding each line and tax to cents. Optional numeric fields default to zero.
3. Choose **Preview invoice**. The private preview disables scripts and links. Review the dates, contact details, line items and balance. Edits or changes to the ticket require another preview. Preview authorization expires in 15 minutes.
4. Choose a lifetime of 1 to 30 days and publish only when ready. The default is seven days. Anyone with the link can read the published snapshot. Deliver the link privately. Repeated submission of the same reviewed request returns the active share.
5. Use **Invoice shares** in the Desk or the **Invoice shares** tab in Listing the Unlisted to copy or revoke that same URL. Reopen the desktop app to load a newly installed tab. The panel refreshes on entry, manually and every minute. Revocation takes effect at the server. It cannot recall copies already downloaded, printed or emailed.
6. Choose **Download email HTML** in the Desk for the issued snapshot. It includes the exact active link once in **View hosted invoice**, itemized inline HTML, one direct PayPal button and the Services link. It contains no JavaScript. The action prepares a file and sends no mail. The blank email template uses `{{HostedInvoiceURL}}`. Never send that placeholder or an expired link.

## What a tap records

The hosted PayPal link navigates directly to the existing donation address. Its listener independently starts a same-origin JSON POST to `/unified-clock/esp/api/messages` with keepalive. It does not wait, intercept navigation, add query fields or use a redirect. The email button goes straight to PayPal. Only the hosted button requests an alert.

The supported alert origin is `https://sol.system42.one`. The public handler checks browser origin. In WebKit tests, suppressing the referrer completely on the POST produced a null origin and a rejection. The POST uses strict-origin and omits credentials. PayPal receives no referring URL. A local file, another origin or blocked script retains ordinary link navigation. The alert requires a working browser connection, JavaScript and server acceptance. There is no delayed resend.

The existing [ESP messaging service](https://sol.system42.one/esp-messaging/) accepts a generic sender, an unverified activation with a random 20-character hexadecimal reference, info severity, a 20-second duration and no recipient acknowledgment request. No ticket number, name, amount, payment identifier, contact or share address goes in the notification. A five-second guard suppresses repeat notifications for the same rendered invoice in the same tab. Only the last 12 tab records are retained. The server deduplicates identical submissions for 120 seconds. A fresh independent activation has a new reference. The existing public rate limits still apply.

The Clock commits accepted submissions before attempting delivery. A missing or powered-off pocket display cannot prevent that commit. The owner service imports these records into a private SQLite ledger on startup and checks for changes every ten seconds. A firmware response, display expiry, human observation and a completed PayPal transaction are separate events. The public sender is unauthenticated. No click, receipt or device state can settle an invoice.

Use [the private reconciliation guide](RECONCILE.md) for manual verified linking. Run `python3 reconcile.py --ledger "$HOME/.local/state/sol37-invoices/activations.sqlite" list` as the owner to see reference, timestamp, submission ID, delivery information and linked status. A future importer must independently verify PayPal completion and the match before linking. The unchanged donation URL carries no correlation reference. Ambiguous transactions must remain unlinked. No automatic PayPal integration is enabled.

## Installation on SOL-37

The installation uses the existing Desk bearer authorization, local Clock database and Listing the Unlisted gateway. It does not require a new public notification API. The owner controls require the owner role and IT access. The local desktop socket accepts same-user listing and revocation only.

- Keep the source under `templates/invoices/v1.3.0/`. Install Web.html, Email.html, render.py, ticket_invoice.py, desk_service.py, publish.py, reconcile.py and route.py under `~/.local/opt/sol-invoice/1.3.0/`. Use owner-only permissions. The service creates private state under `~/.local/state/sol37-invoices/`.
- In the Desk directory, review and apply `desk.patch` using `patch -p1` after a successful dry run. Install invoice-editor.js and invoice-editor.css there. Apply `listing.patch` the same way beside local_file_share.py and install invoice_panel.py in that directory. Keep backups and preserve concurrent edits.
- The host must already have the local share gateway, Clock and Desk upstreams. Install the two user units under `~/.config/systemd/user/`. Validate the candidate with `python3 -IB route.py validate` and review the active HTTP configuration. The route tests the exact hostname by expression on the existing HTTP listener. A host matcher that enables automatic HTTPS can disrupt the listener. No global Caddy reload is required.
- Reload user unit definitions, enable both units and start sol-invoice.service before sol-invoice-route.service. Verify that anonymous listing returns 401 and permitted Desk actions work. Compare surrounding routes with the saved baseline. The registry and SQLite record must both be present to restore an active link after a service restart. Removing the runtime registry, including at a full reboot, invalidates links. Issue a fresh link after reviewing the invoice again.
- For rollback, revoke issued shares first, disable the invoice route unit, run `python3 -IB route.py remove` from the installed directory, then disable and stop the invoice service. Remove only these integration changes after checking for later edits. Preserve the private ledger. Never publish real tickets, populated invoices, capability links, activation history or reconciliation data in source control.

## Standalone files and verification

For local rendering use a private directory, `umask 077` and a JSON object keyed by the literal template fields. Supply precomputed totals for the three-row standalone templates. The ticket editor computes its own totals. The email renderer accepts the legacy JSON key `Unlisted invoice URL` if the canonical key is absent.

```sh
python3 render.py Web < fields.json > invoice.html
python3 render.py Email < issued-fields.json > email.html
PYTHONPATH="$HOME/random/bin" python3 -B -m unittest -v test_desk test_reconcile test_ticket_invoice test_offline_node
CHROME=/usr/bin/google-chrome python3 -B test_browser.py
```

Use Python 3.10 or later. Browser tests require Python Playwright, Chromium and WebKit. The disconnected-node test requires the installed SOL Clock modules. It substitutes temporary storage and a disconnected or rejecting device, then observes committed data through another connection. It never turns off hardware. Browser tests intercept requests, including PayPal. For live acceptance use synthetic data, check both copies and both revocation paths, compare the hosted bytes with the approved preview and correlate one authorized activation with its server, firmware and private records. Record any provider challenge or unavailable physical observation separately. Do not complete a payment.
