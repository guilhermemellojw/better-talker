/* Painel Better Talker v2 — Central F1 (read-only).
   Refresh de tela a cada REFRESH_MS via GET /central (SSR dos mesmos APIs),
   sessão ao vivo via GET /api/session a cada LIVE_MS enquanto aberta.
   Sem POST, sem escrita, sem retry automático; timers pausam em document.hidden. */
(function () {
  'use strict';

  var REFRESH_MS = 8000;
  var LIVE_MS = 1000;
  var PANEL_QUERY = '[data-v2-unit-panel]';
  var panelState = {
    open: false,
    seatId: '',
    opener: null,
    session: { open: false, mission: '', seat: '', timer: null, request: 0 },
    dossier: { open: false, seat: '', request: 0 }
  };
  var listVisible = false;
  var sse = { source: null, active: false, debounce: null };
  window.__btSseActive = false;

  function setSseActive(active) {
    sse.active = !!active;
    window.__btSseActive = sse.active;
    if (window.__btPanelV2) window.__btPanelV2.sseActive = sse.active;
  }

  function activeRefreshNow() {
    var api = window.__btPanelV2;
    if (api && typeof api.refreshNow === 'function') api.refreshNow();
  }

  function onSseState() {
    if (sse.debounce) clearTimeout(sse.debounce);
    sse.debounce = setTimeout(function () {
      sse.debounce = null;
      activeRefreshNow();
      if (panelState.session.open && typeof fetchSession === 'function') {
        fetchSession();
      }
    }, 150);
  }

  function isDemo() {
    return document.body && document.body.getAttribute('data-demo') === 'true';
  }
  function startEventStream() {
    if (isDemo()) return;
    if (sse.source || document.hidden || typeof EventSource !== 'function') return;
    var es = new EventSource('/api/events');
    sse.source = es;
    es.addEventListener('hello', function () { setSseActive(true); });
    es.addEventListener('state', onSseState);
    es.addEventListener('ping', function () {});
    es.onerror = function () {
      es.close();
      if (sse.source === es) sse.source = null;
      setSseActive(false);
    };
  }

  function stopEventStream() {
    if (sse.debounce) { clearTimeout(sse.debounce); sse.debounce = null; }
    if (sse.source) { sse.source.close(); sse.source = null; }
    setSseActive(false);
  }

  function onVisibilityChangeForStream() {
    if (isDemo()) return;
    if (document.hidden) { stopEventStream(); return; }
    activeRefreshNow();
    startEventStream();
  }

  function qs(selector, root) {
    return (root || document).querySelector(selector);
  }

  function qsa(selector, root) {
    return Array.prototype.slice.call(
      (root || document).querySelectorAll(selector));
  }

  function el(tag, attrs, children) {
    var node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (key) {
        if (key === 'text') { node.textContent = attrs[key]; return; }
        if (key === 'className') { node.className = attrs[key]; return; }
        node.setAttribute(key, attrs[key]);
      });
    }
    (children || []).forEach(function (child) {
      if (child) node.appendChild(child);
    });
    return node;
  }

  function setText(node, value) {
    if (node) node.textContent = value == null ? '' : String(value);
  }

  function setHidden(node, hidden) {
    if (!node) return;
    if (hidden) node.setAttribute('hidden', '');
    else node.removeAttribute('hidden');
  }

  function escapeSelector(value) {
    if (window.CSS && typeof window.CSS.escape === 'function') {
      return window.CSS.escape(String(value || ''));
    }
    return String(value || '').replace(/["\\]/g, '\\$&');
  }

  function encode(value) {
    return encodeURIComponent(String(value == null ? '' : value));
  }

  function fmtLocal(value) {
    if (!value) return '—';
    try {
      var date = new Date(value);
      if (isNaN(date.getTime())) return String(value).slice(0, 16).replace('T', ' ');
      var formatted = new Intl.DateTimeFormat('pt-BR', {
        timeZone: 'America/Sao_Paulo',
        day: '2-digit',
        month: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        hour12: false
      }).format(date);
      return formatted.replace(',', '');
    } catch (error) {
      return String(value).slice(0, 16).replace('T', ' ');
    }
  }

  function projectId() {
    return document.body.getAttribute('data-project') || '';
  }

  function getConn() {
    return qs('[data-v2-conn]');
  }

  function getLastUpdated() {
    return qs('[data-v2-last-updated]');
  }

  function updateLastUpdated(value) {
    var node = getLastUpdated();
    if (!node) return;
    var iso = value || node.getAttribute('data-datetime') || '';
    node.setAttribute('data-datetime', iso);
    node.textContent = 'atualizado ' + fmtLocal(iso);
  }

  function markOnline() {
    document.documentElement.classList.remove('v2-offline');
    var conn = getConn();
    if (!conn) return;
    conn.setAttribute('data-state', 'online');
    setText(qs('[data-v2-conn-label]', conn), 'Ao vivo');
    conn.removeAttribute('title');
  }

  function markOffline(reason) {
    // Offline congela a última cena conhecida; não simula atividade.
    document.documentElement.classList.add('v2-offline');
    var conn = getConn();
    if (!conn) return;
    conn.setAttribute('data-state', 'offline');
    setText(qs('[data-v2-conn-label]', conn), 'Sem conexão');
    conn.setAttribute('title', reason || 'Falha ao atualizar; dados anteriores mantidos.');
  }

  var ANIM_WORDS = {
    typing: 'trabalhando',
    idle: 'ocioso',
    queued: 'na fila (designado)',
    sleeping: 'dormindo',
    error: 'erro/bloqueado',
    paused: 'pausada'
  };

  function animWord(anim) {
    return ANIM_WORDS[anim] || String(anim || '');
  }

  function announce(message) {
    var node = qs('[data-v2-announcer]');
    if (!node || !message) return;
    if (node.textContent === message) return;
    node.textContent = message;
  }

  function captureUiState() {
    var seats = {};
    qsa('[data-v2-unit]').forEach(function (node) {
      var seatId = node.getAttribute('data-v2-unit') || '';
      if (!seatId) return;
      seats[seatId] = {
        state: node.getAttribute('data-seat-state') || '',
        anim: node.getAttribute('data-v2-anim') || ''
      };
    });
    var delivery = qs('[data-v2-now-delivery="latest"]');
    var badge = qs('[data-v2-chamados]');
    return {
      seats: seats,
      delivery: delivery ? (delivery.getAttribute('data-v2-delivery-key') || '') : '',
      badge: badge ? (badge.getAttribute('data-v2-canonical-count') || '') : ''
    };
  }

  function applyTransitions(previous) {
    if (!previous) return;
    var messages = [];
    qsa('[data-v2-unit]').forEach(function (node) {
      var seatId = node.getAttribute('data-v2-unit') || '';
      var old = previous.seats ? previous.seats[seatId] : null;
      if (!old) return;
      var state = node.getAttribute('data-seat-state') || '';
      var anim = node.getAttribute('data-v2-anim') || '';
      if (old.state === state && old.anim === anim) return;
      node.classList.add('v2-seat-changed');
      node.setAttribute('data-v2-prev-state', old.state);
      node.setAttribute('data-v2-prev-anim', old.anim);
      node.setAttribute('data-v2-transition', old.anim + '>' + anim);
      messages.push(seatId + ': ' + animWord(old.anim) + ' → ' + animWord(anim));
    });
    var delivery = qs('[data-v2-now-delivery="latest"]');
    var deliveryKey = delivery
      ? (delivery.getAttribute('data-v2-delivery-key') || '') : '';
    if (delivery && deliveryKey && previous.delivery !== deliveryKey) {
      delivery.classList.add('v2-delivery-changed');
      var title = qs('.v2-now-card-title', delivery);
      messages.push('Nova entrega: ' + (title ? title.textContent : ''));
    }
    var badge = qs('[data-v2-chamados]');
    var badgeNow = badge
      ? (badge.getAttribute('data-v2-canonical-count') || '') : '';
    if (previous.badge !== '' && badgeNow !== previous.badge) {
      messages.push('Chamados: ' + badgeNow);
    }
    if (messages.length) announce(messages.join(' · '));
  }

  function syncDocumentVisibility() {
    document.documentElement.classList.toggle('v2-doc-hidden',
      Boolean(document.hidden));
  }

  function syncMotionPreference() {
    var media = window.matchMedia
      ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
    var reduced = Boolean(media && media.matches);
    document.documentElement.setAttribute('data-v2-reduced-motion',
      reduced ? 'true' : 'false');
  }

  function markerOf(node) {
    if (!node || !node.getAttribute) return '';
    var keys = ['data-v2-unit', 'data-v2-list-open', 'data-v2-list-toggle',
      'data-v2-panel-close', 'data-v2-session-open',
      'data-v2-dossier-open', 'data-v2-session-close',
      'data-v2-dossier-close'];
    for (var i = 0; i < keys.length; i += 1) {
      if (node.hasAttribute(keys[i])) {
        return { key: keys[i], value: node.getAttribute(keys[i]) };
      }
    }
    return '';
  }

  function findByMarker(marker) {
    if (!marker || !marker.key) return null;
    return qs('[' + marker.key + '="' + escapeSelector(marker.value) + '"]');
  }

  function restoreFocus(marker) {
    var node = findByMarker(marker);
    if (node && typeof node.focus === 'function') node.focus();
  }

  function swapInner(parsed, fragment) {
    var target = qs('[data-v2-fragment="' + fragment + '"]');
    var source = qs('[data-v2-fragment="' + fragment + '"]', parsed);
    if (!target || !source) return false;
    target.innerHTML = source.innerHTML;
    return true;
  }

  function syncRail(parsed) {
    var current = qs('[data-v2-route-pending="/chamados"]');
    var source = qs('[data-v2-route-pending="/chamados"]', parsed);
    if (!current || !source) return;
    current.innerHTML = source.innerHTML;
  }

  function syncUnitPanel(parsed) {
    if (!panelState.open) return;
    var panel = qs(PANEL_QUERY);
    if (!panel) return;
    var activeMarker = markerOf(document.activeElement);
    qsa('[data-v2-unit-detail]', panel).forEach(function (detail) {
      var seatId = detail.getAttribute('data-v2-unit-detail') || '';
      var source = qs('[data-v2-unit-detail="' + escapeSelector(seatId) + '"]',
        parsed);
      if (!source) return;
      detail.setAttribute('data-seat-state',
        source.getAttribute('data-seat-state') || '');
      ['data-v2-unit-fields', 'data-v2-unit-context',
        'data-v2-unit-actions'].forEach(function (attr) {
        var targetNode = qs('[' + attr + ']', detail);
        var sourceNode = qs('[' + attr + ']', source);
        if (targetNode && sourceNode) targetNode.innerHTML = sourceNode.innerHTML;
      });
    });
    if (panelState.session.open) {
      var current = qs('[data-v2-unit-detail="' +
        escapeSelector(panelState.seatId) + '"] [data-v2-session-open]', panel);
      if (current) current.setAttribute('aria-expanded', 'true');
    }
    if (panelState.dossier.open) {
      var dossierBtn = qs('[data-v2-unit-detail="' +
        escapeSelector(panelState.seatId) + '"] [data-v2-dossier-open]', panel);
      if (dossierBtn) dossierBtn.setAttribute('aria-expanded', 'true');
    }
    restoreFocus(activeMarker);
  }

  function applyListState() {
    var list = qs('[data-v2-scene-list]');
    var button = qs('[data-v2-list-toggle]');
    if (!list || !button) return;
    setHidden(list, !listVisible);
    button.setAttribute('aria-expanded', listVisible ? 'true' : 'false');
    button.textContent = listVisible ? 'Ver na cena' : 'Ver em lista';
  }

  function toggleList() {
    listVisible = !listVisible;
    applyListState();
  }

  function refreshCentral() {
    var current = projectId();
    var url = '/central' + (current ? '?project=' + encode(current) : '');
    fetch(url, {
      method: 'GET',
      headers: { 'Accept': 'text/html' },
      cache: 'no-store',
      credentials: 'same-origin'
    }).then(function (response) {
      if (!response.ok) throw new Error('HTTP ' + response.status);
      return response.text();
    }).then(function (html) {
      var parsed = new DOMParser().parseFromString(html, 'text/html');
      var activeMarker = markerOf(document.activeElement);
      var previous = captureUiState();
      swapInner(parsed, 'hud-status');
      swapInner(parsed, 'usage');
      swapInner(parsed, 'banners-wrap');
      swapInner(parsed, 'scene');
      swapInner(parsed, 'now');
      syncRail(parsed);
      applyListState();
      applyTransitions(previous);
      syncUnitPanel(parsed);
      var generated = qs('[data-v2-generated]', parsed);
      var main = qs('#v2-main');
      if (generated && main) {
        var iso = generated.getAttribute('data-v2-generated') || '';
        main.setAttribute('data-v2-generated', iso);
        updateLastUpdated(iso);
      }
      restoreFocus(activeMarker);
      markOnline();
    }).catch(function (error) {
      markOffline(error && error.message ? error.message : '');
    });
  }

  function focusable(panel) {
    return qsa('button:not([disabled]), a[href], select, textarea, input, ' +
      '[tabindex]:not([tabindex="-1"])', panel).filter(function (node) {
      return !node.hasAttribute('hidden') &&
        node.getClientRects().length > 0;
    });
  }

  function openUnit(seatId, opener) {
    var panel = qs(PANEL_QUERY);
    if (!panel || !seatId) return;
    var detail = qs('[data-v2-unit-detail="' + escapeSelector(seatId) + '"]',
      panel);
    if (!detail) return;
    qsa('[data-v2-unit-detail]', panel).forEach(function (section) {
      setHidden(section, section !== detail);
    });
    setText(qs('[data-v2-unit-title]', panel), 'Ficha · ' + seatId);
    panelState.open = true;
    panelState.seatId = seatId;
    panelState.opener = opener || document.activeElement;
    closeSession();
    closeDossier();
    setHidden(qs('[data-v2-panel-backdrop]'), false);
    setHidden(panel, false);
    var close = qs('[data-v2-panel-close]', panel);
    if (close) close.focus();
  }

  function closeUnit() {
    var panel = qs(PANEL_QUERY);
    if (!panel || !panelState.open) return;
    closeSession();
    closeDossier();
    setHidden(panel, true);
    setHidden(qs('[data-v2-panel-backdrop]'), true);
    panelState.open = false;
    if (panelState.opener && document.contains(panelState.opener)) {
      panelState.opener.focus();
    }
    panelState.opener = null;
  }

  function currentDetail() {
    if (!panelState.seatId) return null;
    return qs('[data-v2-unit-detail="' +
      escapeSelector(panelState.seatId) + '"]');
  }

  function closeSession() {
    var state = panelState.session;
    if (state.timer) {
      clearInterval(state.timer);
      state.timer = null;
    }
    state.open = false;
    state.mission = '';
    state.seat = '';
    state.request += 1;
    var detail = currentDetail();
    var region = detail ? qs('[data-v2-session-region]', detail) : null;
    if (region) {
      region.innerHTML = '';
      setHidden(region, true);
    }
    if (detail) {
      qsa('[data-v2-session-open]', detail).forEach(function (button) {
        button.setAttribute('aria-expanded', 'false');
      });
    }
  }

  function closeDossier() {
    var state = panelState.dossier;
    state.open = false;
    state.seat = '';
    state.request += 1;
    var detail = currentDetail();
    var region = detail ? qs('[data-v2-dossier-region]', detail) : null;
    if (region) {
      region.innerHTML = '';
      setHidden(region, true);
    }
    if (detail) {
      qsa('[data-v2-dossier-open]', detail).forEach(function (button) {
        button.setAttribute('aria-expanded', 'false');
      });
    }
  }

  function renderSessionHeader(region, mission) {
    var head = el('div', { className: 'v2-region-head' },
      [el('h4', { text: 'Sessão ao vivo · ' + mission })]);
    var close = el('button', {
      className: 'v2-btn v2-btn-secondary',
      type: 'button',
      'data-v2-session-close': ''
    });
    close.textContent = 'Fechar sessão';
    head.appendChild(close);
    var status = el('p', {
      className: 'v2-live-meta',
      'data-v2-session-status': ''
    });
    status.textContent = 'Carregando sessão…';
    var parts = el('ul', {
      className: 'v2-live-parts',
      'data-v2-session-parts': ''
    });
    region.appendChild(head);
    region.appendChild(status);
    region.appendChild(parts);
  }

  function renderSession(json) {
    var detail = currentDetail();
    var region = detail ? qs('[data-v2-session-region]', detail) : null;
    if (!region) return;
    var status = qs('[data-v2-session-status]', region);
    var list = qs('[data-v2-session-parts]', region);
    if (!json || json.ok !== true) {
      var reason = json && json.error ? json.error : 'sessão indisponível';
      if (status) status.textContent = 'Não foi possível ler a sessão: ' + reason;
      if (list) list.innerHTML = '';
      return;
    }
    var parts = Array.isArray(json.parts) ? json.parts : [];
    var stats = json.stats && typeof json.stats === 'object' ? json.stats : {};
    var bits = [];
    if (stats.modelo) {
      var modelText = stats.modelo;
      if (typeof modelText === 'object') {
        modelText = modelText.ref || modelText.name ||
          JSON.stringify(modelText);
      }
      bits.push('modelo ' + String(modelText));
    }
    if (stats.tokens != null) {
      var tokenText = stats.tokens;
      if (typeof tokenText === 'object') {
        try { tokenText = JSON.stringify(tokenText); } catch (error) {
          tokenText = String(tokenText); }
      }
      bits.push('tokens ' + String(tokenText));
    }
    if (stats.ferramentas != null) bits.push(String(stats.ferramentas) + ' ferramenta(s)');
    if (status) {
      status.textContent = bits.length
        ? bits.join(' · ')
        : 'Sessão carregada; ' + parts.length + ' parte(s).';
    }
    if (!list) return;
    list.innerHTML = '';
    var shown = parts.slice(-80);
    if (parts.length > shown.length) {
      list.appendChild(el('li', {
        className: 'v2-live-reason',
        text: 'Mostrando as últimas ' + shown.length + ' de ' +
          parts.length + ' partes.'
      }));
    }
    shown.forEach(function (part) {
      if (!part || typeof part !== 'object') return;
      var item = el('li', { className: 'v2-live-part' });
      if (part.type === 'tool') {
        item.appendChild(el('span', {
          className: 'v2-live-meta',
          text: 'Ferramenta · ' + String(part.name || '?') +
            (part.status ? ' · ' + String(part.status) : '')
        }));
        if (part.input != null) {
          var input = '';
          try {
            input = typeof part.input === 'string'
              ? part.input : JSON.stringify(part.input);
          } catch (error) {
            input = String(part.input);
          }
          item.appendChild(el('div', {
            className: 'v2-live-reason',
            text: input.slice(0, 400)
          }));
        }
      } else {
        item.appendChild(el('span', {
          className: 'v2-live-meta',
          text: part.type === 'reasoning' ? 'Raciocínio' : 'Texto'
        }));
        item.appendChild(el('div', {
          text: String(part.text || '').slice(0, 4000)
        }));
      }
      list.appendChild(item);
    });
    if (!shown.length) {
      list.appendChild(el('li', {
        className: 'v2-live-reason',
        text: 'Sessão sem partes de texto/ferramenta visíveis.'
      }));
    }
  }

  function fetchSession() {
    var state = panelState.session;
    if (!state.open || !state.mission) return;
    state.request += 1;
    var requestId = state.request;
    var url = '/api/session?project=' + encode(projectId()) +
      '&mission=' + encode(state.mission);
    fetch(url, {
      method: 'GET',
      headers: { 'Accept': 'application/json' },
      cache: 'no-store',
      credentials: 'same-origin'
    }).then(function (response) {
      return response.json();
    }).then(function (json) {
      if (!state.open || state.request !== requestId) return;
      renderSession(json);
    }).catch(function (error) {
      if (!state.open || state.request !== requestId) return;
      renderSession({ ok: false, error: error.message || 'falha de rede' });
    });
  }

  function openSession(mission, seatId, button) {
    var detail = currentDetail();
    if (!detail || !mission) return;
    if (panelState.session.open && panelState.session.mission === mission) {
      closeSession();
      return;
    }
    closeSession();
    closeDossier();
    panelState.session.open = true;
    panelState.session.mission = mission;
    panelState.session.seat = seatId;
    panelState.session.request += 1;
    var region = qs('[data-v2-session-region]', detail);
    if (!region) return;
    region.innerHTML = '';
    renderSessionHeader(region, mission);
    setHidden(region, false);
    if (button) button.setAttribute('aria-expanded', 'true');
    fetchSession();
    panelState.session.timer = setInterval(function () {
      if (!document.hidden && !window.__btSseActive) fetchSession();
    }, LIVE_MS);
  }

  function renderDossierHeader(region) {
    var head = el('div', { className: 'v2-region-head' },
      [el('h4', { text: 'Dossiê da unidade' })]);
    var close = el('button', {
      className: 'v2-btn v2-btn-secondary',
      type: 'button',
      'data-v2-dossier-close': ''
    });
    close.textContent = 'Fechar dossiê';
    head.appendChild(close);
    var status = el('p', {
      className: 'v2-live-meta',
      'data-v2-dossier-status': ''
    });
    status.textContent = 'Carregando dossiê…';
    var list = el('ul', {
      className: 'v2-dossier-list',
      'data-v2-dossier-list': ''
    });
    region.appendChild(head);
    region.appendChild(status);
    region.appendChild(list);
  }

  function renderDossier(json) {
    var detail = currentDetail();
    var region = detail ? qs('[data-v2-dossier-region]', detail) : null;
    if (!region) return;
    var status = qs('[data-v2-dossier-status]', region);
    var list = qs('[data-v2-dossier-list]', region);
    if (!json || json.ok !== true) {
      var reason = json && json.error ? json.error : 'dossiê indisponível';
      if (status) status.textContent = 'Não foi possível ler o dossiê: ' + reason;
      if (list) list.innerHTML = '';
      return;
    }
    var counts = json.counts && typeof json.counts === 'object'
      ? json.counts : {};
    var bits = [];
    ['missions', 'results', 'proposals', 'approvals'].forEach(function (key) {
      if (counts[key] != null) bits.push(key + ' ' + String(counts[key]));
    });
    if (status) {
      status.textContent = 'Somente leitura e determinístico · ' +
        (bits.length ? bits.join(' · ') : 'sem contagens');
    }
    if (!list) return;
    list.innerHTML = '';
    var items = Array.isArray(json.items) ? json.items : [];
    var labels = {
      mission: 'Missão', result: 'Resultado', proposal: 'Proposta',
      approval: 'Auditoria'
    };
    items.slice(0, 12).forEach(function (item) {
      if (!item || typeof item !== 'object') return;
      var row = el('li', { className: 'v2-dossier-item' });
      var kind = labels[item.kind] || String(item.kind || 'Item');
      row.appendChild(el('span', { className: 'v2-live-meta', text: kind }));
      var parts = [];
      if (item.mission_id) parts.push(String(item.mission_id));
      if (item.role_label) parts.push(String(item.role_label));
      if (item.verdict) parts.push('veredito ' + String(item.verdict));
      if (item.action) parts.push(String(item.action));
      if (item.file) parts.push(String(item.file));
      row.appendChild(el('div', {
        className: 'v2-live-reason',
        text: parts.join(' · ')
      }));
      if (item.date) {
        row.appendChild(el('time', {
          datetime: String(item.date),
          text: fmtLocal(item.date)
        }));
      }
      list.appendChild(row);
    });
    if (!items.length) {
      list.appendChild(el('li', {
        className: 'v2-live-reason',
        text: 'Nenhum item de memória registrado.'
      }));
    }
    if (json.truncated) {
      list.appendChild(el('li', {
        className: 'v2-live-reason',
        text: 'Dossiê truncado no limite de itens/caracteres do servidor.'
      }));
    }
  }

  function openDossier(seatId, button) {
    if (!seatId || !panelState.seatId) return;
    if (panelState.dossier.open && panelState.dossier.seat === seatId) {
      closeDossier();
      return;
    }
    closeSession();
    closeDossier();
    var detail = currentDetail();
    var region = detail ? qs('[data-v2-dossier-region]', detail) : null;
    if (!region) return;
    panelState.dossier.open = true;
    panelState.dossier.seat = seatId;
    panelState.dossier.request += 1;
    var requestId = panelState.dossier.request;
    region.innerHTML = '';
    renderDossierHeader(region);
    setHidden(region, false);
    if (button) button.setAttribute('aria-expanded', 'true');
    var url = '/api/seat-dossier?project=' + encode(projectId()) +
      '&seat=' + encode(seatId);
    fetch(url, {
      method: 'GET',
      headers: { 'Accept': 'application/json' },
      cache: 'no-store',
      credentials: 'same-origin'
    }).then(function (response) {
      return response.json();
    }).then(function (json) {
      if (!panelState.dossier.open ||
        panelState.dossier.request !== requestId) return;
      renderDossier(json);
    }).catch(function (error) {
      if (!panelState.dossier.open ||
        panelState.dossier.request !== requestId) return;
      renderDossier({ ok: false, error: error.message || 'falha de rede' });
    });
  }

  function onKeyDown(event) {
    if (onKeyDownF3(event)) return;
    if (onKeyDownF2(event)) return;
    if (!panelState.open) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      var openLook = qs('[data-v2-look-region]:not([hidden])');
      if (openLook) {
        openLook.setAttribute('hidden', '');
        var toggle = qs('[data-v2-look-toggle][aria-controls="' + openLook.id + '"]');
        if (toggle) { toggle.setAttribute('aria-pressed', 'false'); toggle.focus(); }
        return;
      }
      closeUnit();
      return;
    }
    if (event.key !== 'Tab') return;
    var panel = qs(PANEL_QUERY);
    if (!panel) return;
    var nodes = focusable(panel);
    if (!nodes.length) return;
    var first = nodes[0];
    var last = nodes[nodes.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }

  function onClick(event) {
    if (onClickF3(event)) return;
    if (onClickF2(event)) return;
    var target = event.target;
    if (!target || !target.closest) return;
    var listButton = target.closest('[data-v2-list-toggle]');
    if (listButton) {
      toggleList();
      return;
    }
    var unit = target.closest('[data-v2-unit]');
    if (unit) {
      openUnit(unit.getAttribute('data-v2-unit'), unit);
      return;
    }
    var listOpen = target.closest('[data-v2-list-open]');
    if (listOpen) {
      openUnit(listOpen.getAttribute('data-v2-list-open'), listOpen);
      return;
    }
    if (target.closest('[data-v2-panel-close]')) {
      closeUnit();
      return;
    }
    if (target.closest('[data-v2-panel-backdrop]')) {
      closeUnit();
      return;
    }
    if (target.closest('[data-v2-session-close]')) {
      closeSession();
      return;
    }
    if (target.closest('[data-v2-dossier-close]')) {
      closeDossier();
      return;
    }
    var sessionButton = target.closest('[data-v2-session-open]');
    if (sessionButton) {
      var mission = sessionButton.getAttribute('data-v2-session-open') || '';
      var seat = sessionButton.getAttribute('data-v2-session-seat') || '';
      if (mission) openSession(mission, seat, sessionButton);
      return;
    }
    var dossierButton = target.closest('[data-v2-dossier-open]');
    if (dossierButton) {
      openDossier(dossierButton.getAttribute('data-v2-dossier-open') || '',
        dossierButton);
    }
    var tdToggle = target.closest('[data-v2-3d-toggle]');
    if (tdToggle) {
      if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
        return;
      }
      var root = qs('[data-bt-3d-root]');
      if (!root) return;
      if (root.getAttribute('data-loaded') === 'true') {
        setHidden(root, !root.hasAttribute('hidden'));
        tdToggle.setAttribute('aria-pressed', root.hasAttribute('hidden') ? 'false' : 'true');
        return;
      }
      fetch('/api/scene?project=' + encode(projectId()), {
        method: 'GET', headers: { 'Accept': 'application/json' },
        cache: 'no-store', credentials: 'same-origin'
      }).then(function (r) { return r.json(); }).then(function (json) {
        window.__BT_SCENE__ = json;
        root.removeAttribute('hidden');
        root.setAttribute('data-loaded', 'true');
        tdToggle.setAttribute('aria-pressed', 'true');
        if (!document.querySelector('script[data-bt-3d]')) {
          var sc = document.createElement('script');
          sc.type = 'module';
          sc.src = '/static/v2/3d/bt-3d.js';
          sc.setAttribute('data-bt-3d', '');
          document.head.appendChild(sc);
        }
      }).catch(function () {});
      return;
    }
    var lookToggle = target.closest('[data-v2-look-toggle]');
    if (lookToggle) {
      var seatId = lookToggle.getAttribute('data-v2-look-toggle') || '';
      var region = document.getElementById('v2-look-' + seatId);
      var open = region && region.hasAttribute('hidden');
      if (region) {
        if (open) region.removeAttribute('hidden'); else region.setAttribute('hidden', '');
      }
      lookToggle.setAttribute('aria-pressed', open ? 'true' : 'false');
      if (open && region) {
        var first = region.querySelector('button, [tabindex]:not([tabindex="-1"])');
        if (first) first.focus();
      }
      return;
    }
    var lookExit = target.closest('[data-v2-look-exit]');
    if (lookExit) {
      var region2 = lookExit.closest('[data-v2-look-region]');
      if (region2) region2.setAttribute('hidden', '');
      var toggle = qs('[data-v2-look-toggle][aria-controls="' +
        (region2 ? region2.id : '') + '"]');
      if (toggle) {
        toggle.setAttribute('aria-pressed', 'false');
        toggle.focus();
      }
      return;
    }
  }

  function initBaseSelect() {
    var select = qs('[data-v2-base-select]');
    if (!select) return;
    select.addEventListener('change', function () {
      var value = select.value || '';
      if (!value) return;
      var target = '/central?project=' + encode(value);
      if (window.location.pathname + window.location.search === target) return;
      window.location.assign(target);
    });
  }


  // -------------------------------------------------------------------------
  // F2 — Chamados globais + Briefing + ações existentes (sem POST sem gesto).
  // -------------------------------------------------------------------------
  var f2State = {
    filterKind: '',
    briefingId: '',
    opener: null,
    toastTimer: null
  };

  function showToast(message, project) {
    var toast = qs('[data-v2-toast]');
    if (!toast) return;
    toast.innerHTML = '';
    toast.appendChild(el('span', { text: String(message || 'Ação concluída.') }));
    var diary = el('a', {
      href: '/historico' + (project ? '?project=' + encode(project) : ''),
      text: 'Ver no diário'
    });
    toast.appendChild(diary);
    var closeBtn = el('button', { type: 'button', text: 'Fechar' });
    closeBtn.addEventListener('click', function () {
      setHidden(toast, true);
    });
    toast.appendChild(closeBtn);
    setHidden(toast, false);
    if (f2State.toastTimer) clearTimeout(f2State.toastTimer);
    f2State.toastTimer = setTimeout(function () { setHidden(toast, true); }, 12000);
  }

  function briefingDialog() {
    return qs('[data-v2-briefing-dialog]');
  }

  function briefingOpen() {
    var d = briefingDialog();
    return Boolean(d && !d.hasAttribute('hidden'));
  }

  function setBriefingStatus(node, className, message) {
    if (!node) return null;
    var box = el('p', { className: className, text: message });
    node.appendChild(box);
    return box;
  }

  function openBriefing(itemId, opener) {
    var dialog = briefingDialog();
    var body = qs('[data-v2-briefing-body]', dialog);
    if (!dialog || !body) return;
    itemId = String(itemId || '');
    var template = qs('[data-v2-briefing-for="' + escapeSelector(itemId) + '"]');
    body.innerHTML = '';
    f2State.opener = opener || document.activeElement;
    f2State.briefingId = itemId;
    if (!template) {
      setText(qs('[data-v2-briefing-kicker]', dialog), 'Briefing');
      setText(qs('[data-v2-briefing-title]', dialog), 'Chamado');
      setBriefingStatus(
        qs('[data-v2-briefing-actions]', body), 'v2-briefing-status',
        'Este chamado já foi resolvido ou não está mais na lista atual. '
        + 'O contador foi reconciliado.');
      setHidden(qs('[data-v2-briefing-backdrop]'), false);
      setHidden(dialog, false);
      var close = qs('[data-v2-briefing-close]', dialog);
      if (close) close.focus();
      return;
    }
    body.appendChild(template.content.cloneNode(true));
    var content = qs('[data-v2-item-id]', body);
    var kind = content ? (content.getAttribute('data-v2-item-kind') || '') : '';
    var title = qs('.v2-briefing-title', body);
    setText(qs('[data-v2-briefing-kicker]', dialog),
      'Briefing · ' + kind.replace(/_/g, ' '));
    setText(qs('[data-v2-briefing-title]', dialog),
      title ? title.textContent : itemId);
    setHidden(qs('[data-v2-briefing-backdrop]'), false);
    setHidden(dialog, false);
    if (location.pathname === '/chamados') {
      try {
        history.replaceState(null, '', '#'
          + encodeURIComponent(itemId));
      } catch (error) {}
    }
    var closeBtn = qs('[data-v2-briefing-close]', dialog);
    if (closeBtn) closeBtn.focus();
  }

  function closeBriefing() {
    var dialog = briefingDialog();
    if (!dialog || !briefingOpen()) return;
    setHidden(dialog, true);
    setHidden(qs('[data-v2-briefing-backdrop]'), true);
    var opener = f2State.opener;
    f2State.opener = null;
    f2State.briefingId = '';
    if (location.pathname === '/chamados' && location.hash) {
      try {
        history.replaceState(null, '', location.pathname + location.search);
      } catch (error) {}
    }
    if (opener && document.contains(opener) &&
      typeof opener.focus === 'function') opener.focus();
  }

  function canonicalSetFromApi(decisions, attentionItems) {
    // Espelho reduzido da chave de dedup de coord_panel_v2.canonical_chamados.
    var ids = {};
    function keyOf(item, fallbackProject) {
      var kind = String(item.kind || '');
      var target = item.target && typeof item.target === 'object'
        ? item.target : {};
      var pid = String(item.project_id || fallbackProject || '');
      if (kind === 'proposal') {
        return pid + '|proposal|' + String(target.file || item.id || '');
      }
      if (kind === 'question') {
        return pid + '|question|' + String(target.session_id || '')
          + '|' + String(target.form_id || '');
      }
      if (kind === 'mentor_intent') {
        return pid + '|mentor_intent|'
          + String(target.intent_id || item.id || '');
      }
      if (kind === 'merge_pr' || kind === 'escalation') {
        return pid + '|merge_pr|'
          + String(target.pr_url || target.file || item.id || '');
      }
      if (kind === 'dirty_worktree') {
        return pid + '|dirty_worktree|'
          + String(target.seat || item.id || '');
      }
      if (kind === 'config_alert') {
        return pid + '|config_alert|'
          + String(item.config_key || target.config_key || item.id || '');
      }
      if (kind === 'model_limited') {
        return pid + '|model_limited|'
          + String(target.mission_id || item.mission_id || item.id || '');
      }
      return pid + '|' + kind + '|' + String(item.id || '');
    }
    var seen = {};
    (decisions || []).forEach(function (item) {
      if (String(item.severity || 'warn').toLowerCase() === 'info') return;
      seen[keyOf(item, item.project_id)] = String(item.id || '');
    });
    (attentionItems || []).forEach(function (item) {
      if (String(item.severity || 'warn').toLowerCase() === 'info') return;
      var key = keyOf(item, item.project_id);
      if (!seen[key]) seen[key] = String(item.id || '');
    });
    var counts = {};
    Object.keys(seen).forEach(function (key) {
      var rid = seen[key];
      counts[rid] = (counts[rid] || 0) + 1;
    });
    Object.keys(seen).forEach(function (key) {
      var rid = seen[key];
      var pid = key.split('|')[0] || '';
      var stable = counts[rid] > 1 && pid &&
        rid.indexOf(pid + ':') !== 0 ? pid + ':' + rid : rid;
      ids[stable] = true;
    });
    return ids;
  }

  function reconcileItem(itemId, projectId) {
    // Reconciliação somente GET; nunca reenvia o POST.
    var targetId = String(itemId || '');
    var calls = [fetch('/api/attention', {
      method: 'GET', headers: { 'Accept': 'application/json' },
      cache: 'no-store', credentials: 'same-origin'
    }).then(function (r) { return r.json(); })];
    if (projectId) {
      calls.push(fetch('/api/decisions?project=' + encode(projectId), {
        method: 'GET', headers: { 'Accept': 'application/json' },
        cache: 'no-store', credentials: 'same-origin'
      }).then(function (r) { return r.json(); }));
    } else {
      calls.push(Promise.resolve({ items: [] }));
    }
    return Promise.all(calls).then(function (results) {
      var attention = results[0] && results[0].items ? results[0].items : [];
      var decisions = results[1] && results[1].items ? results[1].items : [];
      return Object.prototype.hasOwnProperty.call(
        canonicalSetFromApi(decisions, attention), targetId);
    }).catch(function () { return null; });
  }

  function setFormBusy(form, busy) {
    if (!form) return;
    if (busy) form.setAttribute('data-v2-posting', 'true');
    else form.removeAttribute('data-v2-posting');
    qsa('button[type="submit"]', form).forEach(function (button) {
      button.disabled = Boolean(busy);
      button.setAttribute('aria-busy', busy ? 'true' : 'false');
    });
  }

  function showConfirmForForm(form) {
    if (!form || form.getAttribute('data-v2-posting') === 'true') return;
    if (form.getAttribute('data-v2-confirmed') === 'true') {
      postV2Form(form);
      return;
    }
    if (form.getAttribute('data-v2-confirm-pending') === 'true') return;
    form.setAttribute('data-v2-confirm-pending', 'true');
    setFormBusy(form, true);
    var panel = el('div', { className: 'v2-confirm-panel',
      'data-v2-confirm-panel': '' });
    panel.appendChild(el('h4', { text: 'Confirmar ação' }));
    panel.appendChild(el('p', {
      text: form.getAttribute('data-v2-confirm-text')
        || form.getAttribute('data-v2-effect')
        || 'Confirmar esta ação?'
    }));
    var confirmBtn = el('button', {
      type: 'button', className: 'v2-btn v2-btn-primary',
      'data-v2-confirm-ok': '',
      text: 'Confirmar'
    });
    var cancelBtn = el('button', {
      type: 'button', className: 'v2-btn v2-btn-secondary',
      'data-v2-confirm-cancel': '', text: 'Cancelar'
    });
    cancelBtn.addEventListener('click', function () {
      form.removeAttribute('data-v2-confirm-pending');
      if (panel.parentNode) panel.parentNode.removeChild(panel);
      setFormBusy(form, false);
      var submit = qs('button[type="submit"]', form);
      if (submit) submit.focus();
    });
    confirmBtn.addEventListener('click', function () {
      if (panel.parentNode) panel.parentNode.removeChild(panel);
      form.removeAttribute('data-v2-confirm-pending');
      form.setAttribute('data-v2-confirmed', 'true');
      setFormBusy(form, false);
      postV2Form(form);
    });
    panel.appendChild(confirmBtn);
    panel.appendChild(cancelBtn);
    form.appendChild(panel);
    confirmBtn.focus();
  }

  function postV2Form(form) {
    if (!form || form.getAttribute('data-v2-posting') === 'true') return;
    var endpoint = form.getAttribute('data-v2-post-url')
      || form.getAttribute('action');
    if (!endpoint) return;
    var project = form.getAttribute('data-v2-project') || projectId();
    var itemId = form.getAttribute('data-v2-item-id') || '';
    setFormBusy(form, true);
    var controller = typeof AbortController === 'function'
      ? new AbortController() : null;
    var timeout = controller
      ? setTimeout(function () { controller.abort(); }, 10000) : null;
    var body = new URLSearchParams(new FormData(form)).toString();
    fetch(endpoint, {
      method: 'POST',
      headers: {
        'Accept': 'application/json',
        'X-Requested-With': 'fetch',
        'Content-Type': 'application/x-www-form-urlencoded'
      },
      body: body,
      cache: 'no-store',
      credentials: 'same-origin',
      signal: controller ? controller.signal : undefined
    }).then(function (response) {
      var ct = response.headers.get('content-type') || '';
      if (ct.indexOf('application/json') === -1) {
        throw new Error('resposta não JSON (HTTP ' + response.status + ')');
      }
      return response.json().then(function (json) {
        return { okHttp: response.ok, json: json };
      });
    }).then(function (result) {
      if (timeout) clearTimeout(timeout);
      if (result.json && result.json.ok === true) {
        handleActionSuccess(form, result.json.message || 'Ação concluída.',
          project, itemId);
      } else {
        handleActionError(form,
          (result.json && (result.json.message || result.json.error))
          || 'Ação recusada pelo servidor.');
      }
    }).catch(function (error) {
      if (timeout) clearTimeout(timeout);
      handleActionHold(form,
        form.getAttribute('data-v2-reconcile-id') || itemId, project,
        error && error.name === 'AbortError'
          ? 'timeout após 10s'
          : (error && error.message ? error.message : 'falha de rede'));
    });
  }

  function closeActiveDialog() {
    if (typeof missionSheetOpen === 'function' && missionSheetOpen()) {
      closeMissionSheet();
    } else if (briefingOpen()) {
      closeBriefing();
    }
  }

  function handleActionSuccess(form, message, project, itemId) {
    showToast(message, project);
    closeActiveDialog();
    var card = itemId ? document.getElementById(itemId) : null;
    var refreshPage = function () {
      if (location.pathname === '/missoes') refreshMissoes();
      else if (location.pathname === '/chamados') refreshChamados();
      else refreshCentral();
    };
    if (card) {
      card.classList.add('v2-card-removing');
      setTimeout(refreshPage, 280);
    } else refreshPage();
    announce('Ação concluída: ' + message);
  }

  function handleActionError(form, message) {
    var holder = form.parentNode || qs('[data-v2-briefing-body]') ||
      qs('#v2-main');
    var old = qs('[data-v2-briefing-error]', holder);
    if (old) old.parentNode.removeChild(old);
    holder.appendChild(el('p', {
      className: 'v2-briefing-error',
      'data-v2-briefing-error': '',
      text: 'Não foi possível concluir: ' + message
    }));
    form.removeAttribute('data-v2-confirmed');
    setFormBusy(form, false);
    announce('Erro: ' + message);
  }

  function handleActionHold(form, itemId, project, reason) {
    var holder = form.parentNode || qs('[data-v2-briefing-body]') ||
      qs('#v2-main');
    setFormBusy(form, true);
    var box = setBriefingStatus(
      holder, 'v2-briefing-hold',
      'HOLD — resultado indeterminado (' + reason + '). Não reenviei '
      + 'automaticamente. Reconciliando via GET…');
    box.setAttribute('data-v2-briefing-hold', '');
    announce('HOLD: resultado indeterminado; reconciliando via GET');
    reconcileItem(itemId, project).then(function (stillPresent) {
      if (stillPresent === false) {
        setText(box, 'Já resolvido: o item não está mais na lista; '
          + 'contador reconciliado.');
        showToast('Já resolvido por outro caminho.', project);
        closeActiveDialog();
        if (location.pathname === '/missoes') refreshMissoes();
        else if (location.pathname === '/chamados') refreshChamados();
        else refreshCentral();
        return;
      }
      if (stillPresent === null) {
        setText(box, 'HOLD: não foi possível reconciliar (sem conexão); '
          + 'nenhum POST foi reenviado e os dados anteriores foram mantidos.');
        return;
      }
      setText(box, 'HOLD: o chamado continua na lista e a ação não foi '
        + 'confirmada. Nenhum reenvio automático; faça nova ação só com '
        + 'gesto explícito.');
      var reset = el('button', {
        type: 'button', className: 'v2-btn v2-btn-secondary',
        'data-v2-hold-reset': '', text: 'Reavaliar ação'
      });
      reset.addEventListener('click', function () {
        box.parentNode.removeChild(box);
        form.removeAttribute('data-v2-confirmed');
        setFormBusy(form, false);
        var submit = qs('button[type="submit"]', form);
        if (submit) submit.focus();
      });
      box.appendChild(reset);
    });
  }

  function applyKindFilter(kind) {
    f2State.filterKind = String(kind || '');
    qsa('[data-v2-kind-filter]').forEach(function (button) {
      var active = button.getAttribute('data-v2-kind-filter') === f2State.filterKind;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
    qsa('[data-v2-section]').forEach(function (section) {
      var key = section.getAttribute('data-v2-section');
      if (!key) return;
      var visible = 0;
      qsa('[data-v2-call-id]', section).forEach(function (card) {
        var match = !f2State.filterKind
          || card.getAttribute('data-v2-kind') === f2State.filterKind
          || (f2State.filterKind === 'config_alert'
              && card.getAttribute('data-v2-kind') === 'config_alert');
        // cards hidden por "Ver mais" também contam no total filtrado
        if (match) visible += 1;
        setHidden(card, !match || card.getAttribute('data-v2-extra') === 'true'
          && !section.getAttribute('data-v2-expanded'));
      });
      var count = qs('[data-v2-section-count="' + key + '"]', section);
      if (count) count.textContent = String(visible);
      var empty = qs('[data-v2-section-empty]', section);
      if (empty) setHidden(empty, visible > 0);
    });
    var summary = qs('[data-v2-filter-summary]');
    if (summary) {
      var agora = qs('[data-v2-section-count="agora"]');
      var aguardando = qs('[data-v2-section-count="aguardando"]');
      var avisos = qs('[data-v2-section-count="avisos"]');
      summary.textContent = (Number(agora ? agora.textContent : 0)
        + Number(aguardando ? aguardando.textContent : 0))
        + ' chamado(s) de atenção · '
        + (avisos ? avisos.textContent : '0') + ' aviso(s)';
    }
  }

  function syncRailFrom(parsed) {
    var rail = qs('.v2-rail');
    var source = qs('.v2-rail', parsed);
    if (rail && source) rail.innerHTML = source.innerHTML;
  }

  function refreshChamados() {
    var current = document.body.getAttribute('data-project') || '';
    var url = '/chamados' + (current ? '?project=' + encode(current) : '');
    return fetch(url, {
      method: 'GET',
      headers: { 'Accept': 'text/html' },
      cache: 'no-store',
      credentials: 'same-origin'
    }).then(function (response) {
      if (!response.ok) throw new Error('HTTP ' + response.status);
      return response.text();
    }).then(function (html) {
      var parsed = new DOMParser().parseFromString(html, 'text/html');
      var opened = f2State.briefingId;
      swapInner(parsed, 'hud-status');
      swapInner(parsed, 'chamados-list');
      syncRailFrom(parsed);
      applyKindFilter(f2State.filterKind);
      var generated = qs('[data-v2-generated]', parsed);
      var main = qs('#v2-main');
      if (generated && main) {
        var iso = generated.getAttribute('data-v2-generated') || '';
        main.setAttribute('data-v2-generated', iso);
        updateLastUpdated(iso);
      }
      markOnline();
      if (opened && !qs('[data-v2-briefing-for="' +
        escapeSelector(opened) + '"]')) {
        showToast('Chamado já resolvido; contador atualizado.',
          projectId());
        openBriefing(opened);
      }
    }).catch(function (error) {
      markOffline(error && error.message ? error.message : '');
    });
  }

  function onClickF2(event) {
    var target = event.target;
    if (!target || !target.closest) return false;
    var filter = target.closest('[data-v2-kind-filter]');
    if (filter) {
      applyKindFilter(filter.getAttribute('data-v2-kind-filter') || '');
      return true;
    }
    var more = target.closest('[data-v2-show-more]');
    if (more) {
      var key = more.getAttribute('data-v2-show-more');
      var section = qs('[data-v2-section="' + key + '"]');
      if (section) {
        section.setAttribute('data-v2-expanded', 'true');
        qsa('[data-v2-extra="true"]', section).forEach(function (card) {
          card.removeAttribute('hidden');
        });
      }
      more.setAttribute('aria-expanded', 'true');
      setHidden(more, true);
      return true;
    }
    if (target.closest('[data-v2-briefing-close]')
      || target.closest('[data-v2-briefing-backdrop]')
      || target.closest('[data-v2-briefing-dismiss]')) {
      closeBriefing();
      return true;
    }
    var opener = target.closest('[data-v2-open-briefing]');
    if (opener) {
      event.preventDefault();
      openBriefing(opener.getAttribute('data-v2-open-briefing')
        || opener.getAttribute('data-v2-href') || '', opener);
      return true;
    }
    var postBtn = target.closest('[data-v2-post-url]');
    if (postBtn && postBtn.tagName === 'BUTTON') {
      event.preventDefault();
      var form = postBtn.closest('form');
      if (!form) {
        form = el('form', { method: 'post',
          'data-v2-post-url': postBtn.getAttribute('data-v2-post-url'),
          'data-v2-post-project': postBtn.getAttribute('data-v2-post-project'),
          'data-v2-confirm-text': postBtn.getAttribute('data-v2-confirm-text'),
          'data-v2-effect': postBtn.getAttribute('data-v2-effect'),
          'data-v2-action-label': postBtn.textContent });
        var parent = postBtn.parentNode;
        parent.insertBefore(form, postBtn);
        form.appendChild(el('input', { type: 'hidden', name: 'project',
          value: postBtn.getAttribute('data-v2-post-project') || '' }));
        form.appendChild(postBtn);
      }
      showConfirmForForm(form);
      return true;
    }
    return false;
  }

  function onKeyDownF2(event) {
    if (!briefingOpen()) return false;
    if (event.key === 'Escape') {
      event.preventDefault();
      closeBriefing();
      return true;
    }
    if (event.key !== 'Tab') return false;
    var dialog = briefingDialog();
    var nodes = focusable(dialog);
    if (!nodes.length) return false;
    var first = nodes[0];
    var last = nodes[nodes.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
    return true;
  }

  function onSubmitF2(event) {
    var form = event.target;
    if (!form || !form.getAttribute) return;
    if (!form.classList || !form.classList.contains('v2-action-form')) return;
    event.preventDefault();
    showConfirmForForm(form);
  }

  function initChamados() {
    var select = qs('[data-v2-base-select]');
    if (select) {
      select.addEventListener('change', function () {
        var value = select.value || '';
        window.location.assign('/chamados'
          + (value ? '?project=' + encode(value) : ''));
      });
    }
    applyKindFilter('');
    syncDocumentVisibility();
    syncMotionPreference();
    updateLastUpdated(qs('#v2-main')
      ? qs('#v2-main').getAttribute('data-v2-generated') : '');
    document.addEventListener('click', onClick);
    document.addEventListener('keydown', onKeyDown);
    document.addEventListener('submit', onSubmitF2);
    window.addEventListener('hashchange', function () {
      var id = location.hash ? decodeURIComponent(location.hash.slice(1)) : '';
      if (id && id !== f2State.briefingId) openBriefing(id);
    });
    document.addEventListener('visibilitychange', function () {
      syncDocumentVisibility();
      onVisibilityChangeForStream();
    });
    setInterval(function () {
      if (!document.hidden && !window.__btSseActive) refreshChamados();
    }, REFRESH_MS);
    if (location.hash) {
      var initialId = decodeURIComponent(location.hash.slice(1));
      if (initialId) openBriefing(initialId);
    }
    window.__btPanelV2 = {
      phase: 'F2',
      refreshMs: REFRESH_MS,
      liveMs: LIVE_MS,
      refreshNow: refreshChamados,
      syncDocumentVisibility: syncDocumentVisibility
    };
  }


  // -------------------------------------------------------------------------
  // F3 — Missões por base: grupos, busca, ficha e ações compartilhadas.
  // -------------------------------------------------------------------------
  var f3State = {
    groupFilter: '',
    missionId: '',
    opener: null
  };

  function missionSheet() { return qs('[data-v2-mission-dialog]'); }
  function missionSheetOpen() {
    var d = missionSheet();
    return Boolean(d && !d.hasAttribute('hidden'));
  }

  function openMissionSheet(missionId, opener) {
    var dialog = missionSheet();
    var body = qs('[data-v2-mission-body]', dialog);
    if (!dialog || !body) return;
    missionId = String(missionId || '');
    var template = qs('[data-v2-mission-briefing-for="' +
      escapeSelector(missionId) + '"]');
    body.innerHTML = '';
    f3State.opener = opener || document.activeElement;
    f3State.missionId = missionId;
    if (!template) {
      setText(qs('[data-v2-mission-kicker]', dialog), 'Ficha da missão');
      setText(qs('[data-v2-mission-sheet-title]', dialog), missionId);
      setBriefingStatus(qs('[data-v2-mission-actions]', body),
        'v2-briefing-status',
        'Esta missão não está mais na lista; o estado foi reconciliado.');
      setHidden(qs('[data-v2-mission-backdrop]'), false);
      setHidden(dialog, false);
      var close0 = qs('[data-v2-mission-close]', dialog);
      if (close0) close0.focus();
      return;
    }
    body.appendChild(template.content.cloneNode(true));
    var title = qs('.v2-briefing-title', body);
    setText(qs('[data-v2-mission-kicker]', dialog), 'Ficha da missão');
    setText(qs('[data-v2-mission-sheet-title]', dialog),
      missionId + (title ? ' · ' + title.textContent : ''));
    setHidden(qs('[data-v2-mission-backdrop]'), false);
    setHidden(dialog, false);
    var close = qs('[data-v2-mission-close]', dialog);
    if (close) close.focus();
  }

  function closeMissionSheet() {
    var dialog = missionSheet();
    if (!dialog || !missionSheetOpen()) return;
    setHidden(dialog, true);
    setHidden(qs('[data-v2-mission-backdrop]'), true);
    var opener = f3State.opener;
    f3State.opener = null;
    f3State.missionId = '';
    if (opener && document.contains(opener) &&
      typeof opener.focus === 'function') opener.focus();
  }

  function renderMissionLive(json, region) {
    if (!region) return;
    var old = qs('[data-v2-mission-live-body]', region);
    if (old) old.parentNode.removeChild(old);
    var box = el('div', { className: 'v2-live-parts',
      'data-v2-mission-live-body': '' });
    if (!json || json.ok !== true) {
      box.appendChild(el('p', { className: 'v2-briefing-error',
        text: 'Não foi possível ler a sessão: ' +
          ((json && json.error) || 'indisponível') }));
      region.appendChild(box);
      return;
    }
    var parts = Array.isArray(json.parts) ? json.parts : [];
    if (!parts.length) {
      box.appendChild(el('p', { className: 'v2-live-reason',
        text: 'Sessão sem partes de texto/ferramenta visíveis.' }));
    }
    parts.slice(-60).forEach(function (part) {
      if (!part || typeof part !== 'object') return;
      var row = el('p', { className: 'v2-live-part' });
      row.appendChild(el('span', { className: 'v2-live-meta',
        text: part.type === 'tool'
          ? ('Ferramenta · ' + String(part.name || '?'))
          : (part.type === 'reasoning' ? 'Raciocínio' : 'Texto') }));
      var text = part.type === 'tool'
        ? String((part.state && part.state.status) || '')
        : String(part.text || '');
      row.appendChild(el('div', { text: text.slice(0, 3000) }));
      box.appendChild(row);
    });
    region.appendChild(box);
  }

  function openMissionSession(button) {
    var body = qs('[data-v2-mission-body]');
    var region = qs('[data-v2-mission-live]', body);
    if (!region) return;
    if (!region.hasAttribute('hidden')) {
      setHidden(region, true);
      button.setAttribute('aria-expanded', 'false');
      return;
    }
    var mid = button.getAttribute('data-v2-mission-session-open') || '';
    if (!mid) return;
    var dossier = qs('[data-v2-mission-dossier]', body);
    if (dossier) setHidden(dossier, true);
    setHidden(region, false);
    button.setAttribute('aria-expanded', 'true');
    region.innerHTML = '';
    region.appendChild(el('div', { className: 'v2-region-head' }, [
      el('h4', { text: 'Sessão ao vivo · ' + mid }),
      el('button', { className: 'v2-btn v2-btn-secondary',
        type: 'button', 'data-v2-mission-session-close': '',
        text: 'Fechar sessão' })
    ]));
    region.appendChild(el('p', { className: 'v2-live-meta',
      text: 'Carregando sessão…' }));
    var url = '/api/session?project=' + encode(projectId())
      + '&mission=' + encode(mid);
    fetch(url, { method: 'GET',
      headers: { 'Accept': 'application/json' },
      cache: 'no-store', credentials: 'same-origin'
    }).then(function (r) { return r.json(); }).then(function (json) {
      renderMissionLive(json, region);
    }).catch(function (error) {
      renderMissionLive({ ok: false, error: error.message }, region);
    });
  }

  function openMissionDossier(button) {
    var body = qs('[data-v2-mission-body]');
    var region = qs('[data-v2-mission-dossier]', body);
    if (!region) return;
    if (!region.hasAttribute('hidden')) {
      setHidden(region, true);
      button.setAttribute('aria-expanded', 'false');
      return;
    }
    var seat = button.getAttribute('data-v2-mission-dossier-open') || '';
    var live = qs('[data-v2-mission-live]', body);
    if (live) setHidden(live, true);
    setHidden(region, false);
    button.setAttribute('aria-expanded', 'true');
    region.innerHTML = '';
    region.appendChild(el('div', { className: 'v2-region-head' }, [
      el('h4', { text: 'Dossiê da unidade · ' + seat }),
      el('button', { className: 'v2-btn v2-btn-secondary',
        type: 'button', 'data-v2-mission-dossier-close': '',
        text: 'Fechar dossiê' })
    ]));
    region.appendChild(el('p', { className: 'v2-live-meta',
      text: 'Carregando dossiê…' }));
    var url = '/api/seat-dossier?project=' + encode(projectId())
      + '&seat=' + encode(seat);
    fetch(url, { method: 'GET',
      headers: { 'Accept': 'application/json' },
      cache: 'no-store', credentials: 'same-origin'
    }).then(function (r) { return r.json(); }).then(function (json) {
      var old = qs('[data-v2-mission-dossier-body]', region);
      if (old) old.parentNode.removeChild(old);
      var box = el('div', { className: 'v2-dossier-list',
        'data-v2-mission-dossier-body': '' });
      if (!json || json.ok !== true) {
        box.appendChild(el('p', { className: 'v2-briefing-error',
          text: 'Não foi possível ler o dossiê: ' +
            ((json && json.error) || 'indisponível') }));
      } else {
        var counts = json.counts || {};
        box.appendChild(el('p', { className: 'v2-live-meta',
          text: 'Somente leitura · ' + (counts.missions || 0)
            + ' missões · ' + (counts.results || 0) + ' resultados' }));
        (json.items || []).slice(0, 12).forEach(function (item) {
          var row = el('p', { className: 'v2-dossier-item',
            text: [item.kind, item.mission_id, item.verdict,
                   item.action, item.file].filter(Boolean).join(' · ') });
          box.appendChild(row);
        });
      }
      region.appendChild(box);
    }).catch(function (error) {
      var old = qs('[data-v2-mission-dossier-body]', region);
      if (old) old.parentNode.removeChild(old);
      region.appendChild(el('p', { className: 'v2-briefing-error',
        'data-v2-mission-dossier-body': '',
        text: 'Não foi possível ler o dossiê: ' + error.message }));
    });
  }

  function applyMissionGroupFilter(kind) {
    f3State.groupFilter = String(kind || '');
    qsa('[data-v2-mission-group-filter]').forEach(function (button) {
      var active = (button.getAttribute('data-v2-mission-group-filter') || '')
        === f3State.groupFilter;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
    qsa('[data-v2-mission-group]').forEach(function (section) {
      var key = section.getAttribute('data-v2-mission-group') || '';
      setHidden(section, Boolean(f3State.groupFilter) &&
        key !== f3State.groupFilter);
    });
  }

  function refreshMissoes() {
    var pid = document.body.getAttribute('data-project') || '';
    var input = qs('#v2-mission-q');
    var q = input ? input.value.trim() : '';
    var all = location.search.indexOf('all=1') !== -1;
    var url = '/missoes' + (pid ? '?project=' + encode(pid) : '') +
      (q ? (pid ? '&' : '?') + 'q=' + encode(q) : '') +
      (all ? ((pid || q) ? '&' : '?') + 'all=1' : '');
    return fetch(url, {
      method: 'GET', headers: { 'Accept': 'text/html' },
      cache: 'no-store', credentials: 'same-origin'
    }).then(function (response) {
      if (!response.ok) throw new Error('HTTP ' + response.status);
      return response.text();
    }).then(function (html) {
      var parsed = new DOMParser().parseFromString(html, 'text/html');
      var opened = f3State.missionId;
      swapInner(parsed, 'hud-status');
      swapInner(parsed, 'usage');
      swapInner(parsed, 'missoes-list');
      var rail = qs('.v2-rail');
      var railSource = qs('.v2-rail', parsed);
      if (rail && railSource) rail.innerHTML = railSource.innerHTML;
      if (input && document.activeElement !== input) {
        swapInner(parsed, 'mission-summary');
        var newInput = qs('#v2-mission-q');
        if (newInput && input) input.value = newInput.value;
      }
      applyMissionGroupFilter(f3State.groupFilter);
      var generated = qs('[data-v2-generated]', parsed);
      var main = qs('#v2-main');
      if (generated && main) {
        var iso = generated.getAttribute('data-v2-generated') || '';
        main.setAttribute('data-v2-generated', iso);
        updateLastUpdated(iso);
      }
      markOnline();
      if (opened && !qs('[data-v2-mission-briefing-for="' +
        escapeSelector(opened) + '"]')) {
        showToast('Missão já resolvida; contadores atualizados.', projectId());
        openMissionSheet(opened);
      }
    }).catch(function (error) {
      markOffline(error && error.message ? error.message : '');
    });
  }

  function onClickF3(event) {
    var target = event.target;
    if (!target || !target.closest) return false;
    var chip = target.closest('[data-v2-mission-group-filter]');
    if (chip) {
      applyMissionGroupFilter(chip.getAttribute('data-v2-mission-group-filter') || '');
      return true;
    }
    var open = target.closest('[data-v2-open-mission]');
    if (open) {
      event.preventDefault();
      openMissionSheet(open.getAttribute('data-v2-open-mission') || '', open);
      return true;
    }
    if (target.closest('[data-v2-mission-close]')
      || target.closest('[data-v2-mission-backdrop]')) {
      closeMissionSheet();
      return true;
    }
    if (target.closest('[data-v2-mission-session-close]')) {
      var live = qs('[data-v2-mission-live]');
      if (live) setHidden(live, true);
      var sBtn = qs('[data-v2-mission-session-open]',
        qs('[data-v2-mission-body]'));
      if (sBtn) sBtn.setAttribute('aria-expanded', 'false');
      return true;
    }
    if (target.closest('[data-v2-mission-dossier-close]')) {
      var dossier = qs('[data-v2-mission-dossier]');
      if (dossier) setHidden(dossier, true);
      var dBtn = qs('[data-v2-mission-dossier-open]',
        qs('[data-v2-mission-body]'));
      if (dBtn) dBtn.setAttribute('aria-expanded', 'false');
      return true;
    }
    var sessionBtn = target.closest('[data-v2-mission-session-open]');
    if (sessionBtn && sessionBtn.getAttribute('data-v2-mission-session-open')) {
      event.preventDefault();
      openMissionSession(sessionBtn);
      return true;
    }
    var dossierBtn = target.closest('[data-v2-mission-dossier-open]');
    if (dossierBtn) {
      event.preventDefault();
      openMissionDossier(dossierBtn);
      return true;
    }
    return false;
  }

  function onKeyDownF3(event) {
    if (!missionSheetOpen()) return false;
    if (event.key === 'Escape') {
      event.preventDefault();
      closeMissionSheet();
      return true;
    }
    if (event.key !== 'Tab') return false;
    var nodes = focusable(missionSheet());
    if (!nodes.length) return false;
    var first = nodes[0];
    var last = nodes[nodes.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
    return true;
  }

  function initMissoes() {
    var select = qs('[data-v2-base-select]');
    if (select) {
      select.addEventListener('change', function () {
        var value = select.value || '';
        window.location.assign('/missoes'
          + (value ? '?project=' + encode(value) : ''));
      });
    }
    applyMissionGroupFilter('');
    syncDocumentVisibility();
    syncMotionEvents();
    updateLastUpdated(qs('#v2-main')
      ? qs('#v2-main').getAttribute('data-v2-generated') : '');
    document.addEventListener('click', onClick);
    document.addEventListener('keydown', onKeyDown);
    document.addEventListener('submit', onSubmitF2);
    document.addEventListener('visibilitychange', function () {
      syncDocumentVisibility();
      onVisibilityChangeForStream();
    });
    setInterval(function () {
      if (!document.hidden && !window.__btSseActive) refreshMissoes();
    }, REFRESH_MS);
    window.__btPanelV2 = {
      phase: 'F3',
      refreshMs: REFRESH_MS,
      liveMs: LIVE_MS,
      refreshNow: refreshMissoes,
      syncDocumentVisibility: syncDocumentVisibility
    };
  }

  function syncMotionEvents() {
    syncMotionPreference();
    var motionMedia = window.matchMedia
      ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
    if (motionMedia) {
      if (motionMedia.addEventListener) {
        motionMedia.addEventListener('change', syncMotionPreference);
      } else if (motionMedia.addListener) {
        motionMedia.addListener(syncMotionPreference);
      }
    }
  }

  // -------------------------------------------------------------------------
  // F4 — Arquivo: replay leve (contrato data-replay-*) + refresh read-only.
  // -------------------------------------------------------------------------
  var archiveReplay = { index: -1, timer: null };

  function archiveEventNodes() { return qsa('[data-timeline-event-index]'); }

  function stopArchiveReplay() {
    clearInterval(archiveReplay.timer);
    archiveReplay.timer = null;
    var play = qs('[data-replay-play]');
    if (play) {
      play.setAttribute('aria-pressed', 'false');
      play.textContent = '▶ Reproduzir';
    }
  }

  function updateArchiveReplayUi(total) {
    var prev = qs('[data-replay-prev]');
    var next = qs('[data-replay-next]');
    var play = qs('[data-replay-play]');
    var counter = qs('[data-replay-counter]');
    if (counter) counter.textContent = (total ? archiveReplay.index + 1 : 0) + '/' + total;
    if (prev) prev.disabled = total === 0 || archiveReplay.index <= 0;
    if (next) next.disabled = total === 0 || archiveReplay.index >= total - 1;
    if (play) play.disabled = total === 0;
  }

  function archiveSelect(index) {
    var events = archiveEventNodes();
    if (!events.length) {
      archiveReplay.index = -1;
      updateArchiveReplayUi(0);
      return;
    }
    var nextIndex = Math.max(0, Math.min(events.length - 1, index));
    events.forEach(function (item, i) {
      var active = i === nextIndex;
      item.classList.toggle('current', active);
      if (active) item.setAttribute('aria-current', 'true');
      else item.removeAttribute('aria-current');
    });
    archiveReplay.index = nextIndex;
    updateArchiveReplayUi(events.length);
    var detail = qs('[data-replay-detail]');
    if (detail) {
      var event = events[nextIndex];
      var title = event.getAttribute('data-event-title') || '';
      var extra = event.getAttribute('data-event-detail') || '';
      detail.textContent = (nextIndex + 1) + '/' + events.length + ' · ' + title + (extra ? ' — ' + extra : '');
    }
    var reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    try { events[nextIndex].scrollIntoView({ block: 'nearest', behavior: reduce ? 'auto' : 'smooth' }); } catch (_) {}
  }

  function archivePlayToggle() {
    var events = archiveEventNodes();
    if (!events.length) return;
    var play = qs('[data-replay-play]');
    if (archiveReplay.timer) {
      stopArchiveReplay();
      return;
    }
    if (archiveReplay.index >= events.length - 1) archiveSelect(-1);
    if (play) {
      play.setAttribute('aria-pressed', 'true');
      play.textContent = '⏸ Pausar';
    }
    archiveSelect(archiveReplay.index + 1);
    archiveReplay.timer = setInterval(function () {
      var current = archiveEventNodes();
      if (!current.length || archiveReplay.index >= current.length - 1) {
        stopArchiveReplay();
        return;
      }
      archiveSelect(archiveReplay.index + 1);
    }, 1200);
  }

  function onClickArquivo(event) {
    var target = event.target;
    if (!target || !target.closest) return false;
    if (target.closest('[data-replay-prev]')) {
      event.preventDefault();
      stopArchiveReplay();
      var events = archiveEventNodes();
      if (events.length) archiveSelect(archiveReplay.index <= 0 ? 0 : archiveReplay.index - 1);
      return true;
    }
    if (target.closest('[data-replay-next]')) {
      event.preventDefault();
      stopArchiveReplay();
      var events2 = archiveEventNodes();
      if (events2.length) archiveSelect(archiveReplay.index < 0 ? 0 : archiveReplay.index + 1);
      return true;
    }
    if (target.closest('[data-replay-play]')) {
      event.preventDefault();
      archivePlayToggle();
      return true;
    }
    return false;
  }

  function refreshArquivo() {
    var main = qs('#v2-main');
    var url = window.location.pathname + window.location.search;
    return fetch(url, { method: 'GET', headers: { 'Accept': 'text/html' }, cache: 'no-store', credentials: 'same-origin' })
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.text(); })
      .then(function (html) {
        var parsed = new DOMParser().parseFromString(html, 'text/html');
        swapInner(parsed, 'hud-status');
        swapInner(parsed, 'arquivo-timeline');
        swapInner(parsed, 'arquivo-deliveries');
        var generated = qs('[data-v2-generated]', parsed) || qs('#v2-main', parsed);
        var iso = generated ? generated.getAttribute('data-v2-generated') : '';
        if (iso && main) main.setAttribute('data-v2-generated', iso);
        updateLastUpdated(iso);
        // keep replay index valid after refresh
        var events = archiveEventNodes();
        if (archiveReplay.index >= events.length) archiveReplay.index = events.length - 1;
        if (archiveReplay.index >= 0 && events.length) {
          var keep = archiveReplay.index;
          archiveReplay.index = -1;
          archiveSelect(keep);
          if (archiveReplay.timer) { stopArchiveReplay(); }
        } else {
          updateArchiveReplayUi(events.length);
        }
        markOnline();
      }).catch(function (err) { markOffline(err && err.message ? err.message : ''); });
  }

  function initArquivo() {
    var select = qs('[data-v2-base-select]');
    if (select) {
      select.addEventListener('change', function () {
        var params = new URLSearchParams(window.location.search);
        var value = select.value || '';
        if (value) params.set('project', value); else params.delete('project');
        var qs2 = params.toString();
        window.location.assign('/arquivo' + (qs2 ? '?' + qs2 : ''));
      });
    }
    syncDocumentVisibility();
    syncMotionEvents();
    updateLastUpdated(qs('#v2-main') ? qs('#v2-main').getAttribute('data-v2-generated') : '');
    updateArchiveReplayUi(archiveEventNodes().length);
    document.addEventListener('click', function (event) { if (onClickArquivo(event)) return; onClick(event); });
    document.addEventListener('keydown', onKeyDown);
    document.addEventListener('submit', onSubmitF2);
    document.addEventListener('visibilitychange', function () {
      syncDocumentVisibility();
      onVisibilityChangeForStream();
    });
    setInterval(function () {
      if (!document.hidden && !window.__btSseActive) refreshArquivo();
    }, REFRESH_MS);
    window.__btPanelV2 = {
      phase: 'F4',
      refreshMs: REFRESH_MS,
      liveMs: LIVE_MS,
      refreshNow: refreshArquivo,
      syncDocumentVisibility: syncDocumentVisibility
    };
  }

  // -------------------------------------------------------------------------
  // F5 — FAB Mentor + painel compartilhado (mesmo sistema/ações).
  // -------------------------------------------------------------------------
  var mentorFabState = { opener: null };

  function mentorPanel() { return qs('[data-v2-mentor-panel]'); }
  function mentorBackdrop() { return qs('[data-v2-mentor-backdrop]'); }
  function mentorFab() { return qs('[data-v2-mentor-fab]'); }
  function mentorPanelOpen() {
    var p = mentorPanel();
    return !!(p && !p.hasAttribute('hidden'));
  }
  function anyModalOpen() {
    return mentorPanelOpen() || (typeof missionSheetOpen === 'function' && missionSheetOpen()) || (typeof briefingOpen === 'function' && briefingOpen());
  }
  function syncFabVisibility() {
    var fab = mentorFab();
    if (!fab) return;
    var hide = mentorPanelOpen() || (typeof missionSheetOpen === 'function' && missionSheetOpen()) || (typeof briefingOpen === 'function' && briefingOpen());
    if (hide) { fab.setAttribute('hidden',''); fab.setAttribute('aria-hidden','true'); }
    else { fab.removeAttribute('hidden'); fab.setAttribute('aria-hidden','false'); }
  }
  function openMentorPanel(opener) {
    var panel = mentorPanel();
    var backdrop = mentorBackdrop();
    var fab = mentorFab();
    if (!panel) return;
    mentorFabState.opener = opener || fab || document.activeElement;
    panel.removeAttribute('hidden');
    if (backdrop) backdrop.removeAttribute('hidden');
    if (fab) fab.setAttribute('aria-expanded', 'true');
    document.body.classList.add('v2-modal-open');
    var close = qs('[data-v2-mentor-close]', panel);
    if (close) { try { close.focus({ preventScroll: true }); } catch (_) { close.focus(); } }
    syncFabVisibility();
  }
  function closeMentorPanel() {
    var panel = mentorPanel();
    var backdrop = mentorBackdrop();
    var fab = mentorFab();
    if (!panel || panel.hasAttribute('hidden')) return;
    panel.setAttribute('hidden', '');
    if (backdrop) backdrop.setAttribute('hidden', '');
    if (fab) fab.setAttribute('aria-expanded', 'false');
    document.body.classList.remove('v2-modal-open');
    syncFabVisibility();
    var opener = mentorFabState.opener;
    mentorFabState.opener = null;
    if (opener && typeof opener.focus === 'function') {
      try { opener.focus({ preventScroll: true }); } catch (_) { opener.focus(); }
    }
  }
  function onClickMentorFab(event) {
    var t = event.target;
    if (!t) return false;
    var fab = t.closest ? t.closest('[data-v2-mentor-fab]') : null;
    if (fab) {
      event.preventDefault();
      if (mentorPanelOpen()) closeMentorPanel(); else openMentorPanel(fab);
      return true;
    }
    if (t.closest && t.closest('[data-v2-mentor-close]')) {
      event.preventDefault();
      closeMentorPanel();
      return true;
    }
    if (t.closest && t.closest('[data-v2-mentor-backdrop]')) {
      event.preventDefault();
      closeMentorPanel();
      return true;
    }
    return false;
  }
  function onKeyDownMentor(event) {
    if (event.key === 'Escape' && mentorPanelOpen()) {
      event.preventDefault();
      closeMentorPanel();
      return true;
    }
    return false;
  }

  function initMentorFab() {
    document.addEventListener('click', onClickMentorFab);
    document.addEventListener('keydown', onKeyDownMentor);
    // sync when other modals open/close
    document.addEventListener('click', function(){ setTimeout(syncFabVisibility, 0); });
  }

  function refreshInteligencia() {
    var main = qs('#v2-main');
    var url = window.location.pathname + window.location.search;
    return fetch(url, { method: 'GET', headers: { 'Accept': 'text/html' }, cache: 'no-store', credentials: 'same-origin' })
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.text(); })
      .then(function (html) {
        var parsed = new DOMParser().parseFromString(html, 'text/html');
        swapInner(parsed, 'hud-status');
        swapInner(parsed, 'intel-body');
        var generated = qs('[data-v2-generated]', parsed) || qs('#v2-main', parsed);
        var iso = generated ? generated.getAttribute('data-v2-generated') : '';
        if (iso && main) main.setAttribute('data-v2-generated', iso);
        updateLastUpdated(iso);
        markOnline();
      }).catch(function (err) { markOffline(err && err.message ? err.message : ''); });
  }

  function initInteligencia() {
    var select = qs('[data-v2-base-select]');
    if (select) {
      select.addEventListener('change', function () {
        var params = new URLSearchParams(window.location.search);
        var value = select.value || '';
        if (value) params.set('project', value); else params.delete('project');
        var qs2 = params.toString();
        window.location.assign('/inteligencia' + (qs2 ? '?' + qs2 : ''));
      });
    }
    syncDocumentVisibility();
    syncMotionEvents();
    updateLastUpdated(qs('#v2-main') ? qs('#v2-main').getAttribute('data-v2-generated') : '');
    document.addEventListener('click', onClick);
    document.addEventListener('keydown', onKeyDown);
    document.addEventListener('submit', onSubmitF2);
    document.addEventListener('visibilitychange', function () {
      syncDocumentVisibility();
      onVisibilityChangeForStream();
    });
    setInterval(function () {
      if (!document.hidden && !window.__btSseActive) refreshInteligencia();
    }, REFRESH_MS);
    window.__btPanelV2 = { phase: 'F5', refreshMs: REFRESH_MS, liveMs: LIVE_MS, refreshNow: refreshInteligencia, syncDocumentVisibility: syncDocumentVisibility };
  }

  function init() {
    if (!document.body) return;
    initMentorFab();
    setTimeout(startEventStream, 0);
    var page = document.body.getAttribute('data-page');
    if (page === 'chamados') {
      syncMotionEvents();
      initChamados();
      return;
    }
    if (page === 'missoes') {
      initMissoes();
      return;
    }
    if (page === 'arquivo') {
      initArquivo();
      return;
    }
    if (page === 'inteligencia') {
      initInteligencia();
      return;
    }
    if (page !== 'central') return;
    initBaseSelect();
    applyListState();
    syncDocumentVisibility();
    syncMotionEvents();
    updateLastUpdated(qs('#v2-main')
      ? qs('#v2-main').getAttribute('data-v2-generated') : '');
    document.addEventListener('click', onClick);
    document.addEventListener('keydown', onKeyDown);
    document.addEventListener('submit', onSubmitF2);
    document.addEventListener('visibilitychange', function () {
      syncDocumentVisibility();
      onVisibilityChangeForStream();
    });
    setInterval(function () {
      if (!document.hidden && !window.__btSseActive) refreshCentral();
    }, REFRESH_MS);
    window.__btPanelV2 = {
      phase: document.body.getAttribute('data-v2-phase') || 'F1.1',
      refreshMs: REFRESH_MS,
      liveMs: LIVE_MS,
      refreshNow: refreshCentral,
      syncDocumentVisibility: syncDocumentVisibility
    };
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
