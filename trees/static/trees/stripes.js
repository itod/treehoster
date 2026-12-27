/* TreeHoster Lineage Stripes ("Genealogy Stratigraphy" / Ancestor Tapestry)
 * Powers both the full-page view (/tree/<slug>/stripes/) and lightweight
 * embedded banners via [[stripes:...]] shortcodes on Home & Story pages.
 * Zero external dependencies; 3-theme aware; strict CSP safe. */
(function () {
    'use strict';

    var VIZ = window.TreeHosterViz;
    if (!VIZ) return;

    var EVIDENCE_COLORS_LIGHT = [
        { fill: '#e5dfd3', stroke: '#c7bfb0', label: 'Uncited (GEDCOM only)' },
        { fill: '#e2c48c', stroke: '#b9934c', label: 'Cited / Scan Only' },
        { fill: '#7aa7c7', stroke: '#4c7ea3', label: 'Transcribed' },
        { fill: '#5b9e76', stroke: '#3a7552', label: 'Transcribed & Translated' },
    ];
    var EVIDENCE_COLORS_DARK = [
        { fill: '#33302b', stroke: '#4e4840', label: 'Uncited (GEDCOM only)' },
        { fill: '#755828', stroke: '#9f7836', label: 'Cited / Scan Only' },
        { fill: '#2f5878', stroke: '#497ea6', label: 'Transcribed' },
        { fill: '#2c6145', stroke: '#448a64', label: 'Transcribed & Translated' },
    ];

    var TOWN_PALETTE = [
        [208, 36], [34, 40], [136, 30], [350, 34], [268, 28],
        [176, 32], [48, 40], [16, 36], [228, 30], [96, 30],
        [312, 28], [192, 34],
    ];

    function relationLabel(level, gender) {
        if (level === 0) return 'Root / Focus';
        var base = gender === 'male' ? 'father' : (gender === 'female' ? 'mother' : 'parent');
        if (level === 1) return base.charAt(0).toUpperCase() + base.slice(1);
        if (level === 2) return 'Grand' + base;
        if (level === 3) return 'Great-grand' + base;
        return (level - 2) + 'x Great-grand' + base;
    }

    function resolveColorModeShorthand(raw, tagGroups) {
        if (!raw) return null;
        var val = String(raw).trim().toLowerCase();
        if (val === 'evidence' || val === 'village' || val === 'quadrant' || val === 'gender') return val;
        if (val.indexOf('group:') === 0) return raw;
        if (val === 'lob' || val === 'birth' || val === 'origin') {
            var lob = (tagGroups || []).find(function (g) { return (g.prefix || '').toLowerCase() === 'lob::'; });
            if (lob) return 'group:' + lob.id;
        }
        if (val === 'sur' || val === 'surname') {
            var sur = (tagGroups || []).find(function (g) { return (g.prefix || '').toLowerCase() === 'sur::'; });
            if (sur) return 'group:' + sur.id;
        }
        return null;
    }

    function createStripeColorResolver(data, colorEngine) {
        var topTowns = data.top_towns || [];
        var townIndex = {};
        topTowns.forEach(function (t, i) { townIndex[t] = i; });
        var shuffleSeed = 0;

        function resolve(slot, mode, theme) {
            if (!slot) {
                return {
                    fill: theme.isDark ? '#22201d' : '#f1ede4',
                    stroke: theme.isDark ? '#34302a' : '#e0d9ca',
                    key: '__missing__',
                    label: 'Unknown / Brick Wall',
                };
            }
            if (slot.private) {
                return { fill: theme.privateFill, stroke: theme.border, key: '__private__', label: 'Private' };
            }
            if (mode === 'evidence') {
                var ramp = theme.isDark ? EVIDENCE_COLORS_DARK : EVIDENCE_COLORS_LIGHT;
                var tier = Math.max(0, Math.min(3, slot.tier || 0));
                return { fill: ramp[tier].fill, stroke: ramp[tier].stroke, key: 'tier:' + tier, label: ramp[tier].label };
            }
            if (mode === 'village') {
                var town = slot.town || '';
                if (!town) {
                    return {
                        fill: VIZ.hslCss(VIZ.themeHsl(38, 8, 89, theme, true)),
                        stroke: theme.border,
                        key: '__unknown_town__',
                        label: 'Unspecified Village',
                    };
                }
                if (Object.prototype.hasOwnProperty.call(townIndex, town)) {
                    var hs = TOWN_PALETTE[(townIndex[town] + shuffleSeed) % TOWN_PALETTE.length];
                    return {
                        fill: VIZ.hslCss(VIZ.themeHsl(hs[0], hs[1], 76, theme, false)),
                        stroke: VIZ.hslCss(VIZ.themeHsl(hs[0], hs[1] + 10, theme.isDark ? 42 : 56, theme, false)),
                        key: 'town:' + town,
                        label: town,
                    };
                }
                return {
                    fill: VIZ.hslCss(VIZ.themeHsl(38, 12, 83, theme, true)),
                    stroke: theme.border,
                    key: '__other_towns__',
                    label: 'Other Villages',
                };
            }
            return colorEngine.fillForPerson(slot, mode, theme, { lightness: 77 });
        }

        return {
            resolve: resolve,
            shuffle: function () {
                shuffleSeed = (shuffleSeed + 3) % TOWN_PALETTE.length;
                if (colorEngine.shuffle) colorEngine.shuffle();
            },
        };
    }

    /**
     * Core Stripes renderer used by both the full-page view and inline [[stripes]] embeds.
     */
    function mountStripesWidget(opts) {
        var data = opts.data;
        var canvas = opts.canvas;
        var legendEl = opts.legendEl;
        var tooltipEl = opts.tooltipEl;
        var isEmbed = !!opts.isEmbed;

        var colorEngine = VIZ.createColorEngine(data.tag_groups || [], data.tags || []);
        var resolver = createStripeColorResolver(data, colorEngine);
        var slots = data.slots || {};

        var state = {
            colorMode: opts.initialColorMode || data.default_color_mode || 'quadrant',
            maxGen: opts.initialGens || data.default_gens || 6,
            layout: opts.initialCompact ? 'compact' : 'pedigree',
            order: 'stratigraphy',
            showLabels: !isEmbed,
            highlightKey: null,
            pinnedKey: null,
            hoverRect: null,
            rects: [],
            legendItems: [],
        };

        function buildBandGeometry(cssW, cssH, padLeft, padRight, padTop, padBot) {
            var gens = [];
            if (state.order === 'stratigraphy') {
                for (var g = state.maxGen; g >= 0; g--) gens.push(g);
            } else {
                for (var g2 = 0; g2 <= state.maxGen; g2++) gens.push(g2);
            }
            var bandCount = gens.length;
            var gapY = isEmbed ? 2 : 4;
            var usableH = Math.max(40, cssH - padTop - padBot - gapY * Math.max(0, bandCount - 1));
            var bandH = usableH / Math.max(1, bandCount);
            var usableW = Math.max(100, cssW - padLeft - padRight);
            return { gens: gens, bandH: bandH, gapY: gapY, usableW: usableW };
        }

        function renderToContext(ctx, cssW, cssH, theme, optsDraw) {
            optsDraw = optsDraw || {};
            var padLeft = isEmbed ? 0 : 62;
            var padRight = isEmbed ? 0 : 14;
            var padTop = optsDraw.padTop != null ? optsDraw.padTop : (isEmbed ? 4 : 12);
            var padBot = optsDraw.padBot != null ? optsDraw.padBot : (isEmbed ? 4 : 12);

            var geom = buildBandGeometry(cssW, cssH, padLeft, padRight, padTop, padBot);
            var rects = [];
            var legendMap = new Map();
            var activeKey = state.pinnedKey || state.highlightKey;

            ctx.fillStyle = optsDraw.bgFill || theme.surface;
            ctx.fillRect(0, 0, cssW, cssH);

            for (var r = 0; r < geom.gens.length; r++) {
                var g = geom.gens[r];
                var y = padTop + r * (geom.bandH + geom.gapY);
                var startIdx = 1 << g;
                var slotCount = 1 << g;

                if (!isEmbed) {
                    ctx.fillStyle = theme.textMuted;
                    ctx.font = '600 11px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
                    ctx.textAlign = 'right';
                    ctx.textBaseline = 'middle';
                    ctx.fillText('Gen ' + g, padLeft - 10, y + geom.bandH * 0.5);
                }

                var itemsInBand = [];
                if (state.layout === 'compact') {
                    for (var sIdx = startIdx; sIdx < startIdx + slotCount; sIdx++) {
                        var sObj = slots[String(sIdx)];
                        if (sObj) itemsInBand.push({ idx: sIdx, slot: sObj });
                    }
                    if (!itemsInBand.length) {
                        itemsInBand.push({ idx: startIdx, slot: null });
                    }
                } else {
                    for (var pIdx = startIdx; pIdx < startIdx + slotCount; pIdx++) {
                        itemsInBand.push({ idx: pIdx, slot: slots[String(pIdx)] || null });
                    }
                }

                var nBand = itemsInBand.length;
                var cellW = geom.usableW / nBand;

                for (var c = 0; c < nBand; c++) {
                    var entry = itemsInBand[c];
                    var x = padLeft + c * cellW;
                    var sw = resolver.resolve(entry.slot, state.colorMode, theme);

                    if (entry.slot && sw.key !== '__missing__') {
                        if (!legendMap.has(sw.key)) {
                            legendMap.set(sw.key, { key: sw.key, label: sw.label, fill: sw.fill, stroke: sw.stroke, count: 0 });
                        }
                        legendMap.get(sw.key).count++;
                    }

                    var dimmed = activeKey && sw.key !== activeKey;
                    ctx.save();
                    if (dimmed) ctx.globalAlpha = 0.22;
                    ctx.fillStyle = sw.fill;
                    ctx.fillRect(x, y, Math.max(0.75, cellW - (cellW > 6 ? 1 : 0)), geom.bandH);

                    if (entry.slot && cellW >= 4) {
                        ctx.strokeStyle = theme.isDark ? 'rgba(0,0,0,0.28)' : 'rgba(255,255,255,0.45)';
                        ctx.lineWidth = 0.75;
                        ctx.strokeRect(x + 0.35, y + 0.35, Math.max(0, cellW - 1.2), Math.max(0, geom.bandH - 0.7));
                    }

                    if (state.showLabels && entry.slot && !entry.slot.private && cellW >= 82 && geom.bandH >= 22) {
                        ctx.fillStyle = theme.text;
                        ctx.font = '600 11.5px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
                        ctx.textAlign = 'center';
                        ctx.textBaseline = 'middle';
                        var lbl = VIZ.truncateText(ctx, entry.slot.name, cellW - 12);
                        ctx.fillText(lbl, x + cellW * 0.5, y + geom.bandH * 0.5);
                    }
                    ctx.restore();

                    if (state.hoverRect && state.hoverRect.idx === entry.idx && entry.slot) {
                        ctx.save();
                        ctx.strokeStyle = theme.focusStroke;
                        ctx.lineWidth = 2;
                        ctx.strokeRect(x + 1, y + 1, Math.max(1, cellW - 2), Math.max(1, geom.bandH - 2));
                        ctx.restore();
                    }

                    rects.push({
                        x: x,
                        y: y,
                        w: cellW,
                        h: geom.bandH,
                        idx: entry.idx,
                        level: g,
                        slot: entry.slot,
                        swatch: sw,
                    });
                }
            }

            if (!optsDraw.skipStateUpdate) {
                state.rects = rects;
                state.legendItems = Array.from(legendMap.values()).sort(function (a, b) {
                    return b.count - a.count || a.label.localeCompare(b.label);
                });
            }
        }

        function renderLegend() {
            if (!legendEl) return;
            legendEl.textContent = '';
            if (!state.legendItems.length) return;
            var activeKey = state.pinnedKey || state.highlightKey;
            state.legendItems.forEach(function (item) {
                var btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'th-stripes-legend-chip' + (activeKey === item.key ? ' is-active' : '');
                btn.setAttribute('aria-pressed', state.pinnedKey === item.key ? 'true' : 'false');
                var dot = document.createElement('span');
                dot.className = 'th-stripes-legend-swatch';
                dot.style.backgroundColor = item.fill;
                dot.style.borderColor = item.stroke;
                var txt = document.createElement('span');
                txt.textContent = item.label + ' (' + item.count + ')';
                btn.appendChild(dot);
                btn.appendChild(txt);

                btn.addEventListener('mouseenter', function () {
                    if (!state.pinnedKey) {
                        state.highlightKey = item.key;
                        draw(false);
                    }
                });
                btn.addEventListener('mouseleave', function () {
                    if (!state.pinnedKey) {
                        state.highlightKey = null;
                        draw(false);
                    }
                });
                btn.addEventListener('click', function () {
                    state.pinnedKey = state.pinnedKey === item.key ? null : item.key;
                    state.highlightKey = null;
                    draw(true);
                });
                legendEl.appendChild(btn);
            });
        }

        function draw(rebuildLegend) {
            if (!canvas) return;
            var rect = canvas.getBoundingClientRect();
            var cssW = Math.max(240, Math.round(rect.width || canvas.parentElement.clientWidth || 720));
            var bandUnit = isEmbed ? 20 : Math.max(28, Math.min(48, Math.round(340 / (state.maxGen + 1))));
            var cssH = isEmbed
                ? Math.max(116, Math.min(200, (state.maxGen + 1) * bandUnit + 12))
                : Math.max(290, (state.maxGen + 1) * (bandUnit + 4) + 24);
            var dpr = Math.min(window.devicePixelRatio || 1, 2);

            canvas.style.height = cssH + 'px';
            if (canvas.width !== Math.round(cssW * dpr) || canvas.height !== Math.round(cssH * dpr)) {
                canvas.width = Math.round(cssW * dpr);
                canvas.height = Math.round(cssH * dpr);
            }
            var ctx = canvas.getContext('2d');
            ctx.save();
            ctx.scale(dpr, dpr);
            renderToContext(ctx, cssW, cssH, VIZ.getTheme());
            ctx.restore();
            if (rebuildLegend !== false) renderLegend();
        }

        function hitTest(sx, sy) {
            for (var i = 0; i < state.rects.length; i++) {
                var r = state.rects[i];
                if (sx >= r.x && sx <= r.x + r.w && sy >= r.y && sy <= r.y + r.h) {
                    return r;
                }
            }
            return null;
        }

        function showTooltip(hit, clientX, clientY) {
            if (!tooltipEl) return;
            if (!hit || !hit.slot) {
                tooltipEl.hidden = true;
                return;
            }
            var s = hit.slot;
            tooltipEl.textContent = '';
            var title = document.createElement('div');
            title.className = 'th-tip-title';
            title.textContent = s.name + (s.years ? ' (' + s.years + ')' : '');
            tooltipEl.appendChild(title);

            var line1 = document.createElement('div');
            line1.className = 'th-tip-meta';
            line1.textContent = 'Gen ' + hit.level + ' \u00b7 ' + relationLabel(hit.level, s.gender) + ' (#' + hit.idx + ')';
            tooltipEl.appendChild(line1);

            var bits = [];
            if (hit.swatch && hit.swatch.label) bits.push(hit.swatch.label);
            if (s.town && (!hit.swatch || hit.swatch.label !== s.town)) bits.push(s.town);
            if (s.citation_count > 0) bits.push(s.citation_count + (s.citation_count === 1 ? ' citation' : ' citations'));
            if (s.implex_count > 1) bits.push('appears ' + s.implex_count + '\u00d7 (pedigree collapse)');
            if (bits.length) {
                var line2 = document.createElement('div');
                line2.className = 'th-tip-meta';
                line2.textContent = bits.join(' \u00b7 ');
                tooltipEl.appendChild(line2);
            }

            tooltipEl.hidden = false;
            var pad = 14;
            var tw = tooltipEl.offsetWidth || 220;
            var th = tooltipEl.offsetHeight || 72;
            var left = Math.min(window.innerWidth - tw - pad, clientX + 14);
            var top = clientY + 14;
            if (top + th + pad > window.innerHeight) top = Math.max(pad, clientY - th - 14);
            tooltipEl.style.left = Math.max(pad, left) + 'px';
            tooltipEl.style.top = top + 'px';
        }

        function exportPosterPng() {
            var theme = VIZ.getTheme();
            var expW = 1800;
            var headerH = 92;
            var stripeH = Math.max(460, (state.maxGen + 1) * 58);
            var legendH = state.legendItems.length ? 86 : 24;
            var expH = headerH + stripeH + legendH;

            var off = document.createElement('canvas');
            off.width = expW;
            off.height = expH;
            var ctx = off.getContext('2d');

            ctx.fillStyle = theme.bg;
            ctx.fillRect(0, 0, expW, expH);

            // Title block
            ctx.fillStyle = theme.text;
            ctx.font = '600 32px Georgia, "Times New Roman", serif';
            ctx.textAlign = 'left';
            ctx.textBaseline = 'top';
            ctx.fillText(data.tree ? data.tree.name + ' \u2014 Lineage Stripes' : 'Lineage Stripes', 62, 24);

            ctx.fillStyle = theme.textMuted;
            ctx.font = '400 18px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
            var sub = (data.focus ? data.focus.name : '') + ' \u00b7 ' + (state.maxGen + 1) + ' generations';
            ctx.fillText(sub, 62, 62);

            renderToContext(ctx, expW, headerH + stripeH, theme, {
                padTop: headerH,
                padBot: 16,
                bgFill: theme.bg,
                skipStateUpdate: true,
            });

            // Legend footer
            if (state.legendItems.length) {
                var lx = 62;
                var ly = headerH + stripeH + 18;
                ctx.font = '500 16px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
                ctx.textBaseline = 'middle';
                state.legendItems.slice(0, 12).forEach(function (it) {
                    var labelTxt = it.label + ' (' + it.count + ')';
                    var itemW = 24 + ctx.measureText(labelTxt).width + 22;
                    if (lx + itemW > expW - 40) {
                        lx = 62;
                        ly += 28;
                    }
                    ctx.fillStyle = it.fill;
                    ctx.fillRect(lx, ly - 7, 14, 14);
                    ctx.strokeStyle = it.stroke;
                    ctx.lineWidth = 1;
                    ctx.strokeRect(lx, ly - 7, 14, 14);
                    ctx.fillStyle = theme.text;
                    ctx.fillText(labelTxt, lx + 20, ly);
                    lx += itemW;
                });
            }

            VIZ.downloadCanvasPng(off, (data.tree ? data.tree.slug : 'lineage') + '-stripes.png');
        }

        // Pointer interactions (hover + click/tap)
        canvas.addEventListener('pointermove', function (ev) {
            if (ev.pointerType === 'touch') return;
            var rect = canvas.getBoundingClientRect();
            var hit = hitTest(ev.clientX - rect.left, ev.clientY - rect.top);
            var prevIdx = state.hoverRect ? state.hoverRect.idx : null;
            var nextIdx = hit ? hit.idx : null;
            state.hoverRect = hit;
            canvas.style.cursor = hit && hit.slot ? 'pointer' : 'default';
            if (prevIdx !== nextIdx) draw(false);
            showTooltip(hit, ev.clientX, ev.clientY);
        });

        canvas.addEventListener('pointerleave', function () {
            if (state.hoverRect) {
                state.hoverRect = null;
                draw(false);
            }
            if (tooltipEl) tooltipEl.hidden = true;
        });

        canvas.addEventListener('click', function (ev) {
            var rect = canvas.getBoundingClientRect();
            var hit = hitTest(ev.clientX - rect.left, ev.clientY - rect.top);
            if (!hit || !hit.slot || hit.slot.private) return;
            if (tooltipEl) tooltipEl.hidden = true;
            if (typeof opts.onSelectSlot === 'function') {
                opts.onSelectSlot(hit, ev.clientX, ev.clientY);
            } else if (hit.slot.url) {
                window.location.href = hit.slot.url;
            }
        });

        VIZ.onThemeChange(function () { draw(true); });
        window.addEventListener('resize', function () { draw(false); });

        draw(true);

        return {
            state: state,
            draw: draw,
            shuffle: function () {
                resolver.shuffle();
                draw(true);
            },
            exportPosterPng: exportPosterPng,
        };
    }

    // -----------------------------------------------------------------------
    // 1. Full-page Lineage Stripes (/tree/<slug>/stripes/)
    // -----------------------------------------------------------------------
    var pageDataEl = document.getElementById('stripes-chart-data');
    if (pageDataEl) {
        var PAGE_DATA = JSON.parse(pageDataEl.textContent || '{}');
        var colorSelect = document.getElementById('stripes-color-select');
        var gensSelect = document.getElementById('stripes-gens-select');
        var layoutSelect = document.getElementById('stripes-layout-select');
        var orderSelect = document.getElementById('stripes-order-select');
        var labelsToggle = document.getElementById('stripes-labels-toggle');
        var shuffleBtn = document.getElementById('stripes-shuffle-btn');
        var exportBtn = document.getElementById('stripes-export-btn');
        var statsBadge = document.getElementById('stripes-stats-badge');

        var actionCard = document.getElementById('stripes-action-card');
        var actionClose = document.getElementById('stripes-action-close');
        var actionName = document.getElementById('stripes-action-name');
        var actionMeta = document.getElementById('stripes-action-meta');
        var actionLinks = document.getElementById('stripes-action-links');

        // Insert TagGroups at the top of the Color dropdown
        if (colorSelect && PAGE_DATA.tag_groups && PAGE_DATA.tag_groups.length) {
            var firstBuiltIn = colorSelect.firstChild;
            PAGE_DATA.tag_groups.forEach(function (g) {
                var opt = document.createElement('option');
                opt.value = 'group:' + g.id;
                opt.textContent = g.name;
                colorSelect.insertBefore(opt, firstBuiltIn);
            });
            colorSelect.value = PAGE_DATA.default_color_mode || colorSelect.value;
        }
        if (gensSelect) {
            gensSelect.value = String(PAGE_DATA.default_gens || 6);
        }
        if (statsBadge && PAGE_DATA.summary) {
            var sm = PAGE_DATA.summary;
            var txt = sm.unique_ancestors + ' unique ancestors across ' + (PAGE_DATA.max_populated_gen + 1) + ' generations';
            if (sm.documented_count > 0) txt += ' \u00b7 ' + sm.documented_pct + '% cited';
            statsBadge.textContent = txt;
        }

        function hideActionCard() {
            if (actionCard) actionCard.hidden = true;
        }
        if (actionClose) actionClose.addEventListener('click', hideActionCard);
        document.addEventListener('click', function (ev) {
            if (actionCard && !actionCard.hidden && !actionCard.contains(ev.target) && ev.target.id !== 'stripes-canvas') {
                hideActionCard();
            }
        });

        var widget = mountStripesWidget({
            data: PAGE_DATA,
            canvas: document.getElementById('stripes-canvas'),
            legendEl: document.getElementById('stripes-legend'),
            tooltipEl: document.getElementById('stripes-tooltip'),
            isEmbed: false,
            initialColorMode: colorSelect ? colorSelect.value : PAGE_DATA.default_color_mode,
            initialGens: gensSelect ? Number(gensSelect.value) : PAGE_DATA.default_gens,
            onSelectSlot: function (hit, clientX, clientY) {
                if (!actionCard) return;
                var s = hit.slot;
                actionName.textContent = s.name;
                var metaBits = ['Gen ' + hit.level + ' (' + relationLabel(hit.level, s.gender) + ')'];
                if (s.years) metaBits.push(s.years);
                if (s.town) metaBits.push(s.town);
                actionMeta.textContent = metaBits.join(' \u00b7 ');
                actionLinks.textContent = '';

                [
                    { label: 'View Profile', url: s.url, cls: 'btn btn-primary btn-sm' },
                    { label: 'Recenter Stripes', url: s.stripes_url, cls: 'btn btn-secondary btn-sm' },
                    { label: 'Fan Chart', url: s.fan_url, cls: 'btn btn-secondary btn-sm' },
                    { label: 'Ancestor Map', url: s.map_url, cls: 'btn btn-secondary btn-sm' },
                ].forEach(function (lnk) {
                    if (!lnk.url) return;
                    var a = document.createElement('a');
                    a.className = lnk.cls;
                    a.href = lnk.url;
                    a.textContent = lnk.label;
                    actionLinks.appendChild(a);
                });

                actionCard.hidden = false;
                var pad = 12;
                var cw = actionCard.offsetWidth || 260;
                var ch = actionCard.offsetHeight || 130;
                actionCard.style.left = Math.max(pad, Math.min(window.innerWidth - cw - pad, clientX + 10)) + 'px';
                actionCard.style.top = Math.max(pad, Math.min(window.innerHeight - ch - pad, clientY + 10)) + 'px';
            },
        });

        if (colorSelect) {
            colorSelect.addEventListener('change', function () {
                widget.state.colorMode = colorSelect.value;
                widget.state.pinnedKey = null;
                widget.draw(true);
            });
        }
        if (gensSelect) {
            gensSelect.addEventListener('change', function () {
                widget.state.maxGen = Number(gensSelect.value) || 6;
                widget.draw(true);
            });
        }
        if (layoutSelect) {
            layoutSelect.addEventListener('change', function () {
                widget.state.layout = layoutSelect.value;
                widget.draw(true);
            });
        }
        if (orderSelect) {
            orderSelect.addEventListener('change', function () {
                widget.state.order = orderSelect.value;
                widget.draw(false);
            });
        }
        if (labelsToggle) {
            labelsToggle.addEventListener('change', function () {
                widget.state.showLabels = labelsToggle.checked;
                widget.draw(false);
            });
        }
        if (shuffleBtn) shuffleBtn.addEventListener('click', function () { widget.shuffle(); });
        if (exportBtn) exportBtn.addEventListener('click', function () { widget.exportPosterPng(); });

        // Focus Person Picker Popover
        VIZ.wirePopovers();
        var focusInput = document.getElementById('stripes-focus-search');
        var focusResults = document.getElementById('stripes-focus-results');
        if (focusInput && focusResults && PAGE_DATA.people_picker) {
            var kbd = VIZ.wireListKeyboard(focusInput, focusResults, { itemSelector: '.viz-ev-focus-item' });
            function renderPicker(q) {
                var ql = (q || '').trim().toLowerCase();
                focusResults.textContent = '';
                var shown = 0;
                for (var i = 0; i < PAGE_DATA.people_picker.length && shown < 40; i++) {
                    var p = PAGE_DATA.people_picker[i];
                    if (ql && p.name.toLowerCase().indexOf(ql) === -1 && (p.years || '').toLowerCase().indexOf(ql) === -1) continue;
                    var a = document.createElement('a');
                    a.className = 'viz-ev-focus-item';
                    a.href = p.url;
                    a.setAttribute('role', 'option');
                    var n = document.createElement('span');
                    n.className = 'viz-ev-focus-name';
                    n.textContent = p.name;
                    a.appendChild(n);
                    if (p.years) {
                        var y = document.createElement('span');
                        y.className = 'viz-ev-focus-years';
                        y.textContent = p.years;
                        a.appendChild(y);
                    }
                    focusResults.appendChild(a);
                    shown++;
                }
                kbd.reset(!!ql);
            }
            renderPicker('');
            focusInput.addEventListener('input', function () { renderPicker(focusInput.value); });
        }
    }

    // -----------------------------------------------------------------------
    // 2. Embedded [[stripes:...]] banners on Home & Story pages
    // -----------------------------------------------------------------------
    var embeds = document.querySelectorAll('.th-stripes-embed-host[data-th-stripes-url]');
    if (embeds.length) {
        var sharedTip = document.createElement('div');
        sharedTip.className = 'viz-fixed-tooltip';
        sharedTip.hidden = true;
        document.body.appendChild(sharedTip);

        embeds.forEach(function (host) {
            var dataUrl = host.getAttribute('data-th-stripes-url');
            if (!dataUrl) return;
            fetch(dataUrl, { credentials: 'same-origin' })
                .then(function (resp) { return resp.ok ? resp.json() : null; })
                .then(function (payload) {
                    if (!payload || !payload.slots) return;
                    host.textContent = '';
                    var canvas = document.createElement('canvas');
                    canvas.className = 'th-stripes-canvas th-stripes-embed-canvas';
                    var legend = document.createElement('div');
                    legend.className = 'th-stripes-legend th-stripes-embed-legend';
                    host.appendChild(canvas);
                    host.appendChild(legend);

                    var reqColor = resolveColorModeShorthand(host.getAttribute('data-th-stripes-color'), payload.tag_groups);
                    var reqGens = parseInt(host.getAttribute('data-th-stripes-gens') || '', 10);
                    var reqCompact = host.getAttribute('data-th-stripes-compact') === '1';

                    mountStripesWidget({
                        data: payload,
                        canvas: canvas,
                        legendEl: legend,
                        tooltipEl: sharedTip,
                        isEmbed: true,
                        initialColorMode: reqColor || payload.default_color_mode,
                        initialGens: (reqGens >= 3 && reqGens <= 10) ? reqGens : Math.min(payload.default_gens || 6, 6),
                        initialCompact: reqCompact,
                    });
                })
                .catch(function () { /* keep graceful fallback link */ });
        });
    }
})();
