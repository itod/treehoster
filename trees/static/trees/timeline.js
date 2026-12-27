/* Interactive Generational Lifespan Timeline ("Gantt Chart of Lives"). */
(function () {
    'use strict';

    var dataEl = document.getElementById('timeline-chart-data');
    if (!dataEl || !window.TreeHosterViz) return;

    var Viz = window.TreeHosterViz;
    var DATA = JSON.parse(dataEl.textContent);

    var scrollWrap = document.getElementById('tl-scroll-wrap');
    var axisCanvas = document.getElementById('tl-axis-canvas');
    var bodyCanvas = document.getElementById('tl-body-canvas');
    var axisCtx = axisCanvas.getContext('2d');
    var bodyCtx = bodyCanvas.getContext('2d');
    var tooltipEl = document.getElementById('tl-tooltip');
    var countBadge = document.getElementById('tl-count-badge');

    var scopeSelect = document.getElementById('tl-scope-select');
    var sortSelect = document.getElementById('tl-sort-select');
    var bandsToggle = document.getElementById('tl-bands-toggle');
    var colorBtn = document.getElementById('tl-color-btn');
    var colorLabel = document.getElementById('tl-color-label');
    var colorMenu = document.getElementById('tl-color-menu');
    var legendEl = document.getElementById('tl-legend');
    var legendTitle = document.getElementById('tl-legend-title');
    var legendList = document.getElementById('tl-legend-list');
    var shuffleBtn = document.getElementById('tl-shuffle-colors');
    var searchInput = document.getElementById('tl-search-input');
    var zoomInBtn = document.getElementById('tl-zoom-in');
    var zoomOutBtn = document.getElementById('tl-zoom-out');
    var zoomFitBtn = document.getElementById('tl-zoom-fit');
    var exportBtn = document.getElementById('tl-export-btn');

    // Generic historical reference milestones (toggleable on/off)
    var HISTORICAL_BANDS = [
        { start: 1789, end: 1799, label: 'French Rev.' },
        { start: 1848, end: 1849, label: '1848' },
        { start: 1861, end: 1865, label: 'US Civil War' },
        { start: 1870, end: 1871, label: '1870–71' },
        { start: 1914, end: 1918, label: 'WWI' },
        { start: 1939, end: 1945, label: 'WWII' },
    ];

    var LABEL_COL_W = 220;
    var ROW_H = 28;
    var GROUP_HDR_H = 26;
    var AXIS_H = 44;
    var RIGHT_PAD = 36;

    var hasAncestors = (DATA.people || []).some(function (p) { return p.is_ancestor; });

    var state = {
        theme: Viz.getTheme(),
        scope: hasAncestors ? 'ancestors' : 'all',
        sortBy: hasAncestors ? 'generation' : 'birth',
        colorMode: hasAncestors ? 'quadrant' : 'gender',
        showBands: true,
        searchQuery: '',
        pxPerYear: 4.5,
        minYear: 1700,
        maxYear: 2000,
        rows: [], // { type: 'header'|'person', y, h, label?, person? }
        totalHeight: 300,
        totalWidth: 1000,
        hoverRow: null,
        hoverYear: null,
        hoverX: null,
    };

    if (scopeSelect) {
        scopeSelect.value = state.scope;
        if (!hasAncestors) {
            var ancOpt = scopeSelect.querySelector('option[value="ancestors"]');
            if (ancOpt) ancOpt.disabled = true;
        }
    }
    if (sortSelect) sortSelect.value = state.sortBy;
    if (colorLabel) colorLabel.textContent = state.colorMode === 'quadrant' ? 'By Lineage Branch' : 'By Gender';

    var colorEngine = Viz.createColorEngine(DATA.tag_groups, DATA.tags);
    var popovers = Viz.wirePopovers([{ btn: colorBtn, menu: colorMenu }]);

    var BASE_COLOR_OPTIONS = [
        { value: 'quadrant', label: 'By Lineage Branch' },
        { value: 'generation', label: 'By Generation' },
        { value: 'gender', label: 'By Gender' },
    ];

    function refreshColorMenu() {
        colorEngine.populateColorMenu(colorMenu, BASE_COLOR_OPTIONS, state.colorMode, function (val, lbl) {
            state.colorMode = val;
            if (colorLabel) colorLabel.textContent = lbl;
            popovers.closeAll(null);
            refreshColorMenu();
            render();
        });
    }

    function filteredPeople() {
        var q = state.searchQuery.trim().toLowerCase();
        return (DATA.people || []).filter(function (p) {
            if (state.scope === 'ancestors' && !p.is_ancestor) return false;
            if (q) {
                var hay = ((p.name || '') + ' ' + (p.years || '')).toLowerCase();
                if (hay.indexOf(q) === -1) return false;
            }
            return true;
        });
    }

    function buildRows() {
        var list = filteredPeople();
        var rows = [];
        var y = 8;

        var minY = Infinity;
        var maxY = -Infinity;
        list.forEach(function (p) {
            if (p.start_year < minY) minY = p.start_year;
            if (p.end_year > maxY) maxY = p.end_year;
        });
        if (!isFinite(minY)) {
            minY = DATA.min_year || 1700;
            maxY = DATA.max_year || 2000;
        }
        state.minYear = Math.floor((minY - 10) / 10) * 10;
        state.maxYear = Math.ceil((maxY + 10) / 10) * 10;
        if (state.maxYear - state.minYear < 40) state.maxYear = state.minYear + 40;

        if (state.sortBy === 'generation') {
            var groups = {};
            var genKeys = [];
            list.forEach(function (p) {
                var key = p.level != null ? String(p.level) : 'other';
                if (!groups[key]) {
                    groups[key] = [];
                    genKeys.push(key);
                }
                groups[key].push(p);
            });
            genKeys.sort(function (a, b) {
                if (a === 'other') return 1;
                if (b === 'other') return -1;
                return Number(a) - Number(b);
            });
            genKeys.forEach(function (gk) {
                var hdrLabel = gk === 'other'
                    ? 'Other Relatives'
                    : (gk === '0' ? 'Generation 0 (Focus)' : 'Generation ' + gk);
                rows.push({ type: 'header', y: y, h: GROUP_HDR_H, label: hdrLabel + ' (' + groups[gk].length + ')' });
                y += GROUP_HDR_H;
                groups[gk].sort(function (a, b) {
                    return (a.index != null && b.index != null ? a.index - b.index : 0) || (a.start_year - b.start_year);
                });
                groups[gk].forEach(function (p) {
                    rows.push({ type: 'person', y: y, h: ROW_H, person: p });
                    y += ROW_H;
                });
            });
        } else if (state.sortBy === 'surname') {
            var sGroups = {};
            var sKeys = [];
            list.forEach(function (p) {
                var fam = (p.family || 'Unknown').trim() || 'Unknown';
                if (!sGroups[fam]) {
                    sGroups[fam] = [];
                    sKeys.push(fam);
                }
                sGroups[fam].push(p);
            });
            sKeys.sort(function (a, b) { return a.localeCompare(b); });
            sKeys.forEach(function (sk) {
                rows.push({ type: 'header', y: y, h: GROUP_HDR_H, label: sk + ' (' + sGroups[sk].length + ')' });
                y += GROUP_HDR_H;
                sGroups[sk].sort(function (a, b) { return a.start_year - b.start_year; });
                sGroups[sk].forEach(function (p) {
                    rows.push({ type: 'person', y: y, h: ROW_H, person: p });
                    y += ROW_H;
                });
            });
        } else {
            list.sort(function (a, b) { return (a.start_year - b.start_year) || (a.name || '').localeCompare(b.name || ''); });
            list.forEach(function (p) {
                rows.push({ type: 'person', y: y, h: ROW_H, person: p });
                y += ROW_H;
            });
        }

        state.rows = rows;
        state.totalHeight = Math.max(220, y + 20);
        if (countBadge) {
            countBadge.textContent = list.length + ' ' + (list.length === 1 ? 'person' : 'people');
        }
    }

    function fitHorizontal() {
        var availW = Math.max(400, (scrollWrap ? scrollWrap.clientWidth : 900) - LABEL_COL_W - RIGHT_PAD);
        var span = Math.max(40, state.maxYear - state.minYear);
        state.pxPerYear = Math.max(1.6, Math.min(14, availW / span));
        resizeAndRender();
    }

    function yearToX(yr) {
        return LABEL_COL_W + (yr - state.minYear) * state.pxPerYear;
    }

    function xToYear(x) {
        return state.minYear + (x - LABEL_COL_W) / state.pxPerYear;
    }

    function resizeAndRender() {
        var span = Math.max(40, state.maxYear - state.minYear);
        var minW = scrollWrap ? scrollWrap.clientWidth : 900;
        state.totalWidth = Math.max(minW, Math.round(LABEL_COL_W + span * state.pxPerYear + RIGHT_PAD));
        var dpr = Math.min(window.devicePixelRatio || 1, 2);

        axisCanvas.width = Math.round(state.totalWidth * dpr);
        axisCanvas.height = Math.round(AXIS_H * dpr);
        axisCanvas.style.width = state.totalWidth + 'px';
        axisCanvas.style.height = AXIS_H + 'px';
        axisCtx.setTransform(dpr, 0, 0, dpr, 0, 0);

        bodyCanvas.width = Math.round(state.totalWidth * dpr);
        bodyCanvas.height = Math.round(state.totalHeight * dpr);
        bodyCanvas.style.width = state.totalWidth + 'px';
        bodyCanvas.style.height = state.totalHeight + 'px';
        bodyCtx.setTransform(dpr, 0, 0, dpr, 0, 0);

        render();
    }

    function tickStep() {
        if (state.pxPerYear >= 9) return 5;
        if (state.pxPerYear >= 4) return 10;
        if (state.pxPerYear >= 2) return 20;
        return 50;
    }

    function getAccentBlue(theme) {
        if (window.getComputedStyle && document.documentElement) {
            var cssVal = window.getComputedStyle(document.documentElement).getPropertyValue('--accent');
            if (cssVal && cssVal.trim()) return cssVal.trim();
        }
        return theme && theme.isDark ? '#5e95c6' : '#23527c';
    }

    function countAliveAt(yr) {
        if (yr == null) return 0;
        var count = 0;
        for (var i = 0; i < state.rows.length; i++) {
            var r = state.rows[i];
            if (r.type === 'person' && yr >= r.person.start_year && yr <= r.person.end_year) {
                count += 1;
            }
        }
        return count;
    }

    function formatAgeAtYear(person, hoverYr) {
        if (!person || hoverYr == null) return null;
        var yr = Math.round(hoverYr);
        if (yr < person.start_year) {
            return 'not yet born';
        }
        if (yr > person.end_year) {
            return 'deceased';
        }
        var age = Math.max(0, yr - person.start_year);
        return (person.start_estimated ? '~age ' : 'age ') + age;
    }

    function formatEventLabel(typeCode) {
        var map = {
            birth: 'Birth',
            baptism: 'Baptism',
            christening: 'Christening',
            marriage: 'Marriage',
            arrival: 'Arrival',
            departure: 'Departure',
            immigration: 'Immigration',
            emigration: 'Emigration',
            residence: 'Residence',
            death: 'Death',
            burial: 'Burial',
        };
        if (map[typeCode]) return map[typeCode];
        var s = String(typeCode || 'Event');
        return s.charAt(0).toUpperCase() + s.slice(1);
    }

    function updateHoverCard(clientX, clientY) {
        if (!tooltipEl) return;
        var hitRow = state.hoverRow;
        var hasYear = state.hoverYear != null;

        if (!hitRow && !hasYear) {
            tooltipEl.hidden = true;
            return;
        }

        tooltipEl.textContent = '';

        // 1. Floating blue capsule (year, living count, hovered person's age at cursor)
        if (hasYear) {
            var capsule = document.createElement('div');
            capsule.className = 'tl-tip-capsule';

            var yrInt = Math.round(state.hoverYear);
            var aliveCount = countAliveAt(state.hoverYear);

            var yrSpan = document.createElement('span');
            yrSpan.className = 'tl-tip-year';
            yrSpan.textContent = String(yrInt);
            capsule.appendChild(yrSpan);

            var sep1 = document.createElement('span');
            sep1.className = 'tl-tip-sep';
            sep1.setAttribute('aria-hidden', 'true');
            sep1.textContent = '\u00b7';
            capsule.appendChild(sep1);

            var aliveSpan = document.createElement('span');
            aliveSpan.className = 'tl-tip-alive';
            aliveSpan.textContent = aliveCount + ' alive';
            capsule.appendChild(aliveSpan);

            if (hitRow && hitRow.person) {
                var ageText = formatAgeAtYear(hitRow.person, state.hoverYear);
                if (ageText) {
                    var sep2 = document.createElement('span');
                    sep2.className = 'tl-tip-sep';
                    sep2.setAttribute('aria-hidden', 'true');
                    sep2.textContent = '\u00b7';
                    capsule.appendChild(sep2);

                    var ageSpan = document.createElement('span');
                    ageSpan.className = 'tl-tip-age';
                    ageSpan.textContent = ageText;
                    capsule.appendChild(ageSpan);
                }
            }

            tooltipEl.appendChild(capsule);
        }

        // 2. Structured person details card
        if (hitRow && hitRow.person) {
            var p = hitRow.person;
            var body = document.createElement('div');
            body.className = 'tl-tip-person';

            var head = document.createElement('div');
            head.className = 'tl-tip-head';

            var nameEl = document.createElement('div');
            nameEl.className = 'tl-tip-name';
            nameEl.textContent = p.name || 'Unknown';
            head.appendChild(nameEl);

            var metaParts = [];
            if (p.years) metaParts.push(p.years);
            if (p.level != null) {
                metaParts.push(p.level === 0 ? 'Focus (Gen 0)' : 'Gen ' + p.level);
            }
            if (metaParts.length) {
                var metaEl = document.createElement('div');
                metaEl.className = 'tl-tip-meta';
                metaEl.textContent = metaParts.join(' \u00b7 ');
                head.appendChild(metaEl);
            }
            body.appendChild(head);

            if (p.start_estimated || p.end_estimated) {
                var noteEl = document.createElement('div');
                noteEl.className = 'tl-tip-note';
                noteEl.textContent = 'Dashed bar indicates estimated birth or death year';
                body.appendChild(noteEl);
            }

            var events = (p.events || []).slice(0, 6);
            if (events.length) {
                var listEl = document.createElement('ul');
                listEl.className = 'tl-tip-events';

                events.forEach(function (ev) {
                    var li = document.createElement('li');
                    li.className = 'tl-tip-event';

                    var badge = document.createElement('span');
                    badge.className = 'tl-tip-ev-badge';
                    if (ev.type === 'marriage') {
                        badge.classList.add('is-marriage');
                    } else if (ev.type === 'arrival' || ev.type === 'departure') {
                        badge.classList.add('is-migration');
                    }
                    badge.textContent = formatEventLabel(ev.type);
                    li.appendChild(badge);

                    var detail = document.createElement('div');
                    detail.className = 'tl-tip-ev-detail';

                    var dateSpan = document.createElement('span');
                    dateSpan.className = 'tl-tip-ev-date';
                    dateSpan.textContent = ev.date_text || String(ev.year || '');
                    detail.appendChild(dateSpan);

                    if (ev.location) {
                        var locSpan = document.createElement('span');
                        locSpan.className = 'tl-tip-ev-loc';
                        locSpan.textContent = ev.location;
                        detail.appendChild(locSpan);
                    }

                    li.appendChild(detail);
                    listEl.appendChild(li);
                });

                body.appendChild(listEl);
            }

            tooltipEl.appendChild(body);
        }

        tooltipEl.classList.toggle('is-capsule-only', !hitRow);
        tooltipEl.hidden = false;

        // Position near cursor with smart edge-flipping so card never clips off-screen
        var pad = 12;
        var offsetX = 16;
        var offsetY = 14;
        var cardW = tooltipEl.offsetWidth || 280;
        var cardH = tooltipEl.offsetHeight || 90;

        var left = clientX + offsetX;
        if (left + cardW + pad > window.innerWidth) {
            left = clientX - cardW - offsetX;
        }
        left = Math.max(pad, Math.min(window.innerWidth - cardW - pad, left));

        var top = clientY + offsetY;
        if (top + cardH + pad > window.innerHeight) {
            top = clientY - cardH - offsetY;
        }
        top = Math.max(pad, Math.min(window.innerHeight - cardH - pad, top));

        tooltipEl.style.left = Math.round(left) + 'px';
        tooltipEl.style.top = Math.round(top) + 'px';
    }

    function drawAxis(ctxTarget, theme) {
        ctxTarget.save();
        ctxTarget.fillStyle = theme.surface;
        ctxTarget.fillRect(0, 0, state.totalWidth, AXIS_H);

        // Historical band header labels (collision-avoidant left-to-right placement)
        if (state.showBands) {
            ctxTarget.font = '600 10px -apple-system, BlinkMacSystemFont, sans-serif';
            ctxTarget.textAlign = 'center';
            ctxTarget.textBaseline = 'middle';
            var lastLabelRightX = LABEL_COL_W + 4;
            HISTORICAL_BANDS.forEach(function (band) {
                if (band.end < state.minYear || band.start > state.maxYear) return;
                var x1 = yearToX(Math.max(band.start, state.minYear));
                var x2 = yearToX(Math.min(band.end, state.maxYear));
                var bw = Math.max(4, x2 - x1);
                ctxTarget.fillStyle = theme.bandFill;
                ctxTarget.fillRect(x1, 0, bw, AXIS_H);
                if (state.pxPerYear >= 1.4) {
                    var cx = x1 + bw / 2;
                    var textW = ctxTarget.measureText(band.label).width;
                    var leftEdge = cx - textW / 2;
                    if (leftEdge >= lastLabelRightX + 8) {
                        ctxTarget.fillStyle = theme.bandText;
                        ctxTarget.fillText(band.label, cx, 12);
                        lastLabelRightX = cx + textW / 2;
                    }
                }
            });
        }

        // Left header cell
        ctxTarget.fillStyle = theme.surface;
        ctxTarget.fillRect(0, 0, LABEL_COL_W, AXIS_H);
        ctxTarget.font = '600 11.5px -apple-system, BlinkMacSystemFont, sans-serif';
        ctxTarget.fillStyle = theme.textMuted;
        ctxTarget.textAlign = 'left';
        ctxTarget.textBaseline = 'middle';
        ctxTarget.fillText('PERSON', 14, AXIS_H / 2 + 4);

        // Year ticks
        var step = tickStep();
        var startTick = Math.ceil(state.minYear / step) * step;
        ctxTarget.font = '600 11px -apple-system, BlinkMacSystemFont, sans-serif';
        ctxTarget.textAlign = 'center';
        ctxTarget.textBaseline = 'bottom';
        for (var yr = startTick; yr <= state.maxYear; yr += step) {
            var x = yearToX(yr);
            ctxTarget.strokeStyle = yr % 50 === 0 ? theme.gridMajor : theme.gridLine;
            ctxTarget.lineWidth = 1;
            ctxTarget.beginPath();
            ctxTarget.moveTo(x, AXIS_H - 8);
            ctxTarget.lineTo(x, AXIS_H);
            ctxTarget.stroke();
            ctxTarget.fillStyle = theme.textMuted;
            ctxTarget.fillText(String(yr), x, AXIS_H - 10);
        }

        // Crosshair marker on axis
        if (state.hoverYear != null && state.hoverX != null && state.hoverX >= LABEL_COL_W) {
            ctxTarget.strokeStyle = getAccentBlue(theme);
            ctxTarget.lineWidth = 1.5;
            ctxTarget.beginPath();
            ctxTarget.moveTo(state.hoverX, 0);
            ctxTarget.lineTo(state.hoverX, AXIS_H);
            ctxTarget.stroke();
        }

        // Bottom border
        ctxTarget.strokeStyle = theme.border;
        ctxTarget.lineWidth = 1;
        ctxTarget.beginPath();
        ctxTarget.moveTo(0, AXIS_H - 0.5);
        ctxTarget.lineTo(state.totalWidth, AXIS_H - 0.5);
        ctxTarget.stroke();
        ctxTarget.restore();
    }

    function drawBody(ctxTarget, theme) {
        ctxTarget.save();
        ctxTarget.fillStyle = theme.bg;
        ctxTarget.fillRect(0, 0, state.totalWidth, state.totalHeight);

        // Vertical historical bands
        if (state.showBands) {
            HISTORICAL_BANDS.forEach(function (band) {
                if (band.end < state.minYear || band.start > state.maxYear) return;
                var x1 = yearToX(Math.max(band.start, state.minYear));
                var x2 = yearToX(Math.min(band.end, state.maxYear));
                ctxTarget.fillStyle = theme.bandFill;
                ctxTarget.fillRect(x1, 0, Math.max(4, x2 - x1), state.totalHeight);
            });
        }

        // Vertical year gridlines
        var step = tickStep();
        var startTick = Math.ceil(state.minYear / step) * step;
        for (var yr = startTick; yr <= state.maxYear; yr += step) {
            var gx = yearToX(yr);
            ctxTarget.strokeStyle = yr % 50 === 0 ? theme.gridMajor : theme.gridLine;
            ctxTarget.lineWidth = 1;
            ctxTarget.beginPath();
            ctxTarget.moveTo(gx, 0);
            ctxTarget.lineTo(gx, state.totalHeight);
            ctxTarget.stroke();
        }

        // Divider after label column
        ctxTarget.strokeStyle = theme.border;
        ctxTarget.lineWidth = 1;
        ctxTarget.beginPath();
        ctxTarget.moveTo(LABEL_COL_W - 0.5, 0);
        ctxTarget.lineTo(LABEL_COL_W - 0.5, state.totalHeight);
        ctxTarget.stroke();

        var legendCounts = {};
        var accentBlue = getAccentBlue(theme);

        state.rows.forEach(function (row) {
            if (row.type === 'header') {
                ctxTarget.fillStyle = theme.surfaceHover;
                ctxTarget.fillRect(0, row.y, state.totalWidth, row.h);
                ctxTarget.font = '700 11px -apple-system, BlinkMacSystemFont, sans-serif';
                ctxTarget.fillStyle = theme.textMuted;
                ctxTarget.textAlign = 'left';
                ctxTarget.textBaseline = 'middle';
                ctxTarget.fillText(row.label.toUpperCase(), 14, row.y + row.h / 2);
                return;
            }

            var p = row.person;
            var col = colorEngine.fillForPerson(p, state.colorMode, theme, { lightness: 80 });
            if (col.key && col.label) {
                if (!legendCounts[col.key]) legendCounts[col.key] = { key: col.key, label: col.label, fill: col.fill, stroke: col.stroke, count: 0 };
                legendCounts[col.key].count += 1;
            }

            var isHover = state.hoverRow === row;
            var isAliveAtHover = state.hoverYear != null && state.hoverYear >= p.start_year && state.hoverYear <= p.end_year;

            if (isHover) {
                ctxTarget.fillStyle = theme.surfaceHover;
                ctxTarget.fillRect(0, row.y, state.totalWidth, row.h);
            }

            // Person label in left column
            ctxTarget.font = isHover ? '600 12px Georgia, serif' : '500 11.5px Georgia, serif';
            ctxTarget.fillStyle = isHover ? theme.accent : (state.hoverYear != null && !isAliveAtHover ? theme.textMuted : theme.text);
            ctxTarget.textAlign = 'left';
            ctxTarget.textBaseline = 'middle';
            ctxTarget.fillText(Viz.truncateText(ctxTarget, p.name, LABEL_COL_W - 22), 14, row.y + row.h / 2);

            // Lifespan bar
            var x1 = yearToX(p.start_year);
            var x2 = Math.max(x1 + 8, yearToX(p.end_year));
            var barY = row.y + 6;
            var barH = row.h - 12;

            ctxTarget.save();
            if (state.hoverYear != null && !isAliveAtHover && !isHover) {
                ctxTarget.globalAlpha = 0.45;
            }
            Viz.drawRoundedRect(ctxTarget, x1, barY, x2 - x1, barH, 4);
            ctxTarget.fillStyle = col.fill;
            ctxTarget.fill();

            ctxTarget.lineWidth = isHover ? 1.8 : 1.1;
            ctxTarget.strokeStyle = isHover ? theme.borderStrong : col.stroke;
            if (p.start_estimated || p.end_estimated) {
                ctxTarget.setLineDash([4, 3]);
            }
            ctxTarget.stroke();
            ctxTarget.setLineDash([]);

            // Event milestone markers along bar
            var cy = row.y + row.h / 2;
            (p.events || []).forEach(function (ev) {
                var ex = yearToX(ev.year);
                if (ev.type === 'marriage') {
                    ctxTarget.fillStyle = accentBlue;
                    ctxTarget.strokeStyle = theme.surface;
                    ctxTarget.lineWidth = 1.25;
                    ctxTarget.beginPath();
                    ctxTarget.moveTo(ex, cy - 5);
                    ctxTarget.lineTo(ex + 5, cy);
                    ctxTarget.lineTo(ex, cy + 5);
                    ctxTarget.lineTo(ex - 5, cy);
                    ctxTarget.closePath();
                    ctxTarget.fill();
                    ctxTarget.stroke();
                } else if (ev.type === 'arrival' || ev.type === 'departure') {
                    ctxTarget.fillStyle = theme.matchStroke;
                    ctxTarget.strokeStyle = theme.surface;
                    ctxTarget.lineWidth = 1.1;
                    ctxTarget.beginPath();
                    ctxTarget.moveTo(ex, cy - 5);
                    ctxTarget.lineTo(ex + 5, cy + 4);
                    ctxTarget.lineTo(ex - 5, cy + 4);
                    ctxTarget.closePath();
                    ctxTarget.fill();
                    ctxTarget.stroke();
                }
            });

            // Years text to right of bar
            if (p.years) {
                ctxTarget.font = '400 10px -apple-system, BlinkMacSystemFont, sans-serif';
                ctxTarget.fillStyle = theme.textMuted;
                ctxTarget.textAlign = 'left';
                ctxTarget.textBaseline = 'middle';
                ctxTarget.fillText(p.years, x2 + 6, cy);
            }
            ctxTarget.restore();
        });

        // Vertical live-year crosshair
        if (state.hoverYear != null && state.hoverX != null && state.hoverX >= LABEL_COL_W) {
            ctxTarget.strokeStyle = accentBlue;
            ctxTarget.lineWidth = 1.25;
            ctxTarget.setLineDash([4, 3]);
            ctxTarget.beginPath();
            ctxTarget.moveTo(state.hoverX, 0);
            ctxTarget.lineTo(state.hoverX, state.totalHeight);
            ctxTarget.stroke();
            ctxTarget.setLineDash([]);
        }

        ctxTarget.restore();
        return legendCounts;
    }

    function render() {
        drawAxis(axisCtx, state.theme);
        var legendCounts = drawBody(bodyCtx, state.theme);
        colorEngine.renderLegend(legendEl, legendTitle, legendList, state.colorMode, legendCounts, state.theme);
    }

    // ---- Interaction (Mouse + Touch Tap-to-Inspect + 2-Finger Pinch Zoom) ----

    function hitRowAt(my) {
        for (var i = 0; i < state.rows.length; i++) {
            var r = state.rows[i];
            if (r.type === 'person' && my >= r.y && my < r.y + r.h) {
                return r;
            }
        }
        return null;
    }

    bodyCanvas.addEventListener('mousemove', function (ev) {
        var rect = bodyCanvas.getBoundingClientRect();
        var mx = ev.clientX - rect.left;
        var my = ev.clientY - rect.top;

        var hitRow = hitRowAt(my);
        state.hoverRow = hitRow;
        if (mx >= LABEL_COL_W) {
            state.hoverX = mx;
            state.hoverYear = xToYear(mx);
        } else {
            state.hoverX = null;
            state.hoverYear = null;
        }
        bodyCanvas.style.cursor = hitRow ? 'pointer' : 'default';

        updateHoverCard(ev.clientX, ev.clientY);
        render();
    });

    bodyCanvas.addEventListener('mouseleave', function () {
        state.hoverRow = null;
        state.hoverYear = null;
        state.hoverX = null;
        if (tooltipEl) tooltipEl.hidden = true;
        render();
    });

    var lastTouchNavRow = null;
    var tlPinchStartDist = 0;
    var tlPinchStartPxPerYear = state.pxPerYear;
    var tlPinchFocusYear = null;
    var tlPinchMidViewportX = 0;
    var tlTouchStartX = 0;
    var tlTouchStartY = 0;
    var tlTouchMoved = false;
    var tlSuppressNextClick = false;

    bodyCanvas.addEventListener('touchstart', function (ev) {
        if (ev.touches.length === 1) {
            tlTouchStartX = ev.touches[0].clientX;
            tlTouchStartY = ev.touches[0].clientY;
            tlTouchMoved = false;
        } else if (ev.touches.length === 2) {
            ev.preventDefault();
            tlTouchMoved = true;
            var t0 = ev.touches[0];
            var t1 = ev.touches[1];
            tlPinchStartDist = Math.hypot(t1.clientX - t0.clientX, t1.clientY - t0.clientY) || 1;
            tlPinchStartPxPerYear = state.pxPerYear;
            var midClientX = (t0.clientX + t1.clientX) * 0.5;
            var rect = bodyCanvas.getBoundingClientRect();
            var mx = midClientX - rect.left;
            tlPinchFocusYear = xToYear(Math.max(LABEL_COL_W, mx));
            tlPinchMidViewportX = scrollWrap ? (midClientX - scrollWrap.getBoundingClientRect().left) : mx;
        }
    }, { passive: false });

    bodyCanvas.addEventListener('touchmove', function (ev) {
        if (ev.touches.length === 2 && tlPinchStartDist > 0) {
            ev.preventDefault();
            var t0 = ev.touches[0];
            var t1 = ev.touches[1];
            var dist = Math.hypot(t1.clientX - t0.clientX, t1.clientY - t0.clientY) || 1;
            var nextPx = Math.max(1.2, Math.min(18, tlPinchStartPxPerYear * (dist / tlPinchStartDist)));
            if (Math.abs(nextPx - state.pxPerYear) > 0.02) {
                state.pxPerYear = nextPx;
                resizeAndRender();
                if (scrollWrap && tlPinchFocusYear != null) {
                    var targetCanvasX = LABEL_COL_W + (tlPinchFocusYear - state.minYear) * state.pxPerYear;
                    scrollWrap.scrollLeft = Math.max(0, targetCanvasX - tlPinchMidViewportX);
                }
            }
            return;
        }
        if (ev.touches.length === 1) {
            if (Math.hypot(ev.touches[0].clientX - tlTouchStartX, ev.touches[0].clientY - tlTouchStartY) > 10) {
                tlTouchMoved = true;
            }
        }
    }, { passive: false });

    bodyCanvas.addEventListener('touchend', function (ev) {
        if (ev.touches.length < 2) {
            tlPinchStartDist = 0;
        }
        if (ev.touches.length === 0 && !tlTouchMoved && ev.changedTouches.length === 1) {
            var touch = ev.changedTouches[0];
            var rect = bodyCanvas.getBoundingClientRect();
            var mx = touch.clientX - rect.left;
            var my = touch.clientY - rect.top;
            var hitRow = hitRowAt(my);
            tlSuppressNextClick = true;
            if (hitRow && hitRow === lastTouchNavRow && hitRow.person && hitRow.person.url) {
                window.location.href = hitRow.person.url;
                return;
            }
            lastTouchNavRow = hitRow;
            state.hoverRow = hitRow;
            if (mx >= LABEL_COL_W) {
                state.hoverX = mx;
                state.hoverYear = xToYear(mx);
            } else {
                state.hoverX = null;
                state.hoverYear = null;
            }
            updateHoverCard(touch.clientX, touch.clientY);
            render();
        }
    }, { passive: true });

    bodyCanvas.addEventListener('click', function () {
        if (tlSuppressNextClick) {
            tlSuppressNextClick = false;
            return;
        }
        if (state.hoverRow && state.hoverRow.person && state.hoverRow.person.url) {
            window.location.href = state.hoverRow.person.url;
        }
    });

    if (scopeSelect) scopeSelect.addEventListener('change', function () {
        state.scope = scopeSelect.value;
        buildRows();
        fitHorizontal();
    });
    if (sortSelect) sortSelect.addEventListener('change', function () {
        state.sortBy = sortSelect.value;
        buildRows();
        resizeAndRender();
    });
    if (bandsToggle) bandsToggle.addEventListener('change', function () {
        state.showBands = Boolean(bandsToggle.checked);
        render();
    });
    if (searchInput) searchInput.addEventListener('input', function () {
        state.searchQuery = searchInput.value;
        buildRows();
        resizeAndRender();
    });
    if (zoomInBtn) zoomInBtn.addEventListener('click', function () {
        state.pxPerYear = Math.min(18, state.pxPerYear * 1.3);
        resizeAndRender();
    });
    if (zoomOutBtn) zoomOutBtn.addEventListener('click', function () {
        state.pxPerYear = Math.max(1.2, state.pxPerYear / 1.3);
        resizeAndRender();
    });
    if (zoomFitBtn) zoomFitBtn.addEventListener('click', fitHorizontal);
    if (shuffleBtn) shuffleBtn.addEventListener('click', function () {
        colorEngine.shuffle();
        render();
    });
    if (exportBtn) exportBtn.addEventListener('click', function () {
        var off = document.createElement('canvas');
        var totalH = Math.min(state.totalHeight + AXIS_H, 6000);
        off.width = state.totalWidth;
        off.height = totalH;
        var octx = off.getContext('2d');
        var prevHoverYear = state.hoverYear;
        var prevHoverRow = state.hoverRow;
        state.hoverYear = null;
        state.hoverRow = null;
        drawAxis(octx, state.theme);
        octx.save();
        octx.translate(0, AXIS_H);
        drawBody(octx, state.theme);
        octx.restore();
        state.hoverYear = prevHoverYear;
        state.hoverRow = prevHoverRow;
        Viz.downloadCanvasPng(off, 'timeline-' + (DATA.tree.name || 'tree').toLowerCase().replace(/[^a-z0-9]+/g, '-') + '.png');
    });

    Viz.onThemeChange(function (t) {
        state.theme = t;
        render();
    });

    window.addEventListener('resize', resizeAndRender);

    refreshColorMenu();
    buildRows();
    fitHorizontal();
})();
