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
  var searching = false;   // a "search without colour" request is in flight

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
    filterUsed = f || filterUsed;
    $('filter').textContent = t('F3_FILTER_USED', { filter: filterText(filterUsed) });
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
        onclick: function () { reportListing(c); }
      });
      list.appendChild(ui.el('li', null, ui.petCard(c, {
        rank: i + 1, total: cands.length, actions: [contact, report]
      })));
    });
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

  function reportListing(card) {
    api.report('pet', card.pet_id, t('F3_LINK_REPORT')).then(function () {
      ui.setState($('notice'), 'success', { node: ui.banner('ok', t('F4_REPORTED')) });
    }, function (err) {
      ui.setState($('notice'), 'error', { text: ui.errorText(err) });
    });
  }

  /* "None of these": registers the animal as listed (N14). */
  function listAnimal() {
    if (!sighting) return;
    var btn = $('none-btn');
    btn.disabled = true;
    api.listSighting(sighting.sighting_id, sighting.finder_token).then(function () {
      ui.announce(t('F3_BUTTON_NONE'));
    }, function (err) {
      btn.disabled = false;
      ui.setState($('notice'), 'error', { text: ui.errorText(err) });
    });
  }

  /* Same photo, same area and species; the colour filter is dropped (N8). */
  function searchWithoutColour() {
    if (!sighting || searching) return;
    searching = true;
    var box = $('f3-state');
    ui.setState(box, 'loading');
    api.searchAgain(sighting.sighting_id, null, sighting.finder_token).then(function (r) {
      searching = false;
      ui.setState(box, 'success');
      showCards(r.candidates, r.filter_used);
    }, function (err) {
      searching = false;
      ui.setState(box, 'error', { text: searchError(err) });
    });
  }

  /* ---------- F2 ---------- */
  function submitSearch(ev) {
    ev.preventDefault();
    var box = $('f2-state');
    var area = $('area');
    var ids = photo.uploadIds();
    if (photo.isBusy() || searching) return;
    if (ids.length !== 1) {
      ui.setState(box, 'empty', { text: t('F2_EMPTY') });
      return;
    }
    var value = area.value.replace(/\s+/g, ' ').trim();
    if (!value || /\d/.test(value)) {
      ui.fieldError(area, t('FIELD_AREA_HINT'));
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
    ui.setState(box, 'loading', { text: t('F2_LOADING') });
    api.createSighting(body).then(function (r) {
      $('search-btn').disabled = false;
      sighting = { sighting_id: r.sighting_id, finder_token: r.finder_token };
      showErase();
      ui.setState(box, 'success');
      photo.reset();
      ui.clear($('notice'));
      $('none-btn').disabled = false;
      showCards(r.candidates, r.filter_used);
    }, function (err) {
      $('search-btn').disabled = false;
      ui.setState(box, 'error', { text: searchError(err) });
    });
  }

  /* Delete the photos sent from this tab, with their searches and chats. */
  function showErase() {
    var box = $('erase');
    box.hidden = false;
    ui.clear(box).appendChild(ui.eraseButton({
      label: 'ERASE_FOUND', confirm: 'ERASE_FOUND_CONFIRM', run: api.eraseSent,
      done: function () { sighting = null; $('results').hidden = true; }
    }));
  }

  /* Sample pictures from the server pack: one per tap, species set from the file. */
  function nextSample() {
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
