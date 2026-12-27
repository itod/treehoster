/* Interactive Archival Evidence / Citation Heatmap Controller. */
(function () {
    'use strict';

    var dataEl = document.getElementById('evidence-chart-data');
    if (!dataEl || !window.TreeHosterViz) return;

    var Viz = window.TreeHosterViz;
    var DATA = JSON.parse(dataEl.textContent);

    var viewModeSelect = document.getElementById('ev-view-select');
    var matrixHost = document.getElementById('ev-matrix-host');
    var tilesHost = document.getElementById('ev-tiles-host');
    var legendWrap = document.getElementById('ev-legend');
    var tooltipEl = document.getElementById('ev-tooltip');

    var scopeFilter = document.getElementById('ev-scope-filter');
    var tierFilter = document.getElementById('ev-tier-filter');
    var searchInput = document.getElementById('ev-search-input');
    var queueBody = document.getElementById('ev-queue-tbody');
    var queueCount = document.getElementById('ev-queue-count');
    var focusSearchInput = document.getElementById('ev-focus-search');
    var focusResultsEl = document.getElementById('ev-focus-results');

    var TIER_META = {
        3: { label: 'Transcribed & Translated', short: 'Transcribed + Translated', hs: [148, 42], lightL: 64, darkL: 34 },
        2: { label: 'Transcribed (Original)', short: 'Transcribed', hs: [176, 36], lightL: 74, darkL: 30 },
        1: { label: 'Scan / Citation Only', short: 'Scan / Cited Only', hs: [38, 62], lightL: 76, darkL: 33 },
        0: { label: 'Uncited', short: 'Uncited', hs: [38, 8], lightL: 90, darkL: 21, neutral: true },
    };

    var state = {
        theme: Viz.getTheme(),
        viewMode: 'pedigree', // 'pedigree' | 'tiles'
        selectedTier: 'all',
    };

    function tierColors(tier, theme) {
        var m = TIER_META[tier] || TIER_META[0];
        var fill = Viz.hslCss(Viz.themeHsl(m.hs[0], m.hs[1], m.lightL, theme, Boolean(m.neutral)));
        var stroke = m.neutral
            ? theme.border
            : Viz.hslCss(Viz.themeHsl(m.hs[0], Math.min(68, m.hs[1] + 10), theme.isDark ? 48 : 48, theme, false));
        return { fill: fill, stroke: stroke, label: m.label, short: m.short };
    }

    function renderLegend() {
        if (!legendWrap) return;
        legendWrap.innerHTML = '';
        var s = DATA.summary || {};
        [3, 2, 1, 0].forEach(function (t) {
            var tc = tierColors(t, state.theme);
            var cnt = s['tier_' + t] || 0;
            var btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'viz-ev-legend-btn' + (state.selectedTier === String(t) ? ' is-active' : '');
            var sw = document.createElement('span');
            sw.className = 'fan-legend-swatch';
            sw.style.backgroundColor = tc.fill;
            sw.style.borderColor = tc.stroke;
            btn.appendChild(sw);
            btn.appendChild(document.createTextNode(tc.label + ' (' + cnt + ')'));
            btn.addEventListener('click', function () {
                state.selectedTier = state.selectedTier === String(t) ? 'all' : String(t);
                if (tierFilter) tierFilter.value = state.selectedTier;
                renderLegend();
                renderCurrentHeatmap();
                filterQueue();
            });
            legendWrap.appendChild(btn);
        });
    }

    function renderPedigreeMatrix() {
        if (!matrixHost) return;
        var maxGen = DATA.summary ? DATA.summary.matrix_max_gen : 0;
        var slots = DATA.matrix_slots || {};
        if (!Object.keys(slots).length) {
            matrixHost.innerHTML = '<p class="text-muted">No focus person pedigree available. Switch to All People Tiles view.</p>';
            return;
        }

        var theme = state.theme;
        var svgNS = 'http://www.w3.org/2000/svg';
        var labelW = 68;
        var rowH = 30;
        var rowGap = 6;
        var gridW = 900;
        var totalW = labelW + gridW + 12;
        var totalH = (maxGen + 1) * (rowH + rowGap) + 12;

        var svg = document.createElementNS(svgNS, 'svg');
        svg.setAttribute('viewBox', '0 0 ' + totalW + ' ' + totalH);
        svg.setAttribute('class', 'viz-comp-svg');
        svg.setAttribute('role', 'img');
        svg.setAttribute('aria-label', 'Pedigree Archival Evidence Heatmap');

        for (var gen = 0; gen <= maxGen; gen++) {
            var y = 6 + gen * (rowH + rowGap);
            var slotCount = 1 << gen;
            var startIdx = slotCount;
            var cellW = gridW / slotCount;
            var cellGap = slotCount <= 16 ? 2 : (slotCount <= 64 ? 1 : 0.4);

            var lbl = document.createElementNS(svgNS, 'text');
            lbl.setAttribute('x', '4');
            lbl.setAttribute('y', String(y + rowH / 2 + 4));
            lbl.setAttribute('class', 'viz-comp-gen-label');
            lbl.textContent = gen === 0 ? 'Root' : 'Gen ' + gen;
            svg.appendChild(lbl);

            for (var s = 0; s < slotCount; s++) {
                var idx = startIdx + s;
                var slot = slots[String(idx)];
                var x = labelW + s * cellW;
                var w = Math.max(1.2, cellW - cellGap);

                var rect = document.createElementNS(svgNS, 'rect');
                rect.setAttribute('x', x.toFixed(2));
                rect.setAttribute('y', String(y));
                rect.setAttribute('width', w.toFixed(2));
                rect.setAttribute('height', String(rowH));
                rect.setAttribute('rx', slotCount <= 32 ? '3' : '1');

                if (!slot) {
                    rect.setAttribute('fill', theme.isDark ? 'rgba(255,255,255,0.03)' : 'rgba(120,112,98,0.07)');
                    rect.setAttribute('stroke', theme.isDark ? 'rgba(255,255,255,0.07)' : 'rgba(120,112,98,0.16)');
                    rect.setAttribute('stroke-width', '0.6');
                } else {
                    var tc = tierColors(slot.tier, theme);
                    var dimmed = state.selectedTier !== 'all' && String(slot.tier) !== state.selectedTier;
                    rect.setAttribute('fill', tc.fill);
                    rect.setAttribute('stroke', tc.stroke);
                    rect.setAttribute('stroke-width', slotCount <= 32 ? '1' : '0.5');
                    if (dimmed) rect.setAttribute('opacity', '0.22');
                    rect.style.cursor = slot.url ? 'pointer' : 'default';

                    (function (sd, sIdx, sGen, tierLabel) {
                        rect.addEventListener('mouseenter', function (ev) {
                            if (!tooltipEl) return;
                            var langs = (sd.languages && sd.languages.length) ? ' [' + sd.languages.join(', ').toUpperCase() + ']' : '';
                            var hint = (sIdx > 1 && sd.evidence_url && !sd.private) ? '\nClick: Person Detail \u00b7 Shift-click: Recenter Heatmap' : '';
                            tooltipEl.textContent = '#' + sIdx + ' (Gen ' + sGen + '): ' + sd.name +
                                (sd.years ? ' (' + sd.years + ')' : '') + '\n' +
                                tierLabel + ' \u2014 ' + sd.citation_count + ' citation(s), ' + sd.image_count + ' scan(s), ' + sd.transcription_count + ' transcription(s)' + langs + hint;
                            tooltipEl.style.left = Math.min(window.innerWidth - 300, Math.max(12, ev.clientX + 14)) + 'px';
                            tooltipEl.style.top = Math.max(12, ev.clientY - 58) + 'px';
                            tooltipEl.hidden = false;
                        });
                        rect.addEventListener('mouseleave', function () {
                            if (tooltipEl) tooltipEl.hidden = true;
                        });
                        rect.addEventListener('click', function (ev) {
                            if (sd.private) return;
                            if (ev.shiftKey && sd.evidence_url) {
                                window.location.href = sd.evidence_url;
                            } else if (sd.url) {
                                window.location.href = sd.url;
                            }
                        });
                    })(slot, idx, gen, tc.label);
                }
                svg.appendChild(rect);

                if (slot && gen <= 3) {
                    var txt = document.createElementNS(svgNS, 'text');
                    txt.setAttribute('x', (x + w / 2).toFixed(1));
                    txt.setAttribute('y', String(y + rowH / 2 + 4));
                    txt.setAttribute('text-anchor', 'middle');
                    txt.setAttribute('class', 'viz-comp-cell-text');
                    txt.style.pointerEvents = 'none';
                    var maxC = gen === 0 ? 48 : (gen === 1 ? 34 : (gen === 2 ? 19 : 11));
                    var nm = slot.name.length > maxC ? slot.name.slice(0, maxC - 1) + '\u2026' : slot.name;
                    txt.textContent = nm;
                    svg.appendChild(txt);
                }
            }
        }

        matrixHost.innerHTML = '';
        matrixHost.appendChild(svg);
    }

    function renderTiles() {
        if (!tilesHost) return;
        tilesHost.innerHTML = '';
        var people = DATA.people || [];
        var frag = document.createDocumentFragment();
        people.forEach(function (p) {
            if (state.selectedTier !== 'all' && String(p.tier) !== state.selectedTier) return;
            var tc = tierColors(p.tier, state.theme);
            var a = document.createElement(p.url ? 'a' : 'span');
            if (p.url) a.href = p.url;
            a.className = 'viz-ev-tile';
            a.style.backgroundColor = tc.fill;
            a.style.borderColor = tc.stroke;
            a.title = p.name + (p.years ? ' (' + p.years + ')' : '') + ' — ' + tc.label + ' (' + p.citation_count + ' cite, ' + p.transcription_count + ' trans)';
            var nm = document.createElement('span');
            nm.className = 'viz-ev-tile-name';
            nm.textContent = p.name;
            var meta = document.createElement('span');
            meta.className = 'viz-ev-tile-meta';
            meta.textContent = p.citation_count ? (p.citation_count + 'c' + (p.transcription_count ? ' / ' + p.transcription_count + 't' : '')) : '0';
            a.appendChild(nm);
            a.appendChild(meta);
            frag.appendChild(a);
        });
        tilesHost.appendChild(frag);
    }

    function renderCurrentHeatmap() {
        if (state.viewMode === 'pedigree') {
            if (matrixHost) matrixHost.hidden = false;
            if (tilesHost) tilesHost.hidden = true;
            renderPedigreeMatrix();
        } else {
            if (matrixHost) matrixHost.hidden = true;
            if (tilesHost) tilesHost.hidden = false;
            renderTiles();
        }
    }

    function filterQueue() {
        if (!queueBody) return;
        var sc = scopeFilter ? scopeFilter.value : 'all';
        var trVal = tierFilter ? tierFilter.value : 'all';
        var q = searchInput ? searchInput.value.trim().toLowerCase() : '';
        var rows = queueBody.querySelectorAll('tr[data-ev-tier]');
        var shown = 0;
        rows.forEach(function (tr) {
            var isAnc = tr.getAttribute('data-ev-anc') === '1';
            var tier = tr.getAttribute('data-ev-tier');
            var name = (tr.getAttribute('data-ev-name') || '').toLowerCase();
            var ok = (sc === 'all' || (sc === 'ancestors' && isAnc)) &&
                (trVal === 'all' || tier === trVal) &&
                (!q || name.indexOf(q) !== -1);
            tr.hidden = !ok;
            if (ok) shown += 1;
        });
        if (queueCount) queueCount.textContent = shown + ' shown';
    }

    if (viewModeSelect) viewModeSelect.addEventListener('change', function () {
        state.viewMode = viewModeSelect.value;
        renderCurrentHeatmap();
    });
    if (scopeFilter) scopeFilter.addEventListener('change', filterQueue);
    if (tierFilter) tierFilter.addEventListener('change', function () {
        state.selectedTier = tierFilter.value;
        renderLegend();
        renderCurrentHeatmap();
        filterQueue();
    });
    if (searchInput) searchInput.addEventListener('input', filterQueue);

    // Live "Center on person..." switcher
    var focusKb = Viz.wireListKeyboard(focusSearchInput, focusResultsEl, {
        itemSelector: 'a.fan-search-item',
        onEscape: function () {
            if (focusResultsEl) focusResultsEl.hidden = true;
            if (focusSearchInput) focusSearchInput.blur();
        },
    });

    function renderFocusResults(query) {
        if (!focusResultsEl) return;
        var q = (query || '').trim().toLowerCase();
        if (!q) {
            focusResultsEl.hidden = true;
            focusResultsEl.innerHTML = '';
            focusKb.reset(false);
            return;
        }
        var people = DATA.people || [];
        var matches = [];
        for (var i = 0; i < people.length; i++) {
            var p = people[i];
            if (!p.evidence_url || p.private) continue;
            var hay = ((p.name || '') + ' ' + (p.years || '')).toLowerCase();
            if (hay.indexOf(q) !== -1) {
                matches.push(p);
                if (matches.length >= 12) break;
            }
        }
        focusResultsEl.innerHTML = '';
        if (!matches.length) {
            var empty = document.createElement('div');
            empty.className = 'fan-search-empty';
            empty.textContent = 'No matching people';
            focusResultsEl.appendChild(empty);
            focusResultsEl.hidden = false;
            focusKb.reset(false);
            return;
        }
        matches.forEach(function (p) {
            var a = document.createElement('a');
            a.className = 'fan-search-item';
            a.href = p.evidence_url;
            var nm = document.createElement('span');
            nm.className = 'fan-search-name';
            nm.textContent = p.name;
            var meta = document.createElement('span');
            meta.className = 'fan-search-meta';
            meta.textContent = (p.years ? (p.years + ' \u00b7 ') : '') + p.citation_count + ' cite';
            a.appendChild(nm);
            a.appendChild(meta);
            focusResultsEl.appendChild(a);
        });
        focusResultsEl.hidden = false;
        focusKb.reset(true);
    }

    if (focusSearchInput && focusResultsEl) {
        focusSearchInput.addEventListener('input', function () {
            renderFocusResults(focusSearchInput.value);
        });
        focusSearchInput.addEventListener('focus', function () {
            if (focusSearchInput.value.trim()) renderFocusResults(focusSearchInput.value);
        });
        document.addEventListener('click', function (ev) {
            if (!focusResultsEl.contains(ev.target) && ev.target !== focusSearchInput) {
                focusResultsEl.hidden = true;
            }
        });
    }

    Viz.onThemeChange(function (t) {
        state.theme = t;
        renderLegend();
        renderCurrentHeatmap();
    });

    renderLegend();
    renderCurrentHeatmap();
    filterQueue();
})();
