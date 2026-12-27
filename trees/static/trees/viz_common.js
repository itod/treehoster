/* Shared 3-theme palette, color-mode engine, popover manager, and Canvas helpers
 * for TreeHoster's interactive visualizations (zero external dependencies). */
(function () {
    'use strict';

    var THEMES = {
        light: {
            isDark: false,
            bg: '#faf9f5',
            surface: '#ffffff',
            surfaceHover: '#f6f3eb',
            border: '#cfc9bc',
            borderStrong: '#8b8374',
            connector: '#b5ae9f',
            connectorHighlight: '#2b2824',
            text: '#2b2824',
            textMuted: '#5e584e',
            textPrivate: '#7a7469',
            gridLine: 'rgba(130, 122, 108, 0.16)',
            gridMajor: 'rgba(130, 122, 108, 0.34)',
            bandFill: 'rgba(148, 120, 74, 0.09)',
            bandText: '#6c5c43',
            accent: '#8b3a2b',
            matchStroke: '#d97706',
            focusStroke: '#8b3a2b',
            collapseStroke: '#9a3412',
            privateFill: 'hsl(40, 8%, 89%)',
            neutralFill: 'hsl(40, 14%, 93%)',
            maleHS: [206, 30],
            femaleHS: [350, 26],
            unknownHS: [38, 12],
            lightOffset: 0,
            satScale: 1,
        },
        sepia: {
            isDark: false,
            bg: '#f4ecd8',
            surface: '#faf4e4',
            surfaceHover: '#efe5cd',
            border: '#c5b492',
            borderStrong: '#7a6544',
            connector: '#a89675',
            connectorHighlight: '#34291b',
            text: '#34291b',
            textMuted: '#65553e',
            textPrivate: '#807058',
            gridLine: 'rgba(120, 98, 66, 0.17)',
            gridMajor: 'rgba(120, 98, 66, 0.36)',
            bandFill: 'rgba(132, 92, 42, 0.10)',
            bandText: '#654b2c',
            accent: '#7c2d12',
            matchStroke: '#b45309',
            focusStroke: '#7c2d12',
            collapseStroke: '#9a3412',
            privateFill: 'hsl(38, 14%, 83%)',
            neutralFill: 'hsl(38, 22%, 88%)',
            maleHS: [204, 28],
            femaleHS: [350, 24],
            unknownHS: [38, 16],
            lightOffset: -3.5,
            satScale: 0.96,
        },
        dark: {
            isDark: true,
            bg: '#191816',
            surface: '#252320',
            surfaceHover: '#312e2a',
            border: '#4c463e',
            borderStrong: '#968d7f',
            connector: '#5b554b',
            connectorHighlight: '#efeae0',
            text: '#ede8df',
            textMuted: '#b5ada0',
            textPrivate: '#8f887c',
            gridLine: 'rgba(220, 210, 195, 0.09)',
            gridMajor: 'rgba(220, 210, 195, 0.22)',
            bandFill: 'rgba(205, 168, 108, 0.08)',
            bandText: '#c5b28f',
            accent: '#d97757',
            matchStroke: '#f59e0b',
            focusStroke: '#fbbf24',
            collapseStroke: '#fb923c',
            privateFill: 'hsl(36, 8%, 22%)',
            neutralFill: 'hsl(36, 8%, 25%)',
            maleHS: [206, 32],
            femaleHS: [350, 28],
            unknownHS: [38, 10],
            lightOffset: 0,
            satScale: 0.92,
        },
    };

    var QUADRANT_HS = [
        [34, 28],   // Paternal GF: warm ochre
        [124, 24],  // Paternal GM: soft sage
        [206, 28],  // Maternal GF: soft slate blue
        [350, 24],  // Maternal GM: dusty rose
    ];

    var GENERATION_HS = [
        [34, 28],
        [206, 28],
        [124, 24],
        [350, 24],
        [268, 22],
        [174, 25],
        [48, 30],
        [14, 28],
    ];

    var GROUP_PALETTE = [
        [208, 34], [34, 38], [134, 28], [350, 32], [268, 26],
        [178, 30], [50, 38], [16, 36], [230, 28], [96, 28],
        [312, 26], [192, 32], [28, 34], [154, 26], [332, 28],
    ];

    function getTheme() {
        var name = 'light';
        if (window.TreeHosterTheme && typeof window.TreeHosterTheme.get === 'function') {
            name = window.TreeHosterTheme.get();
        } else if (document.documentElement) {
            name = document.documentElement.getAttribute('data-theme') || 'light';
        }
        return THEMES[name] || THEMES.light;
    }

    function onThemeChange(cb) {
        window.addEventListener('th-theme-change', function () {
            cb(getTheme());
        });
    }

    function themeHsl(h, s, l, theme, isNeutral) {
        if (!theme || !theme.isDark) {
            var adjS = Math.max(4, Math.min(80, Math.round(s * (theme ? theme.satScale : 1))));
            var adjL = Math.max(12, Math.min(95, l + (theme ? theme.lightOffset : 0)));
            return { h: h, s: adjS, l: adjL };
        }
        if (isNeutral) {
            return { h: h, s: Math.min(12, Math.round(s * 0.8)), l: 22 };
        }
        var darkS = Math.max(16, Math.min(52, Math.round(s * 0.92)));
        var darkL = Math.max(22, Math.min(36, 24 + (l - 72) * 0.55));
        return { h: h, s: darkS, l: darkL };
    }

    function hslCss(hsl) {
        return 'hsl(' + hsl.h + ', ' + hsl.s + '%, ' + hsl.l.toFixed(1) + '%)';
    }

    function hashString(str) {
        var h = 2166136261;
        var s = String(str || '');
        for (var i = 0; i < s.length; i++) {
            h ^= s.charCodeAt(i);
            h = Math.imul(h, 16777619);
        }
        return h >>> 0;
    }

    /**
     * Build a reusable color resolver for any visualization supporting:
     *   - 'gender' / 'generation' / 'quadrant'
     *   - 'group:<groupId>' (mutually exclusive TagGroup like lob::* / sur::*)
     *   - 'tag:<tagId>' (single Tag highlight)
     */
    function createColorEngine(tagGroups, tags) {
        var groupsById = {};
        var tagsById = {};
        var tagsByGroup = {};
        var seedOffset = 0;

        (tagGroups || []).forEach(function (g) {
            groupsById[String(g.id)] = g;
            tagsByGroup[String(g.id)] = [];
        });
        (tags || []).forEach(function (t) {
            tagsById[String(t.id)] = t;
            if (t.group_id != null && tagsByGroup[String(t.group_id)]) {
                tagsByGroup[String(t.group_id)].push(t);
            }
        });

        function hsForGroupTag(tagId, groupId) {
            var list = tagsByGroup[String(groupId)] || [];
            var idx = -1;
            for (var i = 0; i < list.length; i++) {
                if (String(list[i].id) === String(tagId)) {
                    idx = i;
                    break;
                }
            }
            if (idx < 0) idx = hashString(tagId) % GROUP_PALETTE.length;
            return GROUP_PALETTE[(idx + seedOffset) % GROUP_PALETTE.length];
        }

        function fillForPerson(person, mode, theme, opts) {
            opts = opts || {};
            if (!person || person.private) {
                return { fill: theme.privateFill, stroke: theme.border, key: '__private__', label: 'Private' };
            }
            var lBase = opts.lightness != null ? opts.lightness : 87;

            if (mode === 'gender') {
                var ghs = person.gender === 'male' ? theme.maleHS : (person.gender === 'female' ? theme.femaleHS : theme.unknownHS);
                var gFill = hslCss(themeHsl(ghs[0], ghs[1], lBase, theme, person.gender === 'unknown'));
                var gStroke = hslCss(themeHsl(ghs[0], Math.min(48, ghs[1] + 10), theme.isDark ? 42 : 66, theme, false));
                return { fill: gFill, stroke: gStroke, key: person.gender || 'unknown', label: person.gender === 'male' ? 'Male' : (person.gender === 'female' ? 'Female' : 'Unknown') };
            }

            if (mode === 'quadrant') {
                var q = typeof person.quadrant === 'number' ? person.quadrant : -1;
                if (q < 0 || q > 3) {
                    return { fill: theme.surface, stroke: theme.borderStrong, key: '__root__', label: 'Focus' };
                }
                var qhs = QUADRANT_HS[q];
                var qFill = hslCss(themeHsl(qhs[0], qhs[1], lBase, theme, false));
                var qStroke = hslCss(themeHsl(qhs[0], qhs[1] + 10, theme.isDark ? 42 : 64, theme, false));
                return { fill: qFill, stroke: qStroke, key: 'q' + q, label: ['Paternal Grandfather', 'Paternal Grandmother', 'Maternal Grandfather', 'Maternal Grandmother'][q] };
            }

            if (mode === 'generation') {
                var lvl = typeof person.level === 'number' ? Math.abs(person.level) : 0;
                var lhs = GENERATION_HS[lvl % GENERATION_HS.length];
                var lFill = hslCss(themeHsl(lhs[0], lhs[1], lBase, theme, false));
                var lStroke = hslCss(themeHsl(lhs[0], lhs[1] + 10, theme.isDark ? 42 : 64, theme, false));
                return { fill: lFill, stroke: lStroke, key: 'gen' + lvl, label: 'Gen ' + lvl };
            }

            if (mode && mode.indexOf('group:') === 0) {
                var gid = mode.slice(6);
                var pTags = person.tag_ids || [];
                for (var i = 0; i < pTags.length; i++) {
                    var tObj = tagsById[String(pTags[i])];
                    if (tObj && String(tObj.group_id) === gid) {
                        var hs = hsForGroupTag(tObj.id, gid);
                        return {
                            fill: hslCss(themeHsl(hs[0], hs[1], lBase - 2, theme, false)),
                            stroke: hslCss(themeHsl(hs[0], hs[1] + 10, theme.isDark ? 44 : 60, theme, false)),
                            key: String(tObj.id),
                            label: tObj.label || tObj.name,
                            url: tObj.url,
                        };
                    }
                }
                return {
                    fill: hslCss(themeHsl(38, 8, 90, theme, true)),
                    stroke: theme.border,
                    key: '__unknown__',
                    label: 'Unclassified',
                };
            }

            if (mode && mode.indexOf('tag:') === 0) {
                var tid = mode.slice(4);
                var hasTag = (person.tag_ids || []).some(function (id) { return String(id) === tid; });
                var tagMeta = tagsById[tid];
                if (hasTag) {
                    var ths = GROUP_PALETTE[(hashString(tid) + seedOffset) % GROUP_PALETTE.length];
                    return {
                        fill: hslCss(themeHsl(ths[0], ths[1] + 6, lBase - 4, theme, false)),
                        stroke: hslCss(themeHsl(ths[0], ths[1] + 14, theme.isDark ? 48 : 55, theme, false)),
                        key: tid,
                        label: tagMeta ? (tagMeta.label || tagMeta.name) : 'Tagged',
                    };
                }
                return {
                    fill: hslCss(themeHsl(38, 6, 91, theme, true)),
                    stroke: theme.border,
                    key: '__other__',
                    label: 'Other',
                };
            }

            return { fill: theme.surface, stroke: theme.border, key: '__default__', label: '' };
        }

        function populateColorMenu(menuEl, baseOptions, activeMode, onSelect) {
            if (!menuEl) return;
            menuEl.innerHTML = '';

            function addItem(value, label) {
                var btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'fan-menu-item' + (value === activeMode ? ' is-active' : '');
                btn.setAttribute('role', 'menuitemradio');
                btn.setAttribute('data-color', value);
                btn.setAttribute('aria-checked', value === activeMode ? 'true' : 'false');
                var span = document.createElement('span');
                span.textContent = label;
                var chk = document.createElement('span');
                chk.className = 'fan-menu-check';
                chk.textContent = '\u2713';
                btn.appendChild(span);
                btn.appendChild(chk);
                btn.addEventListener('click', function () {
                    onSelect(value, label);
                });
                menuEl.appendChild(btn);
            }

            function addHeader(title) {
                var hdr = document.createElement('div');
                hdr.className = 'fan-menu-section-label';
                hdr.textContent = title;
                menuEl.appendChild(hdr);
            }

            (baseOptions || []).forEach(function (opt) {
                addItem(opt.value, opt.label);
            });

            if (tagGroups && tagGroups.length) {
                addHeader('Tag Groups');
                tagGroups.forEach(function (g) {
                    addItem('group:' + g.id, 'By ' + g.name);
                });
            }

            var standaloneTags = (tags || []).filter(function (t) { return t.group_id == null; });
            if (standaloneTags.length) {
                addHeader('Tags');
                standaloneTags.forEach(function (t) {
                    addItem('tag:' + t.id, t.label || t.name);
                });
            }
        }

        function renderLegend(legendEl, titleEl, listEl, mode, entriesMap, theme) {
            if (!legendEl || !listEl) return;
            var isGroupOrTag = mode && (mode.indexOf('group:') === 0 || mode.indexOf('tag:') === 0 || mode === 'gender' || mode === 'quadrant');
            if (!isGroupOrTag || !entriesMap || Object.keys(entriesMap).length === 0) {
                legendEl.hidden = true;
                return;
            }
            if (titleEl) {
                if (mode === 'gender') titleEl.textContent = 'Gender';
                else if (mode === 'quadrant') titleEl.textContent = 'Lineage Branch';
                else if (mode.indexOf('group:') === 0) {
                    var g = groupsById[mode.slice(6)];
                    titleEl.textContent = g ? g.name : 'Tag Group';
                } else if (mode.indexOf('tag:') === 0) {
                    var t = tagsById[mode.slice(4)];
                    titleEl.textContent = t ? (t.label || t.name) : 'Tag';
                }
            }
            var items = Object.keys(entriesMap).map(function (k) { return entriesMap[k]; });
            items.sort(function (a, b) {
                if (a.key === '__unknown__' || a.key === '__other__') return 1;
                if (b.key === '__unknown__' || b.key === '__other__') return -1;
                return (b.count - a.count) || a.label.localeCompare(b.label);
            });

            listEl.innerHTML = '';
            items.forEach(function (item) {
                var row = document.createElement('div');
                row.className = 'fan-legend-item';
                var sw = document.createElement('span');
                sw.className = 'fan-legend-swatch';
                sw.style.backgroundColor = item.fill;
                sw.style.borderColor = item.stroke || theme.border;
                var lbl = document.createElement('span');
                lbl.className = 'fan-legend-name';
                lbl.textContent = item.label;
                var cnt = document.createElement('span');
                cnt.className = 'fan-legend-count';
                cnt.textContent = String(item.count);
                row.appendChild(sw);
                row.appendChild(lbl);
                row.appendChild(cnt);
                listEl.appendChild(row);
            });
            legendEl.hidden = false;
        }

        return {
            fillForPerson: fillForPerson,
            populateColorMenu: populateColorMenu,
            renderLegend: renderLegend,
            shuffle: function () { seedOffset = (seedOffset + 3) % GROUP_PALETTE.length; },
            getGroup: function (id) { return groupsById[String(id)] || null; },
            getTag: function (id) { return tagsById[String(id)] || null; },
        };
    }

    function wirePopovers(pairs) {
        if (!Array.isArray(pairs)) {
            pairs = [];
            document.querySelectorAll('[data-viz-popover]').forEach(function (btn) {
                var targetId = btn.getAttribute('data-viz-popover');
                var menu = targetId ? document.getElementById(targetId) : null;
                if (menu) pairs.push({ btn: btn, menu: menu });
            });
        }
        function closeAll(exceptMenu) {
            pairs.forEach(function (pair) {
                if (pair.menu && pair.menu !== exceptMenu) {
                    pair.menu.hidden = true;
                    if (pair.btn) pair.btn.setAttribute('aria-expanded', 'false');
                }
            });
        }

        pairs.forEach(function (pair) {
            if (!pair.btn || !pair.menu) return;
            pair.btn.addEventListener('click', function (ev) {
                ev.stopPropagation();
                var willOpen = pair.menu.hidden;
                closeAll(willOpen ? pair.menu : null);
                pair.menu.hidden = !willOpen;
                pair.btn.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
            });
            pair.menu.addEventListener('click', function (ev) {
                ev.stopPropagation();
            });
        });

        document.addEventListener('click', function () { closeAll(null); });
        document.addEventListener('keydown', function (ev) {
            if (ev.key === 'Escape') closeAll(null);
        });

        return { closeAll: closeAll };
    }

    function wireListKeyboard(inputEl, listEl, opts) {
        if (!inputEl || !listEl) {
            return { reset: function () {}, setActive: function () {}, getActiveIndex: function () { return -1; } };
        }
        opts = opts || {};
        var selector = opts.itemSelector || 'a.fan-menu-item, a.fan-search-item, button.fan-menu-item, button.fan-search-item, label.fan-menu-item';
        var activeIdx = -1;

        function getItems() {
            if (listEl.hidden || (listEl.closest && listEl.closest('[hidden]'))) return [];
            var nodes = listEl.querySelectorAll(selector);
            var out = [];
            for (var i = 0; i < nodes.length; i++) {
                if (!nodes[i].hidden && !nodes[i].disabled) {
                    out.push(nodes[i]);
                }
            }
            return out;
        }

        function clearHighlight() {
            var prev = listEl.querySelectorAll('.is-kbd-active');
            for (var i = 0; i < prev.length; i++) {
                prev[i].classList.remove('is-kbd-active');
                prev[i].removeAttribute('aria-selected');
            }
        }

        function setActive(idx, shouldScroll) {
            clearHighlight();
            var items = getItems();
            if (!items.length || idx < 0) {
                activeIdx = -1;
                return;
            }
            activeIdx = ((idx % items.length) + items.length) % items.length;
            var el = items[activeIdx];
            el.classList.add('is-kbd-active');
            el.setAttribute('aria-selected', 'true');
            if (shouldScroll !== false && el.scrollIntoView) {
                el.scrollIntoView({ block: 'nearest' });
            }
        }

        function reset(selectFirst) {
            var items = getItems();
            if (selectFirst && items.length) {
                setActive(0, false);
            } else {
                clearHighlight();
                activeIdx = -1;
            }
        }

        function activate(el) {
            if (!el) return;
            if (el.tagName === 'LABEL') {
                var cb = el.querySelector('input[type="checkbox"]');
                if (cb) {
                    cb.checked = !cb.checked;
                    cb.dispatchEvent(new Event('change', { bubbles: true }));
                    return;
                }
            }
            if (el.tagName === 'A' && el.href) {
                window.location.href = el.href;
                return;
            }
            el.click();
        }

        inputEl.addEventListener('keydown', function (ev) {
            if (ev.key === 'ArrowDown') {
                var items = getItems();
                if (!items.length) return;
                ev.preventDefault();
                setActive(activeIdx < 0 ? 0 : activeIdx + 1, true);
            } else if (ev.key === 'ArrowUp') {
                var itemsUp = getItems();
                if (!itemsUp.length) return;
                ev.preventDefault();
                setActive(activeIdx < 0 ? itemsUp.length - 1 : activeIdx - 1, true);
            } else if (ev.key === 'Enter') {
                var itemsEnter = getItems();
                if (!itemsEnter.length) return;
                ev.preventDefault();
                var chosen = itemsEnter[activeIdx >= 0 && activeIdx < itemsEnter.length ? activeIdx : 0];
                activate(chosen);
            } else if (ev.key === 'Escape') {
                clearHighlight();
                activeIdx = -1;
                if (typeof opts.onEscape === 'function') {
                    opts.onEscape();
                }
            }
        });

        listEl.addEventListener('mousemove', function (ev) {
            var target = ev.target && ev.target.closest ? ev.target.closest(selector) : null;
            if (!target || !listEl.contains(target)) return;
            var items = getItems();
            var idx = items.indexOf(target);
            if (idx !== -1 && idx !== activeIdx) {
                setActive(idx, false);
            }
        });

        return {
            reset: reset,
            setActive: setActive,
            getActiveIndex: function () { return activeIdx; },
        };
    }

    function drawRoundedRect(ctx, x, y, w, h, r) {
        var radius = Math.min(r, w / 2, h / 2);
        ctx.beginPath();
        ctx.moveTo(x + radius, y);
        ctx.arcTo(x + w, y, x + w, y + h, radius);
        ctx.arcTo(x + w, y + h, x, y + h, radius);
        ctx.arcTo(x, y + h, x, y, radius);
        ctx.arcTo(x, y, x + w, y, radius);
        ctx.closePath();
    }

    function truncateText(ctx, text, maxWidth) {
        if (!text) return '';
        if (ctx.measureText(text).width <= maxWidth) return text;
        var ellipsis = '\u2026';
        var lo = 0;
        var hi = text.length;
        while (lo < hi) {
            var mid = (lo + hi + 1) >> 1;
            if (ctx.measureText(text.slice(0, mid) + ellipsis).width <= maxWidth) {
                lo = mid;
            } else {
                hi = mid - 1;
            }
        }
        return text.slice(0, Math.max(0, lo)) + ellipsis;
    }

    function downloadCanvasPng(canvas, filename) {
        try {
            var link = document.createElement('a');
            link.download = filename || 'treehoster-chart.png';
            link.href = canvas.toDataURL('image/png');
            document.body.appendChild(link);
            link.click();
            document.body.removeChild(link);
        } catch (e) {
            // ignore tainted canvas errors
        }
    }

    function wireFullscreen(btn, stageEl, onResize) {
        if (!btn || !stageEl) return;
        btn.addEventListener('click', function () {
            if (!document.fullscreenElement) {
                if (stageEl.requestFullscreen) stageEl.requestFullscreen();
            } else if (document.exitFullscreen) {
                document.exitFullscreen();
            }
        });
        document.addEventListener('fullscreenchange', function () {
            if (onResize) setTimeout(onResize, 60);
        });
    }

    /**
     * Unified mouse + touch pan, two-finger pinch-to-zoom, wheel zoom, hover, and tap
     * controller for interactive Canvas visualizations (desktop + iPhone/iPad Safari).
     */
    function wireCanvasPanZoom(canvas, opts) {
        if (!canvas) return { reset: function () {} };
        opts = opts || {};
        var stageEl = opts.stageEl || null;
        var minScale = opts.minScale != null ? opts.minScale : 0.15;
        var getMaxScale = typeof opts.getMaxScale === 'function'
            ? opts.getMaxScale
            : function () { return opts.maxScale != null ? opts.maxScale : 2.6; };
        var isEnabled = typeof opts.isEnabled === 'function'
            ? opts.isEnabled
            : function () { return true; };

        var pointers = new Map();
        var dragPointerId = null;
        var dragStartX = 0;
        var dragStartY = 0;
        var dragOriginTx = 0;
        var dragOriginTy = 0;
        var dragMoved = false;

        var pinchStartDist = 0;
        var pinchStartScale = 1;
        var pinchWorldX = 0;
        var pinchWorldY = 0;

        function clampScale(s) {
            return Math.max(minScale, Math.min(getMaxScale(), s));
        }

        function localCoords(ev) {
            var rect = canvas.getBoundingClientRect();
            return {
                x: ev.clientX - rect.left,
                y: ev.clientY - rect.top,
            };
        }

        // Prevent iPadOS/iOS Safari native page pinch-zoom over the canvas
        function preventGesture(ev) {
            if (isEnabled()) ev.preventDefault();
        }
        canvas.addEventListener('gesturestart', preventGesture, { passive: false });
        canvas.addEventListener('gesturechange', preventGesture, { passive: false });

        canvas.addEventListener('wheel', function (ev) {
            if (!isEnabled()) return;
            ev.preventDefault();
            var pt = localCoords(ev);
            var delta = ev.deltaY;
            if (ev.deltaMode === 1) delta *= 18;
            else if (ev.deltaMode === 2) delta *= 240;
            var clamped = Math.max(-180, Math.min(180, delta));
            var factor = Math.exp(-clamped * 0.0022);
            var cur = opts.getTransform();
            var nextScale = clampScale(cur.scale * factor);
            var ratio = nextScale / cur.scale;
            var nextTx = pt.x - (pt.x - cur.tx) * ratio;
            var nextTy = pt.y - (pt.y - cur.ty) * ratio;
            opts.setTransform(nextTx, nextTy, nextScale);
        }, { passive: false });

        canvas.addEventListener('pointerdown', function (ev) {
            if (!isEnabled()) return;
            if (ev.pointerType === 'mouse' && ev.button !== 0) return;

            if (typeof opts.onInteractionStart === 'function') {
                opts.onInteractionStart(ev);
            }

            if (canvas.setPointerCapture) {
                try { canvas.setPointerCapture(ev.pointerId); } catch (err) { /* ignore */ }
            }

            var pt = localCoords(ev);
            pointers.set(ev.pointerId, { x: pt.x, y: pt.y, pointerType: ev.pointerType });

            if (pointers.size === 1) {
                var cur = opts.getTransform();
                dragPointerId = ev.pointerId;
                dragStartX = pt.x;
                dragStartY = pt.y;
                dragOriginTx = cur.tx;
                dragOriginTy = cur.ty;
                dragMoved = false;
                if (stageEl) stageEl.classList.add('is-dragging');
                canvas.style.cursor = 'grabbing';
            } else if (pointers.size === 2) {
                dragPointerId = null;
                dragMoved = true;
                var cur2 = opts.getTransform();
                var pts = Array.from(pointers.values());
                pinchStartDist = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y) || 1;
                pinchStartScale = cur2.scale;
                var midX = (pts[0].x + pts[1].x) * 0.5;
                var midY = (pts[0].y + pts[1].y) * 0.5;
                pinchWorldX = (midX - cur2.tx) / cur2.scale;
                pinchWorldY = (midY - cur2.ty) / cur2.scale;
                if (stageEl) stageEl.classList.add('is-dragging');
            }
        });

        canvas.addEventListener('pointermove', function (ev) {
            if (!isEnabled()) return;
            var pt = localCoords(ev);
            if (pointers.has(ev.pointerId)) {
                pointers.set(ev.pointerId, { x: pt.x, y: pt.y, pointerType: ev.pointerType });
            }

            if (pointers.size >= 2) {
                var pts = Array.from(pointers.values());
                var dist = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y) || 1;
                var midX = (pts[0].x + pts[1].x) * 0.5;
                var midY = (pts[0].y + pts[1].y) * 0.5;
                var nextScale = clampScale(pinchStartScale * (dist / pinchStartDist));
                var nextTx = midX - pinchWorldX * nextScale;
                var nextTy = midY - pinchWorldY * nextScale;
                opts.setTransform(nextTx, nextTy, nextScale);
                return;
            }

            if (dragPointerId === ev.pointerId) {
                var dx = pt.x - dragStartX;
                var dy = pt.y - dragStartY;
                var threshold = ev.pointerType === 'touch' ? 7 : 4;
                if (!dragMoved && Math.hypot(dx, dy) > threshold) {
                    dragMoved = true;
                }
                if (dragMoved) {
                    var cur = opts.getTransform();
                    opts.setTransform(dragOriginTx + dx, dragOriginTy + dy, cur.scale);
                }
                return;
            }

            if (ev.pointerType !== 'touch' && typeof opts.onHover === 'function') {
                opts.onHover(pt.x, pt.y, ev);
            }
        });

        function handlePointerEnd(ev) {
            var wasDragging = (dragPointerId === ev.pointerId);
            var wasMoved = dragMoved;
            pointers.delete(ev.pointerId);
            if (canvas.releasePointerCapture) {
                try { canvas.releasePointerCapture(ev.pointerId); } catch (err) { /* ignore */ }
            }

            if (wasDragging) {
                dragPointerId = null;
            }

            if (pointers.size === 1) {
                // Seamlessly transition from 2-finger pinch back to 1-finger pan without jumping
                var rem = pointers.entries().next().value;
                var cur = opts.getTransform();
                dragPointerId = rem[0];
                dragStartX = rem[1].x;
                dragStartY = rem[1].y;
                dragOriginTx = cur.tx;
                dragOriginTy = cur.ty;
                dragMoved = true;
                return;
            }

            if (pointers.size === 0) {
                if (stageEl) stageEl.classList.remove('is-dragging');
                canvas.style.cursor = 'grab';
            }

            if (ev.type === 'pointerup' && wasDragging && !wasMoved && (ev.pointerType !== 'mouse' || ev.button === 0)) {
                var pt = localCoords(ev);
                if (typeof opts.onTap === 'function') {
                    opts.onTap({
                        sx: pt.x,
                        sy: pt.y,
                        clientX: ev.clientX,
                        clientY: ev.clientY,
                        pointerType: ev.pointerType || 'mouse',
                        shiftKey: ev.shiftKey,
                        metaKey: ev.metaKey,
                        ctrlKey: ev.ctrlKey,
                    });
                }
            }
        }

        canvas.addEventListener('pointerup', handlePointerEnd);
        canvas.addEventListener('pointercancel', handlePointerEnd);
        canvas.addEventListener('pointerleave', function (ev) {
            if (pointers.size === 0 && ev.pointerType !== 'touch' && typeof opts.onLeave === 'function') {
                opts.onLeave();
            }
        });

        return {
            reset: function () {
                pointers.clear();
                dragPointerId = null;
                dragMoved = false;
                if (stageEl) stageEl.classList.remove('is-dragging');
            },
        };
    }

    window.TreeHosterViz = {
        getTheme: getTheme,
        onThemeChange: onThemeChange,
        themeHsl: themeHsl,
        hslCss: hslCss,
        createColorEngine: createColorEngine,
        wirePopovers: wirePopovers,
        wireListKeyboard: wireListKeyboard,
        drawRoundedRect: drawRoundedRect,
        truncateText: truncateText,
        downloadCanvasPng: downloadCanvasPng,
        wireFullscreen: wireFullscreen,
        wireCanvasPanZoom: wireCanvasPanZoom,
    };
})();
