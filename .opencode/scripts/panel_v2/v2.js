/* Painel Better Talker v2 — F0 (casca somente leitura).
   Sem CSS/JS inline; sem POST; sem polling ainda (F1 liga o refresh real).
   Cadência canônica preservada para paridade: REFRESH_MS=8000, LIVE_MS=1000. */
(function () {
  'use strict';

  var REFRESH_MS = 8000;
  var LIVE_MS = 1000;

  function initBaseSelect() {
    var select = document.querySelector('[data-v2-base-select]');
    if (!select) return;
    select.addEventListener('change', function () {
      var value = select.value || '';
      if (!value) return;
      var target = '/central?project=' + encodeURIComponent(value);
      if (window.location.pathname + window.location.search === target) return;
      window.location.assign(target);
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initBaseSelect);
  } else {
    initBaseSelect();
  }

  window.__btPanelV2 = {
    phase: 'F0',
    refreshMs: REFRESH_MS,
    liveMs: LIVE_MS
  };
})();
