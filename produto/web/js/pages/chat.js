/* Balik Rumah - F4, contact chat (T6). Classic script; loaded after embedder.js, api.js and ui.js.
   Role: a finder link (#t=ID&k=TOKEN) sends X-Finder-Token and the server answers as finder;
   without a token the cookie session answers as owner. The token lives in sessionStorage only. */
(function () {
  'use strict';
  var BR = window.BR;
  var ui = BR.ui;
  var api = BR.api;
  var t = ui.t;
  var POLL_MS = 5000;
  var STATE_KEY = { pending_owner: 'F4_STATE_PENDING', open: 'F4_STATE_OPEN', closed: 'F4_STATE_CLOSED' };

  function $(id) { return document.getElementById(id); }

  var frag = api.finder.readFragment();
  var threadId = frag.t || '';
  var token = frag.k || '';
  var busy = false;
  var loading = false;
  var pollTimer = null;
  var last = null;
  var erased = false;

  if (threadId) {
    try {
      if (token) sessionStorage.setItem('br_chat_k_' + threadId, token);
      else token = sessionStorage.getItem('br_chat_k_' + threadId) || '';
    } catch (e) { /* storage blocked: the link fragment still works */ }
  }

  function errorInto(box, err, retry) {
    ui.setState(box, 'error', { text: ui.errorText(err), onRetry: retry || null });
  }

  /* Errors from a user action go to #notice, so the next poll cannot clear them. */
  function actionError(err) {
    ui.setState($('notice'), 'error', { text: ui.errorText(err) });
  }

  /* The lock notice stays while the owner's mark is locked, and goes away when it is not. */
  function setLockBox(err) {
    var box = $('lock-box');
    box.hidden = !err;
    if (err) ui.setState(box, 'error', { text: ui.errorText(err) });
    else ui.clear(box);
  }

  /* ---------- owner's chat list (no thread in the address) ---------- */
  function showList() {
    $('list-box').hidden = false;
    var box = $('list-state');
    ui.setState(box, 'loading');
    Promise.all([api.listThreads(), api.listPets()]).then(function (res) {
      var rows = (res[0] && res[0].threads) || [];
      var names = {};
      ((res[1] && res[1].pets) || []).forEach(function (p) { names[p.pet_id] = p.name || ''; });
      var list = $('list');
      ui.clear(list);
      if (!rows.length) {
        ui.setState(box, 'empty', { text: t('F4_NO_CHATS') });
        return;
      }
      ui.setState(box, 'success');
      rows.forEach(function (row) {
        list.appendChild(ui.el('li', null, [
          ui.el('a', { href: 'chat.html#t=' + encodeURIComponent(row.thread_id), text: names[row.pet_id] || t('F4_TITLE') }),
          ui.el('span', { class: 'muted', text: ' ' + t(STATE_KEY[row.state] || 'F4_STATE_PENDING') + ' · ' + ui.formatDateTime(row.created_at) })
        ]));
      });
    }, function (err) {
      errorInto(box, err, showList);
    });
  }

  /* ---------- one thread ---------- */
  function showThread() {
    $('thread').hidden = false;
    loadThread(true);
    pollTimer = setInterval(function () {
      if (document.visibilityState === 'visible' && !busy) loadThread(false);
    }, POLL_MS);
    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'visible' && !busy) loadThread(false);
    });
  }

  var reloadAfter = false;
  function loadThread(first) {
    if (loading) { reloadAfter = true; return; }
    loading = true;
    var box = $('state');
    if (first) ui.setState(box, 'loading');
    api.getThread(threadId, token || null).then(function (d) {
      loading = false;
      last = d;
      /* A good read clears an earlier error box (a failed send, for example). */
      if (first || box.dataset.state === 'error') ui.setState(box, 'success');
      render(d);
      if (reloadAfter) { reloadAfter = false; loadThread(false); }
    }, function (err) {
      loading = false;
      if (first || !last) errorInto(box, err, function () { loadThread(true); });
      if (reloadAfter) { reloadAfter = false; loadThread(false); }
    });
  }

  function fmtDate(iso) { return iso ? ui.formatDate(iso) : ''; }

  function render(d) {
    if (erased) return;
    var owner = d.role === 'owner';
    var pending = d.state === 'pending_owner';
    var closed = d.state === 'closed';
    var confirmed = !!d.owner_confirmed_at;

    $('thread-body').hidden = false;
    $('title').textContent = t(owner ? 'F4_TITLE_OWNER' : 'F4_TITLE');
    if ($('pair').hidden && d.sighting && d.pet) {
      /* The found photo may be gone after its retention period: hide that side only. */
      $('img-found').onerror = function () { this.closest('figure').hidden = true; };
      $('img-found').src = d.sighting.thumb_url;
      $('cap-found').textContent = t('F4_PHOTO_FOUND', { area: d.sighting.area });
      $('img-pet').src = d.pet.thumb_url || '';
      $('pair').hidden = false;
    }
    $('chat-state').textContent = t(STATE_KEY[d.state] || 'F4_STATE_PENDING');
    $('pending-box').hidden = !pending;
    $('closed-box').hidden = !closed;
    $('confirmed-box').hidden = !confirmed;
    if (confirmed) {
      $('confirmed-text').textContent = t('OWNER_CONFIRMED', {
        registered: fmtDate(d.pet_registered_at),
        found: fmtDate(d.sighting && d.sighting.created_at)
      });
    }

    /* Finder: keep the private link visible (the token is in the address already). */
    var finderMode = d.role === 'finder';
    $('finder-box').hidden = !finderMode;
    if (finderMode) {
      var link = new URL(api.finder.chatLink(threadId, token), location.href).href;
      $('finder-link').href = link;
      if (!$('erase').firstChild && d.sighting && d.sighting.thumb_url) {
        /* /media/<sighting id>.jpg */
        var sightingId = d.sighting.thumb_url.split('/').pop().replace('.jpg', '');
        $('erase').appendChild(ui.eraseButton({
          label: 'ERASE_FOUND', confirm: 'ERASE_FOUND_CHAT_CONFIRM',
          run: function () { return api.eraseSighting(sightingId, token); },
          done: function () {
            erased = true;
            clearInterval(pollTimer);
            $('thread-body').hidden = true;
            ui.setState($('state'), 'success', { node: ui.banner('ok', t('ERASE_DONE')) });
          }
        }));
      }
    }

    /* Owner block: only for the owner, only while pending. The mark box is kept while it stays visible. */
    var showOwner = owner && pending;
    $('owner-box').hidden = !showOwner;
    if (showOwner && d.mark) {
      var locked = d.mark.locked_until;
      $('mark').disabled = !!locked;
      $('mark-btn').disabled = !!locked;
      setLockBox(locked ? { code: 'MARK_LOCKED', detail: { until: locked } } : null);
    } else {
      setLockBox(null);
    }

    /* Messages: the list is rebuilt, the composer keeps what was typed. */
    var msgs = d.messages || [];
    var list = $('messages');
    ui.clear(list);
    msgs.forEach(function (m) {
      var mine = m.sender_role === d.role;
      list.appendChild(ui.el('li', { class: 'msg' + (mine ? ' msg-mine' : '') }, [
        ui.el('p', { text: m.text }),
        ui.el('small', { class: 'muted', text: t(mine ? 'F4_FROM_ME' : m.sender_role === 'owner' ? 'F4_FROM_OWNER' : 'F4_FROM_FINDER') + ' · ' + ui.formatDateTime(m.sent_at) })
      ]));
    });
    $('messages-empty').hidden = msgs.length > 0 || d.state !== 'open';

    var open = d.state === 'open';
    $('msg').disabled = !open || busy;
    $('send-btn').disabled = !open || busy;
    $('msg-form').hidden = !open;
    $('close-btn').hidden = closed;

    if (owner && closed && confirmed && endedHere) showInvite(d);
  }

  function sendMessage(ev) {
    ev.preventDefault();
    var input = $('msg');
    var text = input.value.trim();
    if (!text || busy) return;
    busy = true;
    $('sending').hidden = false;
    $('send-btn').disabled = true;
    input.disabled = true;
    api.sendMessage(threadId, text, token || null).then(function () {
      input.value = '';
      done();
      ui.clear($('notice'));
      loadThread(false);
    }, function (err) {
      done();
      actionError(err);
    });
    function done() {
      busy = false;
      $('sending').hidden = true;
      input.disabled = false;
      $('send-btn').disabled = !(last && last.state === 'open');
      $('msg').disabled = !(last && last.state === 'open');
    }
  }

  function confirmOwner(ev) {
    ev.preventDefault();
    var input = $('mark');
    var value = input.value;
    $('mark-btn').disabled = true;
    api.confirmOwner(threadId, value).then(function () {
      input.value = '';
      $('mark-btn').disabled = false;
      ui.clear($('notice'));
      loadThread(false);
    }, function (err) {
      $('mark-btn').disabled = false;
      if (err && err.code === 'INVALID') {
        ui.fieldError(input, t('FIELD_INVALID'));
        actionError({ code: 'UNKNOWN' });
        return;
      }
      if (err && err.code === 'MARK_MISMATCH') input.select();
      actionError(err);
      if (err && (err.code === 'MARK_MISMATCH' || err.code === 'MARK_LOCKED')) loadThread(false);
    });
  }

  function reportChat() {
    api.report('thread', threadId, t('F4_BUTTON_REPORT')).then(function () {
      ui.setState($('notice'), 'success', { node: ui.banner('ok', t('F4_REPORTED')) });
    }, function (err) {
      actionError(err);
    });
  }

  var endedHere = false;
  function closeChat() {
    api.closeThread(threadId, token || null).then(function () {
      endedHere = true;
      loadThread(false);
    }, function (err) {
      actionError(err);
    });
  }

  /* After a confirmed chat is ended by its owner: one support invite, with the pet's name for the dedication. */
  var inviteShown = false;
  function showInvite(d) {
    if (inviteShown) return;
    inviteShown = true;
    var box = $('thanks-box');
    var petId = d.pet && d.pet.pet_id;
    api.listPets().then(function (r) {
      var name = '', lost = false;
      ((r && r.pets) || []).forEach(function (p) { if (p.pet_id === petId) { name = p.name || ''; lost = p.status === 'lost'; } });
      /* Still reported lost: the chat ended without a reunion, so nothing to thank for yet. lost.html asks later. */
      if (lost) return;
      ui.clear(box).appendChild(ui.supportInvite(name, function () { box.hidden = true; }));
      box.hidden = false;
    }, function () { /* no invite if the pet list cannot be read */ });
  }

  ui.init().then(function () {
    /* Moving from the owner's list to a thread only changes the fragment: reload to start the thread view. */
    window.addEventListener('hashchange', function () { location.reload(); });
    document.title = t('F4_TITLE') + ' - Balik Rumah';
    $('msg-form').addEventListener('submit', sendMessage);
    $('mark-form').addEventListener('submit', confirmOwner);
    $('report-btn').addEventListener('click', reportChat);
    $('close-btn').addEventListener('click', closeChat);
    $('copy-btn').addEventListener('click', function () {
      function say(key) { $('copy-note').textContent = t(key); }
      if (!navigator.clipboard) { say('COPY_FAIL'); return; }
      navigator.clipboard.writeText($('finder-link').href).then(function () { say('COPY_DONE'); }, function () { say('COPY_FAIL'); });
    });
    if (!threadId) showList();
    else showThread();
  });
})();
