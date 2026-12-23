/* Entry page. The only server call is the health check, so the user knows the demo is reachable. */
BR.ui.init().then(function () {
  'use strict';
  var box = document.getElementById('state');

  /* No loading state on open: the box shows something only if the check fails. */
  function check() {
    BR.api.health().then(function () {
      BR.ui.setState(box, 'success');
    }, function (err) {
      BR.ui.setState(box, 'error', { text: BR.ui.errorText(err), onRetry: check });
    });
  }

  check();
});
