(() => {
  'use strict';

  const groups = [
    ['Invoice', 'Number', 'Project', 'Service period', 'Project or PO number', 'Issue date', 'Due date', 'Terms'],
    ['Bill to', 'Client name', 'First name', 'Company', 'Client email', 'Billing address'],
    ['From', 'Business name', 'Contact email', 'Phone'],
    ['Amounts and notes', 'Discount', 'Tax rate', 'Paid', 'Other payment instructions', 'Service notes and agreed terms']
  ];
  const columns = ['service', 'details', 'date', 'qty', 'unit', 'rate'];
  const amounts = ['Subtotal', 'Tax', 'Total', 'Balance'];
  const multiline = ['Billing address', 'Other payment instructions', 'Service notes and agreed terms', 'details'];
  let current;

  function el(tag, className = '', text = '') {
    const node = document.createElement(tag);
    node.className = className;
    node.textContent = text;
    return node;
  }

  function button(action, label, handler, style = '') {
    const node = el('button', style, label);
    node.type = 'button';
    node.dataset.invoiceAction = action;
    node.addEventListener('click', () => {
      if (node.isConnected && !node.closest('[inert]')) handler();
    });
    return node;
  }

  // Parse in inert template contents so resources never load in the Desk.
  function previewFrame(html) {
    const template = document.createElement('template');
    template.innerHTML = html;
    const allowed = 'div p h2 b br a table thead tbody tfoot tr td th span strong em'.split(' ');
    for (const node of template.content.querySelectorAll('*')) {
      if (node.namespaceURI !== 'http://www.w3.org/1999/xhtml' || !allowed.includes(node.localName)) {
        node.remove();
        continue;
      }
      for (const attr of [...node.attributes]) {
        if (!['style', 'width', 'colspan', 'align', 'cellpadding', 'cellspacing', 'bgcolor'].includes(attr.name)) {
          node.removeAttribute(attr.name);
        }
      }
    }
    const frame = el('iframe');
    frame.title = 'Private invoice preview with links disabled';
    frame.setAttribute('sandbox', '');
    frame.referrerPolicy = 'no-referrer';
    frame.srcdoc = `<!doctype html><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"><meta name="format-detection" content="telephone=no">` + template.innerHTML;
    return frame;
  }

  function close() {
    const session = current;
    if (!session) return;
    current = null;
    session.abort.abort();
    session.dialog.close();
    session.dialog.replaceChildren();
    session.dialog.remove();
  }

  function launch(apiFetch, ticketId) {
    close();
    const dialog = el('dialog', 'sol-invoice');
    const session = current = {dialog, abort: new AbortController()};
    const header = el('header');
    const title = el('h2', '', ticketId == null ? 'Active links' : 'Invoice editor');
    title.id = 'sol-invoice-title';
    title.tabIndex = -1;
    dialog.setAttribute('aria-labelledby', title.id);
    const status = el('div', 'si-status');
    status.setAttribute('role', 'status');
    const body = el('div', 'si-body');
    const nav = el('div', 'si-actions');
    header.append(title, nav, button('close', 'Close', close));
    dialog.append(header, status, body);
    dialog.addEventListener('cancel', event => {
      event.preventDefault();
      close();
    });
    dialog.addEventListener('close', () => { if (current === session) close(); });
    document.body.append(dialog);
    dialog.showModal();

    let busy = false;
    let editor;
    let snapshot;
    const active = () => current === session && dialog.open;
    const links = button('shares', 'Active links', showShares);
    const review = button('preview', 'Preview invoice', preview, 'si-primary');
    const edit = button('edit', 'Edit invoice', showEditor);

    function message(text, error = false) {
      status.classList.toggle('si-error', error);
      status.textContent = text;
    }

    function screen(heading, content, ...actions) {
      title.textContent = heading;
      nav.replaceChildren(...actions);
      body.replaceChildren(content);
      body.scrollTop = 0;
      message('');
      title.focus({preventScroll: true});
    }

    // Serialize actions in this dialog. Close and logout always remain available.
    async function run(progress, task, hint = '') {
      if (busy || !active()) return;
      busy = true;
      nav.inert = body.inert = true;
      message(progress);
      try {
        await task();
      } catch (error) {
        if (active()) message((error?.message || 'Request failed.') + hint, true);
      } finally {
        if (active()) {
          busy = false;
          nav.inert = body.inert = false;
        }
      }
    }

    function request(path, payload) {
      const options = {signal: session.abort.signal};
      if (payload) Object.assign(options, {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)
      });
      return apiFetch('/api/desk-invoices/' + path, options);
    }

    function field(key, value) {
      const wide = multiline.includes(key) || /[\r\n]/.test(value);
      const suffix = key === 'Tax rate' ? ' (%)' : '';
      const label = el('label', wide ? 'si-wide' : '', key[0].toUpperCase() + key.slice(1) + suffix);
      const input = el(wide ? 'textarea' : 'input');
      input.dataset.invoiceField = key;
      input.autocomplete = 'off';
      if (['qty', 'rate', 'Discount', 'Tax rate', 'Paid'].includes(key)) input.inputMode = 'decimal';
      input.value = value ?? '';
      label.append(input);
      return label;
    }

    function buildEditor({fields, items}) {
      if (!fields || !Array.isArray(items) || !items.length || items.length > 20) {
        throw new Error('Invalid invoice draft.');
      }
      const form = el('div', 'si-stack');
      form.append(el('p', 'si-note', 'Ticket ' + ticketId + ' · Private draft. Closing discards your edits.'));
      const list = el('div', 'si-stack');
      const add = button('add', 'Add service', () => appendItem({qty: '1'}, true));

      function numberItems() {
        add.disabled = list.childElementCount >= 20;
        [...list.children].forEach((row, index) => {
          row.querySelector('legend').textContent = 'Service ' + (index + 1);
          const remove = row.querySelector('button');
          remove.disabled = list.childElementCount === 1;
          remove.setAttribute('aria-label', 'Remove service ' + (index + 1));
        });
      }

      function appendItem(item, focus = false) {
        if (list.childElementCount >= 20) return;
        const row = el('fieldset', 'si-grid si-item');
        row.append(el('legend'), ...columns.map(key => field(key, item[key])));
        row.append(button('remove', 'Remove', () => {
          if (list.childElementCount <= 1) return;
          const next = row.nextElementSibling || row.previousElementSibling;
          row.remove();
          numberItems();
          next.querySelector('input').focus();
        }, 'si-danger'));
        list.append(row);
        numberItems();
        if (focus) row.querySelector('input').focus();
      }

      items.forEach(item => appendItem(item));
      for (const [heading, ...keys] of groups) {
        if (heading === 'Amounts and notes') {
          form.append(el('h3', '', 'Itemized services · USD'), list, add);
        }
        const section = el('fieldset', 'si-grid');
        section.append(el('legend', '', heading), ...keys.map(key => field(key, fields[key])));
        form.append(section);
      }
      return form;
    }

    function showEditor() {
      snapshot = null;
      screen('Invoice editor', editor, links, review);
    }

    function start() {
      const retry = button('retry', 'Retry loading draft', start);
      screen('Invoice editor', retry);
      return run('Preparing private draft…', async () => {
        const draft = await request('start', {ticketId});
        if (!active()) return;
        editor = buildEditor(draft);
        showEditor();
      });
    }

    function readDraft() {
      const read = root => Object.fromEntries([...root.querySelectorAll('[data-invoice-field]')]
        .map(input => [input.dataset.invoiceField, input.value]));
      const sections = [...editor.querySelectorAll('fieldset:not(.si-item)')];
      const fields = Object.assign({}, ...sections.map(read));
      return {ticketId, fields, items: [...editor.querySelectorAll('.si-item')].map(read)};
    }

    function preview() {
      return run('Building private preview…', async () => {
        const draft = readDraft();
        const {html, digest, totals} = await request('preview', draft);
        if (!active()) return;
        if (!html || !digest || amounts.some(key => typeof totals?.[key] !== 'string')) {
          throw new Error('Incomplete preview. Please try again.');
        }
        const panel = el('div', 'si-preview');
        const summary = el('div', 'si-stack');
        const values = el('dl');
        for (const key of amounts) values.append(el('dt', '', key), el('dd', '', '$' + totals[key]));
        const label = el('label', '', 'Link lifetime');
        const days = el('select');
        days.dataset.invoiceDays = '';
        for (let i = 1; i <= 30; i++) days.add(new Option(i + (i === 1 ? ' day' : ' days'), String(i)));
        days.value = '7';
        label.append(days);
        const publish = button('publish', 'Publish on Listing the Unlisted', () => {
          if (snapshot !== draft || JSON.stringify(draft) !== JSON.stringify(readDraft())) {
            showEditor();
            message('Preview your changes before publishing.', true);
            return;
          }
          run('Publishing invoice…', async () => {
            const {share} = await request('publish', {...draft, digest, days: Number(days.value)});
            if (!active()) return;
            snapshot = null;
            const result = el('div', 'si-stack');
            result.append(warning(), shareCard(share));
            screen('Published link', result, edit, links);
            message('Invoice published. Copy this link to share it.');
          }, ' Check active links before trying again.');
        }, 'si-primary');
        summary.append(el('h3', '', 'Invoice totals · USD'), values,
          el('p', '', 'Links are disabled in this private preview.'), warning(), label, publish);
        panel.append(previewFrame(html), summary);
        snapshot = draft;
        screen('Private preview', panel, edit, links);
      });
    }

    function warning() {
      return el('p', 'si-note', 'Anyone with the link can read the published invoice until it expires or you revoke it.');
    }

    function shareCard(share) {
      const {id, number, ticketId, url, expires} = share;
      const card = el('article', 'si-stack');
      card.append(el('h3', '', 'Invoice #' + number + ' · ' + ticketId),
        el('p', '', 'Expires ' + new Date(expires * 1000).toLocaleString()));
      const actions = el('div', 'si-actions');
      let valid = false;
      try {
        const link = new URL(url);
        valid = link.origin === "https://sol.system42.one" && !link.username && !link.password &&
          /^\/\.unlisted\/file-share\/[A-Za-z0-9_-]{24,80}\/$/.test(link.pathname) && !link.search && !link.hash;
      } catch {}
      if (valid) {
        const input = el('input');
        input.readOnly = true;
        input.value = url;
        input.setAttribute('aria-label', 'Invoice link');
        const open = el('a', '', 'Open');
        open.dataset.invoiceAction = 'open';
        open.href = url;
        open.target = '_blank';
        open.rel = 'noopener noreferrer';
        const copy = button('copy', 'Copy link', async () => {
          try {
            await navigator.clipboard.writeText(url);
            if (active() && copy.isConnected && !busy) message('Invoice link copied.');
          } catch {
            if (!active() || !copy.isConnected || busy) return;
            input.focus();
            input.select();
            message('Link selected. Use your device’s Copy command.');
          }
        });
        card.append(input);
        const email = button('email', 'Download email HTML', () => run('Preparing email…', async () => {
          const {html} = await request('email', {id});
          if (!active()) return;
          const file = new Blob([html], {type: 'text/html;charset=utf-8'});
          const download = document.createElement('a');
          download.href = URL.createObjectURL(file);
          download.download = 'invoice-email.html';
          download.click();
          setTimeout(() => URL.revokeObjectURL(download.href), 60000);
          message('Email HTML prepared with the hosted link. Nothing was sent.');
        }));
        actions.append(open, copy, email);
      } else card.append(el('p', 'si-error', 'Invalid share URL.'));
      const confirm = el('div', 'si-actions');
      const revoke = button('revoke', 'Revoke', () => {
        actions.replaceWith(confirm);
        cancel.focus();
      }, 'si-danger');
      const cancel = button('cancel-revoke', 'Cancel', () => {
        confirm.replaceWith(actions);
        revoke.focus();
      });
      confirm.append(el('strong', '', 'Revoke this link immediately?'), cancel,
        button('confirm-revoke', 'Confirm revoke', () => run('Revoking link…', async () => {
          const result = await request('revoke', {id});
          if (!active()) return;
          if (!result.ok) throw new Error('Revocation was not confirmed.');
          card.replaceChildren(el('p', '', 'Link revoked for invoice #' + number + '.'));
          message('Invoice link revoked.');
          title.focus();
        }), 'si-danger'));
      actions.append(revoke);
      card.append(actions);
      return card;
    }

    function showShares() {
      const list = el('div', 'si-stack');
      const refresh = button('refresh', 'Refresh', load);
      function load() {
        return run('Loading active links…', async () => {
          const {shares} = await request('shares');
          if (!active()) return;
          list.replaceChildren(warning(), ...shares.map(shareCard));
          if (!shares.length) list.append(el('p', '', 'No active links.'));
          message('Active links updated.');
        });
      }
      snapshot = null;
      screen('Active links', list, ...(editor ? [edit] : []), refresh);
      return load();
    }

    return ticketId == null ? showShares() : start();
  }

  window.SolInvoice = {
    open: (ticket, apiFetch) => launch(apiFetch, ticket.requestId),
    manage: apiFetch => launch(apiFetch),
    close
  };
})();
