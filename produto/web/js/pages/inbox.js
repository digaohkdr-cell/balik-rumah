/* Inbox for owners: chats still open about their pets, and neighbours' lost-pet alerts.
   Used by index.html and register.html. Stays hidden without an account or when there is nothing to show. */
BR.ui.init().then(function () {
  'use strict';
  var ui = BR.ui;
  var api = BR.api;
  var t = ui.t;
  var box = document.getElementById('inbox');
  if (!box) return;

  api.me().then(function () {
    function soft(p, empty) { return p.then(null, function () { return empty; }); }
    return Promise.all([
      soft(api.listThreads(), { threads: [] }),
      soft(api.listPets(), { pets: [] }),
      soft(api.notices(), { notices: [] })
    ]);
  }).then(function (res) {
    var names = {};
    ((res[1] && res[1].pets) || []).forEach(function (p) { names[p.pet_id] = p.name || ''; });
    var open = ((res[0] && res[0].threads) || []).filter(function (x) { return x.state !== 'closed'; });
    var lost = ((res[2] && res[2].notices) || []).filter(function (n) { return n.pet && n.pet.status === 'lost'; }).slice(0, 3);
    if (!open.length && !lost.length) return;

    box.appendChild(ui.el('h2', { text: t('INBOX_TITLE') }));
    open.forEach(function (x) {
      var name = names[x.pet_id];
      box.appendChild(ui.el('article', { class: 'notice-card' }, ui.el('div', { class: 'body stack-s' }, [
        ui.el('p', { text: name ? t('INBOX_FOUND', { name: name }) : t('INBOX_FOUND_NONAME') }),
        ui.el('p', null, ui.el('a', { class: 'btn', href: 'chat.html#t=' + encodeURIComponent(x.thread_id), text: t('INBOX_OPEN_CHAT') }))
      ])));
    });
    if (lost.length) box.appendChild(ui.el('h3', { text: t('INBOX_LOST_TITLE') }));
    lost.forEach(function (n) {
      box.appendChild(ui.el('p', { class: 'small', text: t('INBOX_LOST_TEXT', { area: n.area, date: ui.formatDate(n.sent_at) }) }));
      box.appendChild(ui.petCard(n.pet, {}));
    });
    box.hidden = false;
  }, function () { /* no account yet, or offline: the page works without the inbox */ });
});
