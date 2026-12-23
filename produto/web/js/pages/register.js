/* F1: register a pet (up to 5 photos), and list and extend the owner's pets. */
BR.ui.init().then(function () {
  'use strict';
  var t = BR.ui.t;
  var el = BR.ui.el;
  var form = document.getElementById('form');
  var saveBtn = document.getElementById('save');
  var state = document.getElementById('state');
  var petsBox = document.getElementById('pets-state');
  var petsList = document.getElementById('pets');
  var colour = document.getElementById('colour');
  var areaInput = document.getElementById('area');
  var nameInput = document.getElementById('name');
  var secretInput = document.getElementById('secret');
  var saving = false;

  document.title = t('F1_TITLE');
  BR.ui.fillColourSelect(colour, t('F1_OPTION_CHOOSE'));
  BR.ui.setState(state, 'empty', { text: t('F1_EMPTY') });

  function refreshButtons() {
    saveBtn.disabled = saving || photos.isBusy();
  }
  var photos = BR.ui.photoPicker(document.getElementById('photos'), { max: 5, onChange: refreshButtons });

  function clean(v) { return String(v || '').replace(/\s+/g, ' ').trim(); }

  function fieldTargets() {
    return {
      area: areaInput, name: nameInput, secret_mark: secretInput, main_color: colour,
      species: document.getElementById('species-field'), photos: document.getElementById('photos-field'),
      upload_ids: document.getElementById('photos-field')
    };
  }

  /* Client checks only save a round trip; the server decides (INVALID with detail.field). */
  function checkForm() {
    var errors = [];
    var targets = fieldTargets();
    if (photos.uploadIds().length === 0) errors.push([targets.photos, t('FIELD_REQUIRED')]);
    if (!form.querySelector('input[name="species"]:checked')) errors.push([targets.species, t('FIELD_REQUIRED')]);
    if (!colour.value) errors.push([colour, t('FIELD_REQUIRED')]);
    var area = clean(areaInput.value);
    if (!area) errors.push([areaInput, t('FIELD_REQUIRED')]);
    else if (/\d/.test(area)) errors.push([areaInput, t('FIELD_AREA_INVALID')]);
    var secret = clean(secretInput.value);
    if (!secret) errors.push([secretInput, t('FIELD_REQUIRED')]);
    else if (secret.length < 4) errors.push([secretInput, t('FIELD_SECRET_SHORT')]);
    return errors;
  }

  form.addEventListener('submit', function (ev) {
    ev.preventDefault();
    if (saving || photos.isBusy()) return;
    BR.ui.clearErrors(form);
    if (photos.hasErrors()) {
      BR.ui.setState(state, 'error', { text: t('F1_PHOTO_FIX') });
      return;
    }
    var errors = checkForm();
    if (errors.length) {
      errors.forEach(function (e) { BR.ui.fieldError(e[0], e[1]); });
      var first = errors[0][0];
      (first.matches('fieldset') ? first.querySelector('input') : first).focus();
      return;
    }
    var area = clean(areaInput.value);
    var payload = {
      name: clean(nameInput.value) || null,
      species: form.querySelector('input[name="species"]:checked').value,
      main_color: Number(colour.value),
      area: area,
      secret_mark: clean(secretInput.value),
      upload_ids: photos.uploadIds()
    };
    saving = true;
    refreshButtons();
    BR.ui.setState(state, 'loading', { text: t('F1_LOADING') });
    BR.api.ensureSession(area)
      .then(function () { return BR.api.createPet(payload); })
      .then(function () {
        form.reset();
        photos.reset();
        BR.ui.setState(state, 'success', { node: BR.ui.banner('ok', t('F1_SUCCESS')) });
        return loadPets();
      })
      .catch(function (err) {
        BR.ui.setState(state, 'error', { text: BR.ui.errorText(err) });
        if (err && err.code === 'INVALID' && err.detail && err.detail.field) {
          var fields = fieldTargets();
          var target = Object.prototype.hasOwnProperty.call(fields, err.detail.field) ? fields[err.detail.field] : null;
          if (target) BR.ui.fieldError(target, t('FIELD_INVALID'));
        }
      })
      .then(function () {
        saving = false;
        refreshButtons();
      });
  });

  /* Delete everything: account, pets, photos and chats. */
  var eraseBox = document.getElementById('erase');
  eraseBox.appendChild(BR.ui.eraseButton({
    label: 'ERASE_ALL', confirm: 'ERASE_ALL_CONFIRM', run: BR.api.eraseAccount,
    done: function () {
      var inbox = document.getElementById('inbox');
      if (inbox) inbox.hidden = true;
      photos.reset();
      BR.ui.clear(document.getElementById('erased')).appendChild(BR.ui.banner('ok', t('ERASE_DONE')));
      loadPets();
    }
  }));

  /* My pets */
  function loadPets() {
    BR.ui.setState(petsBox, 'loading', { text: t('COMMON_LOADING') });
    return BR.api.listPets().then(function (r) {
      var pets = (r && r.pets) || [];
      eraseBox.hidden = false;
      BR.ui.clear(petsList);
      if (!pets.length) {
        BR.ui.setState(petsBox, 'empty', { text: t('F1_EMPTY') });
        return;
      }
      BR.ui.setState(petsBox, 'success');
      pets.forEach(function (p) { petsList.appendChild(petItem(p)); });
    }, function (err) {
      BR.ui.clear(petsList);
      if (err.status === 401) {
        eraseBox.hidden = true;
        BR.ui.setState(petsBox, 'empty', { text: t('F1_EMPTY') });
        return;
      }
      BR.ui.setState(petsBox, 'error', { text: BR.ui.errorText(err), onRetry: loadPets });
    });
  }

  function fact(label, value) {
    return el('li', null, [el('span', { class: 'k', text: label + ':' }), el('span', { text: value || '' })]);
  }

  function petItem(p) {
    var species = BR.ui.speciesName(p.species);
    var colourText = BR.ui.colourName(p.main_color);
    var count = (p.photos || []).length;
    var label = t('CARD_PHOTO_ALT', { species: species.toLowerCase(), colour: colourText.toLowerCase(), area: p.area });
    var thumbs = (p.photos || []).map(function (url) {
      return el('li', { class: 'photo-tile' }, el('img', {
        class: 'thumb', src: url, loading: 'lazy', width: '256', height: '256', alt: label
      }));
    });

    var picker = null;
    var pickerBox = el('div');
    var savingPhotos = false;
    var addMsg = el('p', { class: 'field-error', role: 'alert' });
    addMsg.hidden = true;
    function showAddMsg(text) {
      addMsg.textContent = text || '';
      addMsg.hidden = !text;
    }
    var savePhotos = el('button', {
      type: 'button', class: 'btn btn-auto', text: t('F1_BUTTON_SAVE_PHOTOS'),
      onclick: function () {
        if (!picker || savingPhotos) return;
        if (picker.isBusy()) { showAddMsg(t('PHOTO_WAIT')); return; }
        if (picker.hasErrors()) { showAddMsg(t('F1_PHOTO_FIX')); return; }
        if (picker.uploadIds().length === 0) { showAddMsg(t('PHOTO_CHOOSE_FIRST')); return; }
        showAddMsg(null);
        savingPhotos = true;
        savePhotos.disabled = true;
        BR.api.addPetPhotos(p.pet_id, picker.uploadIds()).then(function () {
          return loadPets();
        }, function (err) {
          savingPhotos = false;
          savePhotos.disabled = false;
          showAddMsg(BR.ui.errorText(err));
        });
      }
    });
    var addBox = el('div', { class: 'stack-s', id: 'add-photos-' + p.pet_id }, [pickerBox, addMsg, savePhotos]);
    addBox.hidden = true;

    var addBtn = el('button', {
      type: 'button', class: 'btn btn-plain btn-auto', text: t('F1_BUTTON_ADD_PHOTOS'),
      onclick: function () {
        addBox.hidden = !addBox.hidden;
        addBtn.setAttribute('aria-expanded', addBox.hidden ? 'false' : 'true');
        if (!addBox.hidden && !picker) picker = BR.ui.photoPicker(pickerBox, { max: 5 - count });
      }
    });
    addBtn.setAttribute('aria-expanded', 'false');
    addBtn.setAttribute('aria-controls', addBox.id);
    if (count >= 5) addBtn.setAttribute('disabled', '');

    var actions = [addBtn];
    if (p.status === 'home') {
      actions.unshift(el('a', {
        class: 'btn btn-plain btn-auto', href: 'lost.html?pet=' + encodeURIComponent(p.pet_id),
        text: t('F1_BUTTON_MARK_LOST')
      }));
    }

    var body = el('div', { class: 'body stack-s' }, [
      el('h3', { text: p.name || species }),
      el('ul', { class: 'facts' }, [
        fact(t('CARD_SPECIES'), species), fact(t('CARD_COLOUR'), colourText), fact(t('CARD_AREA'), p.area)
      ]),
      el('div', { class: 'row' }, [BR.ui.statusTag(p.status)]),
      thumbs.length ? el('ul', { class: 'photo-grid' }, thumbs) : null
    ]);
    var tear = el('div', { class: 'tear' }, [el('div', { class: 'row' }, actions), addBox,
      BR.ui.eraseButton({
        label: 'ERASE_PET', confirm: 'ERASE_PET_CONFIRM',
        run: function () { return BR.api.deletePet(p.pet_id); }, done: loadPets
      })]);
    return el('li', null, el('article', { class: 'notice-card', dataset: { petId: p.pet_id } }, [body, tear]));
  }

  /* Area suggestions: areas already used by lost pets (public list). On error there are no suggestions. */
  BR.api.lostList().then(function (r) {
    var list = document.getElementById('areas');
    var seen = Object.create(null);
    ((r && r.pets) || []).forEach(function (p) {
      if (!seen[p.area]) {
        seen[p.area] = true;
        list.appendChild(el('option', { value: p.area }));
      }
    });
  }, function () { /* no suggestions */ });

  refreshButtons();
  loadPets();
});
