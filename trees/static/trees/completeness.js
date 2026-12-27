/* Interactive Pedigree Completeness & Collapse ("Implex") Matrix Controller. */
(function () {
    'use strict';

    var dataEl = document.getElementById('completeness-chart-data');
    if (!dataEl || !window.TreeHosterViz) return;

    var Viz = window.TreeHosterViz;
    var DATA = JSON.parse(dataEl.textContent);

    var matrixHost = document.getElementById('comp-matrix-svg-host');
    var colorSelect = document.getElementById('comp-color-select');
    var legendWrap = document.getElementById('comp-matrix-legend');
    var highlightBar = document.getElementById('comp-highlight-bar');
    var highlightText = document.getElementById('comp-highlight-text');
    var highlightClear = document.getElementById('comp-highlight-clear');
    var tooltipEl = document.getElementById('comp-tooltip');
    var brickGenFilter = document.getElementById('comp-brick-gen');
    var brickSideFilter = document.getElementById('comp-brick-side');
    var brickSearch = document.getElementById('comp-brick-search');
    var brickBody = document.getElementById('comp-brick-tbody');
    var brickCount = document.getElementById('comp-brick-count');

    var colorEngine = Viz.createColorEngine(DATA.tag_groups, DATA.tags);

    var state = {
        theme: Viz.getTheme(),
        colorMode: 'status', // 'status' | 'group:<id>'
        pinnedPersonId: null,
        hoveredPersonId: null,
    };

    // Populate matrix color mode selector
    if (colorSelect) {
        (DATA.tag_groups || []).forEach(function (g) {
            var opt = document.createElement('option');
            opt.value = 'group:' + g.id;
            opt.textContent = 'By ' + g.name;
            colorSelect.appendChild(opt);
        });
        colorSelect.addEventListener('change', function () {
            state.colorMode = colorSelect.value;
            renderMatrix();
        });
    }

    function activeHighlightId() {
        return state.hoveredPersonId != null ? state.hoveredPersonId : state.pinnedPersonId;
    }

    function syncCollapseRowHighlights() {
        var activeId = activeHighlightId();
        var rows = document.querySelectorAll('[data-collapse-person-id]');
        rows.forEach(function (tr) {
            var pid = Number(tr.getAttribute('data-collapse-person-id'));
            tr.classList.toggle('is-highlighted', activeId != null && pid === activeId);
        });

        if (highlightBar && highlightText) {
            if (state.pinnedPersonId != null) {
                var match = (DATA.collapse_people || []).find(function (c) { return c.id === state.pinnedPersonId; });
                if (match) {
                    var slotDesc = match.slots.map(function (s) { return 'Gen ' + s.level + ' #' + s.index; }).join(', ');
                    highlightText.textContent = 'Highlighting ' + match.name + ' (' + match.count + ' slots: ' + slotDesc + ')';
                    highlightBar.hidden = false;
                } else {
                    highlightBar.hidden = true;
                }
            } else {
                highlightBar.hidden = true;
            }
        }
    }

    function renderMatrix() {
        if (!matrixHost) return;
        var maxGen = DATA.summary ? DATA.summary.matrix_max_gen : 0;
        if (!maxGen) {
            matrixHost.innerHTML = '<p class="text-muted">No ancestor generations available to display.</p>';
            return;
        }

        var theme = state.theme;
        var svgNS = 'http://www.w3.org/2000/svg';
        var labelW = 68;
        var rowH = 30;
        var rowGap = 6;
        var gridW = 900;
        var totalW = labelW + gridW + 12;
        var totalH = maxGen * (rowH + rowGap) + 12;

        var svg = document.createElementNS(svgNS, 'svg');
        svg.setAttribute('viewBox', '0 0 ' + totalW + ' ' + totalH);
        svg.setAttribute('class', 'viz-comp-svg');
        svg.setAttribute('role', 'img');
        svg.setAttribute('aria-label', 'Ahnentafel Pedigree Completeness Matrix');

        var activeId = activeHighlightId();
        var legendCounts = {};
        var slots = DATA.matrix_slots || {};

        var cellRecords = [];
        function applyCellHighlights() {
            var aid = activeHighlightId();
            cellRecords.forEach(function (rec) {
                var isHi = Boolean(rec.personId != null && aid != null && rec.personId === aid);
                var isDim = Boolean(aid != null && (rec.personId == null || rec.personId !== aid));
                rec.el.setAttribute('stroke', isHi ? theme.focusStroke : rec.baseStroke);
                rec.el.setAttribute('stroke-width', isHi ? '2.4' : rec.baseStrokeW);
                rec.el.setAttribute('opacity', isDim ? '0.28' : '1');
            });
        }

        for (var gen = 1; gen <= maxGen; gen++) {
            var y = 6 + (gen - 1) * (rowH + rowGap);
            var slotCount = 1 << gen;
            var startIdx = slotCount;
            var cellW = gridW / slotCount;
            var cellGap = slotCount <= 16 ? 2 : (slotCount <= 64 ? 1 : 0.4);

            // Row label
            var lbl = document.createElementNS(svgNS, 'text');
            lbl.setAttribute('x', '4');
            lbl.setAttribute('y', String(y + rowH / 2 + 4));
            lbl.setAttribute('class', 'viz-comp-gen-label');
            lbl.textContent = 'Gen ' + gen;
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

                var fillColor, strokeColor;
                if (!slot) {
                    fillColor = theme.isDark ? 'rgba(255,255,255,0.04)' : 'rgba(120,112,98,0.09)';
                    strokeColor = theme.isDark ? 'rgba(255,255,255,0.08)' : 'rgba(120,112,98,0.18)';
                } else if (state.colorMode === 'status') {
                    if (slot.is_repeat) {
                        fillColor = Viz.hslCss(Viz.themeHsl(24, 58, 72, theme, false));
                        strokeColor = theme.collapseStroke;
                    } else {
                        fillColor = Viz.hslCss(Viz.themeHsl(136, 28, 78, theme, false));
                        strokeColor = Viz.hslCss(Viz.themeHsl(136, 32, theme.isDark ? 44 : 56, theme, false));
                    }
                } else {
                    var col = colorEngine.fillForPerson(slot, state.colorMode, theme, { lightness: 80 });
                    fillColor = col.fill;
                    strokeColor = col.stroke;
                    if (col.key && col.label) {
                        if (!legendCounts[col.key]) legendCounts[col.key] = { key: col.key, label: col.label, fill: col.fill, stroke: col.stroke, count: 0 };
                        legendCounts[col.key].count += 1;
                    }
                }

                var baseSW = slotCount <= 32 ? '1' : '0.5';
                rect.setAttribute('fill', fillColor);
                rect.setAttribute('stroke', strokeColor);
                rect.setAttribute('stroke-width', baseSW);
                cellRecords.push({ el: rect, personId: slot ? slot.id : null, baseStroke: strokeColor, baseStrokeW: baseSW });

                if (slot) {
                    rect.style.cursor = 'pointer';
                    (function (slotData, slotIndex, slotGen) {
                        rect.addEventListener('mouseenter', function (ev) {
                            if (slotData.is_repeat && slotData.id != null) {
                                state.hoveredPersonId = slotData.id;
                                applyCellHighlights();
                                syncCollapseRowHighlights();
                            }
                            if (tooltipEl) {
                                tooltipEl.textContent = '#' + slotIndex + ' (Gen ' + slotGen + '): ' + slotData.name +
                                    (slotData.years ? ' (' + slotData.years + ')' : '') +
                                    (slotData.is_repeat ? ' \u2014 Pedigree Collapse (' + slotData.repeat_count + 'x)' : '');
                                tooltipEl.style.left = Math.min(window.innerWidth - 280, Math.max(12, ev.clientX + 14)) + 'px';
                                tooltipEl.style.top = Math.max(12, ev.clientY - 36) + 'px';
                                tooltipEl.hidden = false;
                            }
                        });
                        rect.addEventListener('mousemove', function (ev) {
                            if (tooltipEl && !tooltipEl.hidden) {
                                tooltipEl.style.left = Math.min(window.innerWidth - 280, Math.max(12, ev.clientX + 14)) + 'px';
                                tooltipEl.style.top = Math.max(12, ev.clientY - 36) + 'px';
                            }
                        });
                        rect.addEventListener('mouseleave', function () {
                            if (tooltipEl) tooltipEl.hidden = true;
                            if (state.hoveredPersonId !== null) {
                                state.hoveredPersonId = null;
                                applyCellHighlights();
                                syncCollapseRowHighlights();
                            }
                        });
                        rect.addEventListener('click', function () {
                            if (slotData.is_repeat && slotData.id != null) {
                                state.pinnedPersonId = state.pinnedPersonId === slotData.id ? null : slotData.id;
                                applyCellHighlights();
                                syncCollapseRowHighlights();
                            } else if (slotData.url && !slotData.private) {
                                window.location.href = slotData.url;
                            }
                        });
                    })(slot, idx, gen);
                }

                svg.appendChild(rect);

                // Inline text labels for early generations (Gen 1..3)
                if (slot && gen <= 3) {
                    var txt = document.createElementNS(svgNS, 'text');
                    txt.setAttribute('x', (x + w / 2).toFixed(1));
                    txt.setAttribute('y', String(y + rowH / 2 + 4));
                    txt.setAttribute('text-anchor', 'middle');
                    txt.setAttribute('class', 'viz-comp-cell-text');
                    txt.style.pointerEvents = 'none';
                    var maxChars = gen === 1 ? 38 : (gen === 2 ? 20 : 11);
                    var shortName = slot.name.length > maxChars ? slot.name.slice(0, maxChars - 1) + '\u2026' : slot.name;
                    txt.textContent = shortName;
                    svg.appendChild(txt);
                }
            }
        }
        applyCellHighlights();

        matrixHost.innerHTML = '';
        matrixHost.appendChild(svg);
        renderMatrixLegend(legendCounts, theme);
    }

    function renderMatrixLegend(legendCounts, theme) {
        if (!legendWrap) return;
        legendWrap.innerHTML = '';
        var items = [];
        if (state.colorMode === 'status') {
            items = [
                { label: 'Known Ancestor', fill: Viz.hslCss(Viz.themeHsl(136, 28, 78, theme, false)), stroke: Viz.hslCss(Viz.themeHsl(136, 32, theme.isDark ? 44 : 56, theme, false)) },
                { label: 'Repeated (Pedigree Collapse)', fill: Viz.hslCss(Viz.themeHsl(24, 58, 72, theme, false)), stroke: theme.collapseStroke },
                { label: 'Unknown Slot', fill: theme.isDark ? 'rgba(255,255,255,0.04)' : 'rgba(120,112,98,0.09)', stroke: theme.border },
            ];
        } else {
            items = Object.keys(legendCounts).map(function (k) { return legendCounts[k]; });
            items.sort(function (a, b) { return (b.count - a.count) || a.label.localeCompare(b.label); });
        }
        items.forEach(function (it) {
            var span = document.createElement('span');
            span.className = 'viz-comp-legend-pill';
            var sw = document.createElement('span');
            sw.className = 'fan-legend-swatch';
            sw.style.backgroundColor = it.fill;
            sw.style.borderColor = it.stroke;
            span.appendChild(sw);
            span.appendChild(document.createTextNode(it.label + (it.count != null ? ' (' + it.count + ')' : '')));
            legendWrap.appendChild(span);
        });
    }

    // Wire Pedigree Collapse table highlight buttons
    document.querySelectorAll('[data-highlight-person-id]').forEach(function (btn) {
        btn.addEventListener('click', function () {
            var pid = Number(btn.getAttribute('data-highlight-person-id'));
            state.pinnedPersonId = state.pinnedPersonId === pid ? null : pid;
            renderMatrix();
            syncCollapseRowHighlights();
            if (matrixHost && state.pinnedPersonId != null) {
                matrixHost.scrollIntoView({ behavior: 'smooth', block: 'center' });
            }
        });
    });

    if (highlightClear) {
        highlightClear.addEventListener('click', function () {
            state.pinnedPersonId = null;
            renderMatrix();
            syncCollapseRowHighlights();
        });
    }

    // Brick Walls table filtering
    function filterBrickWalls() {
        if (!brickBody) return;
        var genVal = brickGenFilter ? brickGenFilter.value : 'all';
        var sideVal = brickSideFilter ? brickSideFilter.value : 'all';
        var q = brickSearch ? brickSearch.value.trim().toLowerCase() : '';
        var rows = brickBody.querySelectorAll('tr[data-brick-gen]');
        var shown = 0;
        rows.forEach(function (tr) {
            var rGen = tr.getAttribute('data-brick-gen');
            var rSide = tr.getAttribute('data-brick-side');
            var rName = (tr.getAttribute('data-brick-name') || '').toLowerCase();
            var ok = (genVal === 'all' || rGen === genVal) &&
                     (sideVal === 'all' || rSide === sideVal) &&
                     (!q || rName.indexOf(q) !== -1);
            tr.hidden = !ok;
            if (ok) shown += 1;
        });
        if (brickCount) brickCount.textContent = shown + ' shown';
    }

    if (brickGenFilter) brickGenFilter.addEventListener('change', filterBrickWalls);
    if (brickSideFilter) brickSideFilter.addEventListener('change', filterBrickWalls);
    if (brickSearch) brickSearch.addEventListener('input', filterBrickWalls);

    Viz.onThemeChange(function (t) {
        state.theme = t;
        renderMatrix();
    });

    renderMatrix();
    syncCollapseRowHighlights();
    filterBrickWalls();
})();
