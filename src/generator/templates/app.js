(function () {
  'use strict';

  // Load embedded Balfolk events JSON
  function loadEmbeddedEvents() {
    var dataEl = document.getElementById('balfolk-events-data');
    if (!dataEl) return [];
    try {
      var parsed = JSON.parse(dataEl.textContent || '[]');
      return Array.isArray(parsed) ? parsed : [];
    } catch (err) {
      console.error('[BalfolkMap] Failed to parse embedded events JSON:', err);
      return [];
    }
  }

  var allEvents = loadEmbeddedEvents().filter(function (ev) {
    return (ev.evt_type || 'balfolk') === 'balfolk';
  });

  // UI state
  var state = {
    selectedSource: 'all',
    activePreset: 'all',
    startDate: '',
    endDate: '',
    isDateBound: false,
    isFilterCollapsed: window.innerWidth <= 768,
  };

  var SOURCE_LABELS = {
    agendatrad: 'AgendaTrad',
    umap: 'TuttoBalfolk',
    folkdance: 'Folkdance.page',
    portugal: 'Portugal',
  };

  // DOM elements
  var hudHeader = document.getElementById('hud-header');
  var mapTitleBtn = document.getElementById('map-title-btn');
  var filterToggleBtn = document.getElementById('filter-toggle-btn');
  var filterToggleLabel = document.getElementById('filter-toggle-label');
  var filterChevron = document.getElementById('filter-chevron');
  var collapsibleFilters = document.getElementById('collapsible-filters');
  var activeFilterSummary = document.getElementById('active-filter-summary');
  var eventCountBadge = document.getElementById('event-count-badge');
  var fitBoundsBtn = document.getElementById('fit-bounds-btn');
  var sourceButtons = document.querySelectorAll('#source-filter-group .type-pill');
  var presetButtons = document.querySelectorAll('#date-presets .preset-pill');
  var startDateInput = document.getElementById('start-date');
  var endDateInput = document.getElementById('end-date');
  var bindToggleBtn = document.getElementById('bind-toggle-btn');
  var bindSvgLinked = document.getElementById('bind-svg-linked');
  var bindSvgUnlinked = document.getElementById('bind-svg-unlinked');
  var bindBtnText = document.getElementById('bind-btn-text');
  var clearFilterBtn = document.getElementById('clear-filter-btn');

  // Initialize Leaflet Map centered on Italy
  var ITALY_CENTER = [42.5, 12.5];
  var ITALY_BOUNDS = L.latLngBounds([36.6, 6.6], [47.1, 18.6]);

  var map = L.map('map-container', {
    center: ITALY_CENTER,
    zoom: 6,
    zoomControl: false,
  });

  L.control.zoom({ position: 'bottomright' }).addTo(map);

  // Tile layers:
  // OpenStreetMap's main tile server (tile.openstreetmap.org) returns a 403 error
  // image when opened locally via file:// because browsers omit the Referer header.
  // Use tile.openstreetmap.de by default on file:// (works without Referer) and
  // expose a layer switcher with multiple free providers.
  var isLocalFile = window.location.protocol === 'file:';

  var osmDeLayer = L.tileLayer('https://tile.openstreetmap.de/{z}/{x}/{y}.png', {
    maxZoom: 18,
    attribution:
      '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap</a> contributors (OSM DE)',
  });

  var osmFrLayer = L.tileLayer('https://{s}.tile.openstreetmap.fr/osmfr/{z}/{x}/{y}.png', {
    maxZoom: 20,
    attribution:
      '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap</a> France',
  });

  var esriStreetLayer = L.tileLayer(
    'https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}',
    {
      maxZoom: 19,
      attribution: 'Tiles &copy; Esri',
    }
  );

  var openTopoLayer = L.tileLayer('https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png', {
    maxZoom: 17,
    attribution:
      'Map data: &copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap</a>, <a href="https://opentopomap.org" target="_blank" rel="noopener noreferrer">OpenTopoMap</a>',
  });

  var baseLayers = {
    'OpenStreetMap (DE)': osmDeLayer,
    'OpenStreetMap (FR)': osmFrLayer,
    'Esri Streets': esriStreetLayer,
    OpenTopoMap: openTopoLayer,
  };

  if (!isLocalFile) {
    var osmStdLayer = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19,
      attribution:
        '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap</a> contributors',
    });
    baseLayers = Object.assign({ 'OpenStreetMap (Standard)': osmStdLayer }, baseLayers);
    osmStdLayer.addTo(map);
  } else {
    osmDeLayer.addTo(map);
  }

  L.control.layers(baseLayers, null, { position: 'bottomright' }).addTo(map);

  var balfolkClusterGroup = L.markerClusterGroup({
    showCoverageOnHover: false,
    maxClusterRadius: 40,
    iconCreateFunction: function (cluster) {
      var count = cluster.getChildCount();
      return L.divIcon({
        html: '<div class="cluster-bubble"><span>🎵 ' + count + '</span></div>',
        className: 'custom-cluster-wrapper',
        iconSize: [42, 42],
        iconAnchor: [21, 21],
      });
    },
  });
  map.addLayer(balfolkClusterGroup);

  var balfolkIcon = L.divIcon({
    className: 'custom-pin-wrapper',
    html:
      '<div class="custom-map-pin">' +
      '  <div class="pin-badge">🎵</div>' +
      '  <div class="pin-tip"></div>' +
      '</div>',
    iconSize: [30, 38],
    iconAnchor: [15, 38],
    popupAnchor: [0, -36],
  });

  function formatDateIso(d) {
    var year = d.getFullYear();
    var month = String(d.getMonth() + 1).padStart(2, '0');
    var day = String(d.getDate()).padStart(2, '0');
    return year + '-' + month + '-' + day;
  }

  function updateSourceCounts() {
    var counts = { all: allEvents.length, agendatrad: 0, umap: 0, folkdance: 0, portugal: 0 };
    allEvents.forEach(function (ev) {
      if (ev.source && Object.prototype.hasOwnProperty.call(counts, ev.source)) {
        counts[ev.source] += 1;
      }
    });
    Object.keys(counts).forEach(function (key) {
      var el = document.getElementById('count-' + key);
      if (el) el.textContent = String(counts[key]);
    });
  }

  var ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

  function validIsoDate(val) {
    return typeof val === 'string' && ISO_DATE_RE.test(val) ? val : null;
  }

  function getFilteredEvents() {
    return allEvents.filter(function (ev) {
      if (state.selectedSource !== 'all' && ev.source !== state.selectedSource) {
        return false;
      }
      var evStart = validIsoDate(ev.start_date) || validIsoDate(ev.end_date);
      var evEnd = validIsoDate(ev.end_date) || validIsoDate(ev.start_date);

      if (state.startDate && evEnd && evEnd < state.startDate) return false;
      if (state.endDate && evStart && evStart > state.endDate) return false;
      return true;
    });
  }

  function fallbackSanitizeHtml(raw) {
    var tpl = document.createElement('template');
    tpl.innerHTML = raw;
    var blockedTags = 'script,style,iframe,object,embed,link,meta,base,form';
    tpl.content.querySelectorAll(blockedTags).forEach(function (node) {
      node.remove();
    });
    tpl.content.querySelectorAll('*').forEach(function (el) {
      Array.prototype.slice.call(el.attributes).forEach(function (attr) {
        var name = attr.name.toLowerCase();
        var value = (attr.value || '').trim();
        if (name.indexOf('on') === 0 || name === 'srcdoc') {
          el.removeAttribute(attr.name);
        } else if (
          (name === 'href' || name === 'src' || name === 'action' || name === 'xlink:href') &&
          /^(?:javascript|vbscript|data):/i.test(value.replace(/[\u0000-\u0020]+/g, ''))
        ) {
          el.removeAttribute(attr.name);
        }
      });
    });
    return tpl.innerHTML;
  }

  function sanitizeHtml(raw) {
    var content = raw || 'No details provided';
    if (window.DOMPurify) {
      return window.DOMPurify.sanitize(content, {
        ADD_ATTR: ['target', 'rel'],
      });
    }
    return fallbackSanitizeHtml(content);
  }

  var lastBounds = L.latLngBounds([]);

  function renderMarkers(events, fitView) {
    balfolkClusterGroup.clearLayers();
    var bounds = L.latLngBounds([]);

    events.forEach(function (ev) {
      if (typeof ev.lat !== 'number' || typeof ev.lng !== 'number' || isNaN(ev.lat) || isNaN(ev.lng)) {
        return;
      }
      var marker = L.marker([ev.lat, ev.lng], { icon: balfolkIcon });
      marker.bindPopup(sanitizeHtml(ev.content), {
        maxWidth: 320,
        className: 'custom-festival-popup popup-balfolk',
      });
      balfolkClusterGroup.addLayer(marker);
      bounds.extend([ev.lat, ev.lng]);
    });

    lastBounds = bounds;

    if (fitView && bounds.isValid()) {
      map.invalidateSize();
      map.fitBounds(bounds, { padding: [50, 50], maxZoom: 14 });
    }
  }

  function syncUi(fitView) {
    // Collapse state
    hudHeader.classList.toggle('is-collapsed', state.isFilterCollapsed);
    collapsibleFilters.hidden = state.isFilterCollapsed;
    filterToggleBtn.classList.toggle('active', !state.isFilterCollapsed);
    filterToggleBtn.setAttribute('aria-expanded', String(!state.isFilterCollapsed));
    filterToggleBtn.title = state.isFilterCollapsed ? 'Show filters panel' : 'Hide filters panel';
    filterToggleLabel.textContent = state.isFilterCollapsed ? 'Filters' : 'Hide';
    filterChevron.classList.toggle('rotated', !state.isFilterCollapsed);

    // Source pills
    sourceButtons.forEach(function (btn) {
      btn.classList.toggle('active', btn.dataset.source === state.selectedSource);
    });

    // Preset pills
    presetButtons.forEach(function (btn) {
      btn.classList.toggle('active', btn.dataset.preset === state.activePreset);
    });

    // Date inputs & Bind toggle
    startDateInput.value = state.startDate;
    endDateInput.value = state.endDate;
    bindToggleBtn.classList.toggle('active', state.isDateBound);
    bindSvgLinked.hidden = !state.isDateBound;
    bindSvgUnlinked.hidden = state.isDateBound;
    bindBtnText.textContent = state.isDateBound ? 'Bound' : 'Bind';
    bindToggleBtn.title = state.isDateBound
      ? 'Dates linked: changes reflect in both (click to unbind)'
      : 'Link From and To dates (click to bind)';

    var hasActiveFilter =
      state.selectedSource !== 'all' || Boolean(state.startDate) || Boolean(state.endDate);
    clearFilterBtn.hidden = !hasActiveFilter;

    // Collapsed active filter summary
    if (state.isFilterCollapsed && hasActiveFilter) {
      activeFilterSummary.textContent = '';
      var pillCount = 0;
      if (state.selectedSource !== 'all') {
        var sourcePill = document.createElement('span');
        sourcePill.className = 'summary-pill pill-balfolk';
        sourcePill.textContent =
          '🎵 ' + (SOURCE_LABELS[state.selectedSource] || state.selectedSource);
        activeFilterSummary.appendChild(sourcePill);
        pillCount += 1;
      }
      if (state.activePreset !== 'all') {
        var presetLabel =
          state.activePreset === 'weekend'
            ? 'Weekend'
            : state.activePreset === 'custom'
            ? (state.startDate || '…') + ' → ' + (state.endDate || '…')
            : state.activePreset;
        var datePill = document.createElement('span');
        datePill.className = 'summary-pill';
        datePill.textContent = '📅 ' + presetLabel;
        activeFilterSummary.appendChild(datePill);
        pillCount += 1;
      }
      activeFilterSummary.hidden = pillCount === 0;
    } else {
      activeFilterSummary.hidden = true;
    }

    // Filter & render markers
    var filtered = getFilteredEvents();
    if (filtered.length !== allEvents.length) {
      eventCountBadge.innerHTML =
        filtered.length + ' <span class="count-total">/ ' + allEvents.length + '</span>';
    } else {
      eventCountBadge.textContent = String(filtered.length);
    }

    renderMarkers(filtered, Boolean(fitView));
  }

  function applyPreset(preset) {
    state.activePreset = preset;
    if (preset !== 'all') {
      state.isDateBound = false;
    }
    var now = new Date();

    if (preset === 'all') {
      state.startDate = '';
      state.endDate = '';
    } else if (preset === '7days') {
      state.startDate = formatDateIso(now);
      var next7 = new Date(now);
      next7.setDate(next7.getDate() + 7);
      state.endDate = formatDateIso(next7);
    } else if (preset === '30days') {
      state.startDate = formatDateIso(now);
      var next30 = new Date(now);
      next30.setDate(next30.getDate() + 30);
      state.endDate = formatDateIso(next30);
    } else if (preset === 'weekend') {
      var day = now.getDay();
      var start = new Date(now);
      var end;
      if (day === 6) {
        // Saturday: today through Sunday
        end = new Date(start);
        end.setDate(end.getDate() + 1);
      } else if (day === 0) {
        // Sunday: today only
        end = new Date(start);
      } else {
        // Monday–Friday: upcoming Friday through Sunday
        var distToFriday = 5 - day;
        start.setDate(start.getDate() + distToFriday);
        end = new Date(start);
        end.setDate(end.getDate() + 2);
      }
      state.startDate = formatDateIso(start);
      state.endDate = formatDateIso(end);
    }
    syncUi(false);
  }

  function toggleFilterPanel() {
    state.isFilterCollapsed = !state.isFilterCollapsed;
    syncUi(false);
    setTimeout(function () {
      map.invalidateSize();
    }, 250);
  }

  // Bind Event Listeners
  filterToggleBtn.addEventListener('click', toggleFilterPanel);
  mapTitleBtn.addEventListener('click', toggleFilterPanel);
  mapTitleBtn.addEventListener('keydown', function (e) {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      toggleFilterPanel();
    }
  });

  fitBoundsBtn.addEventListener('click', function () {
    if (lastBounds.isValid()) {
      map.fitBounds(lastBounds, { padding: [50, 50], maxZoom: 14 });
    }
  });

  sourceButtons.forEach(function (btn) {
    btn.addEventListener('click', function () {
      state.selectedSource = btn.dataset.source || 'all';
      syncUi(false);
    });
  });

  presetButtons.forEach(function (btn) {
    btn.addEventListener('click', function () {
      applyPreset(btn.dataset.preset || 'all');
    });
  });

  function onStartDateChange() {
    state.startDate = startDateInput.value;
    if (state.isDateBound) {
      state.endDate = state.startDate;
    }
    state.activePreset = state.startDate || state.endDate ? 'custom' : 'all';
    syncUi(false);
  }

  function onEndDateChange() {
    state.endDate = endDateInput.value;
    if (state.isDateBound) {
      state.startDate = state.endDate;
    }
    state.activePreset = state.startDate || state.endDate ? 'custom' : 'all';
    syncUi(false);
  }

  startDateInput.addEventListener('input', onStartDateChange);
  startDateInput.addEventListener('change', onStartDateChange);
  endDateInput.addEventListener('input', onEndDateChange);
  endDateInput.addEventListener('change', onEndDateChange);

  bindToggleBtn.addEventListener('click', function () {
    state.isDateBound = !state.isDateBound;
    if (state.isDateBound) {
      if (state.startDate) {
        state.endDate = state.startDate;
      } else if (state.endDate) {
        state.startDate = state.endDate;
      }
    }
    syncUi(false);
  });

  clearFilterBtn.addEventListener('click', function () {
    state.selectedSource = 'all';
    state.isDateBound = false;
    applyPreset('all');
  });

  window.addEventListener('resize', function () {
    map.invalidateSize();
  });

  // Initial render (zoom on Italy; user can click 🎯 to fit all visible markers)
  updateSourceCounts();
  syncUi(false);
  map.fitBounds(ITALY_BOUNDS, {
    paddingTopLeft: [20, 90],
    paddingBottomRight: [20, 20],
  });
  setTimeout(function () {
    map.invalidateSize();
    map.fitBounds(ITALY_BOUNDS, {
      paddingTopLeft: [20, 90],
      paddingBottomRight: [20, 20],
    });
  }, 250);
})();
