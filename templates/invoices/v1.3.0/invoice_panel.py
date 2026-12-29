"""Owner-only invoice links for the GTK share manager."""

import http.client
import json
import os
import re
from pathlib import Path
import socket
import struct
import threading
import time
from typing import NamedTuple
from urllib.parse import urlsplit


class _OwnerConnection(http.client.HTTPConnection):
    def connect(self):
        path = Path.home() / '.local/state/sol37-invoices/owner.sock'
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(str(path))
        creds = self.sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i'))
        if struct.unpack('3i', creds)[1] != os.geteuid():
            raise PermissionError('Unexpected owner socket peer')


def _request(share_id=None):
    conn = _OwnerConnection('localhost', timeout=5)
    try:
        if share_id is None:
            conn.request('GET', '/api/desk-invoices/shares')
        else:
            conn.request('POST', '/api/desk-invoices/revoke', json.dumps({'id': share_id}),
                         {'Content-Type': 'application/json'})
        response = conn.getresponse()
        if not 200 <= response.status < 300:
            raise ValueError('Owner request failed')
        limit = 2 * 1024 * 1024
        data = response.read(limit + 1)
        if len(data) > limit:
            raise ValueError('Owner response too large')
        return json.loads(data)
    finally:
        conn.close()


class _Share(NamedTuple):
    number: str
    ticket: str
    local: str
    expires: float
    url: str


def _load_shares():
    items = _request()['shares']
    if not isinstance(items, list):
        raise ValueError('Invalid invoice list')
    shares = {}
    for item in items:
        key, ticket, number = (item[k] for k in ('id', 'ticketId', 'number'))
        if any(type(v) not in (str, int) or not str(v).strip() or not str(v).isprintable()
               for v in (key, ticket, number)) or key in shares:
            raise ValueError('Invalid invoice identifier')
        url, expires = item['url'], item['expires']
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or parsed.netloc != "sol.system42.one"
                or not re.fullmatch(r"/\.unlisted/file-share/[A-Za-z0-9_-]{24,80}/", parsed.path)
                or parsed.query or parsed.fragment
                or not url.isprintable() or any(c.isspace() for c in url)):
            raise ValueError('Invalid invoice URL')
        if type(expires) not in (int, float):
            raise ValueError('Invalid expiry')
        local = time.strftime('%Y-%m-%d %H:%M:%S %Z', time.localtime(expires))
        shares[key] = _Share(str(number), str(ticket), local, expires, url)
    return shares


def mount(tabs):
    # The host selects GTK 3 before constructing the owner console.
    from gi.repository import Gdk, GLib, Gtk

    panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    panel.set_border_width(20)
    warning = 'Anyone with a link can view the invoice until it expires or you revoke it. Share it privately.'
    panel.pack_start(Gtk.Label(label=warning, xalign=0), False, False, 0)
    controls = Gtk.Box(spacing=8)
    panel.pack_start(controls, False, False, 0)
    refresh = Gtk.Button(label='Refresh')
    copy = Gtk.Button(label='Copy URL')
    revoke = Gtk.Button(label='Revoke link…')
    for button in (refresh, copy, revoke):
        controls.pack_start(button, False, False, 0)
    status = Gtk.Label(xalign=0)
    panel.pack_start(status, False, False, 0)
    store = Gtk.ListStore(str, str, str, object)
    tree = Gtk.TreeView(model=store)
    for column, title in enumerate(('Invoice number', 'Ticket ID', 'Expires in local time')):
        tree.append_column(Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=column))
    scroll = Gtk.ScrolledWindow()
    scroll.add(tree)
    panel.pack_start(scroll, True, True, 0)
    selection = tree.get_selection()
    shares = {}
    busy = closed = False
    timer = None

    def selected():
        model, row = selection.get_selected()
        return model[row][3] if row is not None else None

    def update_buttons(*_):
        item = shares.get(selected())
        refresh.set_sensitive(not busy)
        copy.set_sensitive(not busy and item is not None and item.expires > time.time())
        revoke.set_sensitive(not busy and item is not None)

    def finished(result, message):
        nonlocal busy, shares
        if closed:
            return False
        busy = False
        if result is None:
            message += 'Invoice links unavailable. Try Refresh.'
            result = {}
        if result != shares:
            previous = selected()
            shares = result
            store.clear()
            for key, item in shares.items():
                row = store.append([item.number, item.ticket, item.local, key])
                if key == previous:
                    selection.select_iter(row)
        for row in store:
            item = shares[row[3]]
            label = item.local + (' · Expired' if item.expires <= time.time() else '')
            if row[2] != label:
                row[2] = label
        status.set_text(message or ('Select an invoice link.' if shares else 'No invoice links.'))
        update_buttons()
        return False

    def start(key=None, quiet=False):
        nonlocal busy
        if busy or closed or not panel.get_mapped():
            return
        busy = True
        update_buttons()
        if not quiet:
            status.set_text('Refreshing…' if key is None else 'Revoking link…')

        def work():
            message = ''
            if key is not None:
                try:
                    confirmed = _request(key).get('ok') is True
                except Exception:
                    confirmed = False
                message = 'Link revoked. ' if confirmed else 'Revocation unconfirmed. Check the list. '
            try:
                result = _load_shares()
            except Exception:
                result = None
            GLib.idle_add(finished, result, message)

        threading.Thread(target=work, daemon=True).start()

    def copy_link(_):
        item = shares.get(selected())
        if busy or item is None:
            return
        if item.expires <= time.time():
            status.set_text('This link has expired.')
            update_buttons()
            return
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(item.url, -1)
        status.set_text('Invoice URL copied. Share it privately.')

    def confirm_revoke(_):
        nonlocal busy
        key = selected()
        if busy or key is None:
            return
        busy = True
        update_buttons()
        number, ticket = shares[key][:2]
        dialog = Gtk.MessageDialog(transient_for=panel.get_toplevel(), modal=True,
                                   destroy_with_parent=True, message_type=Gtk.MessageType.WARNING,
                                   text=f'Revoke the link for invoice {number} on ticket {ticket}?')
        dialog.format_secondary_text('Everyone using this link will lose access.')
        dialog.add_buttons('Cancel', Gtk.ResponseType.CANCEL, 'Revoke link', Gtk.ResponseType.ACCEPT)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        response = dialog.run()
        dialog.destroy()
        busy = False
        if not closed:
            update_buttons()
            if response == Gtk.ResponseType.ACCEPT:
                start(key)

    def poll():
        start(quiet=True)
        return True

    def mapped(_):
        nonlocal timer
        timer = GLib.timeout_add_seconds(60, poll)
        start()

    def unmapped(_):
        nonlocal timer
        if timer is not None:
            GLib.source_remove(timer)
            timer = None

    def destroyed(widget):
        nonlocal closed
        closed = True
        unmapped(widget)

    selection.connect('changed', update_buttons)
    refresh.connect('clicked', lambda _: start())
    copy.connect('clicked', copy_link)
    revoke.connect('clicked', confirm_revoke)
    panel.connect('map', mapped)
    panel.connect('unmap', unmapped)
    panel.connect('destroy', destroyed)
    update_buttons()
    tabs.append_page(panel, Gtk.Label(label='Invoice shares'))
