/* F5: mark one of the owner's pets as lost (alert in its area), or as found again. */
BR.ui.init().then(function () {
  'use strict';
  var t = BR.ui.t;
  var el = BR.ui.el;
  var state = document.getElementById('state');
  var emptyLinkBox = document.getElementById('empty-link-box');
  var select = document.getElementById('pet');
  var detail = document.getElementById('detail');
  var f5text = document.getElementById('f5-text');
  var markBtn = document.getElementById('mark');
  var foundBtn = document.getElementById('found');
  var posterLink = document.getElementById('poster-link');
  var confirmBox = document.getElementById('confirm');
  var confirmText = document.getElementById('confirm-text');
  var confirmYes = document.getElementById('confirm-yes');
  var confirmNo = document.getElementById('confirm-no');
  var sightingsBox = document.getElementById('sightings');
  var sightingList = document.getElementById('sighting-list');
  var pets = [];
  var busy = false;
  var wanted = new URLSearchParams(location.search).get('pet');
  var justMarked = null; /* pet_id the user just marked as lost: no "already lost" notice for it */

  document.title = t('F5_TITLE');

  function selected() {
    var found = null;
    pets.forEach(function (p) { if (p.pet_id === select.value) found = p; });
    return found;
  }

  function petName(p) { return p.name || BR.ui.speciesName(p.species); }

  function setBusy(on) {
    busy = on;
    markBtn.disabled = on;
    foundBtn.disabled = on;
    confirmYes.disabled = on;
  }

  function empty() {
    pets = [];
    BR.ui.clear(select);
    BR.ui.setState(state, 'empty', { text: t('F5_EMPTY') });
    emptyLinkBox.hidden = false;
    render();
  }

  /* keepId: pet to keep selected after reloading; default is the current choice, then ?pet= from the URL. */
  function load(keepId) {
    var want = keepId || select.value || wanted;
    BR.ui.setState(state, 'loading', { text: t('COMMON_LOADING') });
    return BR.api.listPets().then(function (r) {
      pets = (r && r.pets) || [];
      if (!pets.length) return empty();
      emptyLinkBox.hidden = true;
      BR.ui.setState(state, 'success');
      BR.ui.clear(select);
      pets.forEach(function (p) {
        select.appendChild(el('option', { value: p.pet_id, text: petName(p) + ' (' + BR.ui.speciesName(p.species) + ', ' + p.area + ')' }));
      });
      var keep = null;
      pets.forEach(function (p) { if (p.pet_id === want) keep = p.pet_id; });
      if (keep) select.value = keep;
      render();
      return true;
    }, function (err) {
      if (err.status === 401) return empty();
      BR.ui.setState(state, 'error', { text: BR.ui.errorText(err), onRetry: function () { load(); } });
      return false;
    });
  }

  function render() {
    var p = selected();
    BR.ui.clear(detail);
    confirmBox.hidden = true;
    if (!p) {
      f5text.hidden = true;
      markBtn.disabled = true;
      foundBtn.hidden = true;
      posterLink.hidden = true;
      return;
    }
    detail.appendChild(BR.ui.petCard({
      pet_id: p.pet_id, thumb_url: (p.photos || [])[0] || null, species: p.species,
      main_color: p.main_color, area: p.area, status: p.status, is_demo: p.is_demo
    }, {}));
    f5text.textContent = t('F5_TEXT', { area: p.area });
    f5text.hidden = p.status === 'lost';
    posterLink.href = 'poster.html?pet=' + encodeURIComponent(p.pet_id);
    posterLink.hidden = p.status !== 'lost';
    markBtn.disabled = busy || p.status === 'lost';
    foundBtn.hidden = p.status !== 'lost';
    if (p.status === 'lost' && p.pet_id !== justMarked && p.alert && p.alert.sent_at) {
      detail.appendChild(BR.ui.banner('warn', BR.ui.errorText({
        code: 'ALREADY_LOST', detail: { sent_at: p.alert && p.alert.sent_at }
      })));
    }
  }

  function renderSightings(list) {
    BR.ui.clear(sightingList);
    if (!list.length) {
      sightingsBox.hidden = true;
      return;
    }
    list.forEach(function (s, i) {
      var label = t('PHOTO_ALT', { n: i + 1 });
      sightingList.appendChild(el('li', null, el('article', { class: 'notice-card' }, el('div', { class: 'body candidate' }, [
        el('img', { class: 'photo', src: s.thumb_url, loading: 'lazy', width: '256', height: '256', alt: label }),
        el('div', { class: 'stack-s' }, [
          el('span', { class: 'rank' }, [String(i + 1), ' ', el('small', { text: t('CARD_RANK', { n: i + 1, total: list.length }) })]),
          el('ul', { class: 'facts' }, [
            el('li', null, [el('span', { class: 'k', text: t('CARD_SPECIES') + ':' }), el('span', { text: BR.ui.speciesName(s.species) })]),
            el('li', null, [el('span', { class: 'k', text: t('CARD_AREA') + ':' }), el('span', { text: s.area || '' })])
          ])
        ])
      ]))));
    });
    sightingsBox.hidden = false;
  }

  select.addEventListener('change', function () {
    justMarked = null;
    renderSightings([]);
    render();
  });

  markBtn.addEventListener('click', function () {
    var p = selected();
    if (!p || busy) return;
    confirmText.textContent = t('F5_CONFIRM', { area: p.area, pet_name: petName(p) });
    confirmBox.hidden = false;
    confirmYes.focus();
  });

  confirmNo.addEventListener('click', function () {
    confirmBox.hidden = true;
    markBtn.focus();
  });

  confirmYes.addEventListener('click', function () {
    var p = selected();
    if (!p || busy) return;
    setBusy(true);
    confirmBox.hidden = true;
    BR.ui.setState(state, 'loading', { text: t('F5_LOADING') });
    BR.api.markLost(p.pet_id).then(function (r) {
      var alert = (r && r.alert) || {};
      justMarked = p.pet_id;
      return load(p.pet_id).then(function (ok) {
        if (ok === false) return;
        if (alert.queued) {
          BR.ui.setState(state, 'error', { text: t('F5_ERROR') });
        } else {
          BR.ui.setState(state, 'success', { node: BR.ui.banner('ok', t('F5_SUCCESS', { area: p.area })) });
        }
        renderSightings((r && r.possible_sightings) || []);
      });
    }, function (err) {
      if (err && err.code === 'ALREADY_LOST') {
        return load(p.pet_id).then(function () {
          BR.ui.setState(state, 'error', { text: BR.ui.errorText(err) });
        });
      }
      BR.ui.setState(state, 'error', { text: BR.ui.errorText(err), onRetry: function () { confirmYes.click(); } });
    }).then(function () {
      setBusy(false);
      render();
    });
  });

  foundBtn.addEventListener('click', function () {
    var p = selected();
    if (!p || busy) return;
    setBusy(true);
    BR.ui.setState(state, 'loading', { text: t('COMMON_LOADING') });
    BR.api.markFound(p.pet_id).then(function () {
      justMarked = null;
      return load(p.pet_id).then(function (ok) {
        if (ok === false) return;
        renderSightings([]);
        BR.ui.setState(state, 'success', { node: [
          BR.ui.banner('ok', t('F5_FOUND_OK')),
          BR.ui.supportInvite(p.name || '', function () { /* "Not now": hides the invitation until the next page load */ })
        ] });
      });
    }, function (err) {
      BR.ui.setState(state, 'error', { text: BR.ui.errorText(err) });
    }).then(function () {
      setBusy(false);
      render();
    });
  });

  load();
});
