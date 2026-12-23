/* F2 (found a pet: one photo, no account) and F3 (possible matches, never a confirmation) on one page. */
BR.ui.init().then(function () {
  'use strict';
  var t = BR.ui.t;
  var el = BR.ui.el;
  var READY_SAMPLE = 'synthetic_dog_03_found.jpg';   /* its own registered pet comes first on the real server (checked) */
  var READY_SAMPLE_AREA = 'Demo District North';
  var form = document.getElementById('form');
  var search = document.getElementById('search');
  var state = document.getElementById('state');
  var stateF3 = document.getElementById('state-f3');
  var results = document.getElementById('results');
  var cards = document.getElementById('cards');
  var filterLine = document.getElementById('filter');
  var none = document.getElementById('none');
  var noColour = document.getElementById('no-colour');
  var colour = document.getElementById('colour');
  var areaInput = document.getElementById('area');
  var sampleSelect = document.getElementById('sample');
  var sampleGo = document.getElementById('sample-go');
  var sampleState = document.getElementById('sample-state');
  var busy = false;
  var current = null;       /* { sightingId } of the search on screen */
  var samples = [];

  document.title = t('F2_TITLE');
  BR.ui.fillColourSelect(colour, t('F2_OPTION_ANY_COLOUR'));
  BR.ui.setState(state, 'empty', { text: t('F2_EMPTY') });
  BR.ui.setState(stateF3, 'empty', { text: t('F3_EMPTY') });
  none.setAttribute('disabled', '');
  noColour.setAttribute('disabled', '');
  sampleGo.setAttribute('disabled', '');

  var photo = BR.ui.photoPicker(document.getElementById('photo'), { max: 1, onChange: refreshButtons });

  function refreshButtons() {
    search.disabled = busy || photo.isBusy();
  }

  function clean(v) { return String(v || '').replace(/\s+/g, ' ').trim(); }

  function setSpecies(species) {
    var input = form.querySelector('input[name="species"][value="' + species + '"]');
    if (input) input.checked = true;
  }

  /* Sample pictures from the server (synthetic drawings only). */
  BR.ui.setState(sampleState, 'loading', { text: t('COMMON_LOADING') });
  BR.api.samples().then(function (r) {
    samples = (r && r.samples) || [];
    BR.ui.clear(sampleSelect);
    samples.forEach(function (s) {
      sampleSelect.appendChild(el('option', { value: s.file, text: s.label }));
    });
    sampleSelect.value = READY_SAMPLE;
    BR.ui.setState(sampleState, 'success');
    sampleGo.removeAttribute('disabled');
  }, function (err) {
    BR.ui.setState(sampleState, 'error', { text: BR.ui.errorText(err) });
  });

  sampleGo.addEventListener('click', function () {
    var file = sampleSelect.value;
    var sample = null;
    samples.forEach(function (s) { if (s.file === file) sample = s; });
    if (!sample) {
      BR.ui.setState(sampleState, 'error', { text: t('ERROR_GENERIC') });
      return;
    }
    BR.api.sampleBlob(file).then(function (blob) {
      BR.ui.setState(sampleState, 'success');
      photo.addBlob(blob);
      setSpecies(sample.species);
      if (!clean(areaInput.value)) areaInput.value = READY_SAMPLE_AREA;
      refreshButtons();
    }, function (err) {
      BR.ui.setState(sampleState, 'error', { text: BR.ui.errorText(err) });
    });
  });

  form.addEventListener('submit', function (ev) {
    ev.preventDefault();
    if (busy) return;
    if (photo.isBusy()) {
      BR.ui.setState(state, 'error', { text: t('PHOTO_WAIT') });
      return;
    }
    BR.ui.clearErrors(form);
    if (photo.hasErrors()) {
      var photoField = document.getElementById('photo-field');
      BR.ui.setState(state, 'error', { text: t('F2_PHOTO_FIX') });
      BR.ui.fieldError(photoField, t('F2_PHOTO_FIX'));
      var focusable = photoField.querySelector('input, button');
      if (focusable) focusable.focus();
      return;
    }
    var ids = photo.uploadIds();
    var speciesInput = form.querySelector('input[name="species"]:checked');
    var area = clean(areaInput.value);
    var problems = [];
    if (ids.length === 0) problems.push([document.getElementById('photo-field'), t('FIELD_REQUIRED')]);
    if (!speciesInput) problems.push([document.getElementById('species-field'), t('FIELD_REQUIRED')]);
    if (!area) problems.push([areaInput, t('FIELD_REQUIRED')]);
    else if (/\d/.test(area)) problems.push([areaInput, t('FIELD_AREA_INVALID')]);
    if (problems.length) {
      problems.forEach(function (p) { BR.ui.fieldError(p[0], p[1]); });
      var first = problems[0][0];
      (first.matches('fieldset') ? first.querySelector('input') : first).focus();
      return;
    }
    startSearch({
      species: speciesInput.value,
      main_color: colour.value ? Number(colour.value) : null,
      area: area,
      upload_id: ids[0]
    });
  });

  function startSearch(payload) {
    var ctrl = new AbortController();
    busy = true;
    refreshButtons();
    BR.ui.setState(state, 'loading', { text: t('F2_LOADING'), onCancel: function () { ctrl.abort(); } });
    BR.api.createSighting(payload, { signal: ctrl.signal, timeoutMs: 60000, timeoutCode: 'MODEL_TIMEOUT' })
      .then(function (r) {
        current = { sightingId: r.sighting_id };
        eraseBox.hidden = false;
        photo.reset();
        BR.ui.setState(state, 'success');
        showResults(r.candidates || [], r.filter_used);
      }, function (err) {
        if (err && err.code === 'ABORTED') {
          BR.ui.setState(state, 'empty', { text: t('F2_EMPTY') });
          return;
        }
        BR.ui.setState(state, 'error', { text: BR.ui.errorText(err) });
      })
      .then(function () {
        busy = false;
        refreshButtons();
      });
  }

  /* Delete the photos sent from this tab, with their searches and chats. */
  var eraseBox = document.getElementById('erase');
  eraseBox.appendChild(BR.ui.eraseButton({
    label: 'ERASE_FOUND', confirm: 'ERASE_FOUND_CONFIRM', run: BR.api.eraseSent,
    done: function () {
      current = null;
      BR.ui.clear(cards);
      filterLine.hidden = true;
      none.setAttribute('disabled', '');
      noColour.setAttribute('disabled', '');
      BR.ui.setState(stateF3, 'empty', { text: t('F3_EMPTY') });
    }
  }));
  eraseBox.hidden = BR.api.finder.sent().length === 0;

  function filterText(used) {
    var parts = [BR.ui.speciesName(used.species)];
    if (used.main_color) parts.push(BR.ui.colourName(used.main_color));
    return parts.join(', ');
  }

  /* Candidates. Cards are always "possible", numbered 1 to 5, with no score anywhere. */
  function showResults(list, used) {
    BR.ui.clear(cards);
    /* When every candidate is a demo drawing, say so: none of them can be a real animal. */
    var onlyDemo = list.length > 0 && list.every(function (c) { return !!c.is_demo; });
    var demoBox = document.getElementById('only-demo');
    BR.ui.clear(demoBox);
    if (onlyDemo) {
      demoBox.appendChild(BR.ui.banner('warn', [
        el('p', { text: t('F3_ONLY_DEMO') }),
        el('p', null, el('a', { href: 'register.html', text: t('F3_ONLY_DEMO_LINK') }))
      ]));
    }
    demoBox.hidden = !onlyDemo;
    if (used) {
      filterLine.textContent = t('F3_FILTER_USED', { filter: filterText(used) });
      filterLine.hidden = false;
    } else {
      filterLine.textContent = '';
      filterLine.hidden = true;
    }
    if (!list.length) {
      BR.ui.setState(stateF3, 'empty', { text: t('F3_NO_CARDS') });
    } else {
      BR.ui.setState(stateF3, 'success');
      list.forEach(function (c, i) { cards.appendChild(cardItem(c, i + 1, list.length)); });
    }
    none.removeAttribute('disabled');
    noColour.removeAttribute('disabled');
    BR.ui.announce(t('F3_TITLE'));
    results.focus();
  }

  function cardItem(c, rank, total) {
    var note = el('div');
    var contact = el('button', {
      type: 'button', class: 'btn btn-auto', text: t('F3_BUTTON_CONTACT'),
      onclick: function () { openContact(c, contact); }
    });
    var report = el('button', {
      type: 'button', class: 'btn btn-plain btn-auto', text: t('F3_LINK_REPORT'),
      onclick: function () { sendReport(c, note, report); }
    });
    var actions = [contact, report];
    if (c.is_demo) actions.push(el('p', { class: 'note-line', text: t('F3_DEMO_CARD_NOTE') }));
    var card = BR.ui.petCard(c, { rank: rank, total: total, actions: actions });
    return el('li', null, [card, note]);
  }

  function openContact(c, button) {
    button.setAttribute('disabled', '');
    BR.api.openThread(current.sightingId, c.pet_id).then(function (r) {
      location.href = BR.api.finder.chatLink(r.thread_id, BR.api.finder.get(current.sightingId));
    }, function (err) {
      button.removeAttribute('disabled');
      BR.ui.setState(stateF3, 'error', { text: BR.ui.errorText(err) });
    });
  }

  function sendReport(c, note, button) {
    button.setAttribute('disabled', '');
    BR.api.report('pet', c.pet_id, 'listing').then(function () {
      BR.ui.clear(note).appendChild(BR.ui.banner('ok', t('F4_REPORTED')));
    }, function (err) {
      button.removeAttribute('disabled');
      BR.ui.clear(note).appendChild(BR.ui.banner('error', BR.ui.errorText(err)));
    });
  }

  /* The finder registers the animal as listed (N14): it can then appear as a possible sighting for owners. */
  none.addEventListener('click', function () {
    if (!current) return;
    none.setAttribute('disabled', '');
    BR.api.listSighting(current.sightingId).then(function () {
      BR.ui.setState(stateF3, 'success', { node: BR.ui.banner('ok', t('F3_LISTED')) });
    }, function (err) {
      none.removeAttribute('disabled');
      BR.ui.setState(stateF3, 'error', { text: BR.ui.errorText(err) });
    });
  });

  /* Same photo, same sighting, no colour filter (N8). */
  noColour.addEventListener('click', function () {
    if (!current || busy) return;
    busy = true;
    refreshButtons();
    var id = current.sightingId;
    BR.ui.setState(stateF3, 'loading', { text: t('F3_LOADING') });
    BR.api.searchAgain(id, null).then(function (r) {
      showResults(r.candidates || [], r.filter_used);
    }, function (err) {
      var code = err && err.code;
      var text = (code === 'RATE_LIMIT' || code === 'NETWORK') ? BR.ui.errorText(err) : t('F3_ERROR');
      BR.ui.setState(stateF3, 'error', { text: text });
    }).then(function () {
      busy = false;
      refreshButtons();
    });
  });

  BR.api.lostList().then(function (r) {
    var list = document.getElementById('areas');
    var seen = {};
    ((r && r.pets) || []).forEach(function (p) {
      if (!seen[p.area]) {
        seen[p.area] = true;
        list.appendChild(el('option', { value: p.area }));
      }
    });
  }, function () { /* no suggestions */ });

  refreshButtons();
});
