/* TreeHoster "Time Machine" Living-Family Scrubber (Year Snapshot View)
 * Zero external dependencies; 3-theme aware; keyboard + touch friendly. */
(function () {
    'use strict';

    var VIZ = window.TreeHosterViz;
    if (!VIZ) return;

    var dataEl = document.getElementById('time-machine-data');
    if (!dataEl) return;

    var DATA = JSON.parse(dataEl.textContent || '{}');
    var PEOPLE = DATA.people || [];
    var RANGE = DATA.range || { min_year: 1800, max_year: 2000, default_year: 1900, peak_year: 1900 };
    var COLOR_ENGINE = VIZ.createColorEngine(DATA.tag_groups || [], DATA.tags || []);

    var HISTORICAL_ERAS = [
        [1789, 1799, 'French Revolution'],
        [1803, 1815, 'Napoleonic Wars'],
        [1848, 1849, 'Revolutions of 1848'],
        [1861, 1865, 'American Civil War'],
        [1870, 1871, 'Franco-Prussian War & German Unification'],
        [1914, 1918, 'World War I'],
        [1929, 1939, 'Great Depression'],
        [1939, 1945, 'World War II'],
        [1989, 1991, 'Fall of the Berlin Wall'],
    ];

    var EVENT_BADGE = {
        birth: { icon: '\u2605', cls: 'tm-ms-birth' },
        baptism: { icon: '\u2726', cls: 'tm-ms-birth' },
        marriage: { icon: '\u2665', cls: 'tm-ms-marriage' },
        emigration: { icon: '\u26F5', cls: 'tm-ms-move' },
        immigration: { icon: '\u26F5', cls: 'tm-ms-move' },
        arrival: { icon: '\u26F5', cls: 'tm-ms-move' },
        residence: { icon: '\u2302', cls: 'tm-ms-other' },
        census: { icon: '\u25A3', cls: 'tm-ms-other' },
        military: { icon: '\u2694', cls: 'tm-ms-other' },
        occupation: { icon: '\u2692', cls: 'tm-ms-other' },
        death: { icon: '\u271D', cls: 'tm-ms-death' },
        burial: { icon: '\u271D', cls: 'tm-ms-death' },
    };

    var yearDisplayEl = document.getElementById('tm-year-display');
    var livingHeadlineEl = document.getElementById('tm-living-headline');
    var eraLineEl = document.getElementById('tm-era-line');
    var sliderEl = document.getElementById('tm-year-slider');
    var sparkCanvas = document.getElementById('tm-spark-canvas');
    var minLabelEl = document.getElementById('tm-min-label');
    var midLabelEl = document.getElementById('tm-mid-label');
    var maxLabelEl = document.getElementById('tm-max-label');
    var presetsBarEl = document.getElementById('tm-presets-bar');

    var btnBack10 = document.getElementById('tm-step-back10');
    var btnBack1 = document.getElementById('tm-step-back1');
    var btnPlay = document.getElementById('tm-play-btn');
    var btnFwd1 = document.getElementById('tm-step-fwd1');
    var btnFwd10 = document.getElementById('tm-step-fwd10');
    var speedSelect = document.getElementById('tm-speed-select');

    var scopeSelect = document.getElementById('tm-scope-select');
    var groupSelect = document.getElementById('tm-group-select');
    var colorSelect = document.getElementById('tm-color-select');
    var estToggle = document.getElementById('tm-est-toggle');
    var filterInput = document.getElementById('tm-filter-input');

    var groupsHostEl = document.getElementById('tm-groups-host');
    var milestonesTitleEl = document.getElementById('tm-milestones-title');
    var yearDetailLinkEl = document.getElementById('tm-year-detail-link');
    var milestonesListEl = document.getElementById('tm-milestones-list');
    var sidebarStatsEl = document.getElementById('tm-sidebar-stats');

    // Populate TagGroup options into Color dropdown
    (DATA.tag_groups || []).forEach(function (g) {
        if (!colorSelect) return;
        var opt = document.createElement('option');
        opt.value = 'group:' + g.id;
        opt.textContent = g.name;
        colorSelect.appendChild(opt);
    });

    var state = {
        year: RANGE.default_year || 1900,
        minYear: RANGE.min_year || 1800,
        maxYear: RANGE.max_year || 2000,
        scope: 'all',
        groupBy: 'generation',
        colorMode: 'gender',
        includeEst: true,
        query: '',
        playing: false,
        playTimer: null,
        sparkCounts: [],
        sparkMax: 1,
    };

    if (sliderEl) {
        sliderEl.min = String(state.minYear);
        sliderEl.max = String(state.maxYear);
        sliderEl.value = String(state.year);
    }
    if (minLabelEl) minLabelEl.textContent = String(state.minYear);
    if (midLabelEl) midLabelEl.textContent = String(Math.round((state.minYear + state.maxYear) / 2));
    if (maxLabelEl) maxLabelEl.textContent = String(state.maxYear);

    function el(tag, className, text) {
        var node = document.createElement(tag);
        if (className) node.className = className;
        if (text != null) node.textContent = text;
        return node;
    }

    function activePool() {
        return PEOPLE.filter(function (p) {
            if (state.scope === 'ancestors' && !p.is_ancestor) return false;
            if (!state.includeEst && (p.start_est || p.end_est)) return false;
            return true;
        });
    }

    function activeLocationForYear(person, year) {
        var seq = person.places || [];
        var best = '';
        for (var i = 0; i < seq.length; i++) {
            if (seq[i][0] <= year) {
                best = seq[i][1];
            } else {
                break;
            }
        }
        return best || person.primary_town || '';
    }

    function eraNoteForYear(year) {
        var matches = [];
        for (var i = 0; i < HISTORICAL_ERAS.length; i++) {
            var e = HISTORICAL_ERAS[i];
            if (year >= e[0] && year <= e[1]) {
                matches.push(e[2]);
            }
        }
        return matches.join(' \u00b7 ');
    }

    function recomputeSparkline() {
        var span = Math.max(1, state.maxYear - state.minYear + 1);
        var counts = new Array(span);
        for (var i = 0; i < span; i++) counts[i] = 0;
        var pool = activePool();
        for (var pIdx = 0; pIdx < pool.length; pIdx++) {
            var p = pool[pIdx];
            var s = Math.max(state.minYear, p.start);
            var e = Math.min(state.maxYear, p.end);
            for (var y = s; y <= e; y++) {
                counts[y - state.minYear]++;
            }
        }
        var maxC = 1;
        for (var k = 0; k < counts.length; k++) {
            if (counts[k] > maxC) maxC = counts[k];
        }
        state.sparkCounts = counts;
        state.sparkMax = maxC;
    }

    function drawSparkline() {
        if (!sparkCanvas) return;
        var rect = sparkCanvas.getBoundingClientRect();
        var cssW = Math.max(200, Math.round(rect.width || sparkCanvas.clientWidth || 600));
        var cssH = 58;
        var dpr = Math.min(window.devicePixelRatio || 1, 2);
        if (sparkCanvas.width !== Math.round(cssW * dpr) || sparkCanvas.height !== Math.round(cssH * dpr)) {
            sparkCanvas.width = Math.round(cssW * dpr);
            sparkCanvas.height = Math.round(cssH * dpr);
        }
        var ctx = sparkCanvas.getContext('2d');
        ctx.save();
        ctx.scale(dpr, dpr);

        var theme = VIZ.getTheme();
        ctx.clearRect(0, 0, cssW, cssH);

        var counts = state.sparkCounts;
        var n = counts.length;
        if (n < 1) {
            ctx.restore();
            return;
        }
        var padTop = 8;
        var padBot = 4;
        var plotH = cssH - padTop - padBot;

        // Filled area silhouette
        ctx.beginPath();
        ctx.moveTo(0, cssH - padBot);
        for (var i = 0; i < n; i++) {
            var x = n === 1 ? cssW * 0.5 : (i / (n - 1)) * cssW;
            var y = cssH - padBot - (counts[i] / state.sparkMax) * plotH;
            ctx.lineTo(x, y);
        }
        ctx.lineTo(cssW, cssH - padBot);
        ctx.closePath();
        ctx.fillStyle = theme.isDark ? 'rgba(217, 119, 87, 0.22)' : 'rgba(35, 82, 124, 0.14)';
        ctx.fill();

        // Top stroke
        ctx.beginPath();
        for (var j = 0; j < n; j++) {
            var sx = n === 1 ? cssW * 0.5 : (j / (n - 1)) * cssW;
            var sy = cssH - padBot - (counts[j] / state.sparkMax) * plotH;
            if (j === 0) ctx.moveTo(sx, sy);
            else ctx.lineTo(sx, sy);
        }
        ctx.strokeStyle = theme.isDark ? '#d97757' : '#23527c';
        ctx.lineWidth = 1.6;
        ctx.stroke();

        // Current year vertical cursor
        var frac = n <= 1 ? 0.5 : (state.year - state.minYear) / (n - 1);
        var cx = Math.max(2, Math.min(cssW - 2, frac * cssW));
        var curCount = counts[Math.max(0, Math.min(n - 1, state.year - state.minYear))] || 0;
        var cy = cssH - padBot - (curCount / state.sparkMax) * plotH;

        ctx.beginPath();
        ctx.moveTo(cx, 2);
        ctx.lineTo(cx, cssH - padBot);
        ctx.strokeStyle = theme.accent;
        ctx.lineWidth = 2;
        ctx.stroke();

        ctx.beginPath();
        ctx.arc(cx, cy, 4, 0, Math.PI * 2);
        ctx.fillStyle = theme.accent;
        ctx.fill();
        ctx.strokeStyle = theme.surface;
        ctx.lineWidth = 1.5;
        ctx.stroke();

        ctx.restore();
    }

    function genLabel(lvl) {
        if (lvl === null || lvl === undefined) return 'Extended Family & Collaterals';
        if (lvl === 0) return 'Gen 0 \u2014 Anchor';
        if (lvl === 1) return 'Gen 1 \u2014 Parents';
        if (lvl === 2) return 'Gen 2 \u2014 Grandparents';
        if (lvl === 3) return 'Gen 3 \u2014 Great-Grandparents';
        return 'Gen ' + lvl + ' \u2014 ' + (lvl - 2) + 'x Great-Grandparents';
    }

    function ageCohortKey(age) {
        if (age <= 12) return { order: 0, label: 'Children (0\u201312)' };
        if (age <= 24) return { order: 1, label: 'Youth & Young Adults (13\u201324)' };
        if (age <= 49) return { order: 2, label: 'Adults (25\u201349)' };
        if (age <= 69) return { order: 3, label: 'Older Adults (50\u201369)' };
        return { order: 4, label: 'Elders (70+)' };
    }

    function formatAgeText(person, year) {
        var age = Math.max(0, year - person.start);
        var prefix = person.start_est ? '~' : '';
        if (age === 0 && !person.start_est) return 'Newborn';
        return prefix + 'age ' + age;
    }

    function renderSnapshot() {
        var year = state.year;
        var theme = VIZ.getTheme();
        var qLower = state.query.trim().toLowerCase();

        if (yearDisplayEl) yearDisplayEl.textContent = String(year);
        if (sliderEl && Number(sliderEl.value) !== year) sliderEl.value = String(year);
        if (milestonesTitleEl) milestonesTitleEl.textContent = 'Milestones in ' + year;
        if (yearDetailLinkEl && DATA.year_url_template) {
            yearDetailLinkEl.href = DATA.year_url_template.replace('1850', String(year));
        }

        var pool = activePool();
        var living = [];
        var yearMilestones = [];
        var ancCount = 0;
        var oldest = null;
        var youngest = null;

        for (var i = 0; i < pool.length; i++) {
            var p = pool[i];
            var pEventsInYear = [];
            for (var eIdx = 0; eIdx < (p.events || []).length; eIdx++) {
                if (p.events[eIdx].y === year) {
                    pEventsInYear.push(p.events[eIdx]);
                }
            }
            if (p.start <= year && year <= p.end) {
                var locNow = activeLocationForYear(p, year);
                var ageVal = Math.max(0, year - p.start);
                if (p.is_ancestor) ancCount++;
                if (!oldest || ageVal > oldest.age) oldest = { p: p, age: ageVal };
                if (!youngest || ageVal < youngest.age) youngest = { p: p, age: ageVal };

                if (!qLower || p.name.toLowerCase().indexOf(qLower) !== -1 || locNow.toLowerCase().indexOf(qLower) !== -1) {
                    living.push({
                        person: p,
                        age: ageVal,
                        location: locNow,
                        yearEvents: pEventsInYear,
                    });
                }
            }
            for (var mIdx = 0; mIdx < pEventsInYear.length; mIdx++) {
                yearMilestones.push({
                    person: p,
                    ev: pEventsInYear[mIdx],
                });
            }
        }

        if (livingHeadlineEl) {
            var totalLiving = living.length;
            var headline = totalLiving + (totalLiving === 1 ? ' living person' : ' living people');
            if (state.scope === 'all' && ancCount > 0 && !qLower) {
                headline += ' (' + ancCount + ' direct ' + (ancCount === 1 ? 'ancestor' : 'ancestors') + ')';
            }
            livingHeadlineEl.textContent = headline;
        }

        if (eraLineEl) {
            var bits = [];
            var era = eraNoteForYear(year);
            if (era) bits.push(era);
            if (oldest && living.length > 1) {
                bits.push('Oldest: ' + oldest.p.name + ' (' + formatAgeText(oldest.p, year) + ')');
            }
            if (youngest && living.length > 1 && youngest.p.id !== oldest.p.id) {
                bits.push('Youngest: ' + youngest.p.name + ' (' + formatAgeText(youngest.p, year) + ')');
            }
            eraLineEl.textContent = bits.join(' \u00b7 ');
        }

        // Group living people
        var groupsMap = new Map();
        for (var li = 0; li < living.length; li++) {
            var item = living[li];
            var gKey, gTitle, gOrder;
            if (state.groupBy === 'village') {
                gTitle = item.location || 'Unspecified Location';
                gKey = gTitle;
                gOrder = item.location ? 0 : 1;
            } else if (state.groupBy === 'age') {
                var coh = ageCohortKey(item.age);
                gKey = String(coh.order);
                gTitle = coh.label;
                gOrder = coh.order;
            } else if (state.groupBy === 'surname') {
                gTitle = item.person.family || 'Unknown';
                gKey = gTitle.toLowerCase();
                gOrder = 0;
            } else {
                var lvl = item.person.level;
                gKey = lvl !== null && lvl !== undefined ? 'gen:' + lvl : 'ext';
                gTitle = genLabel(lvl);
                gOrder = lvl !== null && lvl !== undefined ? lvl : 999;
            }
            if (!groupsMap.has(gKey)) {
                groupsMap.set(gKey, { key: gKey, title: gTitle, order: gOrder, items: [] });
            }
            groupsMap.get(gKey).items.push(item);
        }

        var groups = Array.from(groupsMap.values());
        groups.sort(function (a, b) {
            if (state.groupBy === 'village') {
                if (a.order !== b.order) return a.order - b.order;
                if (b.items.length !== a.items.length) return b.items.length - a.items.length;
                return a.title.localeCompare(b.title);
            }
            if (state.groupBy === 'surname') {
                if (b.items.length !== a.items.length) return b.items.length - a.items.length;
                return a.title.localeCompare(b.title);
            }
            return a.order - b.order;
        });

        // Render living groups
        if (groupsHostEl) {
            groupsHostEl.textContent = '';
            if (!groups.length) {
                var emptyCard = el('div', 'th-cite-card');
                emptyCard.appendChild(el('p', 'text-muted mb-0', 'No documented living people match this filter in ' + year + '.'));
                groupsHostEl.appendChild(emptyCard);
            } else {
                groups.forEach(function (grp) {
                    grp.items.sort(function (a, b) {
                        if (b.age !== a.age) return b.age - a.age;
                        return a.person.name.localeCompare(b.person.name);
                    });

                    var sec = el('section', 'th-cite-card th-tm-group-card');
                    var head = el('div', 'th-tm-group-head');
                    var h3 = el('h3', 'th-tm-group-title', grp.title);
                    var cnt = el('span', 'th-cite-count', String(grp.items.length));
                    head.appendChild(h3);
                    head.appendChild(cnt);
                    sec.appendChild(head);

                    var grid = el('div', 'th-tm-person-grid');
                    grp.items.forEach(function (it) {
                        var p = it.person;
                        var swatch = COLOR_ENGINE.fillForPerson(p, state.colorMode, theme, { lightness: 88 });
                        var card = el('a', 'th-tm-person-card' + (it.yearEvents.length ? ' has-milestone' : ''));
                        card.href = p.url;
                        card.style.borderLeftColor = swatch.stroke;

                        var topRow = el('div', 'th-tm-person-top');
                        var nameSpan = el('span', 'th-tm-person-name', p.name);
                        var ageBadge = el('span', 'th-tm-age-pill', formatAgeText(p, year));
                        topRow.appendChild(nameSpan);
                        topRow.appendChild(ageBadge);
                        card.appendChild(topRow);

                        var subBits = [];
                        if (p.years) subBits.push(p.years);
                        if (it.location) subBits.push(it.location);
                        if (subBits.length) {
                            card.appendChild(el('div', 'th-tm-person-sub', subBits.join(' \u00b7 ')));
                        }

                        if (it.yearEvents.length) {
                            var msWrap = el('div', 'th-tm-card-badges');
                            it.yearEvents.forEach(function (ev) {
                                var meta = EVENT_BADGE[ev.t] || { icon: '\u2022', cls: 'tm-ms-other' };
                                var txt = meta.icon + ' ' + ev.l + (ev.sp ? ' ' + ev.sp : '');
                                msWrap.appendChild(el('span', 'th-tm-ms-pill ' + meta.cls, txt));
                            });
                            card.appendChild(msWrap);
                        }

                        grid.appendChild(card);
                    });

                    sec.appendChild(grid);
                    groupsHostEl.appendChild(sec);
                });
            }
        }

        // Render milestones sidebar (deduplicate shared couple marriages)
        if (milestonesListEl) {
            milestonesListEl.textContent = '';
            var deduped = [];
            var seenMarriage = new Set();
            yearMilestones.forEach(function (m) {
                if (m.ev.t === 'marriage' && m.ev.sp) {
                    var pair = [m.person.name, m.ev.sp].sort().join('|') + '|' + m.ev.loc;
                    if (seenMarriage.has(pair)) return;
                    seenMarriage.add(pair);
                }
                deduped.push(m);
            });

            if (!deduped.length) {
                milestonesListEl.appendChild(el('p', 'small text-muted mb-0', 'No dated family milestones recorded in ' + year + '.'));
            } else {
                var ul = el('ul', 'th-tm-ms-list');
                deduped.forEach(function (m) {
                    var meta = EVENT_BADGE[m.ev.t] || { icon: '\u2022', cls: 'tm-ms-other' };
                    var li = el('li', 'th-tm-ms-item');
                    var pill = el('span', 'th-tm-ms-pill ' + meta.cls, meta.icon + ' ' + m.ev.l);
                    var body = el('div', 'th-tm-ms-body');
                    var a = el('a', 'th-tm-ms-person', m.person.name);
                    a.href = m.person.url;
                    body.appendChild(a);
                    if (m.ev.t === 'marriage' && m.ev.sp) {
                        body.appendChild(document.createTextNode(' & ' + m.ev.sp));
                    }
                    if (m.ev.loc) {
                        body.appendChild(el('div', 'small text-muted', m.ev.loc));
                    }
                    li.appendChild(pill);
                    li.appendChild(body);
                    ul.appendChild(li);
                });
                milestonesListEl.appendChild(ul);
            }
        }

        if (sidebarStatsEl) {
            sidebarStatsEl.textContent = '';
            var note = RANGE.dated_people + ' dated people in tree';
            if (RANGE.undated_people) note += ' (' + RANGE.undated_people + ' undated)';
            sidebarStatsEl.appendChild(el('div', 'small text-muted', note));
        }

        drawSparkline();
    }

    function setYear(y) {
        var clamped = Math.max(state.minYear, Math.min(state.maxYear, Math.round(y)));
        if (clamped === state.year && yearDisplayEl && yearDisplayEl.textContent !== '\u2014') return;
        state.year = clamped;
        renderSnapshot();
    }

    function stopPlayback() {
        state.playing = false;
        if (state.playTimer) {
            clearInterval(state.playTimer);
            state.playTimer = null;
        }
        if (btnPlay) btnPlay.textContent = '\u25B6 Play';
    }

    function startPlayback() {
        stopPlayback();
        if (state.year >= state.maxYear) {
            state.year = state.minYear;
        }
        state.playing = true;
        if (btnPlay) btnPlay.textContent = '\u23F8 Pause';
        var delay = Number(speedSelect ? speedSelect.value : 480) || 480;
        state.playTimer = setInterval(function () {
            if (state.year >= state.maxYear) {
                stopPlayback();
                return;
            }
            setYear(state.year + 1);
        }, delay);
    }

    // Build quick-jump presets
    if (presetsBarEl) {
        var presets = [];
        if (RANGE.peak_year) {
            presets.push({ label: 'Peak Family (' + RANGE.peak_year + ')', year: RANGE.peak_year });
        }
        if (RANGE.focus_birth_year) {
            var fn = DATA.focus ? DATA.focus.given || DATA.focus.name : 'Focus';
            presets.push({ label: fn + ' Born (' + RANGE.focus_birth_year + ')', year: RANGE.focus_birth_year });
        }
        if (RANGE.busiest_event_year && RANGE.busiest_event_year !== RANGE.peak_year) {
            presets.push({ label: 'Busiest Year (' + RANGE.busiest_event_year + ')', year: RANGE.busiest_event_year });
        }
        [1848, 1871, 1900, 1914, 1945].forEach(function (hy) {
            if (hy >= state.minYear && hy <= state.maxYear) {
                presets.push({ label: String(hy), year: hy });
            }
        });
        if (presets.length) {
            presetsBarEl.appendChild(el('span', 'th-tm-preset-label', 'Jump to:'));
            presets.forEach(function (pr) {
                var b = el('button', 'btn btn-secondary btn-sm th-tm-preset-btn', pr.label);
                b.type = 'button';
                b.addEventListener('click', function () {
                    stopPlayback();
                    setYear(pr.year);
                });
                presetsBarEl.appendChild(b);
            });
        }
    }

    // Wire scrubber & sparkline direct scrubbing
    if (sliderEl) {
        sliderEl.addEventListener('input', function () {
            stopPlayback();
            setYear(Number(sliderEl.value));
        });
    }

    if (sparkCanvas) {
        var sparkDragging = false;
        function jumpFromSpark(ev) {
            var rect = sparkCanvas.getBoundingClientRect();
            var frac = Math.max(0, Math.min(1, (ev.clientX - rect.left) / Math.max(1, rect.width)));
            var y = state.minYear + Math.round(frac * (state.maxYear - state.minYear));
            stopPlayback();
            setYear(y);
        }
        sparkCanvas.addEventListener('pointerdown', function (ev) {
            sparkDragging = true;
            if (sparkCanvas.setPointerCapture) {
                try { sparkCanvas.setPointerCapture(ev.pointerId); } catch (e) {}
            }
            jumpFromSpark(ev);
        });
        sparkCanvas.addEventListener('pointermove', function (ev) {
            if (sparkDragging) jumpFromSpark(ev);
        });
        sparkCanvas.addEventListener('pointerup', function () { sparkDragging = false; });
        sparkCanvas.addEventListener('pointercancel', function () { sparkDragging = false; });
    }

    if (btnBack10) btnBack10.addEventListener('click', function () { stopPlayback(); setYear(state.year - 10); });
    if (btnBack1) btnBack1.addEventListener('click', function () { stopPlayback(); setYear(state.year - 1); });
    if (btnFwd1) btnFwd1.addEventListener('click', function () { stopPlayback(); setYear(state.year + 1); });
    if (btnFwd10) btnFwd10.addEventListener('click', function () { stopPlayback(); setYear(state.year + 10); });
    if (btnPlay) {
        btnPlay.addEventListener('click', function () {
            if (state.playing) stopPlayback();
            else startPlayback();
        });
    }
    if (speedSelect) {
        speedSelect.addEventListener('change', function () {
            if (state.playing) startPlayback();
        });
    }

    if (scopeSelect) {
        scopeSelect.addEventListener('change', function () {
            state.scope = scopeSelect.value;
            recomputeSparkline();
            renderSnapshot();
        });
    }
    if (groupSelect) {
        groupSelect.addEventListener('change', function () {
            state.groupBy = groupSelect.value;
            renderSnapshot();
        });
    }
    if (colorSelect) {
        colorSelect.addEventListener('change', function () {
            state.colorMode = colorSelect.value;
            renderSnapshot();
        });
    }
    if (estToggle) {
        estToggle.addEventListener('change', function () {
            state.includeEst = estToggle.checked;
            recomputeSparkline();
            renderSnapshot();
        });
    }
    if (filterInput) {
        filterInput.addEventListener('input', function () {
            state.query = filterInput.value || '';
            renderSnapshot();
        });
    }

    // Keyboard shortcuts when not focused in a text input
    document.addEventListener('keydown', function (ev) {
        var tag = ev.target && ev.target.tagName ? ev.target.tagName.toLowerCase() : '';
        if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
        if (ev.key === ' ') {
            ev.preventDefault();
            if (state.playing) stopPlayback();
            else startPlayback();
        } else if (ev.key === 'ArrowLeft') {
            ev.preventDefault();
            stopPlayback();
            setYear(state.year - (ev.shiftKey ? 10 : 1));
        } else if (ev.key === 'ArrowRight') {
            ev.preventDefault();
            stopPlayback();
            setYear(state.year + (ev.shiftKey ? 10 : 1));
        }
    });

    // Anchor Person Popover + Keyboard List
    VIZ.wirePopovers();
    var focusInput = document.getElementById('tm-focus-search');
    var focusResults = document.getElementById('tm-focus-results');
    if (focusInput && focusResults && DATA.people_picker) {
        var kbd = VIZ.wireListKeyboard(focusInput, focusResults, { itemSelector: '.viz-ev-focus-item' });
        function renderFocusList(q) {
            var ql = (q || '').trim().toLowerCase();
            focusResults.textContent = '';
            var shown = 0;
            for (var i = 0; i < DATA.people_picker.length && shown < 40; i++) {
                var p = DATA.people_picker[i];
                if (ql && p.name.toLowerCase().indexOf(ql) === -1 && (p.years || '').toLowerCase().indexOf(ql) === -1) {
                    continue;
                }
                var a = el('a', 'viz-ev-focus-item');
                a.href = p.url;
                a.setAttribute('role', 'option');
                a.appendChild(el('span', 'viz-ev-focus-name', p.name));
                if (p.years) a.appendChild(el('span', 'viz-ev-focus-years', p.years));
                focusResults.appendChild(a);
                shown++;
            }
            if (!shown) {
                focusResults.appendChild(el('div', 'small text-muted p-2', 'No matching people.'));
            }
            kbd.reset(!!ql);
        }
        renderFocusList('');
        focusInput.addEventListener('input', function () { renderFocusList(focusInput.value); });
    }

    VIZ.onThemeChange(function () { renderSnapshot(); });
    window.addEventListener('resize', function () { drawSparkline(); });

    recomputeSparkline();
    renderSnapshot();
})();
