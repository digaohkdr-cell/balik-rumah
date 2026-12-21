/* Entry page. The only server call is the health check, so the user knows the demo is reachable. */
BR.ui.init().then(function () {
  'use strict';
  var box = document.getElementById('state');

  function check() {
    BR.ui.setState(box, 'loading', { text: BR.ui.t('COMMON_LOADING') });
    BR.api.health().then(function () {
      BR.ui.setState(box, 'success');
    }, function (err) {
      BR.ui.setState(box, 'error', { text: BR.ui.errorText(err), onRetry: check });
    });
  }

  check();
});
