/* Balik Rumah - integration widget (F2 + F3, narrow, for an iframe) (T6). Classic script; loaded after ui.js.
   Acts only as the finder: no account, no cookie-based data. Results are public cards plus the finder's
   private chat link, which opens chat.html with the token in the fragment. */
(function () {
  'use strict';
  var BR = window.BR;
  var ui = BR.ui;
  var api = BR.api;
  var t = ui.t;

  function $(id) { return document.getElementById(id); }

  var form = $('form');
  var photo = null;
  var sighting = null;     // { sighting_id, finder_token }
  var filterUsed = null;
  var samples = null;
  var sampleIdx = 0;
  var searching = false;   // a search request is in flight
  var searchSeq = 0;       // answers to an older search are ignored
  var listed = false;      // the animal on screen is already listed

  /* While a search runs, the two buttons under the cards stay off. */
  function setSearching(on) {
    searching = on;
    $('nocolour-btn').disabled = on;
    $('none-btn').disabled = on || listed || !sighting;
  }

  function searchError(err) {
    var code = err && err.code;
    return (code === 'NETWORK' || code === 'RATE_LIMIT' || code === 'MODEL_TIMEOUT' || code === 'BAD_FILE' || code === 'TOO_LARGE' || code === 'NO_ANIMAL')
      ? ui.errorText(err) : t('F3_ERROR');
  }

  function filterText(f) {
    if (!f) return '';
    var parts = [ui.speciesName(f.species)];
    if (f.main_color) parts.push(ui.colourName(f.main_color));
    return parts.join(', ');
  }

  /* ---------- F3 ---------- */
  function showCards(cands, f) {
    $('results').hidden = false;
    ui.setState($('f3-state'), 'success');
    filterUsed = f || null;
    var filterLine = $('filter');
    filterLine.textContent = filterUsed ? t('F3_FILTER_USED', { filter: filterText(filterUsed) }) : '';
    filterLine.hidden = !filterUsed;
    var list = $('cards');
    ui.clear(list);
    var none = !cands || !cands.length;
    $('no-cards').hidden = !none;
    var demoBox = ui.clear($('only-demo'));
    demoBox.hidden = none || !cands.every(function (c) { return !!c.is_demo; });
    if (!demoBox.hidden) {
      demoBox.appendChild(ui.banner('warn', [
        ui.el('p', { text: t('F3_ONLY_DEMO') }),
        ui.el('p', null, ui.el('a', { href: 'register.html', target: '_blank', rel: 'noopener', text: t('F3_ONLY_DEMO_LINK') }))
      ]));
    }
    (cands || []).forEach(function (c, i) {
      var contact = ui.el('button', {
        type: 'button', class: 'btn btn-auto', text: t('F3_BUTTON_CONTACT'),
        onclick: function () { contactOwner(c, contact); }
      });
      var report = ui.el('button', {
        type: 'button', class: 'btn-link', text: t('F3_LINK_REPORT'),
        onclick: function () { reportListing(c, report); }
      });
      var actions = [contact, report];
      if (c.is_demo) actions.push(ui.el('p', { class: 'note-line', text: t('F3_DEMO_CARD_NOTE') }));
      list.appendChild(ui.el('li', null, ui.petCard(c, {
        rank: i + 1, total: cands.length, actions: actions
      })));
    });
    if (cands && cands.length) ui.announce(t('F3_RESULTS_ANNOUNCE', { n: cands.length }));
  }

  function contactOwner(card, btn) {
    btn.disabled = true;
    api.openThread(sighting.sighting_id, card.pet_id, sighting.finder_token).then(function (r) {
      var out = $('notice');
      ui.setState(out, 'success', {
        node: ui.el('div', { class: 'banner banner-info' }, [
          ui.el('div', null, [
            ui.el('p', { text: t('FINDER_LINK') }),
            ui.el('p', null, ui.el('a', {
              class: 'btn', href: api.finder.chatLink(r.thread_id, sighting.finder_token),
              target: '_blank', rel: 'noopener', text: t('F4_TITLE')
            }))
          ])
        ])
      });
    }, function (err) {
      btn.disabled = false;
      ui.setState($('notice'), 'error', { text: ui.errorText(err) });
    });
  }

  function reportListing(card, btn) {
    btn.disabled = true;
    api.report('pet', card.pet_id, t('F3_LINK_REPORT')).then(function () {
      ui.setState($('notice'), 'success', { node: ui.banner('ok', t('F4_REPORTED')) });
    }, function (err) {
      btn.disabled = false;
      ui.setState($('notice'), 'error', { text: ui.errorText(err) });
    });
  }

  /* "None of these": registers the animal as listed (N14). */
  function listAnimal() {
    if (!sighting) return;
    var btn = $('none-btn');
    btn.disabled = true;
    api.listSighting(sighting.sighting_id, sighting.finder_token).then(function () {
      listed = true;
      ui.setState($('notice'), 'success', { node: ui.banner('ok', t('F3_LISTED')) });
      ui.announce(t('F3_LISTED'));
    }, function (err) {
      btn.disabled = false;
      ui.setState($('notice'), 'error', { text: ui.errorText(err) });
    });
  }

  /* Same photo, same area and species; the colour filter is dropped (N8). */
  function searchWithoutColour() {
    if (!sighting || searching) return;
    setSearching(true);
    var seq = ++searchSeq;
    var box = $('f3-state');
    ui.setState(box, 'loading');
    api.searchAgain(sighting.sighting_id, null, sighting.finder_token).then(function (r) {
      if (seq !== searchSeq) return;
      setSearching(false);
      ui.setState(box, 'success');
      showCards(r.candidates, r.filter_used);
    }, function (err) {
      if (seq !== searchSeq) return;
      setSearching(false);
      ui.setState(box, 'error', { text: searchError(err) });
    });
  }

  /* ---------- F2 ---------- */
  function submitSearch(ev) {
    ev.preventDefault();
    var box = $('f2-state');
    var area = $('area');
    var ids = photo.uploadIds();
    if (searching) return;
    if (photo.isBusy()) {
      ui.setState(box, 'error', { text: t('PHOTO_WAIT') });
      return;
    }
    if (ids.length !== 1) {
      ui.setState(box, 'empty', { text: t('F2_EMPTY') });
      return;
    }
    var value = area.value.replace(/\s+/g, ' ').trim();
    if (!value || /\d/.test(value)) {
      ui.fieldError(area, t('FIELD_AREA_INVALID'));
      area.focus();
      return;
    }
    ui.fieldError(area, null);
    var species = form.querySelector('input[name="species"]:checked');
    var colour = $('colour').value;
    var body = {
      species: species ? species.value : null,
      main_color: colour ? Number(colour) : null,
      area: value,
      upload_id: ids[0]
    };
    $('search-btn').disabled = true;
    setSearching(true);
    var seq = ++searchSeq;
    ui.setState(box, 'loading', { text: t('F2_LOADING') });
    api.createSighting(body).then(function (r) {
      if (seq !== searchSeq) return;
      $('search-btn').disabled = false;
      sighting = { sighting_id: r.sighting_id, finder_token: r.finder_token };
      listed = false;
      setSearching(false);
      showErase();
      ui.setState(box, 'success');
      photo.reset();
      ui.clear($('notice'));
      showCards(r.candidates, r.filter_used);
    }, function (err) {
      if (seq !== searchSeq) return;
      $('search-btn').disabled = false;
      setSearching(false);
      ui.setState(box, 'error', { text: searchError(err) });
    });
  }

  /* Delete the photos sent from this tab, with their searches and chats. */
  function showErase() {
    var box = $('erase');
    box.hidden = false;
    ui.clear(box).appendChild(ui.eraseButton({
      label: 'ERASE_FOUND', confirm: 'ERASE_FOUND_CONFIRM', run: api.eraseSent,
      done: function () { sighting = null; listed = false; searchSeq += 1; setSearching(false); $('results').hidden = true; }
    }));
  }

  /* Sample pictures from the server pack: one per tap, species set from the file. */
  function nextSample() {
    if (photo.isBusy()) return;
    var box = $('f2-state');
    var ready = samples ? Promise.resolve(samples) : api.samples().then(function (r) {
      samples = (r && r.samples) || [];
      return samples;
    });
    ready.then(function (list) {
      if (!list.length) throw new BR.ApiError('UNKNOWN');
      var s = list[sampleIdx % list.length];
      sampleIdx += 1;
      return api.sampleBlob(s.file).then(function (blob) {
        photo.reset();
        photo.addBlob(blob);
        var radio = form.querySelector('input[name="species"][value="' + s.species + '"]');
        if (radio) radio.checked = true;
      });
    }).catch(function (err) {
      ui.setState(box, 'error', { text: ui.errorText(err) });
    });
  }

  function init() {
    document.title = t('F2_TITLE') + ' - Balik Rumah';
    photo = ui.photoPicker($('photos'), {
      max: 1,
      onChange: function () {
        /* The "send one photo" hint goes once a photo is ready. */
        if (photo.uploadIds().length === 1 && !photo.isBusy()) ui.setState($('f2-state'), 'success');
      }
    });
    ui.fillColourSelect($('colour'), '');
    ui.setState($('f2-state'), 'empty', { text: t('F2_EMPTY') });
    ui.setState($('f3-state'), 'empty', { text: t('F3_EMPTY') });
    form.addEventListener('submit', submitSearch);
    $('sample-btn').addEventListener('click', nextSample);
    $('nocolour-btn').addEventListener('click', searchWithoutColour);
    $('none-btn').addEventListener('click', listAnimal);
  }

  ui.init().then(init);
})();
