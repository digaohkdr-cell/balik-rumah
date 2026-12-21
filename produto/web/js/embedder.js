/* Balik Rumah - the swappable point where the model could move to the browser.
   Contract (PLANO_CONSTRUCAO.md, 1.3):
     createEmbedder() -> { id, ready(): Promise<void>, embed(blob): Promise<null | Embedding> }
     Embedding = { model_id, animal: number[384], orig: number[384], dh: string of 64 "0"/"1", area: number 0..1 }
   embed() returning null means "the server computes the vector" - the only mode that exists today.
   A browser embedder may only be registered after the parity experiment described in the plan.
   No page calls anything but createEmbedder(). */
(function () {
  'use strict';
  var BR = window.BR = window.BR || {};

  function ServerEmbedder() {
    return {
      id: 'server',
      ready: function () { return Promise.resolve(); },
      embed: function () { return Promise.resolve(null); }
    };
  }

  var registry = { server: ServerEmbedder };
  var current = null;

  BR.embedder = {
    /* For a future browser implementation: BR.embedder.register('browser', factory). */
    register: function (id, factory) { registry[id] = factory; current = null; },
    createEmbedder: function (mode) {
      if (current && (!mode || current.id === mode)) return current;
      var factory = registry[mode] || registry.server;
      current = factory();
      return current;
    }
  };
})();
