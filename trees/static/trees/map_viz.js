/* Interactive Ancestor & Migration Map powered by self-hosted Leaflet.
 * Features: zoom-aware clustered pins, migration arcs, canvas density heatmap,
 * 1871-1918 Historical Atlas & 1914 European borders, Surname geographic distribution,
 * TagGroup / Event-Type color modes, year-range scrubber with animation,
 * CORS-safe 2x PNG snapshot export, and 3-theme archival styling. */
(function () {
    'use strict';

    var dataEl = document.getElementById('map-chart-data');
    var mapEl = document.getElementById('th-leaflet-map');
    if (!dataEl || !mapEl || !window.L || !window.TreeHosterViz || !window.TreeHosterOfflineMap) {
        return;
    }

    var L = window.L;
    var Viz = window.TreeHosterViz;
    var OfflineMap = window.TreeHosterOfflineMap;
    var Historical = window.TreeHosterHistorical || null;
    var DATA = JSON.parse(dataEl.textContent);

    var stageEl = document.getElementById('map-stage');
    var countBadgeEl = document.getElementById('map-count-badge');
    var offlineNoticeEl = document.getElementById('map-offline-notice');
    var searchInput = document.getElementById('map-search-input');
    var searchClear = document.getElementById('map-search-clear');
    var searchResults = document.getElementById('map-search-results');

    var legendEl = document.getElementById('map-legend');
    var legendTitleEl = document.getElementById('map-legend-title');
    var legendListEl = document.getElementById('map-legend-list');
    var shuffleBtn = document.getElementById('map-shuffle-colors');

    var scopeBtn = document.getElementById('map-scope-btn');
    var scopeLabel = document.getElementById('map-scope-label');
    var scopeMenu = document.getElementById('map-scope-menu');

    var focusBtn = document.getElementById('map-focus-btn');
    var focusMenu = document.getElementById('map-focus-menu');
    var focusSearchInput = document.getElementById('map-focus-search');
    var focusListEl = document.getElementById('map-focus-list');

    var layersBtn = document.getElementById('map-layers-btn');
    var layersMenu = document.getElementById('map-layers-menu');

    var surnameBtn = document.getElementById('map-surname-btn');
    var surnameLabel = document.getElementById('map-surname-label');
    var surnameMenu = document.getElementById('map-surname-menu');

    var eventBtn = document.getElementById('map-event-btn');
    var eventLabel = document.getElementById('map-event-label');
    var eventMenu = document.getElementById('map-event-menu');

    var colorBtn = document.getElementById('map-color-btn');
    var colorLabel = document.getElementById('map-color-label');
    var colorMenu = document.getElementById('map-color-menu');

    var basemapBtn = document.getElementById('map-basemap-btn');
    var basemapLabel = document.getElementById('map-basemap-label');
    var basemapMenu = document.getElementById('map-basemap-menu');

    var zoomInBtn = document.getElementById('map-zoom-in');
    var zoomOutBtn = document.getElementById('map-zoom-out');
    var zoomFitBtn = document.getElementById('map-zoom-fit');
    var exportBtn = document.getElementById('map-export-btn');
    var fullscreenBtn = document.getElementById('map-fullscreen-btn');

    var playBtn = document.getElementById('map-play-btn');
    var yearMinRange = document.getElementById('map-year-min');
    var yearMaxRange = document.getElementById('map-year-max');
    var yearReadout = document.getElementById('map-year-readout');
    var yearResetBtn = document.getElementById('map-year-reset');

    var colorEngine = Viz.createColorEngine(DATA.tag_groups, DATA.tags);
    var ALL_PLACES = DATA.places || [];
    var ALL_SURNAMES = DATA.surnames || [];
    var ALL_PEOPLE = DATA.people || [];
    var PLACES_BY_ID = {};
    ALL_PLACES.forEach(function (pl) { PLACES_BY_ID[String(pl.id)] = pl; });

    var SURNAME_RANK = {};
    ALL_SURNAMES.forEach(function (s, idx) { SURNAME_RANK[s.name] = idx; });

    var MIN_YEAR = DATA.min_year || 1650;
    var MAX_YEAR = DATA.max_year || new Date().getFullYear();

    var tileCfg = DATA.tile_config || {};
    var initialBasemap = tileCfg.offline_only
        ? 'offline'
        : (tileCfg.default_basemap || 'archival');

    // When recentered on a non-root person, default to their Direct Ancestors so recentering takes immediate effect
    var initialScope = (DATA.focus && !DATA.is_root_person) ? 'ancestors' : 'all';

    var state = {
        scope: initialScope,
        eventType: 'all',
        colorMode: 'density',
        selectedSurnames: {},
        surnameSearch: '',
        surnameColorSeed: 0,
        showPins: true,
        showArcs: true,
        showHeatmap: false,
        showBorders: initialBasemap === 'historical_atlas',
        showLabels: initialBasemap === 'historical_atlas',
        arcKind: 'all',
        yearMin: MIN_YEAR,
        yearMax: MAX_YEAR,
        includeUndated: true,
        basemap: initialBasemap,
        playing: false,
        playTimer: null,
        selectedPlaceId: null,
    };

    var EVENT_TYPE_COLORS = {
        birth: { light: '#2d7a4d', dark: '#54b97c', label: 'Birth' },
        baptism: { light: '#2f7f8c', dark: '#5bc0d0', label: 'Baptism' },
        marriage: { light: '#8b3a62', dark: '#d678a6', label: 'Marriage' },
        death: { light: '#6b4f3a', dark: '#c09878', label: 'Death' },
        burial: { light: '#5a534a', dark: '#a89f92', label: 'Burial' },
        emigration: { light: '#b45309', dark: '#f59e0b', label: 'Emigration' },
        departure: { light: '#b45309', dark: '#f59e0b', label: 'Departure' },
        immigration: { light: '#1d5e8a', dark: '#60a5fa', label: 'Immigration' },
        arrival: { light: '#1d5e8a', dark: '#60a5fa', label: 'Arrival' },
        residence: { light: '#6a622a', dark: '#c8be6b', label: 'Residence' },
        census: { light: '#5c4d8a', dark: '#a78bfa', label: 'Census' },
    };

    var FLOW_KIND_META = {
        parent_child: { label: 'Parent \u2192 Child', light: '#9e3b2b', dark: '#e07a5f' },
        marriage: { label: 'Inter-Village Marriage', light: '#2f6b8c', dark: '#6eb5d8' },
        lifetime: { label: 'Lifetime Move', light: '#477341', dark: '#7fc274' },
    };

    var SURNAME_PALETTE = [
        [12, 54], [208, 52], [142, 42], [336, 46], [38, 60],
        [264, 42], [182, 48], [24, 58], [94, 40], [304, 40],
        [226, 48], [48, 56], [162, 44], [352, 50], [282, 40],
    ];

    var BASEMAP_LABELS = {
        historical_atlas: 'Historical Atlas (1871\u20131918)',
        archival: 'Archival Map',
        osm: 'OpenStreetMap',
        topo: 'Topographic',
        historical: 'Historical Overlay',
        offline: 'Offline Vector',
    };

    function escapeHtml(str) {
        return String(str == null ? '' : str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    function currentThemeName() {
        if (window.TreeHosterTheme && typeof window.TreeHosterTheme.get === 'function') {
            return window.TreeHosterTheme.get();
        }
        return (document.documentElement && document.documentElement.getAttribute('data-theme')) || 'light';
    }

    function activeSurnameKeys() {
        return Object.keys(state.selectedSurnames);
    }

    function colorForSurname(name, theme) {
        if (!name || name === '__other__') {
            return theme.isDark ? '#6f695f' : '#8d8578';
        }
        var idx = SURNAME_RANK[name];
        if (idx == null) {
            idx = 0;
            for (var i = 0; i < name.length; i++) {
                idx = (idx * 31 + name.charCodeAt(i)) % SURNAME_PALETTE.length;
            }
        }
        var hs = SURNAME_PALETTE[(idx + state.surnameColorSeed) % SURNAME_PALETTE.length];
        var l = theme.isDark ? 56 : 42;
        var s = theme.isDark ? Math.min(62, hs[1] + 6) : hs[1];
        return 'hsl(' + hs[0] + ', ' + s + '%, ' + l + '%)';
    }

    // Initialize Leaflet map
    var map = L.map(mapEl, {
        zoomControl: false,
        minZoom: 2,
        maxZoom: 18,
        worldCopyJump: true,
        preferCanvas: false,
    }).setView([48.5, 10.0], 5);

    var cachedFilteredPlaces = [];
    var cachedFilteredFlows = [];
    var lastRenderedMarkers = [];
    var lastLegendItems = [];

    var bordersLayer = Historical ? Historical.createBordersLayer(L, currentThemeName) : null;
    var labelsLayer = Historical
        ? Historical.createHistoricalLabelsLayer(L, function () { return cachedFilteredPlaces; }, currentThemeName)
        : null;

    function syncHistoricalOverlayLayers() {
        if (bordersLayer) {
            if (state.showBorders) {
                if (!map.hasLayer(bordersLayer)) bordersLayer.addTo(map);
                else bordersLayer.redraw();
            } else if (map.hasLayer(bordersLayer)) {
                map.removeLayer(bordersLayer);
            }
        }
        if (labelsLayer) {
            if (state.showLabels) {
                if (!map.hasLayer(labelsLayer)) labelsLayer.addTo(map);
                else labelsLayer.redraw();
            } else if (map.hasLayer(labelsLayer)) {
                map.removeLayer(labelsLayer);
            }
        }
    }

    var basemapMgr = OfflineMap.createBasemapManager(L, map, DATA.tile_config, {
        initialMode: state.basemap,
        manageHistoricalOverlays: false,
        onChange: function (mode) {
            var prevMode = state.basemap;
            state.basemap = mode;
            if (basemapMgr) {
                if (mode === 'historical_atlas') {
                    state.showBorders = true;
                    state.showLabels = true;
                } else if (prevMode === 'historical_atlas') {
                    state.showLabels = false;
                }
                syncHistoricalOverlayLayers();
                renderLayersMenu();
            }
            updateBasemapMenuUI();
        },
        onAutoFallback: function () {
            if (offlineNoticeEl) {
                offlineNoticeEl.hidden = false;
            }
        },
    });

    // Dedicated Leaflet layers
    var pinLayer = L.layerGroup().addTo(map);
    var arcLayer = L.layerGroup().addTo(map);

    // Custom lightweight Canvas Heatmap layer
    var HeatmapCanvasLayer = L.Layer.extend({
        initialize: function () {
            this._points = [];
        },
        setPoints: function (pts) {
            this._points = pts || [];
            this._redraw();
        },
        onAdd: function (m) {
            this._map = m;
            this._canvas = L.DomUtil.create('canvas', 'th-heat-canvas leaflet-zoom-animated');
            this._canvas.style.pointerEvents = 'none';
            m.getPane('overlayPane').appendChild(this._canvas);
            m.on('moveend zoomend resize viewreset', this._redraw, this);
            this._redraw();
        },
        onRemove: function (m) {
            m.off('moveend zoomend resize viewreset', this._redraw, this);
            if (this._canvas && this._canvas.parentNode) {
                this._canvas.parentNode.removeChild(this._canvas);
            }
            this._canvas = null;
            this._map = null;
        },
        _redraw: function () {
            if (!this._map || !this._canvas) return;
            var m = this._map;
            var size = m.getSize();
            if (!size || size.x <= 0 || size.y <= 0) return;

            var topLeft = m.containerPointToLayerPoint([0, 0]);
            L.DomUtil.setPosition(this._canvas, topLeft);
            this._canvas.width = size.x;
            this._canvas.height = size.y;
            this._canvas.style.width = size.x + 'px';
            this._canvas.style.height = size.y + 'px';

            var ctx = this._canvas.getContext('2d');
            ctx.clearRect(0, 0, size.x, size.y);
            if (!this._points.length) return;

            var alphaCanvas = document.createElement('canvas');
            alphaCanvas.width = size.x;
            alphaCanvas.height = size.y;
            var actx = alphaCanvas.getContext('2d');

            var maxWeight = 1;
            for (var i = 0; i < this._points.length; i++) {
                if (this._points[i].weight > maxWeight) maxWeight = this._points[i].weight;
            }
            var zoom = m.getZoom();
            var radius = Math.max(22, Math.min(54, 18 + zoom * 3));

            for (var j = 0; j < this._points.length; j++) {
                var item = this._points[j];
                var pt = m.latLngToContainerPoint([item.lat, item.lng]);
                if (pt.x < -radius || pt.x > size.x + radius || pt.y < -radius || pt.y > size.y + radius) {
                    continue;
                }
                var norm = Math.max(0.18, Math.min(1, item.weight / maxWeight));
                var grad = actx.createRadialGradient(pt.x, pt.y, 0, pt.x, pt.y, radius);
                grad.addColorStop(0, 'rgba(0,0,0,' + (0.42 + norm * 0.45).toFixed(3) + ')');
                grad.addColorStop(0.55, 'rgba(0,0,0,' + (0.14 + norm * 0.2).toFixed(3) + ')');
                grad.addColorStop(1, 'rgba(0,0,0,0)');
                actx.fillStyle = grad;
                actx.beginPath();
                actx.arc(pt.x, pt.y, radius, 0, Math.PI * 2);
                actx.fill();
            }

            var img = actx.getImageData(0, 0, size.x, size.y);
            var px = img.data;
            var isDark = Viz.getTheme().isDark;
            for (var k = 0; k < px.length; k += 4) {
                var a = px[k + 3];
                if (a === 0) continue;
                var t = a / 255;
                var r, g, b;
                if (t < 0.35) {
                    var u = t / 0.35;
                    r = isDark ? (60 + u * 130) : (230 - u * 10);
                    g = isDark ? (110 + u * 65) : (185 - u * 35);
                    b = isDark ? (120 - u * 50) : (95 - u * 45);
                } else if (t < 0.7) {
                    var v = (t - 0.35) / 0.35;
                    r = isDark ? (190 + v * 45) : (220 - v * 40);
                    g = isDark ? (175 - v * 75) : (150 - v * 85);
                    b = isDark ? (70 - v * 35) : (50 - v * 20);
                } else {
                    var w = (t - 0.7) / 0.3;
                    r = isDark ? (235 + w * 20) : (180 - w * 40);
                    g = isDark ? (100 - w * 50) : (65 - w * 40);
                    b = isDark ? (35 + w * 10) : (30 - w * 10);
                }
                px[k] = Math.round(r);
                px[k + 1] = Math.round(g);
                px[k + 2] = Math.round(b);
                px[k + 3] = Math.min(205, Math.round(a * 0.85));
            }
            ctx.putImageData(img, 0, 0);
        },
    });
    var heatLayer = new HeatmapCanvasLayer();

    // Filtering helpers
    function listMatchesSelectedSurnames(surnames) {
        var active = activeSurnameKeys();
        if (!active.length) return true;
        if (!surnames || !surnames.length) return false;
        for (var i = 0; i < surnames.length; i++) {
            if (state.selectedSurnames[surnames[i]]) return true;
        }
        return false;
    }

    function eventMatchesFilters(evt) {
        if (state.scope === 'ancestors' && !evt.is_ancestor) return false;
        if (state.scope === 'focus' && DATA.focus) {
            var pids = evt.person_ids || (evt.person_id != null ? [evt.person_id] : []);
            if (pids.indexOf(DATA.focus.id) === -1) return false;
        }
        if (state.eventType !== 'all' && evt.type !== state.eventType) return false;
        var evSurnames = (evt.surnames && evt.surnames.length)
            ? evt.surnames
            : (evt.person_surname ? [evt.person_surname] : []);
        if (!listMatchesSelectedSurnames(evSurnames)) return false;
        if (evt.year != null) {
            if (evt.year < state.yearMin || evt.year > state.yearMax) return false;
        } else if (!state.includeUndated) {
            return false;
        }
        return true;
    }

    function getFilteredPlaces() {
        var out = [];
        for (var i = 0; i < ALL_PLACES.length; i++) {
            var pl = ALL_PLACES[i];
            var evts = [];
            for (var j = 0; j < pl.events.length; j++) {
                if (eventMatchesFilters(pl.events[j])) {
                    evts.push(pl.events[j]);
                }
            }
            if (evts.length) {
                out.push({ place: pl, events: evts });
            }
        }
        return out;
    }

    function getFilteredFlows() {
        var flows = DATA.flows || {};
        var lists = [];
        if (state.arcKind === 'all') {
            lists = [flows.parent_child || [], flows.marriage || [], flows.lifetime || []];
        } else {
            lists = [flows[state.arcKind] || []];
        }
        var surnameFiltered = activeSurnameKeys().length > 0;
        var out = [];
        for (var li = 0; li < lists.length; li++) {
            var arr = lists[li];
            for (var i = 0; i < arr.length; i++) {
                var fl = arr[i];
                if (surnameFiltered && !listMatchesSelectedSurnames(fl.surnames || [])) {
                    continue;
                }
                var matchingSamples = [];
                for (var s = 0; s < fl.samples.length; s++) {
                    var smp = fl.samples[s];
                    if (state.scope === 'ancestors' && !smp.is_ancestor) continue;
                    if (state.scope === 'focus' && DATA.focus && (fl.kind !== 'lifetime' || smp.person_id !== DATA.focus.id)) continue;
                    if (surnameFiltered && !listMatchesSelectedSurnames(smp.surnames || [])) continue;
                    if (smp.year != null && (smp.year < state.yearMin || smp.year > state.yearMax)) continue;
                    matchingSamples.push(smp);
                }
                if (state.scope === 'ancestors' && fl.ancestor_count === 0) continue;
                if (state.scope === 'focus' && matchingSamples.length === 0) continue;
                if (fl.min_year != null && fl.max_year != null) {
                    if (fl.max_year < state.yearMin || fl.min_year > state.yearMax) continue;
                }
                if (matchingSamples.length === 0 && (state.yearMin > MIN_YEAR || state.yearMax < MAX_YEAR || surnameFiltered)) {
                    continue;
                }
                var cnt = surnameFiltered
                    ? Math.max(1, matchingSamples.length)
                    : (state.scope === 'ancestors' ? Math.max(1, fl.ancestor_count) : fl.count);
                out.push({
                    flow: fl,
                    count: cnt,
                    samples: matchingSamples.length ? matchingSamples : fl.samples,
                });
            }
        }
        return out;
    }

    function colorForPlace(entry, theme, legendAcc) {
        var evts = entry.events;
        var mode = state.colorMode;

        if (mode === 'density') {
            var n = evts.length;
            var fill = theme.isDark
                ? (n >= 25 ? '#e07a5f' : (n >= 8 ? '#d49a52' : '#6ca0b8'))
                : (n >= 25 ? '#8b3a2b' : (n >= 8 ? '#b56e2d' : '#3d6f8e'));
            return { fill: fill, stroke: theme.isDark ? '#191816' : '#ffffff', label: '' };
        }

        if (mode === 'surname') {
            var activeSurnames = activeSurnameKeys();
            var snCounts = {};
            var topSn = '';
            var topSnCnt = 0;
            for (var si = 0; si < evts.length; si++) {
                var sList = (evts[si].surnames && evts[si].surnames.length)
                    ? evts[si].surnames
                    : (evts[si].person_surname ? [evts[si].person_surname] : []);
                for (var sj = 0; sj < sList.length; sj++) {
                    var sn = sList[sj];
                    if (activeSurnames.length && !state.selectedSurnames[sn]) continue;
                    snCounts[sn] = (snCounts[sn] || 0) + 1;
                    if (snCounts[sn] > topSnCnt) {
                        topSnCnt = snCounts[sn];
                        topSn = sn;
                    }
                    if (legendAcc) {
                        if (!legendAcc[sn]) {
                            legendAcc[sn] = {
                                key: sn,
                                label: sn,
                                fill: colorForSurname(sn, theme),
                                stroke: theme.border,
                                count: 0,
                            };
                        }
                        legendAcc[sn].count += 1;
                    }
                }
            }
            var snFill = colorForSurname(topSn || '__other__', theme);
            return { fill: snFill, stroke: theme.isDark ? '#191816' : '#ffffff', label: topSn || 'Unknown' };
        }

        if (mode === 'event_type') {
            var counts = {};
            var topType = evts[0].type;
            var topCnt = 0;
            for (var i = 0; i < evts.length; i++) {
                var t = evts[i].type;
                counts[t] = (counts[t] || 0) + 1;
                if (counts[t] > topCnt) {
                    topCnt = counts[t];
                    topType = t;
                }
            }
            var meta = EVENT_TYPE_COLORS[topType] || { light: '#6c6458', dark: '#a89f92', label: evts[0].type_label || topType };
            var col = theme.isDark ? meta.dark : meta.light;
            if (legendAcc) {
                if (!legendAcc[topType]) {
                    legendAcc[topType] = { key: topType, label: meta.label, fill: col, stroke: theme.border, count: 0 };
                }
                legendAcc[topType].count += evts.length;
            }
            return { fill: col, stroke: theme.isDark ? '#191816' : '#ffffff', label: meta.label };
        }

        if (mode.indexOf('group:') === 0 || mode.indexOf('tag:') === 0) {
            var bucketCounts = {};
            var bucketStyle = {};
            var bestKey = null;
            var bestCnt = -1;
            for (var k = 0; k < evts.length; k++) {
                var fakePerson = { tag_ids: evts[k].tag_ids || [], private: false };
                var res = colorEngine.fillForPerson(fakePerson, mode, theme, { lightness: theme.isDark ? 34 : 52 });
                bucketCounts[res.key] = (bucketCounts[res.key] || 0) + 1;
                bucketStyle[res.key] = res;
                if (legendAcc) {
                    if (!legendAcc[res.key]) {
                        legendAcc[res.key] = { key: res.key, label: res.label, fill: res.fill, stroke: res.stroke, count: 0 };
                    }
                    legendAcc[res.key].count += 1;
                }
                var effectiveCnt = (res.key === '__unknown__' || res.key === '__other__')
                    ? bucketCounts[res.key] * 0.2
                    : bucketCounts[res.key];
                if (effectiveCnt > bestCnt) {
                    bestCnt = effectiveCnt;
                    bestKey = res.key;
                }
            }
            var chosen = bucketStyle[bestKey] || { fill: theme.accent, stroke: theme.border };
            return { fill: chosen.fill, stroke: theme.isDark ? '#191816' : '#ffffff', label: chosen.label };
        }

        return { fill: theme.accent, stroke: '#ffffff', label: '' };
    }

    function buildPlacePopupHtml(entry) {
        var pl = entry.place;
        var evts = entry.events;
        var subParts = [];
        if (pl.region) subParts.push(pl.region);
        if (pl.country) subParts.push(pl.country);
        var subtitle = subParts.join(', ');

        var html = '<div class="th-map-popup">';
        html += '<div class="th-map-popup-title">' + escapeHtml(pl.short_name) + '</div>';
        if (subtitle && subtitle !== pl.short_name) {
            html += '<div class="th-map-popup-sub">' + escapeHtml(subtitle) + '</div>';
        }
        html += '<div class="th-map-popup-meta">' + evts.length + ' ' + (evts.length === 1 ? 'event' : 'events');
        if (pl.precision && pl.precision !== 'village' && pl.precision !== 'exact') {
            html += ' &middot; ' + escapeHtml(pl.precision) + ' precision';
        }
        if (pl.gov_id) {
            html += ' &middot; <a href="https://gov.genealogy.net/item/show/' + encodeURIComponent(pl.gov_id) + '" target="_blank" rel="noopener">GOV</a>';
        }
        html += '</div>';

        html += '<ul class="th-map-popup-list">';
        var maxShow = 14;
        for (var i = 0; i < Math.min(evts.length, maxShow); i++) {
            var e = evts[i];
            html += '<li>';
            html += '<span class="th-map-popup-yr">' + escapeHtml(e.year || e.date_text || '\u2014') + '</span> ';
            html += '<span class="th-map-popup-type">' + escapeHtml(e.type_label) + '</span> ';
            html += '<a href="' + escapeHtml(e.person_url) + '">' + escapeHtml(e.person_name) + '</a>';
            if (e.person_map_url && (!DATA.focus || e.person_id !== DATA.focus.id)) {
                html += ' <a href="' + escapeHtml(e.person_map_url) + '" class="th-popup-center-link" title="Recenter map on ' + escapeHtml(e.person_name) + '">[\u2316]</a>';
            }
            html += '</li>';
        }
        html += '</ul>';
        if (evts.length > maxShow) {
            html += '<div class="th-map-popup-more">+ ' + (evts.length - maxShow) + ' more events</div>';
        }
        html += '<div class="th-map-popup-actions">';
        html += '<a href="' + escapeHtml(pl.location_url) + '">Location Detail</a>';
        if (DATA.can_edit && pl.change_url) {
            html += ' &middot; <a href="' + escapeHtml(pl.change_url) + '">Edit Coords</a>';
        }
        html += '</div></div>';
        return html;
    }

    function buildFlowPopupHtml(item) {
        var fl = item.flow;
        var kindMeta = FLOW_KIND_META[fl.kind] || { label: fl.kind };
        var yrTxt = '';
        if (fl.min_year && fl.max_year) {
            yrTxt = fl.min_year === fl.max_year ? String(fl.min_year) : (fl.min_year + '\u2013' + fl.max_year);
        }
        var html = '<div class="th-map-popup">';
        html += '<div class="th-map-popup-title">' + escapeHtml(fl.src_name) + ' \u2192 ' + escapeHtml(fl.dst_name) + '</div>';
        html += '<div class="th-map-popup-meta">' + escapeHtml(kindMeta.label) + ' &middot; ' + item.count + (yrTxt ? (' &middot; ' + escapeHtml(yrTxt)) : '') + '</div>';
        html += '<ul class="th-map-popup-list">';
        var list = item.samples || [];
        for (var i = 0; i < Math.min(list.length, 12); i++) {
            var s = list[i];
            html += '<li>';
            if (s.year) html += '<span class="th-map-popup-yr">' + escapeHtml(s.year) + '</span> ';
            html += '<a href="' + escapeHtml(s.url) + '">' + escapeHtml(s.label) + '</a>';
            html += '</li>';
        }
        html += '</ul></div>';
        return html;
    }

    function curvedArcLatLngs(lat1, lng1, lat2, lng2, steps) {
        steps = steps || 24;
        var dLat = lat2 - lat1;
        var dLng = lng2 - lng1;
        var dist = Math.sqrt(dLat * dLat + dLng * dLng);
        var bend = Math.min(10, Math.max(0.06, dist * 0.22));
        var nx = -dLat / (dist || 1);
        var ny = dLng / (dist || 1);
        var midLat = (lat1 + lat2) / 2 + Math.abs(ny) * bend * 0.75 + (ny >= 0 ? 0 : -bend * 0.15);
        var midLng = (lng1 + lng2) / 2 + nx * bend * 0.45;

        var pts = [];
        for (var i = 0; i <= steps; i++) {
            var t = i / steps;
            var u = 1 - t;
            var la = u * u * lat1 + 2 * u * t * midLat + t * t * lat2;
            var lo = u * u * lng1 + 2 * u * t * midLng + t * t * lng2;
            pts.push([la, lo]);
        }
        return pts;
    }

    function renderPins(filteredPlaces, theme, legendAcc) {
        pinLayer.clearLayers();
        lastRenderedMarkers = [];
        if (!state.showPins || !filteredPlaces.length) return;

        var zoom = map.getZoom();
        var shouldCluster = zoom < 11;
        var cellSize = zoom <= 4 ? 54 : (zoom <= 7 ? 46 : 38);

        var clusters = {};
        for (var i = 0; i < filteredPlaces.length; i++) {
            var entry = filteredPlaces[i];
            var pl = entry.place;
            var key;
            if (shouldCluster) {
                var pt = map.latLngToLayerPoint([pl.lat, pl.lng]);
                key = Math.floor(pt.x / cellSize) + ':' + Math.floor(pt.y / cellSize);
            } else {
                key = 'p:' + pl.id;
            }
            if (!clusters[key]) {
                clusters[key] = [];
            }
            clusters[key].push(entry);
        }

        Object.keys(clusters).forEach(function (ckey) {
            var items = clusters[ckey];
            if (items.length === 1) {
                var single = items[0];
                var pl = single.place;
                var sty = colorForPlace(single, theme, legendAcc);
                var n = single.events.length;
                var size = Math.max(16, Math.min(34, 14 + Math.round(Math.log(n + 1) * 5.2)));
                var isSelected = state.selectedPlaceId && String(pl.id) === String(state.selectedPlaceId);
                var html = '<span class="th-pin-dot' + (isSelected ? ' is-selected' : '') + '"></span>';
                var icon = L.divIcon({
                    className: 'th-map-pin-icon',
                    html: html,
                    iconSize: [size, size],
                    iconAnchor: [size / 2, size / 2],
                });
                var marker = L.marker([pl.lat, pl.lng], { icon: icon, title: pl.short_name + ' (' + n + ')' });
                marker.on('add', function () {
                    var el = marker.getElement();
                    if (!el) return;
                    var dot = el.querySelector('.th-pin-dot');
                    if (dot) {
                        dot.style.width = size + 'px';
                        dot.style.height = size + 'px';
                        dot.style.backgroundColor = sty.fill;
                        dot.style.borderColor = sty.stroke;
                        if (n > 1 && size >= 20) {
                            dot.textContent = String(n);
                        }
                    }
                });
                marker.bindPopup(function () { return buildPlacePopupHtml(single); }, { maxWidth: 320 });
                marker.addTo(pinLayer);
                lastRenderedMarkers.push({
                    isCluster: false,
                    lat: pl.lat,
                    lng: pl.lng,
                    size: size,
                    fill: sty.fill,
                    stroke: sty.stroke,
                    count: n,
                });
                if (isSelected) {
                    setTimeout(function () { marker.openPopup(); }, 60);
                }
            } else {
                var sumLat = 0;
                var sumLng = 0;
                var totalEvents = 0;
                var latLngs = [];
                var dominantFill = null;
                var maxEv = -1;
                for (var j = 0; j < items.length; j++) {
                    var it = items[j];
                    var w = it.events.length;
                    sumLat += it.place.lat * w;
                    sumLng += it.place.lng * w;
                    totalEvents += w;
                    latLngs.push([it.place.lat, it.place.lng]);
                    var cSty = colorForPlace(it, theme, legendAcc);
                    if (w > maxEv) {
                        maxEv = w;
                        dominantFill = cSty.fill;
                    }
                }
                var cLat = sumLat / totalEvents;
                var cLng = sumLng / totalEvents;
                var cSize = Math.max(30, Math.min(48, 26 + Math.round(Math.log(totalEvents + 1) * 4.5)));
                var useCustomFill = (state.colorMode === 'surname' || state.colorMode === 'event_type' || state.colorMode.indexOf('group:') === 0) && dominantFill;
                var cIcon = L.divIcon({
                    className: 'th-map-cluster-icon',
                    html: '<span class="th-cluster-badge">' + totalEvents + '</span>',
                    iconSize: [cSize, cSize],
                    iconAnchor: [cSize / 2, cSize / 2],
                });
                var cMarker = L.marker([cLat, cLng], {
                    icon: cIcon,
                    title: items.length + ' places, ' + totalEvents + ' events (click to zoom)',
                });
                cMarker.on('add', function () {
                    var el = cMarker.getElement();
                    if (!el) return;
                    var badge = el.querySelector('.th-cluster-badge');
                    if (badge) {
                        badge.style.width = cSize + 'px';
                        badge.style.height = cSize + 'px';
                        badge.style.lineHeight = (cSize - 4) + 'px';
                        if (useCustomFill) {
                            badge.style.backgroundColor = dominantFill;
                        }
                    }
                });
                cMarker.on('click', function () {
                    var b = L.latLngBounds(latLngs);
                    map.fitBounds(b.pad(0.35), { maxZoom: Math.min(14, map.getZoom() + 3) });
                });
                cMarker.addTo(pinLayer);
                lastRenderedMarkers.push({
                    isCluster: true,
                    lat: cLat,
                    lng: cLng,
                    size: cSize,
                    fill: useCustomFill ? dominantFill : theme.accent,
                    stroke: theme.surface,
                    count: totalEvents,
                });
            }
        });
    }

    function renderArcs(filteredFlows, theme) {
        arcLayer.clearLayers();
        if (!state.showArcs || !filteredFlows.length) return;

        var topFlows = filteredFlows.slice(0, 160);
        for (var j = 0; j < topFlows.length; j++) {
            (function (item) {
                var fl = item.flow;
                var meta = FLOW_KIND_META[fl.kind] || FLOW_KIND_META.parent_child;
                var color = theme.isDark ? meta.dark : meta.light;
                var baseWeight = 1.6 + Math.min(4.2, Math.log(item.count + 1) * 1.35);
                var baseOpacity = theme.isDark ? 0.62 : 0.56;
                var curvePts = curvedArcLatLngs(fl.src_lat, fl.src_lng, fl.dst_lat, fl.dst_lng, 22);

                var line = L.polyline(curvePts, {
                    color: color,
                    weight: baseWeight,
                    opacity: baseOpacity,
                    dashArray: fl.kind === 'marriage' ? '6 5' : null,
                });

                line.bindTooltip(
                    escapeHtml(fl.src_name) + ' \u2192 ' + escapeHtml(fl.dst_name) + ' (' + item.count + ')',
                    { sticky: true, direction: 'top', className: 'th-map-arc-tip' }
                );
                line.bindPopup(function () { return buildFlowPopupHtml(item); }, { maxWidth: 300 });
                line.on('mouseover', function () {
                    line.setStyle({ weight: baseWeight + 2.2, opacity: 0.95 });
                    if (line.bringToFront) line.bringToFront();
                });
                line.on('mouseout', function () {
                    line.setStyle({ weight: baseWeight, opacity: baseOpacity });
                });
                line.addTo(arcLayer);
            })(topFlows[j]);
        }
    }

    function renderHeatmap(filteredPlaces) {
        if (!state.showHeatmap) {
            if (map.hasLayer(heatLayer)) map.removeLayer(heatLayer);
            return;
        }
        var pts = filteredPlaces.map(function (entry) {
            return {
                lat: entry.place.lat,
                lng: entry.place.lng,
                weight: Math.log(entry.events.length + 1),
            };
        });
        heatLayer.setPoints(pts);
        if (!map.hasLayer(heatLayer)) {
            heatLayer.addTo(map);
        }
    }

    function toggleSurnameSelection(name) {
        if (state.selectedSurnames[name]) {
            delete state.selectedSurnames[name];
        } else {
            state.selectedSurnames[name] = true;
        }
        updateSurnameLabel();
        renderSurnameMenu();
        refreshAll();
    }

    function renderLegend(theme, legendAcc) {
        lastLegendItems = [];
        if (!legendEl || !legendListEl) return;

        if (state.colorMode === 'surname') {
            if (legendTitleEl) legendTitleEl.textContent = 'Dominant Surname';
            var snItems = Object.keys(legendAcc).map(function (k) { return legendAcc[k]; });
            snItems.sort(function (a, b) { return (b.count - a.count) || a.label.localeCompare(b.label); });
            var maxShow = 12;
            var shown = snItems.slice(0, maxShow);
            var overflowCnt = 0;
            for (var oi = maxShow; oi < snItems.length; oi++) {
                overflowCnt += snItems[oi].count;
            }
            legendListEl.innerHTML = '';
            shown.forEach(function (it) {
                var isSelected = Boolean(state.selectedSurnames[it.key]);
                var row = document.createElement('button');
                row.type = 'button';
                row.className = 'fan-legend-item' + (isSelected ? ' is-selected' : '');
                row.title = isSelected ? ('Remove filter: ' + it.label) : ('Filter map to ' + it.label);
                var left = document.createElement('span');
                left.className = 'fan-legend-left';
                var sw = document.createElement('span');
                sw.className = 'fan-legend-swatch';
                sw.style.backgroundColor = it.fill;
                sw.style.borderColor = theme.border;
                var nm = document.createElement('span');
                nm.className = 'fan-legend-name';
                nm.textContent = it.label;
                var ct = document.createElement('span');
                ct.className = 'fan-legend-count';
                ct.textContent = String(it.count);
                left.appendChild(sw);
                left.appendChild(nm);
                row.appendChild(left);
                row.appendChild(ct);
                row.addEventListener('click', function () {
                    toggleSurnameSelection(it.key);
                });
                legendListEl.appendChild(row);
                lastLegendItems.push({ label: it.label, fill: it.fill, count: it.count });
            });
            if (overflowCnt > 0) {
                var otherRow = document.createElement('div');
                otherRow.className = 'fan-legend-row-static';
                otherRow.innerHTML = '<span class="fan-legend-name">' + (snItems.length - maxShow) + ' other surnames</span><span class="fan-legend-count">' + overflowCnt + '</span>';
                legendListEl.appendChild(otherRow);
            }
            legendEl.hidden = shown.length === 0;
            return;
        }

        if (state.colorMode === 'event_type' || state.colorMode.indexOf('group:') === 0 || state.colorMode.indexOf('tag:') === 0) {
            if (state.colorMode === 'event_type') {
                if (legendTitleEl) legendTitleEl.textContent = 'Dominant Event Type';
                var items = Object.keys(legendAcc).map(function (k) { return legendAcc[k]; });
                items.sort(function (a, b) { return b.count - a.count; });
                legendListEl.innerHTML = '';
                items.forEach(function (it) {
                    var row = document.createElement('div');
                    row.className = 'fan-legend-item';
                    var sw = document.createElement('span');
                    sw.className = 'fan-legend-swatch';
                    sw.style.backgroundColor = it.fill;
                    sw.style.borderColor = theme.border;
                    var nm = document.createElement('span');
                    nm.className = 'fan-legend-name';
                    nm.textContent = it.label;
                    var ct = document.createElement('span');
                    ct.className = 'fan-legend-count';
                    ct.textContent = String(it.count);
                    row.appendChild(sw);
                    row.appendChild(nm);
                    row.appendChild(ct);
                    legendListEl.appendChild(row);
                    lastLegendItems.push({ label: it.label, fill: it.fill, count: it.count });
                });
                legendEl.hidden = items.length === 0;
            } else {
                colorEngine.renderLegend(legendEl, legendTitleEl, legendListEl, state.colorMode, legendAcc, theme);
                Object.keys(legendAcc).forEach(function (k) {
                    var it = legendAcc[k];
                    lastLegendItems.push({ label: it.label, fill: it.fill, count: it.count });
                });
                lastLegendItems.sort(function (a, b) { return b.count - a.count; });
            }
            return;
        }

        if (state.showArcs) {
            if (legendTitleEl) legendTitleEl.textContent = 'Migration Routes';
            legendListEl.innerHTML = '';
            ['parent_child', 'marriage', 'lifetime'].forEach(function (k) {
                if (state.arcKind !== 'all' && state.arcKind !== k) return;
                var m = FLOW_KIND_META[k];
                var col = theme.isDark ? m.dark : m.light;
                var row = document.createElement('div');
                row.className = 'fan-legend-item';
                var sw = document.createElement('span');
                sw.className = 'fan-legend-swatch';
                sw.style.backgroundColor = col;
                sw.style.borderColor = theme.border;
                var nm = document.createElement('span');
                nm.className = 'fan-legend-name';
                nm.textContent = m.label;
                row.appendChild(sw);
                row.appendChild(nm);
                legendListEl.appendChild(row);
                lastLegendItems.push({ label: m.label, fill: col });
            });
            legendEl.hidden = false;
            return;
        }

        legendEl.hidden = true;
    }

    function refreshAll() {
        var theme = Viz.getTheme();
        cachedFilteredPlaces = getFilteredPlaces();
        cachedFilteredFlows = getFilteredFlows();

        var totalEvts = 0;
        for (var i = 0; i < cachedFilteredPlaces.length; i++) {
            totalEvts += cachedFilteredPlaces[i].events.length;
        }
        if (countBadgeEl) {
            countBadgeEl.textContent = cachedFilteredPlaces.length + ' places \u00b7 ' + totalEvts + ' events';
        }

        var legendAcc = {};
        syncHistoricalOverlayLayers();
        renderArcs(cachedFilteredFlows, theme);
        renderPins(cachedFilteredPlaces, theme, legendAcc);
        renderHeatmap(cachedFilteredPlaces);
        renderLegend(theme, legendAcc);
    }

    function fitToVisiblePlaces(animate) {
        var list = cachedFilteredPlaces.length ? cachedFilteredPlaces : ALL_PLACES.map(function (p) { return { place: p }; });
        if (!list.length) return;
        if (list.length === 1) {
            map.setView([list[0].place.lat, list[0].place.lng], 10, { animate: Boolean(animate) });
            return;
        }
        var latLngs = list.map(function (x) { return [x.place.lat, x.place.lng]; });
        map.fitBounds(L.latLngBounds(latLngs).pad(0.14), { maxZoom: 12, animate: Boolean(animate) });
    }

    // Re-cluster smoothly on zoom change
    map.on('zoomend', function () {
        if (state.showPins) {
            var legendAcc = {};
            renderPins(cachedFilteredPlaces, Viz.getTheme(), legendAcc);
        }
    });

    // Wire toolbar popovers
    var popovers = Viz.wirePopovers([
        { btn: focusBtn, menu: focusMenu },
        { btn: scopeBtn, menu: scopeMenu },
        { btn: layersBtn, menu: layersMenu },
        { btn: surnameBtn, menu: surnameMenu },
        { btn: eventBtn, menu: eventMenu },
        { btn: colorBtn, menu: colorMenu },
        { btn: basemapBtn, menu: basemapMenu },
    ]);

    // Populate "Center Person" Switcher Popover
    var focusKb = Viz.wireListKeyboard(focusSearchInput, focusListEl, {
        itemSelector: 'a.th-focus-item',
        onEscape: function () {
            popovers.closeAll(null);
            if (focusBtn) focusBtn.focus();
        },
    });

    function renderFocusPersonList(query) {
        if (!focusListEl) return;
        focusListEl.innerHTML = '';
        var q = (query || '').trim().toLowerCase();
        var matches = ALL_PEOPLE.filter(function (p) {
            if (!q) return true;
            return ((p.name || '') + ' ' + (p.years || '')).toLowerCase().indexOf(q) !== -1;
        });
        if (!matches.length) {
            var empty = document.createElement('div');
            empty.className = 'fan-search-empty';
            empty.textContent = 'No matching people';
            focusListEl.appendChild(empty);
            focusKb.reset(false);
            return;
        }
        matches.slice(0, 80).forEach(function (p) {
            var isCurrent = DATA.focus && p.id === DATA.focus.id;
            var a = document.createElement('a');
            a.className = 'fan-menu-item th-focus-item' + (isCurrent ? ' is-active' : '');
            a.href = p.map_url;
            var left = document.createElement('span');
            left.className = 'th-focus-item-main';
            var nm = document.createElement('span');
            nm.className = 'fan-legend-name';
            nm.textContent = p.name;
            left.appendChild(nm);
            if (p.years) {
                var yr = document.createElement('span');
                yr.className = 'fan-menu-sub';
                yr.textContent = p.years;
                left.appendChild(yr);
            }
            a.appendChild(left);
            if (isCurrent) {
                var chk = document.createElement('span');
                chk.className = 'fan-menu-check';
                chk.textContent = '\u2713';
                a.appendChild(chk);
            }
            focusListEl.appendChild(a);
        });
        focusKb.reset(Boolean(q));
    }

    if (focusSearchInput) {
        focusSearchInput.addEventListener('input', function () {
            renderFocusPersonList(focusSearchInput.value);
        });
    }
    if (focusBtn && focusSearchInput) {
        focusBtn.addEventListener('click', function () {
            setTimeout(function () {
                if (focusMenu && !focusMenu.hidden) {
                    focusSearchInput.focus();
                    focusKb.reset(Boolean(focusSearchInput.value.trim()));
                }
            }, 20);
        });
    }

    // Populate Scope Menu
    function renderScopeMenu() {
        if (!scopeMenu) return;
        scopeMenu.innerHTML = '';
        var opts = [{ val: 'all', label: 'All Visible People' }];
        if (DATA.focus) {
            opts.push({ val: 'ancestors', label: 'Direct Ancestors' });
            opts.push({ val: 'focus', label: 'Focus Person Only' });
        }
        opts.forEach(function (o) {
            if (state.scope === o.val && scopeLabel) {
                scopeLabel.textContent = o.label;
            }
            var btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'fan-menu-item' + (state.scope === o.val ? ' is-active' : '');
            btn.innerHTML = '<span>' + escapeHtml(o.label) + '</span><span class="fan-menu-check">\u2713</span>';
            btn.addEventListener('click', function () {
                state.scope = o.val;
                if (scopeLabel) scopeLabel.textContent = o.label;
                renderScopeMenu();
                popovers.closeAll(null);
                refreshAll();
                fitToVisiblePlaces(true);
            });
            scopeMenu.appendChild(btn);
        });
    }

    // Populate Layers Menu
    function renderLayersMenu() {
        if (!layersMenu) return;
        layersMenu.innerHTML = '';

        function addCheck(label, checked, onChange) {
            var lbl = document.createElement('label');
            lbl.className = 'fan-menu-item th-menu-check-row';
            var cb = document.createElement('input');
            cb.type = 'checkbox';
            cb.checked = checked;
            cb.addEventListener('change', function () {
                onChange(cb.checked);
                refreshAll();
            });
            var sp = document.createElement('span');
            sp.textContent = label;
            lbl.appendChild(cb);
            lbl.appendChild(sp);
            layersMenu.appendChild(lbl);
        }

        addCheck('Clustered Pins', state.showPins, function (v) { state.showPins = v; });
        addCheck('Migration Arcs', state.showArcs, function (v) { state.showArcs = v; });
        addCheck('Density Heatmap', state.showHeatmap, function (v) { state.showHeatmap = v; });
        if (Historical) {
            addCheck('1914 Historical Borders', state.showBorders, function (v) { state.showBorders = v; });
            addCheck('Historical Place Labels', state.showLabels, function (v) { state.showLabels = v; });
        }
        addCheck('Include Undated Events', state.includeUndated, function (v) { state.includeUndated = v; });

        var hdr = document.createElement('div');
        hdr.className = 'fan-menu-section-label';
        hdr.textContent = 'Migration Arc Type';
        layersMenu.appendChild(hdr);

        [
            ['all', 'All Routes'],
            ['parent_child', 'Parent \u2192 Child'],
            ['marriage', 'Inter-Village Marriages'],
            ['lifetime', 'Lifetime Moves'],
        ].forEach(function (pair) {
            var b = document.createElement('button');
            b.type = 'button';
            b.className = 'fan-menu-item' + (state.arcKind === pair[0] ? ' is-active' : '');
            b.innerHTML = '<span>' + escapeHtml(pair[1]) + '</span><span class="fan-menu-check">\u2713</span>';
            b.addEventListener('click', function () {
                state.arcKind = pair[0];
                state.showArcs = true;
                renderLayersMenu();
                refreshAll();
            });
            layersMenu.appendChild(b);
        });
    }

    // Populate Surnames Multi-Select Popover
    function updateSurnameLabel() {
        if (!surnameLabel) return;
        var keys = activeSurnameKeys();
        if (!keys.length) {
            surnameLabel.textContent = 'Surnames';
        } else if (keys.length === 1) {
            surnameLabel.textContent = keys[0];
        } else {
            surnameLabel.textContent = keys.length + ' Surnames';
        }
    }

    function renderSurnameListOnly(listWrap) {
        if (!listWrap) return;
        listWrap.innerHTML = '';
        var q = (state.surnameSearch || '').trim().toLowerCase();
        var theme = Viz.getTheme();

        // Show selected surnames first, then remaining by frequency
        var matches = ALL_SURNAMES.filter(function (s) {
            return !q || s.name.toLowerCase().indexOf(q) !== -1;
        });
        matches.sort(function (a, b) {
            var sa = state.selectedSurnames[a.name] ? 1 : 0;
            var sb = state.selectedSurnames[b.name] ? 1 : 0;
            if (sa !== sb) return sb - sa;
            return (b.count - a.count) || a.name.localeCompare(b.name);
        });

        if (!matches.length) {
            var empty = document.createElement('div');
            empty.className = 'fan-search-empty';
            empty.textContent = 'No matching surnames';
            listWrap.appendChild(empty);
            return;
        }

        matches.slice(0, 120).forEach(function (s) {
            var lbl = document.createElement('label');
            lbl.className = 'fan-menu-item th-menu-check-row' + (state.selectedSurnames[s.name] ? ' is-active' : '');
            var cb = document.createElement('input');
            cb.type = 'checkbox';
            cb.checked = Boolean(state.selectedSurnames[s.name]);
            cb.addEventListener('change', function () {
                if (cb.checked) {
                    state.selectedSurnames[s.name] = true;
                } else {
                    delete state.selectedSurnames[s.name];
                }
                updateSurnameLabel();
                renderSurnameListOnly(listWrap);
                refreshAll();
            });
            var sw = document.createElement('span');
            sw.className = 'fan-legend-swatch';
            sw.style.backgroundColor = colorForSurname(s.name, theme);
            sw.style.borderColor = theme.border;
            var nm = document.createElement('span');
            nm.className = 'fan-legend-name';
            nm.textContent = s.name;
            var ct = document.createElement('span');
            ct.className = 'fan-legend-count';
            ct.textContent = String(s.count);
            lbl.appendChild(cb);
            lbl.appendChild(sw);
            lbl.appendChild(nm);
            lbl.appendChild(ct);
            listWrap.appendChild(lbl);
        });
    }

    function renderSurnameMenu() {
        if (!surnameMenu) return;
        surnameMenu.innerHTML = '';

        var header = document.createElement('div');
        header.className = 'th-surname-header';

        var input = document.createElement('input');
        input.type = 'search';
        input.className = 'th-surname-search';
        input.placeholder = 'Filter surnames\u2026';
        input.value = state.surnameSearch;
        input.setAttribute('aria-label', 'Filter surnames');

        var actions = document.createElement('div');
        actions.className = 'th-surname-actions';

        var resetBtn = document.createElement('button');
        resetBtn.type = 'button';
        resetBtn.className = 'th-surname-action-btn';
        resetBtn.textContent = 'All Surnames';
        resetBtn.addEventListener('click', function () {
            state.selectedSurnames = {};
            state.surnameSearch = '';
            input.value = '';
            updateSurnameLabel();
            renderSurnameListOnly(listWrap);
            refreshAll();
        });

        var colorByBtn = document.createElement('button');
        colorByBtn.type = 'button';
        colorByBtn.className = 'th-surname-action-btn';
        colorByBtn.textContent = 'Color by Surname';
        colorByBtn.addEventListener('click', function () {
            state.colorMode = 'surname';
            if (colorLabel) colorLabel.textContent = 'By Surname';
            renderColorMenu();
            refreshAll();
        });

        actions.appendChild(resetBtn);
        actions.appendChild(colorByBtn);
        header.appendChild(input);
        header.appendChild(actions);

        var listWrap = document.createElement('div');
        listWrap.className = 'th-surname-list';

        var surnameKb = Viz.wireListKeyboard(input, listWrap, {
            itemSelector: 'label.fan-menu-item',
            onEscape: function () {
                popovers.closeAll(null);
                if (surnameBtn) surnameBtn.focus();
            },
        });

        input.addEventListener('input', function () {
            state.surnameSearch = input.value;
            renderSurnameListOnly(listWrap);
            surnameKb.reset(Boolean(state.surnameSearch.trim()));
        });

        surnameMenu.appendChild(header);
        surnameMenu.appendChild(listWrap);
        renderSurnameListOnly(listWrap);
    }

    if (surnameBtn && surnameMenu) {
        surnameBtn.addEventListener('click', function () {
            setTimeout(function () {
                if (!surnameMenu.hidden) {
                    var inp = surnameMenu.querySelector('.th-surname-search');
                    if (inp) inp.focus();
                }
            }, 20);
        });
    }

    // Populate Event Type Menu
    function renderEventMenu() {
        if (!eventMenu) return;
        eventMenu.innerHTML = '';
        var opts = [{ code: 'all', label: 'All Events' }].concat(DATA.event_types || []);
        opts.forEach(function (o) {
            var b = document.createElement('button');
            b.type = 'button';
            b.className = 'fan-menu-item' + (state.eventType === o.code ? ' is-active' : '');
            b.innerHTML = '<span>' + escapeHtml(o.label) + '</span><span class="fan-menu-check">\u2713</span>';
            b.addEventListener('click', function () {
                state.eventType = o.code;
                if (eventLabel) eventLabel.textContent = o.label;
                renderEventMenu();
                popovers.closeAll(null);
                refreshAll();
            });
            eventMenu.appendChild(b);
        });
    }

    // Populate Color Menu
    function renderColorMenu() {
        var baseOpts = [
            { value: 'density', label: 'By Event Density' },
            { value: 'event_type', label: 'By Event Type' },
        ];
        if (ALL_SURNAMES.length) {
            baseOpts.push({ value: 'surname', label: 'By Surname' });
        }
        colorEngine.populateColorMenu(colorMenu, baseOpts, state.colorMode, function (val, lbl) {
            state.colorMode = val;
            if (colorLabel) colorLabel.textContent = lbl;
            renderColorMenu();
            popovers.closeAll(null);
            refreshAll();
        });
    }

    // Populate Basemap Menu
    function updateBasemapMenuUI() {
        if (basemapLabel) {
            basemapLabel.textContent = BASEMAP_LABELS[state.basemap] || 'Map';
        }
        if (!basemapMenu || !basemapMgr) return;
        basemapMenu.innerHTML = '';
        var modes = basemapMgr.isOfflineOnly()
            ? ['offline']
            : ['historical_atlas', 'archival', 'osm', 'topo'].concat(
                DATA.tile_config && DATA.tile_config.historical_url ? ['historical'] : [],
                ['offline']
            );
        modes.forEach(function (m) {
            var b = document.createElement('button');
            b.type = 'button';
            b.className = 'fan-menu-item' + (state.basemap === m ? ' is-active' : '');
            b.innerHTML = '<span>' + escapeHtml(BASEMAP_LABELS[m]) + '</span><span class="fan-menu-check">\u2713</span>';
            b.addEventListener('click', function () {
                basemapMgr.setMode(m);
                popovers.closeAll(null);
            });
            basemapMenu.appendChild(b);
        });
    }

    // CORS-safe 2x High-DPI Composite PNG Export
    function exportMapPng() {
        var size = map.getSize();
        if (!size || size.x <= 0 || size.y <= 0) return;

        var dpr = 2;
        var canvas = document.createElement('canvas');
        canvas.width = Math.round(size.x * dpr);
        canvas.height = Math.round(size.y * dpr);
        var ctx = canvas.getContext('2d');
        ctx.save();
        ctx.scale(dpr, dpr);

        var themeName = currentThemeName();
        var theme = Viz.getTheme();

        // 1. Vector coastlines & graticule base (100% CORS-safe)
        OfflineMap.drawVectorBaseToCanvas(ctx, map, themeName);

        // 2. 1914 Historical Borders & provinces (when enabled)
        if (Historical && state.showBorders) {
            Historical.drawBordersToCanvas(ctx, map, themeName);
        }

        // 3. Density Heatmap (when enabled)
        if (state.showHeatmap && heatLayer && heatLayer._canvas) {
            try {
                ctx.drawImage(heatLayer._canvas, 0, 0, size.x, size.y);
            } catch (e) {
                // ignore
            }
        }

        // 4. Curved Migration Arcs (when enabled)
        if (state.showArcs && cachedFilteredFlows.length) {
            var topFlows = cachedFilteredFlows.slice(0, 160);
            ctx.save();
            ctx.lineCap = 'round';
            for (var fi = 0; fi < topFlows.length; fi++) {
                var item = topFlows[fi];
                var fl = item.flow;
                var meta = FLOW_KIND_META[fl.kind] || FLOW_KIND_META.parent_child;
                var col = theme.isDark ? meta.dark : meta.light;
                var weight = 1.6 + Math.min(4.2, Math.log(item.count + 1) * 1.35);
                var pts = curvedArcLatLngs(fl.src_lat, fl.src_lng, fl.dst_lat, fl.dst_lng, 22);
                ctx.strokeStyle = col;
                ctx.lineWidth = weight;
                ctx.globalAlpha = theme.isDark ? 0.68 : 0.62;
                ctx.setLineDash(fl.kind === 'marriage' ? [6, 5] : []);
                ctx.beginPath();
                for (var pi = 0; pi < pts.length; pi++) {
                    var cp = map.latLngToContainerPoint(pts[pi]);
                    if (pi === 0) ctx.moveTo(cp.x, cp.y);
                    else ctx.lineTo(cp.x, cp.y);
                }
                ctx.stroke();
            }
            ctx.restore();
        }

        // 5. Historical Place Labels (when enabled)
        if (Historical && state.showLabels) {
            Historical.drawHistoricalLabelsToCanvas(ctx, map, cachedFilteredPlaces, themeName);
        }

        // 6. Pins & Clusters (matching current zoom state)
        if (state.showPins && lastRenderedMarkers.length) {
            ctx.save();
            ctx.textAlign = 'center';
            ctx.textBaseline = 'middle';
            for (var mi = 0; mi < lastRenderedMarkers.length; mi++) {
                var mk = lastRenderedMarkers[mi];
                var mp = map.latLngToContainerPoint([mk.lat, mk.lng]);
                if (mp.x < -30 || mp.x > size.x + 30 || mp.y < -30 || mp.y > size.y + 30) continue;
                var rad = mk.size / 2;
                ctx.beginPath();
                ctx.arc(mp.x, mp.y, rad, 0, Math.PI * 2);
                ctx.fillStyle = mk.fill;
                ctx.fill();
                ctx.lineWidth = 2;
                ctx.strokeStyle = mk.stroke;
                ctx.stroke();

                if (mk.isCluster || (mk.count > 1 && mk.size >= 20)) {
                    ctx.fillStyle = '#ffffff';
                    ctx.font = '700 ' + (mk.isCluster ? '12px' : '10.5px') + ' system-ui, -apple-system, sans-serif';
                    ctx.fillText(String(mk.count), mp.x, mp.y + 0.5);
                }
            }
            ctx.restore();
        }

        // 7. Bottom Archival Cartouche (Title, active filters, year span & compact legend)
        var activeSurnames = activeSurnameKeys();
        var totalEvts = 0;
        for (var ei = 0; ei < cachedFilteredPlaces.length; ei++) {
            totalEvts += cachedFilteredPlaces[ei].events.length;
        }
        var titleStr = (DATA.tree ? DATA.tree.name : 'Ancestor Map') +
            (DATA.focus ? (' \u00b7 ' + DATA.focus.name) : '');
        var metaParts = [
            state.yearMin + '\u2013' + state.yearMax,
            cachedFilteredPlaces.length + ' places \u00b7 ' + totalEvts + ' events',
        ];
        if (activeSurnames.length) {
            metaParts.push('Surnames: ' + activeSurnames.slice(0, 4).join(', ') + (activeSurnames.length > 4 ? '\u2026' : ''));
        }
        if (state.showBorders) {
            metaParts.push('1914 Borders');
        }
        var metaStr = metaParts.join('  \u00b7  ');

        var legendSwatches = lastLegendItems.slice(0, 6);
        var boxH = legendSwatches.length ? 68 : 48;
        var boxW = Math.min(size.x - 28, 620);
        var boxX = 14;
        var boxY = size.y - boxH - 14;

        ctx.save();
        Viz.drawRoundedRect(ctx, boxX, boxY, boxW, boxH, 10);
        ctx.fillStyle = theme.isDark ? 'rgba(25, 24, 22, 0.90)' : 'rgba(250, 248, 242, 0.92)';
        ctx.fill();
        ctx.lineWidth = 1;
        ctx.strokeStyle = theme.borderStrong;
        ctx.stroke();

        ctx.textAlign = 'left';
        ctx.textBaseline = 'top';
        ctx.fillStyle = theme.text;
        ctx.font = '600 14px Georgia, "Times New Roman", serif';
        ctx.fillText(Viz.truncateText(ctx, titleStr, boxW - 24), boxX + 12, boxY + 9);

        ctx.fillStyle = theme.textMuted;
        ctx.font = '500 11px system-ui, -apple-system, sans-serif';
        ctx.fillText(Viz.truncateText(ctx, metaStr, boxW - 24), boxX + 12, boxY + 28);

        if (legendSwatches.length) {
            var lx = boxX + 12;
            var ly = boxY + 46;
            ctx.font = '500 10.5px system-ui, -apple-system, sans-serif';
            for (var li = 0; li < legendSwatches.length; li++) {
                var sw = legendSwatches[li];
                var labelTxt = sw.label + (sw.count != null ? (' (' + sw.count + ')') : '');
                var tw = ctx.measureText(labelTxt).width;
                if (lx + 16 + tw > boxX + boxW - 10) break;
                ctx.fillStyle = sw.fill;
                ctx.fillRect(lx, ly + 1, 9, 9);
                ctx.strokeStyle = theme.border;
                ctx.lineWidth = 0.8;
                ctx.strokeRect(lx, ly + 1, 9, 9);
                ctx.fillStyle = theme.text;
                ctx.fillText(labelTxt, lx + 13, ly);
                lx += 24 + tw;
            }
        }
        ctx.restore();
        ctx.restore();

        var slug = (DATA.tree && DATA.tree.slug) ? DATA.tree.slug : 'treehoster';
        Viz.downloadCanvasPng(canvas, slug + '-map.png');
    }

    // Year Scrubber & Animation
    function syncYearUI() {
        if (yearMinRange) yearMinRange.value = String(state.yearMin);
        if (yearMaxRange) yearMaxRange.value = String(state.yearMax);
        if (yearReadout) {
            yearReadout.textContent = state.yearMin + ' \u2013 ' + state.yearMax;
        }
        if (yearResetBtn) {
            yearResetBtn.hidden = (state.yearMin === MIN_YEAR && state.yearMax === MAX_YEAR && !state.playing);
        }
    }

    function stopAnimation() {
        if (state.playTimer) {
            clearInterval(state.playTimer);
            state.playTimer = null;
        }
        state.playing = false;
        if (playBtn) {
            playBtn.textContent = '\u25b6';
            playBtn.setAttribute('aria-label', 'Play timeline animation');
        }
        syncYearUI();
    }

    if (yearMinRange && yearMaxRange) {
        yearMinRange.min = String(MIN_YEAR);
        yearMinRange.max = String(MAX_YEAR);
        yearMaxRange.min = String(MIN_YEAR);
        yearMaxRange.max = String(MAX_YEAR);
        syncYearUI();

        yearMinRange.addEventListener('input', function () {
            stopAnimation();
            state.yearMin = parseInt(yearMinRange.value, 10);
            if (state.yearMin > state.yearMax) state.yearMax = state.yearMin;
            syncYearUI();
            refreshAll();
        });
        yearMaxRange.addEventListener('input', function () {
            stopAnimation();
            state.yearMax = parseInt(yearMaxRange.value, 10);
            if (state.yearMax < state.yearMin) state.yearMin = state.yearMax;
            syncYearUI();
            refreshAll();
        });
    }

    if (yearResetBtn) {
        yearResetBtn.addEventListener('click', function () {
            stopAnimation();
            state.yearMin = MIN_YEAR;
            state.yearMax = MAX_YEAR;
            state.includeUndated = true;
            renderLayersMenu();
            syncYearUI();
            refreshAll();
        });
    }

    if (playBtn) {
        playBtn.addEventListener('click', function () {
            if (state.playing) {
                stopAnimation();
                return;
            }
            state.playing = true;
            playBtn.textContent = '\u23f8';
            playBtn.setAttribute('aria-label', 'Pause timeline animation');
            var span = Math.max(10, MAX_YEAR - MIN_YEAR);
            var stepYears = Math.max(5, Math.round(span / 45));
            state.yearMin = MIN_YEAR;
            state.yearMax = Math.min(MAX_YEAR, MIN_YEAR + stepYears);
            state.includeUndated = false;
            renderLayersMenu();
            syncYearUI();
            refreshAll();

            state.playTimer = setInterval(function () {
                if (state.yearMax >= MAX_YEAR) {
                    stopAnimation();
                    return;
                }
                state.yearMax = Math.min(MAX_YEAR, state.yearMax + stepYears);
                syncYearUI();
                refreshAll();
            }, 320);
        });
    }

    // Live Place & Person Search
    var searchKb = Viz.wireListKeyboard(searchInput, searchResults, {
        itemSelector: 'a.fan-search-item, button.fan-search-item',
        onEscape: function () {
            if (searchResults) searchResults.hidden = true;
            if (searchInput) searchInput.blur();
        },
    });

    function runSearch(q) {
        if (!searchResults) return;
        var term = (q || '').trim().toLowerCase();
        if (searchClear) searchClear.hidden = !term;
        if (!term) {
            searchResults.hidden = true;
            searchResults.innerHTML = '';
            return;
        }
        var personMatches = [];
        for (var pi = 0; pi < ALL_PEOPLE.length; pi++) {
            var per = ALL_PEOPLE[pi];
            if ((per.name || '').toLowerCase().indexOf(term) !== -1) {
                personMatches.push(per);
                if (personMatches.length >= 6) break;
            }
        }

        var matches = [];
        for (var i = 0; i < ALL_PLACES.length; i++) {
            var pl = ALL_PLACES[i];
            if ((pl.name || '').toLowerCase().indexOf(term) !== -1 ||
                (pl.short_name || '').toLowerCase().indexOf(term) !== -1 ||
                (pl.region || '').toLowerCase().indexOf(term) !== -1 ||
                (pl.country || '').toLowerCase().indexOf(term) !== -1) {
                matches.push({ place: pl, label: pl.name, sub: pl.event_count + ' events' });
                if (matches.length >= 12) break;
            }
        }

        searchResults.innerHTML = '';
        if (!personMatches.length && !matches.length) {
            var empty = document.createElement('div');
            empty.className = 'fan-search-empty';
            empty.textContent = 'No matching places or people';
            searchResults.appendChild(empty);
            searchResults.hidden = false;
            return;
        }
        if (personMatches.length) {
            var pHdr = document.createElement('div');
            pHdr.className = 'fan-menu-section-label';
            pHdr.textContent = 'Center Map on Person';
            searchResults.appendChild(pHdr);
            personMatches.forEach(function (per) {
                var a = document.createElement('a');
                a.className = 'fan-search-item th-focus-item';
                a.href = per.map_url;
                a.innerHTML = '<span class="fan-search-name">' + escapeHtml(per.name) + '</span>' +
                    '<span class="fan-search-meta">' + escapeHtml((per.years ? per.years + ' \u00b7 ' : '') + 'Center Ancestor Map') + '</span>';
                searchResults.appendChild(a);
            });
        }
        if (matches.length) {
            if (personMatches.length) {
                var plHdr = document.createElement('div');
                plHdr.className = 'fan-menu-section-label';
                plHdr.textContent = 'Places';
                searchResults.appendChild(plHdr);
            }
            matches.forEach(function (m) {
                var btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'fan-search-item';
                btn.innerHTML = '<span class="fan-search-name">' + escapeHtml(m.label) + '</span>' +
                    '<span class="fan-search-meta">' + escapeHtml(m.sub) + '</span>';
                btn.addEventListener('click', function () {
                    searchResults.hidden = true;
                    focusPlaceById(m.place.id);
                });
                searchResults.appendChild(btn);
            });
        }
        searchResults.hidden = false;
        searchKb.reset(true);
    }

    function focusPlaceById(placeId) {
        var pl = PLACES_BY_ID[String(placeId)];
        if (!pl) return;
        state.selectedPlaceId = pl.id;
        map.setView([pl.lat, pl.lng], Math.max(map.getZoom(), 11), { animate: true });
        refreshAll();
    }

    if (searchInput) {
        searchInput.addEventListener('input', function () { runSearch(searchInput.value); });
        searchInput.addEventListener('focus', function () {
            if (searchInput.value.trim()) runSearch(searchInput.value);
        });
    }
    if (searchClear) {
        searchClear.addEventListener('click', function () {
            searchInput.value = '';
            runSearch('');
            searchInput.focus();
        });
    }
    document.addEventListener('click', function (ev) {
        if (searchResults && !searchResults.contains(ev.target) && ev.target !== searchInput) {
            searchResults.hidden = true;
        }
    });

    // Zoom / Fit / Shuffle / Export / Fullscreen
    if (zoomInBtn) zoomInBtn.addEventListener('click', function () { map.zoomIn(); });
    if (zoomOutBtn) zoomOutBtn.addEventListener('click', function () { map.zoomOut(); });
    if (zoomFitBtn) zoomFitBtn.addEventListener('click', function () { fitToVisiblePlaces(true); });
    if (exportBtn) exportBtn.addEventListener('click', exportMapPng);
    if (shuffleBtn) {
        shuffleBtn.addEventListener('click', function () {
            colorEngine.shuffle();
            state.surnameColorSeed = (state.surnameColorSeed + 3) % SURNAME_PALETTE.length;
            renderSurnameMenu();
            refreshAll();
        });
    }
    Viz.wireFullscreen(fullscreenBtn, stageEl, function () { map.invalidateSize(); });
    Viz.onThemeChange(function () {
        renderSurnameMenu();
        refreshAll();
    });

    // Honor ?surname=<name>[,<name2>] URL deep-link before initial render
    var params = new URLSearchParams(window.location.search);
    var deepSurname = params.get('surname');
    if (deepSurname && ALL_SURNAMES.length) {
        var lowerToExact = {};
        ALL_SURNAMES.forEach(function (s) { lowerToExact[s.name.toLowerCase()] = s.name; });
        var requested = deepSurname.split(',');
        var matchedAny = false;
        requested.forEach(function (raw) {
            var exact = lowerToExact[raw.trim().toLowerCase()];
            if (exact) {
                state.selectedSurnames[exact] = true;
                matchedAny = true;
            }
        });
        if (matchedAny) {
            state.colorMode = 'surname';
            if (colorLabel) colorLabel.textContent = 'By Surname';
        }
    }

    // Initial render
    renderFocusPersonList('');
    renderScopeMenu();
    renderLayersMenu();
    updateSurnameLabel();
    renderSurnameMenu();
    renderEventMenu();
    renderColorMenu();
    updateBasemapMenuUI();
    refreshAll();

    // Honor ?place=<id> deep-link or auto-fit all places
    var deepPlace = params.get('place');
    if (deepPlace && PLACES_BY_ID[deepPlace]) {
        focusPlaceById(deepPlace);
    } else {
        fitToVisiblePlaces(false);
    }
})();
