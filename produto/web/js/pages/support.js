/* Balik Rumah - F6, Shelter Supporter (simulated) (T6). Classic script; loaded after ui.js.
   The subscription buys nothing in the search: no ordering, limit, alert or chat changes. */
(function () {
  'use strict';
  var BR = window.BR;
  var ui = BR.ui;
  var api = BR.api;
  var t = ui.t;

  function $(id) { return document.getElementById(id); }

  function message(err) {
    return err && err.code === 'CONTACT_DETAILS' ? ui.t('WALL_CONTACT_DETAILS') : ui.errorText(err);
  }

  function errorInto(err) {
    ui.setState($('state'), 'error', { text: message(err), onRetry: start });
  }

  /* Shelter list from the server config (fictional demo names). */
  function fillShelters() {
    var select = $('shelter');
    return api.config().then(function (cfg) {
      ui.clear(select);
      (cfg.shelters || []).forEach(function (s) {
        var label = s.name + (s.is_demo ? ' ' + t('DEMO_LABEL') : '');
        select.appendChild(ui.el('option', { value: s.shelter_id, text: label }));
      });
    });
  }

  /* Owner state from /api/me. A 401 means no account yet: the form is shown and the account
     is created with the first tap on Pay (ensureSession), never before. */
  function refresh(quiet) {
    /* quiet: the screen already shows the result of the user's own action, so no loading bar. */
    if (!quiet) ui.setState($('state'), 'loading');
    return api.me().then(function (me) {
      render(me.subscription || null);
      loadPayments();
    }, function (err) {
      if (quiet) {
        /* The action worked but the refresh did not: keep its result, never offer a second cancel. */
        $('cancel-box').hidden = true;
        if (!(err && err.status === 401)) errorInto(err);
        return;
      }
      if (err && err.status === 401) {
        render(null);
        $('payments-box').hidden = true;
        return;
      }
      errorInto(err);
    });
  }

  /* The account's own payments, as receipts: fee and net shown, nothing else. The block stays hidden
     when there is no account or no payment yet. */
  function loadPayments() {
    api.myPayments().then(function (r) {
      var list = (r && r.payments) || [];
      var holder = $('payments');
      ui.clear(holder);
      $('payments-box').hidden = !list.length;
      list.forEach(function (p) {
        var statusKey = p.status === 'approved' ? 'PAYMENT_STATUS_APPROVED'
          : p.status === 'declined' ? 'PAYMENT_STATUS_DECLINED' : null;
        holder.appendChild(ui.el('section', { class: 'receipt' }, ui.el('dl', null, [
          ui.receiptLine(t('MY_PAYMENTS_PAID'), ui.formatDate(p.paid_at)),
          ui.receiptLine(t('MY_PAYMENTS_SHELTER'), p.shelter_name || ''),
          ui.receiptLine(t('MY_PAYMENTS_AMOUNT'), p.amount_sen),
          ui.receiptLine(t('MY_PAYMENTS_FEE'), p.fee_sen),
          ui.receiptLine(t('MY_PAYMENTS_NET'), p.net_sen),
          ui.receiptLine(t('MY_PAYMENTS_STATUS'), statusKey ? t(statusKey) : (p.status || ''))
        ])));
      });
    }, function () {
      /* No account yet (401) or the list cannot be read: the block stays hidden. */
      $('payments-box').hidden = true;
    });
  }

  /* Came from the support invite after a pet was found: prefill the dedication (still editable). */
  function prefillDedication() {
    var raw = null;
    try {
      raw = sessionStorage.getItem('br_thanks');
      sessionStorage.removeItem('br_thanks');
    } catch (e) { /* storage blocked: no prefill */ }
    if (!raw) return;
    var name = '';
    try { name = String(JSON.parse(raw).name || ''); } catch (e) { name = ''; }
    $('tribute').value = t(name ? 'FOUND_THANKS_DEDICATION' : 'FOUND_THANKS_DEDICATION_NONAME', { name: name });
  }

  function render(sub) {
    var active = !!(sub && sub.status === 'active');
    var cancelled = !!(sub && sub.status === 'cancelled');
    $('status-box').hidden = !(active || cancelled);
    $('cancel-box').hidden = !active;
    $('status-text').textContent = active ? t('F6_SUCCESS') : (cancelled ? t('F6_CANCELLED') : '');
    $('see-panel').hidden = !active;
    $('form').hidden = active;
    /* The empty hint only makes sense while no shelter is chosen. */
    if (!active && !$('shelter').value) ui.setState($('state'), 'empty', { text: t('F6_EMPTY') });
    else ui.setState($('state'), 'success');
  }

  function subscribe(ev) {
    ev.preventDefault();
    var wall = $('wall').value.trim();
    var tribute = $('tribute').value.trim();
    var body = {
      shelter_id: $('shelter').value,
      wall_name: wall || null,
      tribute: tribute || null,
      simulate: $('simulate').value
    };
    $('pay-btn').disabled = true;
    ui.setState($('state'), 'loading', { text: t('F6_LOADING') });
    api.ensureSession()
      .then(function () { return api.subscribe(body); })
      .then(function () {
        $('pay-btn').disabled = false;
        render({ status: 'active' });
        ui.announce(t('F6_SUCCESS'));
        refresh(true);
      }, function (err) {
        /* No retry button here: the Pay button already is the retry, and the typed values stay. */
        $('pay-btn').disabled = false;
        ui.setState($('state'), 'error', { text: message(err) });
      });
  }

  function cancel() {
    $('cancel-btn').disabled = true;
    api.cancelSubscription().then(function () {
      $('cancel-btn').disabled = false;
      render({ status: 'cancelled' });
      ui.announce(t('F6_CANCELLED'));
      refresh(true);
    }, function (err) {
      $('cancel-btn').disabled = false;
      errorInto(err);
    });
  }

  /* Retry reloads the shelter list too, not only the owner state. */
  function start() {
    return fillShelters().then(refresh, errorInto);
  }

  ui.init().then(function () {
    document.title = t('F6_TITLE') + ' - Balik Rumah';
    $('form').addEventListener('submit', subscribe);
    $('cancel-btn').addEventListener('click', cancel);
    prefillDedication();
    start();
  });
})();
