/* Balik Rumah - F7, transparency panel as a receipt (T6). Classic script; loaded after ui.js.
   Figures come from /api/panel and are simulated. The sponsor form posts to /api/sponsor; the name is never shown here.
   Sen are shown as RM. */
(function () {
  'use strict';
  var BR = window.BR;
  var ui = BR.ui;
  var api = BR.api;
  var t = ui.t;

  function $(id) { return document.getElementById(id); }

  /* The sponsorship confirmation is spoken once the panel has finished reloading, so a screen reader
     does not end on "loading". */
  var pendingSponsorNote = false;
  function sayPendingSponsorNote() {
    if (!pendingSponsorNote) return;
    pendingSponsorNote = false;
    ui.announce(t('F7_SPONSOR_SUCCESS'));
  }

  var seq = 0;
  function load(month) {
    var mine = ++seq;
    ui.setState($('state'), 'loading', { text: t('F7_LOADING') });
    api.panel(month || null).then(function (d) { if (mine === seq) { render(d); sayPendingSponsorNote(); } }, function (err) {
      if (mine !== seq) return;
      $('receipt-box').hidden = true;
      ui.setState($('state'), 'error', {
        text: (err && (err.code === 'NETWORK' || err.code === 'RATE_LIMIT')) ? ui.errorText(err) : t('F7_ERROR'),
        onRetry: function () { load(month); }
      });
      sayPendingSponsorNote();
    });
  }

  function render(d) {
    $('month').value = d.month;
    if (!d.gross_sen) {
      $('receipt-box').hidden = true;
      ui.setState($('state'), 'empty', { text: t('F7_EMPTY') });
      return;
    }
    ui.setState($('state'), 'success');
    $('receipt-box').hidden = false;
    $('receipt-title').textContent = d.month;
    $('seeded-box').hidden = !d.includes_seeded;

    var lines = $('lines');
    ui.clear(lines);
    lines.appendChild(ui.receiptLine(t('F7_CARD_GROSS'), d.gross_sen));
    lines.appendChild(ui.receiptLine(t('F7_CARD_FEES'), d.fees_sen));
    lines.appendChild(ui.receiptLine(t('HOSTING_LINE'), d.hosting_sen));
    lines.appendChild(ui.receiptLine(t('OPERATOR_COVERS'), d.operator_covers_sen));
    lines.appendChild(ui.receiptLine(t('F7_CARD_SUPPORTERS'), String(d.subscribers)));
    if (typeof d.sponsor_sen === 'number') lines.appendChild(ui.receiptLine(t('F7_SPONSOR_LINE'), d.sponsor_sen));
    lines.appendChild(ui.receiptLine(t('F7_ROW_TO_SHELTERS'), d.to_shelters_sen, 'total'));

    var rows = $('rows');
    ui.clear(rows);
    (d.shelters || []).forEach(function (s) {
      var name = s.name + (s.is_demo ? ' ' + t('DEMO_LABEL') : '');
      rows.appendChild(ui.el('tr', null, [
        ui.el('th', { scope: 'row', text: name }),
        ui.el('td', { text: ui.formatRM(s.amount_sen) })
      ]));
      var names = (s.supporters || []).concat(s.tributes || []);
      if (names.length) {
        rows.appendChild(ui.el('tr', null, [
          ui.el('td', { colspan: '2' }, ui.el('ul', { class: 'plain-list small' },
            names.map(function (n) { return ui.el('li', { text: n }); })))
        ]));
      }
    });
  }

  /* Simulated sponsorship. The name is sent once and not shown anywhere on this page. */
  function fillAmounts() {
    var select = $('sponsor-amount');
    ui.clear(select);
    [2000, 8000, 20000].forEach(function (sen) {
      select.appendChild(ui.el('option', { value: String(sen), text: ui.formatRM(sen) }));
    });
  }

  function sponsor(ev) {
    ev.preventDefault();
    var form = $('sponsor-form');
    var nameInput = $('sponsor-name');
    var name = nameInput.value.trim();
    var box = $('sponsor-state');
    ui.clearErrors(form);
    if (!name) {
      ui.fieldError(nameInput, t('FIELD_REQUIRED'));
      nameInput.focus();
      return;
    }
    $('sponsor-btn').disabled = true;
    ui.setState(box, 'loading', { text: t('F7_SPONSOR_LOADING') });
    api.sponsor({
      sponsor_name: name,
      amount_sen: Number($('sponsor-amount').value),
      simulate: $('sponsor-simulate').value
    }).then(function () {
      $('sponsor-btn').disabled = false;
      nameInput.value = '';
      ui.setState(box, 'success', { node: ui.banner('ok', t('F7_SPONSOR_SUCCESS')) });
      pendingSponsorNote = true;
      load($('month').value);
    }, function (err) {
      $('sponsor-btn').disabled = false;
      ui.setState(box, 'error', { text: ui.errorText(err) });
    });
  }

  ui.init().then(function () {
    document.title = t('F7_TITLE') + ' - Balik Rumah';
    $('month').addEventListener('change', function () { load($('month').value); });
    fillAmounts();
    $('sponsor-form').addEventListener('submit', sponsor);
    load('');
  });
})();
