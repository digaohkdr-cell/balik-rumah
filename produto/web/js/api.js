/* Balik Rumah - API client (PLANO_CONSTRUCAO.md, 2.5). Classic script; needs embedder.js loaded first.
   Every function returns a Promise that resolves with the parsed JSON (null for 204)
   or rejects with BR.ApiError { code, status, detail }.
   Client-side codes (never sent by the server): NETWORK, ABORTED, MODEL_TIMEOUT (photo upload over 60 s), BAD_FILE, UNKNOWN.
   Nothing here reads or shows a score: the server never sends one. */
(function () {
  'use strict';
  var BR = window.BR = window.BR || {};

  function ApiError(code, status, detail) {
    this.name = 'ApiError';
    this.code = code || 'UNKNOWN';
    this.status = status || 0;
    this.detail = detail || {};
    this.message = this.code;
  }
  ApiError.prototype = Object.create(Error.prototype);
  ApiError.prototype.constructor = ApiError;
  BR.ApiError = ApiError;

  var PHOTO_TIMEOUT_MS = 60000;
  var DEFAULT_TIMEOUT_MS = 20000;
  var VISIT_TIMEOUT_MS = 5000;

  /* The browser gets its cookie here, once per page, before the first request that changes something. Without this,
     two first requests in parallel would each receive a different cookie and one would lose access to its data.
     The lock covers two tabs opened together. If it fails, the request goes on: the server also sets the cookie. */
  var visit = null;
  function ensureVisit() {
    if (!visit) {
      var ask = function () { return fetch('/api/visit', { credentials: 'same-origin', cache: 'no-store' }); };
      visit = Promise.race([
        navigator.locks ? navigator.locks.request('br-visit', ask) : ask(),
        new Promise(function (resolve) { setTimeout(resolve, VISIT_TIMEOUT_MS); })
      ]).catch(function () { visit = null; });
    }
    return visit;
  }

  /* opts: { signal, finderToken, timeoutMs, timeoutCode } */
  function request(method, path, body, opts) {
    opts = opts || {};
    var ctrl = new AbortController();
    var timedOut = false;
    var userAborted = false;
    function onUserAbort() { userAborted = true; ctrl.abort(); }
    if (opts.signal) {
      if (opts.signal.aborted) return Promise.reject(new ApiError('ABORTED'));
      opts.signal.addEventListener('abort', onUserAbort, { once: true });
    }
    var timer = setTimeout(function () { timedOut = true; ctrl.abort(); }, opts.timeoutMs || DEFAULT_TIMEOUT_MS);
    var headers = { 'Accept': 'application/json' };
    var init = { method: method, headers: headers, credentials: 'same-origin', signal: ctrl.signal, cache: 'no-store' };
    if (method !== 'GET') {
      headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(body || {});
    }
    if (opts.finderToken) headers['X-Finder-Token'] = opts.finderToken;

    function cleanup() {
      clearTimeout(timer);
      if (opts.signal) opts.signal.removeEventListener('abort', onUserAbort);
    }

    return (method === 'GET' ? Promise.resolve() : ensureVisit()).then(function () {
      return fetch(path, init);
    }).then(function (res) {
      if (res.status === 204) { cleanup(); return null; }
      return res.text().then(function (text) {
        cleanup();
        var data = null;
        if (text) {
          try { data = JSON.parse(text); } catch (e) { data = null; }
        }
        if (!res.ok) {
          var err = (data && data.error) || {};
          throw new ApiError(err.code || 'UNKNOWN', res.status, err.detail);
        }
        return data;
      });
    }).catch(function (e) {
      if (e instanceof ApiError) throw e;
      cleanup();
      if (userAborted) throw new ApiError('ABORTED');
      if (timedOut) throw new ApiError(opts.timeoutCode || 'NETWORK');
      throw new ApiError('NETWORK');
    });
  }

  function blobToBase64(blob) {
    return new Promise(function (resolve, reject) {
      var reader = new FileReader();
      reader.onload = function () {
        var s = String(reader.result);
        resolve(s.slice(s.indexOf(',') + 1));
      };
      reader.onerror = function () { reject(new ApiError('BAD_FILE')); };
      reader.readAsDataURL(blob);
    });
  }

  function enc(id) { return encodeURIComponent(id); }
  function finder(token) { return token ? { finderToken: token } : {}; }

  /* Finder tokens live in sessionStorage (this tab only). The private chat link carries the token
     in the URL fragment, which is never sent to the server as part of the URL. */
  var store = {
    save: function (sightingId, token) {
      try { sessionStorage.setItem('br_finder_' + sightingId, token); } catch (e) { /* storage blocked */ }
    },
    get: function (sightingId) {
      try { return sessionStorage.getItem('br_finder_' + sightingId); } catch (e) { return null; }
    },
    forget: function (sightingId) {
      try { sessionStorage.removeItem('br_finder_' + sightingId); } catch (e) { /* storage blocked */ }
    },
    /* ids of the sightings sent from this tab */
    sent: function () {
      var out = [];
      try {
        for (var i = 0; i < sessionStorage.length; i++) {
          var k = sessionStorage.key(i);
          if (k.indexOf('br_finder_') === 0) out.push(k.slice(10));
        }
      } catch (e) { /* storage blocked */ }
      return out;
    },
    /* chat.html#t=<thread_id>&k=<finder_token> */
    chatLink: function (threadId, token) {
      return 'chat.html#t=' + enc(threadId) + (token ? '&k=' + enc(token) : '');
    },
    readFragment: function () {
      var out = {};
      String(location.hash || '').replace(/^#/, '').split('&').forEach(function (pair) {
        try {
          var i = pair.indexOf('=');
          if (i > 0) out[decodeURIComponent(pair.slice(0, i))] = decodeURIComponent(pair.slice(i + 1));
        } catch (e) { /* malformed % escape: skip this pair only */ }
      });
      return out;
    }
  };

  var api = {
    request: request,
    blobToBase64: blobToBase64,
    finder: store,

    health: function () { return request('GET', '/api/health'); },
    config: function () {
      if (!api._config) {
        api._config = request('GET', '/api/config').catch(function (e) { api._config = null; throw e; });
      }
      return api._config;
    },

    /* --- owner session (anonymous, cookie) --- */
    createSession: function (area) { return request('POST', '/api/session', area ? { area: area } : {}); },
    me: function () { return request('GET', '/api/me'); },
    /* Resolves with /api/me, creating the anonymous account on a 401. */
    ensureSession: function (area) {
      return api.me().catch(function (e) {
        if (e.status !== 401) throw e;
        return api.createSession(area).then(api.me);
      });
    },
    eraseAccount: function () { return request('DELETE', '/api/me'); },

    /* --- photos: step 1 of the two-step upload. opts: { signal } --- */
    uploadPhoto: function (blob, opts) {
      opts = opts || {};
      var embedder = BR.embedder.createEmbedder();
      return embedder.ready()
        .then(function () { return Promise.all([blobToBase64(blob), embedder.embed(blob)]); })
        .then(function (r) {
          var body = { data_b64: r[0] };
          if (r[1]) body.embedding = r[1];
          return request('POST', '/api/photos', body,
            { signal: opts.signal, timeoutMs: PHOTO_TIMEOUT_MS, timeoutCode: 'MODEL_TIMEOUT' });
        });
    },

    /* --- pets (owner) --- */
    createPet: function (pet) { return request('POST', '/api/pets', pet); },
    listPets: function () { return request('GET', '/api/pets'); },
    addPetPhotos: function (petId, uploadIds) {
      return request('POST', '/api/pets/' + enc(petId) + '/photos', { upload_ids: uploadIds });
    },
    deletePet: function (petId) { return request('DELETE', '/api/pets/' + enc(petId)); },
    markLost: function (petId) { return request('POST', '/api/pets/' + enc(petId) + '/lost'); },
    markFound: function (petId) { return request('POST', '/api/pets/' + enc(petId) + '/found'); },
    lostList: function (area) { return request('GET', '/api/lost' + (area ? '?area=' + enc(area) : '')); },
    notices: function () { return request('GET', '/api/notices'); },

    /* --- sightings (finder, no account) --- */
    createSighting: function (s, opts) {
      return request('POST', '/api/sightings', s, opts).then(function (r) {
        if (r && r.sighting_id && r.finder_token) store.save(r.sighting_id, r.finder_token);
        return r;
      });
    },
    searchAgain: function (sightingId, mainColor, token) {
      return request('POST', '/api/sightings/' + enc(sightingId) + '/search',
        { main_color: mainColor == null ? null : mainColor }, finder(token || store.get(sightingId)));
    },
    /* Deletes the photo, its searches and its chats. Already gone (403) counts as deleted. */
    eraseSighting: function (sightingId, token) {
      var key = token || store.get(sightingId);
      if (!key) return Promise.reject(new ApiError('FORBIDDEN', 403));
      return request('DELETE', '/api/sightings/' + enc(sightingId), {}, finder(key))
        .catch(function (e) { if (e.status !== 403) throw e; })
        .then(function () { store.forget(sightingId); });
    },
    eraseSent: function () {
      return Promise.all(store.sent().map(function (id) { return api.eraseSighting(id); }));
    },
    listSighting: function (sightingId, token) {
      return request('POST', '/api/sightings/' + enc(sightingId) + '/list', {}, finder(token || store.get(sightingId)));
    },

    /* --- threads. Pass finderToken ONLY when acting as the finder; without it the cookie (owner) is used. --- */
    openThread: function (sightingId, petId, token) {
      return request('POST', '/api/threads', { sighting_id: sightingId, pet_id: petId },
        finder(token || store.get(sightingId)));
    },
    listThreads: function () { return request('GET', '/api/threads'); },
    getThread: function (threadId, finderToken) {
      return request('GET', '/api/threads/' + enc(threadId), null, finder(finderToken));
    },
    confirmOwner: function (threadId, secretMark) {
      return request('POST', '/api/threads/' + enc(threadId) + '/confirm', { secret_mark: secretMark });
    },
    sendMessage: function (threadId, text, finderToken) {
      return request('POST', '/api/threads/' + enc(threadId) + '/messages', { text: text }, finder(finderToken));
    },
    closeThread: function (threadId, finderToken) {
      return request('POST', '/api/threads/' + enc(threadId) + '/close', {}, finder(finderToken));
    },
    report: function (targetType, targetId, reason) {
      return request('POST', '/api/reports', { target_type: targetType, target_id: targetId, reason: reason });
    },

    /* --- simulated subscription and panel --- */
    subscribe: function (sub) { return request('POST', '/api/subscription', sub); },
    cancelSubscription: function () { return request('DELETE', '/api/subscription'); },
    panel: function (month) { return request('GET', '/api/panel' + (month ? '?month=' + enc(month) : '')); },
    /* Simulated sponsorship: the name is stored for the sponsor record only, never shown on a poster or panel. */
    sponsor: function (s) { return request('POST', '/api/sponsor', s); },
    myPayments: function () { return request('GET', '/api/my-payments'); },

    /* --- demo sample pictures (synthetic drawings) --- */
    samples: function () { return request('GET', '/demo/samples.json'); },
    sampleBlob: function (file) {
      var ctrl = new AbortController();
      var timer = setTimeout(function () { ctrl.abort(); }, DEFAULT_TIMEOUT_MS);
      return fetch('/demo/samples/' + enc(file), { credentials: 'same-origin', signal: ctrl.signal }).then(function (res) {
        if (!res.ok) {
          return res.text().then(function (text) {
            var code = 'NETWORK';
            var detail;
            try {
              var j = JSON.parse(text);
              if (j && j.error && j.error.code) { code = j.error.code; detail = j.error.detail; }
            } catch (e) { /* not JSON: keep NETWORK */ }
            throw new ApiError(code, res.status, detail);
          }, function () { throw new ApiError('NETWORK', res.status); });
        }
        return res.blob();
      }, function () { throw new ApiError('NETWORK'); }).then(function (blob) {
        clearTimeout(timer);
        return blob;
      }, function (e) {
        clearTimeout(timer);
        throw e;
      });
    }
  };

  BR.api = api;
})();
