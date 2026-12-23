/* Printable poster for one lost pet (free for everyone). Shows no name: the pet name is for the owner only. */
BR.ui.init().then(function () {
  'use strict';
  var t = BR.ui.t;
  var el = BR.ui.el;
  var state = document.getElementById('state');
  var poster = document.getElementById('poster');
  var printBtn = document.getElementById('print');
  printBtn.hidden = true;
  var petId = new URLSearchParams(location.search).get('pet');

  function findIn(list) {
    var found = null;
    (list || []).forEach(function (p) { if (p.pet_id === petId) found = p; });
    return found;
  }

  /* The owner sees their own pets; anyone can read the public list of lost pets. */
  function lookup() {
    return BR.api.listPets().then(function (r) {
      return findIn(r && r.pets) || null;
    }, function () {
      return null;
    }).then(function (p) {
      if (p) return p;
      return BR.api.lostList().then(function (r) { return findIn(r && r.pets); });
    });
  }

  function render(p) {
    var species = BR.ui.speciesName(p.species);
    var colour = BR.ui.colourName(p.main_color);
    var title = t('POSTER_TITLE', { species: species });
    document.title = title;
    document.getElementById('headline').textContent = title;
    var photo = document.getElementById('photo');
    photo.setAttribute('src', p.thumb_url || (p.photos || [])[0] || '');
    photo.setAttribute('alt', t('CARD_PHOTO_ALT', { species: species.toLowerCase(), colour: colour.toLowerCase(), area: p.area }));
    var facts = BR.ui.clear(document.getElementById('facts'));
    [[t('CARD_SPECIES'), species], [t('CARD_COLOUR'), colour], [t('CARD_AREA'), p.area]].forEach(function (f) {
      facts.appendChild(el('li', null, [el('span', { class: 'k', text: f[0] + ':' }), el('span', { text: f[1] || '' })]));
    });
    var stamp = document.getElementById('stamp');
    BR.ui.clear(stamp);
    if (p.is_demo) stamp.appendChild(BR.ui.stamp('SYNTHETIC_BADGE'));
    document.getElementById('site').textContent = location.host;
    poster.hidden = false;
    printBtn.hidden = false;
    BR.ui.setState(state, 'success');
  }

  printBtn.addEventListener('click', function () {
    window.print();
  });

  if (!petId) {
    BR.ui.setState(state, 'empty', { text: t('POSTER_NOT_FOUND') });
    return;
  }

  BR.ui.setState(state, 'loading', { text: t('COMMON_LOADING') });
  lookup().then(function (p) {
    if (!p || p.status !== 'lost') {
      poster.hidden = true;
      printBtn.hidden = true;
      BR.ui.setState(state, 'empty', { text: t('POSTER_NOT_FOUND') });
      return;
    }
    render(p);
  }, function (err) {
    BR.ui.setState(state, 'error', { text: BR.ui.errorText(err), onRetry: function () { location.reload(); } });
  });
});
