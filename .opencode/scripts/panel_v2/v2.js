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
      if (!document.hidden) fetchSession();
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
    if (!panelState.open) return;
    if (event.key === 'Escape') {
      event.preventDefault();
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

  function init() {
    if (!document.body || document.body.getAttribute('data-page') !== 'central') {
      return;
    }
    initBaseSelect();
    applyListState();
    syncDocumentVisibility();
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
    updateLastUpdated(qs('#v2-main')
      ? qs('#v2-main').getAttribute('data-v2-generated') : '');
    document.addEventListener('click', onClick);
    document.addEventListener('keydown', onKeyDown);
    document.addEventListener('visibilitychange', function () {
      syncDocumentVisibility();
      if (!document.hidden) refreshCentral();
    });
    setInterval(function () {
      if (!document.hidden) refreshCentral();
    }, REFRESH_MS);
    window.__btPanelV2 = {
      phase: 'F1.1',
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
