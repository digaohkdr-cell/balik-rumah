/* Balik Rumah - shared UI helpers (onda 0). Classic script; needs api.js loaded first.
   The server sends "Content-Security-Policy: default-src 'self'": pages must NOT use inline <script>,
   on*="" attributes or style="" attributes. Build nodes with BR.ui.el and classes from base.css.
   All interface text comes from textos.json through BR.ui.t(key, vars). */
(function () {
  'use strict';
  var BR = window.BR = window.BR || {};
  var SVG_NS = 'http://www.w3.org/2000/svg';

  /* Used only when a key is missing from textos.json, so nothing renders blank. */
  var FALLBACK = {
    ERROR_GENERIC: 'Something went wrong. Your details were not saved. Try again.',
    LOADING_GENERIC: 'Working on it...',
    CANCEL: 'Cancel',
    COMMON_CANCEL: 'Cancel',
    RETRY: 'Try again',
    EDGE_3: 'This file can\'t be used. Send a JPEG, PNG or WebP photo of up to 10 MB.',
    EDGE_6: 'Connection lost. Nothing was saved. Your details are still here. Try again when you\'re online.',
    PHOTO_ADD: 'Add a photo',
    PHOTO_REMOVE: 'Remove photo {n}',
    PHOTO_ALT: 'Photo {n}',
    PHOTO_UPLOADING: 'Preparing...',
    PHOTO_READY: 'Ready',
    PHOTO_LIMIT_HINT: 'Up to {max} photos.',
    SPECIES_DOG: 'Dog',
    SPECIES_CAT: 'Cat',
    STATUS_LOST: 'Reported lost',
    STATUS_HOME: 'At home',
    SYNTHETIC_BADGE: 'Synthetic demo pet',
    DEMO_LABEL: '(demo)',
    CARD_SPECIES: 'Species',
    CARD_COLOUR: 'Main colour',
    CARD_AREA: 'Area',
    CARD_RANK: 'Possible match {n} of {total}',
    CARD_PHOTO_ALT: 'Photo of a registered {species}, {colour}, {area}',
    CARD_PHOTO_ALT_NO_COLOUR: 'Photo of a registered {species}, {area}'
  };

  var COLOURS = { 1: 'Black', 2: 'Brown', 3: 'Golden', 4: 'Yellow', 5: 'Cream', 6: 'Grey', 7: 'White' };

  /* API or client error code -> text key (plan 2.8). Codes not listed use their own name as the key. */
  var ERROR_KEYS = {
    NO_ANIMAL: 'EDGE_1', BAD_FILE: 'EDGE_3', TOO_LARGE: 'EDGE_3', MODEL_TIMEOUT: 'EDGE_5',
    NETWORK: 'EDGE_6', PAYMENT_DECLINED: 'EDGE_7', MARK_MISMATCH: 'EDGE_8', MARK_LOCKED: 'EDGE_8_LOCKED',
    ALREADY_LOST: 'EDGE_9'
  };

  var texts = null;
  var textsPromise = null;

  function loadTexts() {
    if (!textsPromise) {
      textsPromise = fetch('textos.json', { credentials: 'same-origin' })
        .then(function (r) { return r.ok ? r.json() : {}; })
        .catch(function () { return {}; })
        .then(function (j) { texts = j || {}; return texts; });
    }
    return textsPromise;
  }

  function has(key) {
    return !!((texts && typeof texts[key] === 'string') || typeof FALLBACK[key] === 'string');
  }

  /* t('KEY', {area: 'Ipoh'}) fills {area}. Unknown key: returns the key and warns in the console. */
  function t(key, vars) {
    var s = (texts && typeof texts[key] === 'string') ? texts[key] : FALLBACK[key];
    if (typeof s !== 'string') {
      if (window.console) console.warn('missing text key: ' + key);
      s = key;
    }
    return s.replace(/\{(\w+)\}/g, function (m, name) {
      return (vars && vars[name] != null) ? String(vars[name]) : m;
    });
  }

  /* Fills every [data-t] (text), [data-t-placeholder], [data-t-label] (aria-label) and [data-t-alt] under root. */
  function applyTexts(root) {
    root = root || document;
    function each(attr, fn) {
      Array.prototype.forEach.call(root.querySelectorAll('[' + attr + ']'), function (node) {
        fn(node, t(node.getAttribute(attr)));
      });
    }
    each('data-t', function (n, s) { n.textContent = s; });
    each('data-t-placeholder', function (n, s) { n.setAttribute('placeholder', s); });
    each('data-t-label', function (n, s) { n.setAttribute('aria-label', s); });
    each('data-t-alt', function (n, s) { n.setAttribute('alt', s); });
  }

  /* el('p', {class: 'muted', text: 'hi'}, [child, 'string']) - attrs: class, text, dataset, on{event}, any attribute. */
  function el(tag, attrs, children) {
    var node = document.createElement(tag);
    attrs = attrs || {};
    Object.keys(attrs).forEach(function (k) {
      var v = attrs[k];
      if (v == null || v === false) return;
      if (k === 'class') node.className = v;
      else if (k === 'text') node.textContent = v;
      else if (k === 'dataset') Object.keys(v).forEach(function (d) { node.dataset[d] = v[d]; });
      else if (k.slice(0, 2) === 'on' && typeof v === 'function') node.addEventListener(k.slice(2), v);
      else if (v === true) node.setAttribute(k, '');
      else node.setAttribute(k, String(v));
    });
    append(node, children);
    return node;
  }
  function append(node, children) {
    if (children == null) return node;
    (Array.isArray(children) ? children : [children]).forEach(function (c) {
      if (c == null || c === false) return;
      node.appendChild(typeof c === 'string' ? document.createTextNode(c) : c);
    });
    return node;
  }
  function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); return node; }

  /* Our own icons, 24x24, 2 px stroke. Decorative: always paired with text. */
  var ICONS = {
    home: ['M3 11 12 3l9 8', 'M5 10v10h14V10', 'M10 20v-6h4v6'],
    lost: ['M12 2 22 12 12 22 2 12Z', 'M12 7v6', 'M12 16.5v.5'],
    camera: ['M3 7h4l2-3h6l2 3h4v13H3Z', 'M12 17a4 4 0 1 0 0-8 4 4 0 0 0 0 8Z'],
    warn: ['M12 3 22 20H2Z', 'M12 9v5', 'M12 17v.5'],
    check: ['M4 12.5 9.5 18 20 6'],
    info: ['M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Z', 'M12 11v6', 'M12 7v.5'],
    flag: ['M5 22V3', 'M5 4h13l-3 4.5 3 4.5H5'],
    lock: ['M6 11h12v10H6Z', 'M8 11V7a4 4 0 0 1 8 0v4'],
    paw: ['M12 21c-3 0-5-1.6-5-3.8 0-2.4 2.6-4.7 5-4.7s5 2.3 5 4.7c0 2.2-2 3.8-5 3.8Z',
      'M6 11.5a1.6 2 0 1 0 0-4 1.6 2 0 0 0 0 4Z', 'M18 11.5a1.6 2 0 1 0 0-4 1.6 2 0 0 0 0 4Z',
      'M9.5 7.5a1.6 2 0 1 0 0-4 1.6 2 0 0 0 0 4Z', 'M14.5 7.5a1.6 2 0 1 0 0-4 1.6 2 0 0 0 0 4Z']
  };
  function icon(name) {
    var svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('width', '24');
    svg.setAttribute('height', '24');
    svg.setAttribute('fill', 'none');
    svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('stroke-width', '2');
    svg.setAttribute('stroke-linecap', 'round');
    svg.setAttribute('stroke-linejoin', 'round');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('focusable', 'false');
    (ICONS[name] || []).forEach(function (d) {
      var p = document.createElementNS(SVG_NS, 'path');
      p.setAttribute('d', d);
      svg.appendChild(p);
    });
    return svg;
  }

  /* One polite live region per page, for results and errors that appear without a page load. */
  function announce(message) {
    var region = document.getElementById('br-live');
    if (!region) {
      region = el('div', { id: 'br-live', class: 'sr-only', 'aria-live': 'polite', role: 'status' });
      document.body.appendChild(region);
    }
    region.textContent = '';
    setTimeout(function () { region.textContent = message; }, 50);
  }

  function colourName(code) { return COLOURS[code] || ''; }
  function speciesName(species) { return species === 'cat' ? t('SPECIES_CAT') : t('SPECIES_DOG'); }
  function formatRM(sen) {
    var n = Math.round(Number(sen) || 0);
    var sign = n < 0 ? '-' : '';
    n = Math.abs(n);
    var whole = String(Math.floor(n / 100)).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    var cents = String(n % 100);
    return sign + 'RM' + whole + '.' + (cents.length < 2 ? '0' + cents : cents);
  }
  function formatDate(iso) {
    if (iso == null || iso === '') return '';
    var d = new Date(iso);
    if (isNaN(d.getTime())) return '';
    return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
  }
  function formatDateTime(iso) {
    if (iso == null || iso === '') return '';
    var d = new Date(iso);
    if (isNaN(d.getTime())) return '';
    return formatDate(iso) + ', ' + d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
  }

  /* Text for a BR.ApiError (or anything thrown). Variables come from err.detail. */
  function errorText(err) {
    var code = err && err.code;
    if (!code || code === 'UNKNOWN') return t('ERROR_GENERIC');
    var key = ERROR_KEYS[code] || code;
    if (!has(key)) return t('ERROR_GENERIC');
    var vars = {};
    var d = (err && err.detail) || {};
    Object.keys(d).forEach(function (k) { vars[k] = d[k]; });
    if (d.until) vars.until = formatDateTime(d.until);
    if (d.sent_at) vars.date = formatDate(d.sent_at);
    if (d.retry_after_s != null) vars.minutes = Math.max(1, Math.ceil(d.retry_after_s / 60));
    if (vars.minutes) vars.wait = vars.minutes < 90 ? vars.minutes + ' min' : Math.ceil(vars.minutes / 60) + ' h';
    return t(key, vars);
  }

  function statusTag(status) {
    var lost = status === 'lost';
    return el('span', { class: 'tag ' + (lost ? 'tag-lost' : 'tag-home') },
      [icon(lost ? 'lost' : 'home'), t(lost ? 'STATUS_LOST' : 'STATUS_HOME')]);
  }
  function stamp(key) { return el('span', { class: 'stamp', text: t(key) }); }

  /* kind: 'info' | 'warn' | 'error' | 'ok'. content: string or node(s). Errors are announced. */
  function banner(kind, content) {
    var iconName = { info: 'info', warn: 'warn', error: 'warn', ok: 'check' }[kind] || 'info';
    var body = el('div', null, typeof content === 'string' ? el('p', { text: content }) : content);
    return el('div', { class: 'banner banner-' + kind, role: kind === 'error' ? 'alert' : null }, [icon(iconName), body]);
  }

  /* The four states. setState(box, 'empty'|'loading'|'error'|'success', {text, onCancel, onRetry, retryText, node})
     - empty: dashed box with text;  - loading: progress bar, text, optional Cancel button;
     - error: error banner with optional retry button;  - success: box is emptied and opts.node (if any) appended. */
  function setState(box, state, opts) {
    opts = opts || {};
    clear(box);
    box.dataset.state = state;
    box.setAttribute('aria-busy', state === 'loading' ? 'true' : 'false');
    if (state === 'empty') {
      box.appendChild(el('div', { class: 'state' }, el('p', { class: 'muted', text: opts.text || '' })));
    } else if (state === 'loading') {
      var text = opts.text || t('LOADING_GENERIC');
      box.appendChild(el('div', { class: 'state state-loading' }, [
        el('p', { text: text }),
        el('div', { class: 'progress', role: 'progressbar', 'aria-label': text }, el('i')),
        opts.onCancel ? el('button', { type: 'button', class: 'btn btn-plain btn-auto', text: t('CANCEL'), onclick: opts.onCancel }) : null
      ]));
      announce(text);
    } else if (state === 'error') {
      var msg = opts.text || t('ERROR_GENERIC');
      box.appendChild(banner('error', [
        el('p', null, el('strong', { text: msg })),
        opts.onRetry ? el('button', { type: 'button', class: 'btn btn-plain btn-auto', text: opts.retryText || t('RETRY'), onclick: opts.onRetry }) : null
      ]));
    } else if (opts.node) {
      append(box, opts.node);
    }
    return box;
  }

  /* Inline field errors, tied to the input with aria-describedby. Pass null to clear. */
  function fieldError(input, message) {
    var id = (input.id || input.name || 'field') + '-error';
    var old = document.getElementById(id);
    if (old) old.parentNode.removeChild(old);
    if (!message) {
      input.removeAttribute('aria-invalid');
      var before = input.getAttribute('data-described-before');
      input.removeAttribute('data-described-before');
      if (before) input.setAttribute('aria-describedby', before);
      else input.removeAttribute('aria-describedby');
      return;
    }
    if (input.getAttribute('aria-invalid') !== 'true') {
      var current = (input.getAttribute('aria-describedby') || '').split(/\s+/).filter(function (x) { return x && x !== id; }).join(' ');
      input.setAttribute('data-described-before', current);
    }
    input.setAttribute('aria-invalid', 'true');
    var kept = input.getAttribute('data-described-before');
    input.setAttribute('aria-describedby', kept ? kept + ' ' + id : id);
    var holder = input.closest('.field') || input.closest('fieldset') || input.parentNode;
    holder.appendChild(el('span', { id: id, class: 'field-error', role: 'alert', text: message }));
  }
  function clearErrors(form) {
    Array.prototype.forEach.call(form.querySelectorAll('[aria-invalid]'), function (i) { fieldError(i, null); });
  }

  /* Fills a <select> with the seven official colours. emptyLabel adds a first blank option (optional colour). */
  function fillColourSelect(select, emptyLabel) {
    clear(select);
    if (emptyLabel != null) select.appendChild(el('option', { value: '', text: emptyLabel }));
    Object.keys(COLOURS).forEach(function (code) {
      select.appendChild(el('option', { value: code, text: COLOURS[code] }));
    });
  }

  /* A pet card as a notice. card = {pet_id, thumb_url, species, main_color, area, status, is_demo}.
     opts: { rank, total, actions: [node, ...] } - actions go under the dashed tear line. Never shows a score. */
  function petCard(card, opts) {
    opts = opts || {};
    var species = speciesName(card.species);
    var colour = colourName(card.main_color);
    var area = card.area || '';
    var info = el('div', { class: 'stack-s' }, [
      opts.rank ? el('span', { class: 'rank' }, [
        el('span', { 'aria-hidden': 'true', text: String(opts.rank) }), ' ',
        el('small', { text: t('CARD_RANK', { n: opts.rank, total: opts.total || opts.rank }) })
      ]) : null,
      el('ul', { class: 'facts' }, [
        fact(t('CARD_SPECIES'), species), fact(t('CARD_COLOUR'), colour), fact(t('CARD_AREA'), area)
      ]),
      el('div', { class: 'row' }, [statusTag(card.status), card.is_demo ? stamp('SYNTHETIC_BADGE') : null])
    ]);
    var alt = colour
      ? t('CARD_PHOTO_ALT', { species: species.toLowerCase(), colour: colour.toLowerCase(), area: area })
      : t('CARD_PHOTO_ALT_NO_COLOUR', { species: species.toLowerCase(), area: area });
    var body = el('div', { class: 'body candidate' }, [
      el('img', {
        class: 'photo', src: card.thumb_url, loading: 'lazy', width: '256', height: '256',
        alt: alt
      }),
      info
    ]);
    var node = el('article', { class: 'notice-card', dataset: { petId: card.pet_id } }, body);
    if (opts.actions && opts.actions.length) node.appendChild(el('div', { class: 'tear' }, opts.actions));
    return node;
  }
  function fact(label, value) {
    return el('li', null, [el('span', { class: 'k', text: label + ':' }), el('span', { text: value || '' })]);
  }

  /* A receipt line for the panel: line('Payment fees', 2025) -> "Payment fees ........ RM20.25". */
  function receiptLine(label, sen, cls) {
    return el('div', { class: 'line' + (cls ? ' ' + cls : '') },
      [el('dt', { text: label }), el('dd', { text: typeof sen === 'number' ? formatRM(sen) : (typeof sen === 'string' ? sen : '') })]);
  }

  /* Photo picker for F1 (max 5) and F2 (max 1). Uploads each photo as soon as it is chosen (step 1 of the
     two-step upload) and keeps the upload_id. Nothing is registered until the page calls createPet/createSighting.
     var p = BR.ui.photoPicker(container, { max: 5, onChange: fn });
     p.uploadIds() -> [upload_id]   p.isBusy() -> bool   p.hasErrors() -> bool   p.count() -> number
     p.addBlob(blob) (sample pictures)   p.reset()   p.cancelAll() */
  function photoPicker(container, opts) {
    opts = opts || {};
    var max = opts.max || 1;
    var maxBytes = 10 * 1024 * 1024;
    var types = ['image/jpeg', 'image/png', 'image/webp'];
    var items = [];
    var seq = 0;

    var list = el('ul', { class: 'photo-grid' });
    var input = el('input', { type: 'file', accept: types.join(','), multiple: max > 1 });
    var addBtn = el('span', { class: 'btn btn-plain file-btn' }, [icon('camera'), el('span', { text: t('PHOTO_ADD') }), input]);
    var errors = el('div');
    var message = el('div');
    append(clear(container), [list, errors, message, addBtn]);
    input.setAttribute('aria-label', t('PHOTO_ADD'));

    input.addEventListener('change', function () {
      var files = Array.prototype.slice.call(input.files || []);
      input.value = '';
      clear(message);
      files.forEach(addBlob);
    });

    function changed() { render(); if (opts.onChange) opts.onChange(api); }

    function addBlob(blob) {
      if (items.length >= max) {
        message.appendChild(banner('warn', t('PHOTO_LIMIT_HINT', { max: max })));
        return;
      }
      if (types.indexOf(blob.type) < 0 || blob.size > maxBytes || blob.size === 0) {
        message.appendChild(banner('error', el('p', null, el('strong', { text: t('EDGE_3') }))));
        return;
      }
      var item = { n: ++seq, blob: blob, url: URL.createObjectURL(blob), status: 'uploading', ctrl: new AbortController() };
      items.push(item);
      changed();
      BR.api.uploadPhoto(blob, { signal: item.ctrl.signal }).then(function (r) {
        item.status = 'done';
        item.uploadId = r.upload_id;
        item.warning = r.warning ? t(r.warning) : null;
        changed();
      }, function (err) {
        if (err && err.code === 'ABORTED') return;
        item.status = 'error';
        item.error = errorText(err);
        announce(item.error);
        changed();
      });
    }

    function remove(item) {
      item.ctrl.abort();
      URL.revokeObjectURL(item.url);
      items = items.filter(function (i) { return i !== item; });
      changed();
      input.focus();
    }

    function render() {
      clear(list);
      clear(errors);
      items.forEach(function (item, index) {
        var n = index + 1;
        var statusText = item.status === 'uploading' ? t('PHOTO_UPLOADING')
          : item.status === 'error' ? item.error : (item.warning || t('PHOTO_READY'));
        list.appendChild(el('li', { class: 'photo-tile is-' + item.status }, [
          el('img', { class: 'thumb', src: item.url, alt: t('PHOTO_ALT', { n: n }) }),
          el('button', {
            type: 'button', class: 'remove', 'aria-label': t('PHOTO_REMOVE', { n: n }), text: '\u00d7',
            onclick: function () { remove(item); }
          }),
          el('span', { class: 'status', text: statusText })
        ]));
      });
      items.forEach(function (item, index) {
        if (item.status === 'error' && item.error) {
          errors.appendChild(el('p', { class: 'photo-error', role: 'alert', text: t('PHOTO_ALT', { n: index + 1 }) + ': ' + item.error }));
        }
      });
      addBtn.hidden = items.length >= max;
    }

    var api = {
      uploadIds: function () {
        return items.filter(function (i) { return i.status === 'done'; }).map(function (i) { return i.uploadId; });
      },
      isBusy: function () { return items.some(function (i) { return i.status === 'uploading'; }); },
      hasErrors: function () { return items.some(function (i) { return i.status === 'error'; }); },
      count: function () { return items.length; },
      addBlob: function (blob) { clear(message); addBlob(blob); },
      cancelAll: function () { items.forEach(function (i) { if (i.status === 'uploading') i.ctrl.abort(); }); },
      reset: function () {
        items.forEach(function (i) { i.ctrl.abort(); URL.revokeObjectURL(i.url); });
        items = [];
        clear(message);
        changed();
      }
    };
    render();
    return api;
  }

  /* Shown only after a pet is back home or a confirmed chat is ended by its owner. The pet's name goes to
     support.html through sessionStorage (never the URL), for the editable dedication. "Not now" hides it only until the next page load. */
  function supportInvite(petName, onSkip) {
    var node = el('section', { class: 'notice-card' }, el('div', { class: 'body stack-s' }, [
      el('h2', { text: t('FOUND_THANKS_TITLE') }),
      el('p', { class: 'muted', text: t('FOUND_THANKS_TEXT') }),
      el('div', { class: 'btn-row' }, [
        el('a', {
          class: 'btn', href: 'support.html', text: t('FOUND_THANKS_BUTTON'),
          onclick: function () {
            try { sessionStorage.setItem('br_thanks', JSON.stringify({ name: petName || '' })); } catch (e) { /* storage blocked: no prefill */ }
          }
        }),
        el('button', {
          type: 'button', class: 'btn btn-plain', text: t('FOUND_THANKS_SKIP'),
          onclick: function () { node.hidden = true; if (onSkip) onSkip(); }
        })
      ])
    ]));
    return node;
  }

  /* A delete button that asks once more before acting. o: { label, confirm (text keys), run() -> Promise, done() } */
  function eraseButton(o) {
    var node = el('div', { class: 'stack-s' });
    var note = el('div');
    var ask = el('button', { type: 'button', class: 'btn btn-plain btn-auto', text: t(o.label), onclick: function () {
      clear(note);
      ask.hidden = true;
      box.hidden = false;
      question.focus();
    } });
    var yes = el('button', { type: 'button', class: 'btn btn-danger btn-auto', text: t('ERASE_YES'), onclick: function () {
      yes.disabled = no.disabled = true;
      o.run().then(function () {
        back();
        clear(note).appendChild(banner('ok', t('ERASE_DONE')));
        announce(t('ERASE_DONE'));
        if (o.done) o.done();
      }, function (err) {
        back();
        clear(note).appendChild(banner('error', errorText(err)));
      });
    } });
    var no = el('button', { type: 'button', class: 'btn btn-plain btn-auto', text: t('COMMON_CANCEL'), onclick: function () {
      back();
      ask.focus();
    } });
    var question = el('p', { tabindex: '-1', text: t(o.confirm) });
    var box = el('div', { class: 'stack-s' }, [question, el('div', { class: 'row' }, [yes, no])]);
    box.hidden = true;
    function back() {
      yes.disabled = no.disabled = false;
      box.hidden = true;
      ask.hidden = false;
    }
    return append(node, [ask, box, note]);
  }

  /* Marks the current page in the header nav and fills texts. Call first in every page script:
     BR.ui.init().then(function () { ...page code... }); */
  function init() {
    return loadTexts().then(function () {
      applyTexts(document);
      var here = (location.pathname.split('/').pop() || 'index.html');
      Array.prototype.forEach.call(document.querySelectorAll('.site-nav a'), function (a) {
        if (a.getAttribute('href') === here) a.setAttribute('aria-current', 'page');
      });
      return texts;
    });
  }

  BR.ui = {
    init: init, loadTexts: loadTexts, t: t, has: has, applyTexts: applyTexts,
    el: el, append: append, clear: clear, icon: icon, announce: announce,
    colourName: colourName, speciesName: speciesName, COLOURS: COLOURS,
    formatRM: formatRM, formatDate: formatDate, formatDateTime: formatDateTime,
    errorText: errorText, statusTag: statusTag, stamp: stamp, banner: banner,
    setState: setState, fieldError: fieldError, clearErrors: clearErrors,
    fillColourSelect: fillColourSelect, petCard: petCard, receiptLine: receiptLine, photoPicker: photoPicker,
    supportInvite: supportInvite, eraseButton: eraseButton
  };
})();
