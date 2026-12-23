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
  var petsPromise = null;   /* api.listPets(), read once per page load */
  var foundState = null;    /* null | 'checking' | 'shown' | 'none' | 'done' */
  var petName = '';
  var seenCount = -1;       /* messages already on screen; -1 before the first render */
  var lastSig = '';
  var closeAsking = false;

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

  /* Pet list, cached. Resolves to an array, or null when it could not be read (and is then tried again later). */
  function getPets() {
    if (!petsPromise) {
      petsPromise = api.listPets().then(function (r) { return (r && r.pets) || []; }, function () {
        petsPromise = null;
        return null;
      });
    }
    return petsPromise;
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
    Promise.all([api.listThreads(), getPets()]).then(function (res) {
      var rows = (res[0] && res[0].threads) || [];
      var names = {};
      (res[1] || []).forEach(function (p) { names[p.pet_id] = p.name || ''; });
      var list = $('list');
      ui.clear(list);
      if (!rows.length) {
        ui.setState(box, 'empty', { text: t('F4_NO_CHATS') });
        return;
      }
      ui.setState(box, 'success');
      rows.forEach(function (row) {
        list.appendChild(ui.el('li', null, [
          ui.el('a', { href: 'chat.html#t=' + encodeURIComponent(row.thread_id), text: names[row.pet_id] || t('F4_TITLE_OWNER') }),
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
      if (document.visibilityState === 'visible' && !busy && !erased) loadThread(false);
    }, POLL_MS);
    document.addEventListener('visibilitychange', onVisible);
  }

  function onVisible() {
    if (erased) return;
    if (document.visibilityState === 'visible' && !busy) loadThread(false);
  }

  var reloadAfter = false;
  function loadThread(first) {
    if (erased) return;
    if (loading) { reloadAfter = true; return; }
    loading = true;
    var box = $('state');
    if (first) ui.setState(box, 'loading');
    api.getThread(threadId, token || null).then(function (d) {
      loading = false;
      if (erased) return;
      last = d;
      $('stale').hidden = true;
      /* A good read clears an earlier load error in #state. A failed send lives in #notice and stays. */
      if (first || box.dataset.state === 'error') ui.setState(box, 'success');
      render(d);
      if (reloadAfter) { reloadAfter = false; loadThread(false); }
    }, function (err) {
      loading = false;
      if (erased) return;
      if (first || !last) errorInto(box, err, function () { loadThread(true); });
      else $('stale').hidden = false;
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
    var title = t(owner ? 'F4_TITLE_OWNER' : 'F4_TITLE');
    $('title').textContent = title;
    document.title = title + ' - Balik Rumah';
    if ($('pair').hidden && d.sighting && d.pet) {
      /* The found photo may be gone after its retention period: hide that side only. */
      $('img-found').onerror = function () { this.closest('figure').hidden = true; };
      $('img-found').src = d.sighting.thumb_url;
      $('img-found').alt = t('F4_PHOTO_FOUND_ALT', { area: d.sighting.area });
      $('cap-found').textContent = t('F4_PHOTO_FOUND', { area: d.sighting.area });
      $('img-pet').src = d.pet.thumb_url || '';
      $('pair').hidden = false;
    }
    $('chat-state').textContent = t(STATE_KEY[d.state] || 'F4_STATE_PENDING');
    $('pending-box').hidden = !pending;
    $('pending-hint').hidden = d.role !== 'finder';
    $('closed-box').hidden = !closed;
    $('confirmed-box').hidden = !confirmed;
    if (confirmed) {
      $('confirmed-text').textContent = t('OWNER_CONFIRMED', {
        registered: fmtDate(d.pet_registered_at),
        found: fmtDate(d.sighting && d.sighting.created_at)
      });
    }
    if (owner && confirmed) checkFound(d);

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
            document.removeEventListener('visibilitychange', onVisible);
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

    /* Messages: rebuilt only when the count or the last message changed; the composer keeps what was typed. */
    var msgs = d.messages || [];
    var tail = msgs.length ? msgs[msgs.length - 1] : null;
    var sig = msgs.length + '|' + (tail ? (tail.id || '') + '|' + tail.sent_at + '|' + tail.text : '');
    if (sig !== lastSig) {
      lastSig = sig;
      var list = $('messages');
      ui.clear(list);
      msgs.forEach(function (m) {
        var mine = m.sender_role === d.role;
        list.appendChild(ui.el('li', { class: 'msg' + (mine ? ' msg-mine' : '') }, [
          ui.el('p', { text: m.text }),
          ui.el('small', { class: 'muted', text: t(mine ? 'F4_FROM_ME' : m.sender_role === 'owner' ? 'F4_FROM_OWNER' : 'F4_FROM_FINDER') + ' \u00b7 ' + ui.formatDateTime(m.sent_at) })
        ]));
      });
      if (seenCount >= 0) {
        msgs.slice(seenCount).forEach(function (m) {
          if (m.sender_role !== d.role) {
            ui.announce(t(m.sender_role === 'owner' ? 'F4_FROM_OWNER' : 'F4_FROM_FINDER') + ': ' + m.text);
          }
        });
      }
      seenCount = msgs.length;
    }
    $('messages-empty').hidden = msgs.length > 0 || d.state !== 'open';

    var open = d.state === 'open';
    $('msg').disabled = !open;
    $('send-btn').disabled = !open || busy;
    $('msg-form').hidden = !open;
    $('close-btn').hidden = closed || closeAsking;
    if (closed) { closeAsking = false; $('close-confirm').hidden = true; }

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
    input.readOnly = true;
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
      input.readOnly = false;
      var open = !!(last && last.state === 'open');
      $('send-btn').disabled = !open;
      if (open) input.focus();
    }
  }

  function confirmOwner(ev) {
    ev.preventDefault();
    var input = $('mark');
    var value = input.value;
    ui.fieldError(input, null);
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
        input.focus();
        return;
      }
      if (err && err.code === 'MARK_MISMATCH') input.select();
      actionError(err);
      if (err && (err.code === 'MARK_MISMATCH' || err.code === 'MARK_LOCKED')) loadThread(false);
    });
  }

  function reportChat() {
    var btn = $('report-btn');
    btn.disabled = true;
    api.report('thread', threadId, t('F4_BUTTON_REPORT')).then(function () {
      ui.setState($('notice'), 'success', { node: ui.banner('ok', t('F4_REPORTED')) });
      ui.announce(t('F4_REPORTED'));
    }, function (err) {
      btn.disabled = false;
      actionError(err);
    });
  }

  var endedHere = false;
  var closeYes = null;
  var closeNo = null;
  function buildCloseConfirm() {
    var box = $('close-confirm');
    var question = ui.el('p', { tabindex: '-1', id: 'close-question', text: t('F4_CLOSE_CONFIRM') });
    closeYes = ui.el('button', { type: 'button', class: 'btn btn-danger btn-auto', text: t('F4_CLOSE_YES'), onclick: closeChat });
    closeNo = ui.el('button', { type: 'button', class: 'btn btn-plain btn-auto', text: t('COMMON_CANCEL'), onclick: function () {
      closeBack();
      $('close-btn').focus();
    } });
    box.appendChild(question);
    box.appendChild(ui.el('div', { class: 'row' }, [closeYes, closeNo]));
  }
  function closeAsk() {
    closeAsking = true;
    $('close-btn').hidden = true;
    $('close-confirm').hidden = false;
    $('close-question').focus();
  }
  function closeBack() {
    closeAsking = false;
    closeYes.disabled = closeNo.disabled = false;
    $('close-confirm').hidden = true;
    $('close-btn').hidden = !!(last && last.state === 'closed');
  }
  function closeChat() {
    closeYes.disabled = closeNo.disabled = true;
    api.closeThread(threadId, token || null).then(function () {
      endedHere = true;
      closeBack();
      loadThread(false);
    }, function (err) {
      closeBack();
      actionError(err);
    });
  }

  /* Owner, confirmed chat, pet still lost: offer "I found my pet" (same call as lost.html). */
  function checkFound(d) {
    if (foundState) return;
    foundState = 'checking';
    var petId = d.pet && d.pet.pet_id;
    getPets().then(function (pets) {
      if (!pets) { foundState = null; return; }
      var lost = false;
      pets.forEach(function (p) { if (p.pet_id === petId) { petName = p.name || ''; lost = p.status === 'lost'; } });
      foundState = lost ? 'shown' : 'none';
      $('found-btn').hidden = !lost;
    });
  }

  function markFound() {
    var btn = $('found-btn');
    var petId = last && last.pet && last.pet.pet_id;
    if (!petId) return;
    btn.disabled = true;
    api.markFound(petId).then(function () {
      foundState = 'done';
      btn.hidden = true;
      btn.disabled = false;
      getPets().then(function (pets) {
        (pets || []).forEach(function (p) { if (p.pet_id === petId) p.status = 'found'; });
      });
      ui.setState($('notice'), 'success', { node: ui.banner('ok', t('F5_FOUND_OK')) });
      ui.announce(t('F5_FOUND_OK'));
      showInviteFor(petName);
    }, function (err) {
      btn.disabled = false;
      actionError(err);
    });
  }

  /* After a confirmed chat is ended by its owner: one support invite, with the pet's name for the dedication. */
  var inviteShown = false;
  function showInviteFor(name) {
    if (inviteShown) return;
    inviteShown = true;
    var box = $('thanks-box');
    ui.clear(box).appendChild(ui.supportInvite(name, function () { box.hidden = true; }));
    box.hidden = false;
  }
  function showInvite(d) {
    if (inviteShown) return;
    var petId = d.pet && d.pet.pet_id;
    getPets().then(function (pets) {
      if (!pets) return; /* no invite if the pet list cannot be read */
      var name = '', lost = false;
      pets.forEach(function (p) { if (p.pet_id === petId) { name = p.name || ''; lost = p.status === 'lost'; } });
      /* Still reported lost: the chat ended without a reunion, so nothing to thank for yet. lost.html asks later. */
      if (lost) return;
      showInviteFor(name);
    });
  }

  ui.init().then(function () {
    /* Moving from the owner's list to a thread only changes the fragment: reload to start the thread view. */
    window.addEventListener('hashchange', function () { location.reload(); });
    document.title = t('F4_TITLE') + ' - Balik Rumah';
    buildCloseConfirm();
    $('found-btn').addEventListener('click', markFound);
    $('msg-form').addEventListener('submit', sendMessage);
    $('mark-form').addEventListener('submit', confirmOwner);
    $('report-btn').addEventListener('click', reportChat);
    $('close-btn').addEventListener('click', closeAsk);
    $('copy-btn').addEventListener('click', function () {
      function say(key) { $('copy-note').textContent = t(key); }
      if (!navigator.clipboard) { say('COPY_FAIL'); return; }
      navigator.clipboard.writeText($('finder-link').href).then(function () { say('COPY_DONE'); }, function () { say('COPY_FAIL'); });
    });
    if (!threadId) showList();
    else showThread();
  });
})();
