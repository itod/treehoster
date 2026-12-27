(function () {
    'use strict';

    var TWO_PI = Math.PI * 2;
    var DEG_TO_RAD = Math.PI / 180;
    var R0 = 64; // Center root hub radius in world coordinates

    var FAN_THEMES = {
        light: {
            isDark: false,
            bg: '#faf9f5',
            divider: 'rgba(255, 255, 255, 0.8)',
            hubFill: '#ffffff',
            hubHover: '#f6f3eb',
            hubStroke: '#cfc9bc',
            hoverStroke: '#2f2d29',
            matchStroke: '#d97706',
            focusStroke: '#b45309',
            text: '#2b2824',
            textMuted: '#5e584e',
            textPrivate: '#706a60',
            privateFill: 'hsl(40, 8%, 88%)',
            privateHover: 'hsl(40, 8%, 82%)',
            exportSwatchBorder: 'rgba(0, 0, 0, 0.22)',
            exportLegendText: '#3a3731',
            exportCaption: '#6c665c',
            lightOffset: 0,
            satScale: 1,
        },
        sepia: {
            isDark: false,
            bg: '#f4ecd8',
            divider: 'rgba(250, 244, 228, 0.85)',
            hubFill: '#faf4e4',
            hubHover: '#efe5cd',
            hubStroke: '#c5b492',
            hoverStroke: '#34291b',
            matchStroke: '#b45309',
            focusStroke: '#92400e',
            text: '#34291b',
            textMuted: '#65553e',
            textPrivate: '#7d6c53',
            privateFill: 'hsl(38, 14%, 83%)',
            privateHover: 'hsl(38, 14%, 77%)',
            exportSwatchBorder: 'rgba(52, 41, 27, 0.28)',
            exportLegendText: '#34291b',
            exportCaption: '#6b5b45',
            lightOffset: -3.5,
            satScale: 0.96,
        },
        dark: {
            isDark: true,
            bg: '#191816',
            divider: 'rgba(25, 24, 22, 0.92)',
            hubFill: '#252320',
            hubHover: '#312e2a',
            hubStroke: '#4c463e',
            hoverStroke: '#efeae0',
            matchStroke: '#f59e0b',
            focusStroke: '#fbbf24',
            text: '#ede8df',
            textMuted: '#b5ada0',
            textPrivate: '#8f887c',
            privateFill: 'hsl(36, 8%, 22%)',
            privateHover: 'hsl(36, 8%, 28%)',
            exportSwatchBorder: 'rgba(235, 228, 214, 0.3)',
            exportLegendText: '#e7e2d8',
            exportCaption: '#a69f93',
            lightOffset: 0,
            satScale: 0.92,
        },
    };

    function getFanTheme() {
        var name = 'light';
        if (window.TreeHosterTheme && typeof window.TreeHosterTheme.get === 'function') {
            name = window.TreeHosterTheme.get();
        } else if (document.documentElement) {
            name = document.documentElement.getAttribute('data-theme') || 'light';
        }
        return FAN_THEMES[name] || FAN_THEMES.light;
    }

    function themeHsl(h, s, l, theme, isNeutral) {
        if (!theme || !theme.isDark) {
            var adjS = Math.max(4, Math.min(80, Math.round(s * (theme ? theme.satScale : 1))));
            var adjL = Math.max(12, Math.min(94, l + (theme ? theme.lightOffset : 0)));
            return { h: h, s: adjS, l: adjL };
        }
        if (isNeutral) {
            return { h: h, s: Math.min(12, Math.round(s * 0.8)), l: 21.5 };
        }
        // Map light archival pastels (l ~ 70..90) into deep restful dark-mode tones (l ~ 24..34)
        var darkS = Math.max(16, Math.min(52, Math.round(s * 0.92)));
        var darkL = Math.max(22, Math.min(36, 24 + (l - 72) * 0.55));
        return { h: h, s: darkS, l: darkL };
    }

    function hslCss(hsl) {
        return 'hsl(' + hsl.h + ', ' + hsl.s + '%, ' + hsl.l.toFixed(1) + '%)';
    }

    var ANGLE_LABELS = {
        180: 'Half Fan (180°)',
        210: 'Fan Chart (210°)',
        270: 'Wide Fan (270°)',
        360: 'Full Circle (360°)',
    };

    var COLOR_LABELS = {
        quadrant: 'By Quadrant',
        evidence: 'By Documentation',
    };

    var EVIDENCE_TIERS = [
        { tier: 3, label: 'Transcribed & Translated', hsl: { h: 148, s: 42, l: 64 }, neutral: false },
        { tier: 2, label: 'Transcribed (Original)',   hsl: { h: 176, s: 36, l: 74 }, neutral: false },
        { tier: 1, label: 'Scan / Citation Only',     hsl: { h: 38,  s: 62, l: 76 }, neutral: false },
        { tier: 0, label: 'Uncited',                  hsl: { h: 38,  s: 8,  l: 90 }, neutral: true },
    ];

    var UNKNOWN_GROUP_KEY = '__unknown__';

    // 4-quadrant archival palette (H, S): Paternal GF, Paternal GM, Maternal GF, Maternal GM
    var QUADRANT_HS = [
        [34, 26],   // Warm sand / ochre
        [124, 23],  // Soft sage green
        [206, 27],  // Soft slate blue
        [354, 24],  // Soft dusty rose
    ];

    function initFanChart() {
        var dataEl = document.getElementById('fan-chart-data');
        var stage = document.getElementById('fan-stage');
        var canvas = document.getElementById('fan-canvas');
        if (!dataEl || !stage || !canvas) {
            return;
        }

        var data;
        try {
            data = JSON.parse(dataEl.textContent);
        } catch (err) {
            return;
        }
        if (!data || !Array.isArray(data.nodes) || !data.nodes.length) {
            return;
        }

        var ctx = canvas.getContext('2d');
        var tooltipEl = document.getElementById('fan-tooltip');
        var countBadgeEl = document.getElementById('fan-count-badge');
        var colorBtn = document.getElementById('fan-color-btn');
        var colorLabel = document.getElementById('fan-color-label');
        var colorMenu = document.getElementById('fan-color-menu');
        var legendEl = document.getElementById('fan-legend');
        var legendTitleEl = document.getElementById('fan-legend-title');
        var legendListEl = document.getElementById('fan-legend-list');
        var legendFooterEl = document.getElementById('fan-legend-footer');
        var shuffleColorsBtn = document.getElementById('fan-shuffle-colors');
        var genBtn = document.getElementById('fan-gen-btn');
        var genLabel = document.getElementById('fan-gen-label');
        var genMenu = document.getElementById('fan-gen-menu');
        var angleBtn = document.getElementById('fan-angle-btn');
        var angleLabel = document.getElementById('fan-angle-label');
        var angleMenu = document.getElementById('fan-angle-menu');
        var zoomOutBtn = document.getElementById('fan-zoom-out');
        var zoomInBtn = document.getElementById('fan-zoom-in');
        var zoomFitBtn = document.getElementById('fan-zoom-fit');
        var exportBtn = document.getElementById('fan-export-btn');
        var fullscreenBtn = document.getElementById('fan-fullscreen-btn');
        var searchInput = document.getElementById('fan-search-input');
        var searchClear = document.getElementById('fan-search-clear');
        var searchResultsEl = document.getElementById('fan-search-results');

        var nodes = data.nodes;
        var treeTagGroups = Array.isArray(data.tag_groups) ? data.tag_groups : [];
        var treeTags = Array.isArray(data.tags) ? data.tags : [];
        var maxDataLevel = Math.max(0, data.max_level || 0);
        var maxGenerations = maxDataLevel + 1;

        // Fast lookups by Ahnentafel index, tag group id/slug, and tag id/slug
        var groupById = new Map();
        var groupBySlug = new Map();
        var exclusiveGroups = [];
        var tagsByGroupId = new Map();
        for (var gi = 0; gi < treeTagGroups.length; gi++) {
            var grp = treeTagGroups[gi];
            groupById.set(grp.id, grp);
            if (grp.slug) {
                groupBySlug.set(grp.slug, grp);
            }
            if (grp.is_exclusive) {
                exclusiveGroups.push(grp);
            }
            tagsByGroupId.set(grp.id, []);
        }

        var tagById = new Map();
        var tagBySlug = new Map();
        for (var ti = 0; ti < treeTags.length; ti++) {
            var tagObj = treeTags[ti];
            tagById.set(tagObj.id, tagObj);
            if (tagObj.slug) {
                tagBySlug.set(tagObj.slug, tagObj);
            }
            if (tagObj.group_id && tagsByGroupId.has(tagObj.group_id)) {
                tagsByGroupId.get(tagObj.group_id).push(tagObj);
            }
        }

        var nodeByIndex = new Map();
        var levelCounts = new Array(maxDataLevel + 1).fill(0);
        for (var i = 0; i < nodes.length; i++) {
            var n = nodes[i];
            var tagIds = Array.isArray(n.tag_ids) ? n.tag_ids : [];
            n.tagSet = new Set(tagIds);
            n.groupTagById = new Map();
            for (var k = 0; k < tagIds.length; k++) {
                var nt = tagById.get(tagIds[k]);
                if (nt && nt.group_id && !n.groupTagById.has(nt.group_id)) {
                    n.groupTagById.set(nt.group_id, nt);
                }
            }
            nodeByIndex.set(n.index, n);
            if (n.level >= 0 && n.level <= maxDataLevel) {
                levelCounts[n.level] += 1;
            }
        }

        // Cumulative person count up to each generation count (1..maxGenerations)
        var cumulativeCounts = new Array(maxGenerations + 1).fill(0);
        var running = 0;
        for (var lvl = 0; lvl <= maxDataLevel; lvl++) {
            running += levelCounts[lvl];
            cumulativeCounts[lvl + 1] = running;
        }

        // Precompute ring radii
        var ringInner = [0];
        var ringOuter = [R0];
        for (var g = 1; g <= maxDataLevel; g++) {
            var thick;
            if (g === 1) {
                thick = 84;
            } else if (g === 2) {
                thick = 94;
            } else if (g === 3) {
                thick = 110;
            } else {
                thick = Math.max(92, 118 - (g - 4) * 1.4);
            }
            ringInner[g] = ringOuter[g - 1];
            ringOuter[g] = ringInner[g] + thick;
        }

        // State
        var state = {
            generations: maxGenerations, // 1..maxGenerations (visible levels: 0..generations-1)
            angleDeg: 210,
            colorMode: 'quadrant', // 'quadrant' | 'group' | 'tag'
            selectedGroupId: null,
            selectedGroupTagKey: null,
            selectedTagId: null,
            panX: 0,
            panY: 0,
            scale: 1,
            width: 800,
            height: 600,
            dpr: window.devicePixelRatio || 1,
            hoveredNode: null,
            searchQuery: '',
            searchMatches: new Set(),
            focusedIndex: null,
            rafId: 0,
            animId: 0,
        };

        var tagHighlightHsl = { h: 162, s: 44, l: 72 };
        var tagUntaggedHsl = { h: 38, s: 10, l: 91 };
        function randomizeTagHighlightColor() {
            var nextHue = (tagHighlightHsl.h + 75 + Math.floor(Math.random() * 210)) % 360;
            tagHighlightHsl = { h: nextHue, s: 44, l: 72 };
        }

        // Random archival palette per TagGroup (golden-angle hue separation)
        var groupPalettes = new Map();
        function randomizeGroupColors(groupId) {
            var palette = new Map();
            var groupTags = (tagsByGroupId.get(groupId) || []).slice();
            // Fisher-Yates shuffle so every tag in the group gets a fresh random slot
            for (var j = groupTags.length - 1; j > 0; j--) {
                var k = Math.floor(Math.random() * (j + 1));
                var tmp = groupTags[j];
                groupTags[j] = groupTags[k];
                groupTags[k] = tmp;
            }
            var baseHue = Math.random() * 360;
            for (var idx = 0; idx < groupTags.length; idx++) {
                var hue = Math.round((baseHue + idx * 137.508) % 360);
                var sat = 34 + (idx % 3) * 6;   // 34%, 40%, 46%
                var lit = 77 + (idx % 2) * 3.5; // 77%, 80.5%
                palette.set(groupTags[idx].id, { h: hue, s: sat, l: lit });
            }
            groupPalettes.set(groupId, palette);
        }
        for (var eg = 0; eg < exclusiveGroups.length; eg++) {
            randomizeGroupColors(exclusiveGroups[eg].id);
        }

        function getGroupTagHsl(groupId, tagId) {
            var palette = groupPalettes.get(groupId);
            if (palette && tagId !== null && tagId !== undefined && palette.has(tagId)) {
                return palette.get(tagId);
            }
            return { h: 38, s: 8, l: 86 };
        }

        // Pointer / touch tracking
        var pointers = new Map();
        var dragPointerId = null;
        var dragStartX = 0;
        var dragStartY = 0;
        var dragOriginPanX = 0;
        var dragOriginPanY = 0;
        var dragMoved = false;
        var pinchStartDist = 0;
        var pinchStartScale = 1;
        var pinchWorldX = 0;
        var pinchWorldY = 0;

        function getSweep() {
            return state.angleDeg * DEG_TO_RAD;
        }

        function getStartAngle() {
            return -Math.PI / 2 - getSweep() / 2;
        }

        function getMaxScale() {
            var visMaxLevel = Math.max(1, state.generations - 1);
            var outerR = ringOuter[visMaxLevel] || R0;
            var minArc = (outerR * getSweep()) / Math.pow(2, visMaxLevel);
            // Ensure even deep outer generations (Gen 14-19) can be zoomed into legibly
            var needed = minArc > 0 ? 34 / minArc : 12;
            return Math.max(10, Math.min(240, needed));
        }

        function getVisibleMaxLevel() {
            return Math.min(maxDataLevel, Math.max(0, state.generations - 1));
        }

        function getNodeColor(node, isHover, isSearchMatch) {
            var theme = getFanTheme();

            if (node.private) {
                return isHover ? theme.privateHover : theme.privateFill;
            }

            if (state.colorMode === 'evidence') {
                var tierVal = typeof node.evidence_tier === 'number' ? node.evidence_tier : 0;
                if (node.level === 0 && tierVal === 0) {
                    return isHover ? theme.hubHover : theme.hubFill;
                }
                var tierInfo = EVIDENCE_TIERS[3 - Math.max(0, Math.min(3, tierVal))] || EVIDENCE_TIERS[3];
                var ec = themeHsl(tierInfo.hsl.h, tierInfo.hsl.s, tierInfo.hsl.l, theme, tierInfo.neutral);
                var eh = ec.h;
                var es = ec.s;
                var el = ec.l + (node.level > 0 && node.level % 2 === 1 ? (theme.isDark ? 1.6 : 1.2) : 0);
                if (isSearchMatch) {
                    es = Math.min(68, es + 14);
                    el = theme.isDark ? Math.min(46, el + 8) : Math.max(58, el - 5);
                }
                if (isHover) {
                    es = Math.min(64, es + 8);
                    el = theme.isDark ? Math.min(48, el + 7) : Math.max(54, el - 6);
                }
                return 'hsl(' + eh + ', ' + es + '%, ' + el.toFixed(1) + '%)';
            }

            if (state.colorMode === 'tag' && state.selectedTagId !== null) {
                var hasTag = node.tagSet && node.tagSet.has(state.selectedTagId);
                if (node.level === 0 && !hasTag) {
                    return isHover ? theme.hubHover : theme.hubFill;
                }
                var tb = hasTag ? tagHighlightHsl : tagUntaggedHsl;
                var tc = themeHsl(tb.h, tb.s, tb.l, theme, !hasTag);
                var th = tc.h;
                var ts = tc.s;
                var tl = tc.l + (node.level > 0 && node.level % 2 === 1 ? (theme.isDark ? 1.8 : 1.4) : 0);
                if (isSearchMatch) {
                    ts = Math.min(68, ts + 16);
                    tl = theme.isDark ? Math.min(46, tl + 8) : Math.max(58, tl - 6);
                }
                if (isHover) {
                    ts = Math.min(64, ts + 8);
                    tl = theme.isDark ? Math.min(48, tl + 7) : Math.max(54, tl - 6);
                }
                return 'hsl(' + th + ', ' + ts + '%, ' + tl.toFixed(1) + '%)';
            }

            if (state.colorMode === 'group' && state.selectedGroupId !== null) {
                var grpTag = node.groupTagById ? node.groupTagById.get(state.selectedGroupId) : null;
                var gKey = grpTag ? String(grpTag.id) : UNKNOWN_GROUP_KEY;
                if (node.level === 0 && !grpTag) {
                    return isHover ? theme.hubHover : theme.hubFill;
                }
                var base = getGroupTagHsl(state.selectedGroupId, grpTag ? grpTag.id : null);
                var bc = themeHsl(base.h, base.s, base.l, theme, !grpTag);
                var bh = bc.h;
                var bs = bc.s;
                var bl = bc.l + (node.level > 0 && node.level % 2 === 1 ? (theme.isDark ? 1.8 : 1.5) : 0);

                if (state.selectedGroupTagKey) {
                    if (gKey === state.selectedGroupTagKey) {
                        bs = Math.min(64, bs + 12);
                        bl = theme.isDark ? Math.min(44, bl + 6) : Math.max(62, bl - 4);
                    } else {
                        bs = Math.max(4, Math.round(bs * 0.25));
                        bl = theme.isDark ? Math.max(17, bl - 7) : Math.min(93, bl + 10);
                    }
                }
                if (isSearchMatch) {
                    bs = Math.min(68, bs + 16);
                    bl = theme.isDark ? Math.min(46, bl + 8) : Math.max(60, bl - 5);
                }
                if (isHover) {
                    bs = Math.min(64, bs + 8);
                    bl = theme.isDark ? Math.min(48, bl + 7) : Math.max(54, bl - 6);
                }
                return 'hsl(' + bh + ', ' + bs + '%, ' + bl.toFixed(1) + '%)';
            }

            if (node.level === 0) {
                return isHover ? theme.hubHover : theme.hubFill;
            }
            var h, s, l;
            if (node.level === 1) {
                // Gen 1: Father = warm sand, Mother = soft dusty blue
                if (node.index === 2) {
                    h = 34; s = 27; l = 77;
                } else {
                    h = 206; s = 28; l = 79;
                }
            } else {
                var count = Math.pow(2, node.level);
                var slot = node.index - count;
                var q = Math.min(3, Math.max(0, Math.floor((slot * 4) / count)));
                h = QUADRANT_HS[q][0];
                s = QUADRANT_HS[q][1];
                var step = Math.min(9.5, (node.level - 2) * 0.58);
                var alt = (node.level % 2 === 1) ? 1.2 : 0;
                l = 79 + step + alt;
            }
            var qc = themeHsl(h, s, l, theme, false);
            h = qc.h;
            s = qc.s;
            l = qc.l;
            if (isSearchMatch) {
                s = Math.min(64, s + 16);
                l = theme.isDark ? Math.min(46, l + 8) : Math.max(62, l - 5);
            }
            if (isHover) {
                s = Math.min(58, s + 8);
                l = theme.isDark ? Math.min(48, l + 7) : Math.max(56, l - 6);
            }
            return 'hsl(' + h + ', ' + s + '%, ' + l.toFixed(1) + '%)';
        }

        function computeBounds(visMaxLevel, angleDeg) {
            var sweep = angleDeg * DEG_TO_RAD;
            var startA = -Math.PI / 2 - sweep / 2;
            var minX = -R0;
            var maxX = R0;
            var minY = -R0;
            var maxY = R0;

            function includePoint(x, y) {
                if (x < minX) minX = x;
                if (x > maxX) maxX = x;
                if (y < minY) minY = y;
                if (y > maxY) maxY = y;
            }

            for (var i = 0; i < nodes.length; i++) {
                var n = nodes[i];
                if (n.level === 0 || n.level > visMaxLevel) continue;
                var rOut = ringOuter[n.level];
                var count = Math.pow(2, n.level);
                var slot = n.index - count;
                var slotAngle = sweep / count;
                var a0 = startA + slot * slotAngle;
                var a1 = a0 + slotAngle;
                var am = (a0 + a1) * 0.5;
                includePoint(Math.cos(a0) * rOut, Math.sin(a0) * rOut);
                includePoint(Math.cos(a1) * rOut, Math.sin(a1) * rOut);
                includePoint(Math.cos(am) * rOut, Math.sin(am) * rOut);
                // Check cardinal angles inside [a0, a1]
                var cardinals = [-Math.PI, -Math.PI / 2, 0, Math.PI / 2, Math.PI, -1.5 * Math.PI, 1.5 * Math.PI];
                for (var c = 0; c < cardinals.length; c++) {
                    var ca = cardinals[c];
                    if (ca >= a0 && ca <= a1) {
                        includePoint(Math.cos(ca) * rOut, Math.sin(ca) * rOut);
                    }
                }
            }

            return {
                minX: minX,
                maxX: maxX,
                minY: minY,
                maxY: maxY,
                width: maxX - minX,
                height: maxY - minY,
            };
        }

        function getFitCamera() {
            var bounds = computeBounds(getVisibleMaxLevel(), state.angleDeg);
            var padTop = 76;
            var padBottom = 94;
            var padSide = 36;
            var availW = Math.max(120, state.width - padSide * 2);
            var availH = Math.max(120, state.height - padTop - padBottom);
            var fitScale = Math.min(availW / bounds.width, availH / bounds.height);
            fitScale = Math.max(0.05, Math.min(2.2, fitScale));
            var cx = (bounds.minX + bounds.maxX) * 0.5;
            var cy = (bounds.minY + bounds.maxY) * 0.5;
            var targetScreenX = state.width * 0.5;
            var targetScreenY = padTop + availH * 0.5;
            return {
                scale: fitScale,
                panX: targetScreenX - cx * fitScale,
                panY: targetScreenY - cy * fitScale,
            };
        }

        function cancelAnimation() {
            if (state.animId) {
                cancelAnimationFrame(state.animId);
                state.animId = 0;
            }
        }

        function animateCameraTo(target, durationMs) {
            cancelAnimation();
            if (!durationMs || durationMs <= 0) {
                state.scale = target.scale;
                state.panX = target.panX;
                state.panY = target.panY;
                updateZoomReadout();
                scheduleRender();
                return;
            }
            var startTime = performance.now();
            var s0 = state.scale;
            var x0 = state.panX;
            var y0 = state.panY;
            var s1 = target.scale;
            var x1 = target.panX;
            var y1 = target.panY;

            function step(now) {
                var t = Math.min(1, (now - startTime) / durationMs);
                var ease = 1 - Math.pow(1 - t, 3);
                state.scale = s0 + (s1 - s0) * ease;
                state.panX = x0 + (x1 - x0) * ease;
                state.panY = y0 + (y1 - y0) * ease;
                updateZoomReadout();
                render();
                if (t < 1) {
                    state.animId = requestAnimationFrame(step);
                } else {
                    state.animId = 0;
                }
            }
            state.animId = requestAnimationFrame(step);
        }

        function fitToScreen(animate) {
            animateCameraTo(getFitCamera(), animate ? 260 : 0);
        }

        function zoomAround(screenX, screenY, factor) {
            cancelAnimation();
            var newScale = Math.max(0.04, Math.min(getMaxScale(), state.scale * factor));
            var wx = (screenX - state.panX) / state.scale;
            var wy = (screenY - state.panY) / state.scale;
            state.scale = newScale;
            state.panX = screenX - wx * newScale;
            state.panY = screenY - wy * newScale;
            updateZoomReadout();
            scheduleRender();
        }

        function updateZoomReadout() {
            if (!zoomFitBtn) return;
            var pct = Math.round(state.scale * 100);
            zoomFitBtn.textContent = pct + '%';
        }

        function updateCountBadge() {
            if (!countBadgeEl) return;
            var total = cumulativeCounts[state.generations] || nodes.length;
            countBadgeEl.textContent = total + (total === 1 ? ' person' : ' people');
        }

        function truncateText(c, text, maxWidth) {
            if (!text || maxWidth <= 0) return '';
            if (c.measureText(text).width <= maxWidth) {
                return text;
            }
            var ellipsis = '…';
            var ellW = c.measureText(ellipsis).width;
            if (ellW >= maxWidth) return '';
            var lo = 0;
            var hi = text.length;
            while (lo < hi) {
                var mid = (lo + hi + 1) >> 1;
                if (c.measureText(text.slice(0, mid)).width + ellW <= maxWidth) {
                    lo = mid;
                } else {
                    hi = mid - 1;
                }
            }
            return lo > 0 ? text.slice(0, lo).trimEnd() + ellipsis : '';
        }

        function wrapCenterText(c, text, maxWidth, maxLines) {
            var words = (text || '').split(/\s+/).filter(Boolean);
            if (!words.length) return [];
            var lines = [];
            var current = words[0];
            for (var i = 1; i < words.length; i++) {
                var candidate = current + ' ' + words[i];
                if (c.measureText(candidate).width <= maxWidth) {
                    current = candidate;
                } else {
                    lines.push(current);
                    current = words[i];
                    if (lines.length >= maxLines - 1) {
                        var rest = words.slice(i).join(' ');
                        current = truncateText(c, rest, maxWidth);
                        break;
                    }
                }
            }
            lines.push(truncateText(c, current, maxWidth));
            return lines.filter(Boolean);
        }

        function wrapWordsStrict(c, words, maxWidth) {
            var lines = [];
            var current = words[0];
            var overflow = c.measureText(current).width > maxWidth;
            for (var i = 1; i < words.length; i++) {
                var w = words[i];
                var candidate = current + ' ' + w;
                if (c.measureText(candidate).width <= maxWidth) {
                    current = candidate;
                } else {
                    lines.push(current);
                    current = w;
                    if (c.measureText(w).width > maxWidth) {
                        overflow = true;
                    }
                }
            }
            lines.push(current);
            return { lines: lines, overflow: overflow };
        }

        function fitMultiLineLabel(c, text, maxW, maxH, fontSizes, maxLines, fontPrefix, showYears, circleRadius) {
            var words = (text || '').split(/\s+/).filter(Boolean);
            if (!words.length) return null;

            for (var i = 0; i < fontSizes.length; i++) {
                var f = fontSizes[i];
                var lineGap = f * 1.18;
                var yrFont = f * 0.78;
                var yrBlock = showYears ? yrFont * 1.45 : 0;
                c.font = fontPrefix + f + 'px Georgia, "Times New Roman", serif';
                var wrapped = wrapWordsStrict(c, words, maxW);
                var totalH = wrapped.lines.length * lineGap + yrBlock;
                if (!wrapped.overflow && wrapped.lines.length <= maxLines && totalH <= maxH) {
                    var fitsCircle = true;
                    if (circleRadius) {
                        var yTop = -totalH * 0.5 + lineGap * 0.5;
                        for (var li = 0; li < wrapped.lines.length; li++) {
                            var ly = yTop + li * lineGap;
                            var halfEdge = Math.abs(ly) + f * 0.55;
                            if (halfEdge >= circleRadius * 0.92) {
                                fitsCircle = false;
                                break;
                            }
                            var chord = 2 * Math.sqrt(Math.max(0, circleRadius * circleRadius - halfEdge * halfEdge)) * 0.92;
                            if (c.measureText(wrapped.lines[li]).width > chord) {
                                fitsCircle = false;
                                break;
                            }
                        }
                    }
                    if (fitsCircle) {
                        return { font: f, lines: wrapped.lines, lineGap: lineGap, yrFont: yrFont, totalH: totalH };
                    }
                }
            }

            // Fallback: smallest candidate font with clean truncation
            var fallbackF = fontSizes[fontSizes.length - 1];
            var fbLineGap = fallbackF * 1.18;
            var fbYrFont = fallbackF * 0.78;
            var fbYrBlock = showYears ? fbYrFont * 1.45 : 0;
            var allowedLines = Math.max(1, Math.min(maxLines, Math.floor((maxH - fbYrBlock) / fbLineGap)));
            c.font = fontPrefix + fallbackF + 'px Georgia, "Times New Roman", serif';
            var fbMaxW = circleRadius && allowedLines >= 3 ? maxW * 0.88 : maxW;
            var fbLines = wrapCenterText(c, text, fbMaxW, allowedLines);
            var fbTotalH = fbLines.length * fbLineGap + fbYrBlock;
            return { font: fallbackF, lines: fbLines, lineGap: fbLineGap, yrFont: fbYrFont, totalH: fbTotalH };
        }

        function drawFanToContext(c, width, height, panX, panY, scale, visMaxLevel, angleDeg, hoveredNode, searchMatches, focusedIndex) {
            var theme = getFanTheme();
            var sweep = angleDeg * DEG_TO_RAD;
            var startA = -Math.PI / 2 - sweep / 2;

            c.save();
            c.fillStyle = theme.bg;
            c.fillRect(0, 0, width, height);

            c.translate(panX, panY);
            c.scale(scale, scale);

            // Viewport world bounds for fast frustum culling
            var margin = 140 / scale;
            var visMinX = -panX / scale - margin;
            var visMaxX = (width - panX) / scale + margin;
            var visMinY = -panY / scale - margin;
            var visMaxY = (height - panY) / scale + margin;

            var dividerWidth = Math.max(0.45 / scale, 0.55);
            var dividerColor = theme.divider;

            var hoveredDrawInfo = null;
            var matchDrawList = [];

            // 1. Draw ancestor wedges (Gen 1..visMaxLevel)
            for (var i = 0; i < nodes.length; i++) {
                var node = nodes[i];
                if (node.level === 0 || node.level > visMaxLevel) continue;

                var rIn = ringInner[node.level];
                var rOut = ringOuter[node.level];
                var count = Math.pow(2, node.level);
                var slot = node.index - count;
                var slotAngle = sweep / count;
                var a0 = startA + slot * slotAngle;
                var a1 = a0 + slotAngle;
                var midA = (a0 + a1) * 0.5;
                var midR = (rIn + rOut) * 0.5;

                // Quick bounding sphere frustum cull for outer rings (always draw inner Gen 1-2)
                if (node.level >= 3) {
                    var cx = Math.cos(midA) * midR;
                    var cy = Math.sin(midA) * midR;
                    var radBound = (rOut - rIn) + rOut * Math.sin(Math.min(Math.PI * 0.5, slotAngle * 0.5));
                    if (cx + radBound < visMinX || cx - radBound > visMaxX || cy + radBound < visMinY || cy - radBound > visMaxY) {
                        continue;
                    }
                }

                var isHover = hoveredNode && hoveredNode.index === node.index;
                var isMatch = searchMatches && searchMatches.has(node.index);
                var isFocused = focusedIndex === node.index;

                c.beginPath();
                c.arc(0, 0, rOut, a0, a1, false);
                c.arc(0, 0, rIn, a1, a0, true);
                c.closePath();

                c.fillStyle = getNodeColor(node, isHover, isMatch);
                c.fill();

                c.strokeStyle = dividerColor;
                c.lineWidth = dividerWidth;
                c.stroke();

                if (isMatch || isFocused) {
                    matchDrawList.push({ rIn: rIn, rOut: rOut, a0: a0, a1: a1, focused: isFocused });
                }
                if (isHover) {
                    hoveredDrawInfo = { rIn: rIn, rOut: rOut, a0: a0, a1: a1 };
                }

                // 2. Smart LOD text rendering
                var arcWorld = midR * slotAngle;
                var radWorld = rOut - rIn;
                var arcPx = arcWorld * scale;
                var radPx = radWorld * scale;

                // Choose tangential for inner rings (Gen 1-3), radial for Gen 4+
                var isTangential = (node.level <= 2) || (node.level === 3 && arcWorld > radWorld * 0.95);

                if (isTangential) {
                    if (radPx >= 14 && arcPx >= 18) {
                        drawTangentialLabel(c, node, midR, midA, rIn, slotAngle, radWorld, scale, angleDeg);
                    }
                } else {
                    if (arcPx >= 7.5 && radPx >= 14) {
                        drawRadialLabel(c, node, midR, midA, arcWorld, radWorld, arcPx, scale);
                    }
                }
            }

            // 3. Draw search match highlights on top of dividers
            for (var m = 0; m < matchDrawList.length; m++) {
                var md = matchDrawList[m];
                c.beginPath();
                c.arc(0, 0, md.rOut, md.a0, md.a1, false);
                c.arc(0, 0, md.rIn, md.a1, md.a0, true);
                c.closePath();
                c.strokeStyle = md.focused ? theme.focusStroke : theme.matchStroke;
                c.lineWidth = (md.focused ? 2.6 : 1.7) / scale;
                c.stroke();
            }

            // 4. Draw center root hub (Gen 0)
            var rootNode = nodeByIndex.get(1);
            if (rootNode) {
                var rootHover = hoveredNode && hoveredNode.index === 1;
                var rootMatch = searchMatches && searchMatches.has(1);

                c.save();
                c.beginPath();
                c.arc(0, 0, R0, 0, TWO_PI);
                c.fillStyle = getNodeColor(rootNode, rootHover, rootMatch);
                c.fill();
                c.strokeStyle = rootHover ? theme.hoverStroke : (rootMatch ? theme.matchStroke : theme.hubStroke);
                c.lineWidth = (rootHover || rootMatch ? 2.0 : 1.2) / scale;
                c.stroke();

                if (R0 * scale >= 16) {
                    var hubMaxW = R0 * 1.72;
                    var hubMaxH = R0 * 1.62;
                    var showHubYears = Boolean(rootNode.years) && (R0 * scale >= 32);
                    var hubFonts = [12.5, 11.4, 10.4, 9.4, 8.4];
                    var hubLayout = fitMultiLineLabel(
                        c, rootNode.name, hubMaxW, hubMaxH, hubFonts, 3, '600 ', showHubYears, R0
                    );
                    if (hubLayout && hubLayout.lines.length) {
                        c.font = '600 ' + hubLayout.font + 'px Georgia, "Times New Roman", serif';
                        c.fillStyle = theme.text;
                        c.textAlign = 'center';
                        c.textBaseline = 'middle';

                        var yStart = -hubLayout.totalH * 0.5 + hubLayout.lineGap * 0.5;
                        for (var li = 0; li < hubLayout.lines.length; li++) {
                            c.fillText(hubLayout.lines[li], 0, yStart + li * hubLayout.lineGap);
                        }
                        if (showHubYears) {
                            var yrY = yStart + hubLayout.lines.length * hubLayout.lineGap + hubLayout.yrFont * 0.1;
                            var yrChord = 2 * Math.sqrt(Math.max(0, R0 * R0 - (Math.abs(yrY) + hubLayout.yrFont * 0.5) * (Math.abs(yrY) + hubLayout.yrFont * 0.5))) * 0.9;
                            c.font = hubLayout.yrFont + 'px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
                            c.fillStyle = theme.textMuted;
                            c.fillText(truncateText(c, rootNode.years, Math.min(hubMaxW, yrChord)), 0, yrY);
                        }
                    }
                }
                c.restore();
            }

            // 5. Draw hovered wedge outline cleanly on top
            if (hoveredDrawInfo) {
                c.beginPath();
                c.arc(0, 0, hoveredDrawInfo.rOut, hoveredDrawInfo.a0, hoveredDrawInfo.a1, false);
                c.arc(0, 0, hoveredDrawInfo.rIn, hoveredDrawInfo.a1, hoveredDrawInfo.a0, true);
                c.closePath();
                c.strokeStyle = theme.hoverStroke;
                c.lineWidth = 1.6 / scale;
                c.stroke();
            }

            c.restore();
        }

        function drawTangentialLabel(c, node, midR, midA, rIn, slotAngle, radWorld, scale, angleDeg) {
            // Chord width at inner-mid arc keeps multi-line text comfortably inside wedge
            var chordW = slotAngle < Math.PI
                ? 2 * (rIn + radWorld * 0.30) * Math.sin(slotAngle * 0.5) * 0.90
                : radWorld * 2.3;
            var maxW = Math.min(midR * slotAngle * 0.88, chordW);
            if (maxW * scale < 16) return;

            var normA = Math.atan2(Math.sin(midA), Math.cos(midA));
            // Keep all cells consistently oriented along the top arch in 180°/210° fans;
            // flip lower-hemisphere cells upright in 270° (deep bottom) and 360° (bottom half).
            var flipBottom = (angleDeg === 360)
                ? (Math.sin(normA) > 0.01)
                : (angleDeg > 210 && Math.sin(normA) > 0.35);
            var rot = flipBottom ? (normA - Math.PI / 2) : (normA + Math.PI / 2);

            var showYears = Boolean(node.years) && (radWorld * scale >= 34);
            var maxH = radWorld * 0.84;
            var fontPrefix = node.private ? 'italic ' : '';

            c.save();
            c.translate(Math.cos(midA) * midR, Math.sin(midA) * midR);
            c.rotate(rot);
            c.textAlign = 'center';
            c.textBaseline = 'middle';

            // When zoomed far out on Gen 1-2, show crisp given name so overview stays airy
            var labelText = node.name;
            var maxLines = (radWorld * scale >= 42) ? 3 : 2;
            if (node.given && node.level <= 2 && maxW * scale < 56) {
                labelText = node.given;
                maxLines = 1;
            }

            var topFont = Math.min(14.5, radWorld * 0.17);
            var candidateFonts = [topFont, topFont * 0.88, topFont * 0.78, topFont * 0.68, topFont * 0.60, 8.2]
                .filter(function (f) { return f >= 8.0 && f * scale >= 6.0; });
            if (!candidateFonts.length) {
                candidateFonts = [Math.max(8.0, topFont * 0.65)];
            }

            var layout = fitMultiLineLabel(c, labelText, maxW, maxH, candidateFonts, maxLines, fontPrefix, showYears, 0);
            if (!layout || !layout.lines.length) {
                c.restore();
                return;
            }

            var theme = getFanTheme();
            c.font = fontPrefix + layout.font + 'px Georgia, "Times New Roman", serif';
            c.fillStyle = node.private ? theme.textPrivate : theme.text;
            var yStart = -layout.totalH * 0.5 + layout.lineGap * 0.5;
            for (var li = 0; li < layout.lines.length; li++) {
                c.fillText(layout.lines[li], 0, yStart + li * layout.lineGap);
            }
            if (showYears) {
                c.font = layout.yrFont + 'px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
                c.fillStyle = theme.textMuted;
                c.fillText(
                    truncateText(c, node.years, maxW),
                    0,
                    yStart + layout.lines.length * layout.lineGap + layout.yrFont * 0.1
                );
            }
            c.restore();
        }

        function drawRadialLabel(c, node, midR, midA, arcWorld, radWorld, arcPx, scale) {
            var theme = getFanTheme();
            var padX = Math.min(7, radWorld * 0.07);
            var maxW = radWorld - padX * 2;
            if (maxW <= 0) return;

            var showYears = Boolean(node.years) && arcPx >= 21;
            var nameFont = showYears
                ? Math.min(13.0, arcWorld * 0.34, radWorld * 0.135)
                : Math.min(13.0, arcWorld * 0.56, radWorld * 0.145);

            if (nameFont * scale < 6.2) return;

            var yearFont = nameFont * 0.78;
            if (showYears && yearFont * scale < 5.5) {
                showYears = false;
                nameFont = Math.min(13.0, arcWorld * 0.56, radWorld * 0.145);
            }

            var isLeft = Math.cos(midA) < 0;
            var rot = isLeft ? (midA + Math.PI) : midA;
            var fontPrefix = node.private ? 'italic ' : '';

            c.save();
            c.translate(Math.cos(midA) * midR, Math.sin(midA) * midR);
            c.rotate(rot);
            c.textAlign = 'center';
            c.textBaseline = 'middle';

            c.font = fontPrefix + nameFont + 'px Georgia, "Times New Roman", serif';
            var fitsSingle = c.measureText(node.name).width <= maxW;

            // If a radial wedge has generous arc height (e.g. Gen 4-5) and the name overflows 1 line,
            // wrap cleanly to 2 lines (and/or gently scale down) before resorting to ellipsis.
            var maxH = arcWorld * 0.84;
            if (!fitsSingle && arcPx >= 34 && maxH >= nameFont * (showYears ? 3.2 : 2.3)) {
                var radFonts = [nameFont, nameFont * 0.88, nameFont * 0.78]
                    .filter(function (f) { return f * scale >= 6.2; });
                if (!radFonts.length) radFonts = [nameFont];
                var radLayout = fitMultiLineLabel(c, node.name, maxW, maxH, radFonts, 2, fontPrefix, showYears, 0);
                if (radLayout && radLayout.lines.length) {
                    c.font = fontPrefix + radLayout.font + 'px Georgia, "Times New Roman", serif';
                    c.fillStyle = node.private ? theme.textPrivate : theme.text;
                    var yStart = -radLayout.totalH * 0.5 + radLayout.lineGap * 0.5;
                    for (var li = 0; li < radLayout.lines.length; li++) {
                        c.fillText(radLayout.lines[li], 0, yStart + li * radLayout.lineGap);
                    }
                    if (showYears) {
                        c.font = radLayout.yrFont + 'px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
                        c.fillStyle = theme.textMuted;
                        c.fillText(
                            truncateText(c, node.years, maxW),
                            0,
                            yStart + radLayout.lines.length * radLayout.lineGap + radLayout.yrFont * 0.1
                        );
                    }
                    c.restore();
                    return;
                }
            }

            var label = truncateText(c, node.name, maxW);
            if (!label) {
                c.restore();
                return;
            }

            c.fillStyle = node.private ? theme.textPrivate : theme.text;
            if (showYears) {
                c.fillText(label, 0, -yearFont * 0.62);
                c.font = yearFont + 'px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
                c.fillStyle = theme.textMuted;
                c.fillText(truncateText(c, node.years, maxW), 0, nameFont * 0.68);
            } else {
                c.fillText(label, 0, 0);
            }
            c.restore();
        }

        function render() {
            state.rafId = 0;
            ctx.setTransform(state.dpr, 0, 0, state.dpr, 0, 0);
            drawFanToContext(
                ctx,
                state.width,
                state.height,
                state.panX,
                state.panY,
                state.scale,
                getVisibleMaxLevel(),
                state.angleDeg,
                state.hoveredNode,
                state.searchMatches,
                state.focusedIndex
            );
        }

        function scheduleRender() {
            if (!state.rafId) {
                state.rafId = requestAnimationFrame(render);
            }
        }

        function resizeCanvas(preserveCamera) {
            var rect = stage.getBoundingClientRect();
            var w = Math.max(200, Math.floor(rect.width));
            var h = Math.max(200, Math.floor(rect.height));
            var dpr = window.devicePixelRatio || 1;
            var prevW = state.width;
            var prevH = state.height;

            state.width = w;
            state.height = h;
            state.dpr = dpr;

            canvas.width = Math.round(w * dpr);
            canvas.height = Math.round(h * dpr);
            canvas.style.width = w + 'px';
            canvas.style.height = h + 'px';

            if (preserveCamera && prevW > 0 && prevH > 0) {
                state.panX += (w - prevW) * 0.5;
                state.panY += (h - prevH) * 0.5;
                scheduleRender();
            } else {
                fitToScreen(false);
            }
        }

        // O(1) polar hit-test
        function hitTest(screenX, screenY) {
            var wx = (screenX - state.panX) / state.scale;
            var wy = (screenY - state.panY) / state.scale;
            var r = Math.hypot(wx, wy);

            if (r <= R0) {
                return nodeByIndex.get(1) || null;
            }

            var visMaxLevel = getVisibleMaxLevel();
            if (visMaxLevel < 1 || r > ringOuter[visMaxLevel]) {
                return null;
            }

            // Binary search ring level
            var lo = 1;
            var hi = visMaxLevel;
            var foundLevel = -1;
            while (lo <= hi) {
                var mid = (lo + hi) >> 1;
                if (r < ringInner[mid]) {
                    hi = mid - 1;
                } else if (r > ringOuter[mid]) {
                    lo = mid + 1;
                } else {
                    foundLevel = mid;
                    break;
                }
            }
            if (foundLevel < 1) return null;

            var sweep = getSweep();
            var startA = getStartAngle();
            var theta = Math.atan2(wy, wx);
            var delta = ((theta - startA) % TWO_PI + TWO_PI) % TWO_PI;
            if (state.angleDeg < 360 && delta > sweep) {
                return null;
            }

            var count = Math.pow(2, foundLevel);
            var slot = Math.floor((delta / sweep) * count);
            if (slot < 0) slot = 0;
            if (slot >= count) slot = count - 1;
            return nodeByIndex.get(count + slot) || null;
        }

        function updateTooltip(node, screenX, screenY) {
            if (!tooltipEl) return;
            if (!node) {
                tooltipEl.hidden = true;
                return;
            }
            tooltipEl.textContent = '';

            var nameEl = document.createElement('div');
            nameEl.className = 'fan-tt-name';
            nameEl.textContent = node.name;
            tooltipEl.appendChild(nameEl);

            var metaParts = [];
            if (node.years) metaParts.push(node.years);
            metaParts.push('Gen ' + (node.level + 1));
            metaParts.push('#' + node.index);
            if (state.colorMode === 'group' && state.selectedGroupId !== null) {
                var activeGrpTag = node.groupTagById ? node.groupTagById.get(state.selectedGroupId) : null;
                if (activeGrpTag) {
                    metaParts.push(activeGrpTag.label || activeGrpTag.name);
                }
            } else {
                var lobGroup = groupBySlug.get('land-of-birth');
                var lobTag = (lobGroup && node.groupTagById) ? node.groupTagById.get(lobGroup.id) : null;
                if (lobTag) {
                    metaParts.push(lobTag.label || lobTag.name);
                }
            }

            var metaEl = document.createElement('div');
            metaEl.className = 'fan-tt-meta';
            metaEl.textContent = metaParts.join(' · ');
            tooltipEl.appendChild(metaEl);

            if (node.url && node.level > 0) {
                var hintEl = document.createElement('div');
                hintEl.className = 'fan-tt-hint';
                hintEl.textContent = 'Click to view · Shift+Click to re-root';
                tooltipEl.appendChild(hintEl);
            }

            tooltipEl.hidden = false;
            var ttW = tooltipEl.offsetWidth || 180;
            var ttH = tooltipEl.offsetHeight || 48;
            var tx = screenX - ttW * 0.5;
            var ty = screenY - ttH - 16;
            if (tx < 12) tx = 12;
            if (tx + ttW > state.width - 12) tx = state.width - ttW - 12;
            if (ty < 12) ty = screenY + 20;
            tooltipEl.style.transform = 'translate(' + Math.round(tx) + 'px, ' + Math.round(ty) + 'px)';
        }

        function focusNode(node) {
            if (!node) return;
            // Expand generation count if needed so the target ancestor is visible
            if (node.level >= state.generations) {
                setGenerations(node.level + 1, false);
            }
            state.focusedIndex = node.index;
            if (node.level === 0) {
                animateCameraTo({
                    scale: 1.15,
                    panX: state.width * 0.5,
                    panY: state.height * 0.5,
                }, 320);
                return;
            }

            var sweep = getSweep();
            var startA = getStartAngle();
            var count = Math.pow(2, node.level);
            var slot = node.index - count;
            var slotAngle = sweep / count;
            var midA = startA + (slot + 0.5) * slotAngle;
            var midR = (ringInner[node.level] + ringOuter[node.level]) * 0.5;
            var wx = Math.cos(midA) * midR;
            var wy = Math.sin(midA) * midR;

            var arcWorld = midR * slotAngle;
            var desiredScale = arcWorld > 0 ? Math.max(0.85, 38 / arcWorld) : 1.0;
            desiredScale = Math.min(getMaxScale(), desiredScale);

            animateCameraTo({
                scale: desiredScale,
                panX: state.width * 0.5 - wx * desiredScale,
                panY: state.height * 0.5 - wy * desiredScale,
            }, 340);
        }

        // ---- Popup Menu Helpers ----
        function closeAllMenus() {
            if (colorMenu) {
                colorMenu.hidden = true;
                colorBtn.setAttribute('aria-expanded', 'false');
            }
            if (genMenu) {
                genMenu.hidden = true;
                genBtn.setAttribute('aria-expanded', 'false');
            }
            if (angleMenu) {
                angleMenu.hidden = true;
                angleBtn.setAttribute('aria-expanded', 'false');
            }
        }

        function getVisibleGroupStats(groupId) {
            var visMaxLevel = getVisibleMaxLevel();
            var counts = new Map();
            var unknownCount = 0;
            for (var i = 0; i < nodes.length; i++) {
                var n = nodes[i];
                if (n.level > visMaxLevel || n.private) continue;
                var grpTag = n.groupTagById ? n.groupTagById.get(groupId) : null;
                if (grpTag) {
                    counts.set(grpTag.id, (counts.get(grpTag.id) || 0) + 1);
                } else {
                    unknownCount += 1;
                }
            }
            var entries = [];
            counts.forEach(function (cnt, tid) {
                var tObj = tagById.get(tid);
                if (!tObj) return;
                entries.push({
                    key: String(tObj.id),
                    label: tObj.label || tObj.name,
                    tag: tObj,
                    count: cnt,
                    hsl: getGroupTagHsl(groupId, tObj.id),
                });
            });
            entries.sort(function (a, b) {
                if (b.count !== a.count) return b.count - a.count;
                return a.label.localeCompare(b.label);
            });
            if (unknownCount > 0) {
                entries.push({
                    key: UNKNOWN_GROUP_KEY,
                    label: 'Unknown',
                    tag: null,
                    count: unknownCount,
                    hsl: getGroupTagHsl(groupId, null),
                });
            }
            return entries;
        }

        function getVisibleTagCounts() {
            var visMaxLevel = getVisibleMaxLevel();
            var counts = new Map();
            var visibleTotal = 0;
            for (var i = 0; i < nodes.length; i++) {
                var n = nodes[i];
                if (n.level > visMaxLevel || n.private) continue;
                visibleTotal += 1;
                if (n.tagSet && n.tagSet.size) {
                    n.tagSet.forEach(function (tid) {
                        counts.set(tid, (counts.get(tid) || 0) + 1);
                    });
                }
            }
            return { counts: counts, visibleTotal: visibleTotal };
        }

        function buildColorMenu() {
            if (!colorMenu) return;
            colorMenu.textContent = '';

            function makeItem(labelText, attrs, isActive, subCount) {
                var btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'fan-menu-item' + (isActive ? ' is-active' : '');
                btn.setAttribute('role', 'menuitemradio');
                btn.setAttribute('aria-checked', isActive ? 'true' : 'false');
                Object.keys(attrs).forEach(function (k) {
                    btn.setAttribute(k, String(attrs[k]));
                });
                var left = document.createElement('span');
                left.textContent = labelText;
                var right = document.createElement('span');
                right.className = 'fan-menu-right';
                if (typeof subCount === 'number') {
                    var cnt = document.createElement('span');
                    cnt.className = 'fan-menu-sub';
                    cnt.textContent = String(subCount);
                    right.appendChild(cnt);
                }
                var chk = document.createElement('span');
                chk.className = 'fan-menu-check';
                chk.textContent = '✓';
                right.appendChild(chk);
                btn.appendChild(left);
                btn.appendChild(right);
                return btn;
            }

            function makeSection(title) {
                var hdr = document.createElement('div');
                hdr.className = 'fan-menu-section';
                hdr.textContent = title;
                return hdr;
            }

            colorMenu.appendChild(makeItem('By Quadrant', { 'data-color': 'quadrant' }, state.colorMode === 'quadrant'));
            colorMenu.appendChild(makeItem('By Documentation', { 'data-color': 'evidence' }, state.colorMode === 'evidence'));

            for (var eg = 0; eg < exclusiveGroups.length; eg++) {
                var eGrp = exclusiveGroups[eg];
                var gActive = state.colorMode === 'group' && state.selectedGroupId === eGrp.id;
                colorMenu.appendChild(
                    makeItem('By ' + eGrp.name, { 'data-color': 'group', 'data-group-id': eGrp.id }, gActive)
                );
            }

            if (treeTags.length) {
                var tagStats = getVisibleTagCounts().counts;
                var ungrouped = [];
                var groupedMap = new Map();
                for (var i = 0; i < treeTags.length; i++) {
                    var t = treeTags[i];
                    var entry = { tag: t, count: tagStats.get(t.id) || 0 };
                    if (t.group_id && groupById.has(t.group_id)) {
                        if (!groupedMap.has(t.group_id)) {
                            groupedMap.set(t.group_id, []);
                        }
                        groupedMap.get(t.group_id).push(entry);
                    } else {
                        ungrouped.push(entry);
                    }
                }
                function sortTagEntries(a, b) {
                    if (b.count !== a.count) return b.count - a.count;
                    return (a.tag.name || '').localeCompare(b.tag.name || '');
                }
                ungrouped.sort(sortTagEntries);

                if (ungrouped.length) {
                    colorMenu.appendChild(makeSection('Tags'));
                    for (var u = 0; u < ungrouped.length; u++) {
                        var ut = ungrouped[u];
                        var uActive = state.colorMode === 'tag' && state.selectedTagId === ut.tag.id;
                        colorMenu.appendChild(makeItem(ut.tag.name, { 'data-color': 'tag', 'data-tag-id': ut.tag.id }, uActive, ut.count));
                    }
                }

                for (var gi = 0; gi < treeTagGroups.length; gi++) {
                    var gObj = treeTagGroups[gi];
                    var gEntries = groupedMap.get(gObj.id) || [];
                    if (!gEntries.length) continue;
                    gEntries.sort(sortTagEntries);
                    colorMenu.appendChild(makeSection(gObj.name + ' Tags'));
                    for (var ge = 0; ge < gEntries.length; ge++) {
                        var gt = gEntries[ge];
                        var gtActive = state.colorMode === 'tag' && state.selectedTagId === gt.tag.id;
                        colorMenu.appendChild(makeItem(gt.tag.name, { 'data-color': 'tag', 'data-tag-id': gt.tag.id }, gtActive, gt.count));
                    }
                }
            }
        }

        function updateLegend() {
            if (!legendEl || !legendListEl) return;
            if (state.colorMode === 'quadrant') {
                legendEl.hidden = true;
                return;
            }

            legendListEl.textContent = '';
            if (legendFooterEl) {
                legendFooterEl.hidden = true;
                legendFooterEl.textContent = '';
            }

            if (state.colorMode === 'evidence') {
                if (legendTitleEl) {
                    legendTitleEl.textContent = 'Documentation';
                }
                var evCounts = { 0: 0, 1: 0, 2: 0, 3: 0 };
                var visMaxLvl = getVisibleMaxLevel();
                for (var ni = 0; ni < nodes.length; ni++) {
                    var nd = nodes[ni];
                    if (nd.level > visMaxLvl || nd.private) continue;
                    var tv = typeof nd.evidence_tier === 'number' ? nd.evidence_tier : 0;
                    evCounts[tv] = (evCounts[tv] || 0) + 1;
                }
                var evTheme = getFanTheme();
                for (var ei = 0; ei < EVIDENCE_TIERS.length; ei++) {
                    var et = EVIDENCE_TIERS[ei];
                    var eRow = document.createElement('div');
                    eRow.className = 'fan-legend-row-static';
                    var eLeft = document.createElement('span');
                    eLeft.className = 'fan-legend-left';
                    var eSwatch = document.createElement('span');
                    eSwatch.className = 'fan-legend-swatch';
                    eSwatch.style.backgroundColor = hslCss(themeHsl(et.hsl.h, et.hsl.s, et.hsl.l, evTheme, et.neutral));
                    var eName = document.createElement('span');
                    eName.className = 'fan-legend-name';
                    eName.textContent = et.label;
                    eLeft.appendChild(eSwatch);
                    eLeft.appendChild(eName);
                    var eCnt = document.createElement('span');
                    eCnt.className = 'fan-legend-count';
                    eCnt.textContent = String(evCounts[et.tier] || 0);
                    eRow.appendChild(eLeft);
                    eRow.appendChild(eCnt);
                    legendListEl.appendChild(eRow);
                }
                legendEl.hidden = false;
                return;
            }

            if (state.colorMode === 'tag' && state.selectedTagId !== null) {
                var tag = tagById.get(state.selectedTagId);
                if (!tag) {
                    legendEl.hidden = true;
                    return;
                }
                var tagInfo = getVisibleTagCounts();
                var taggedCnt = tagInfo.counts.get(tag.id) || 0;
                var untaggedCnt = Math.max(0, tagInfo.visibleTotal - taggedCnt);

                if (legendTitleEl) {
                    legendTitleEl.textContent = 'Tag: ' + tag.name;
                }

                var theme = getFanTheme();
                var rows = [
                    { label: tag.name, count: taggedCnt, hsl: themeHsl(tagHighlightHsl.h, tagHighlightHsl.s, tagHighlightHsl.l, theme, false) },
                    { label: 'Not tagged', count: untaggedCnt, hsl: themeHsl(tagUntaggedHsl.h, tagUntaggedHsl.s, tagUntaggedHsl.l, theme, true) },
                ];
                for (var r = 0; r < rows.length; r++) {
                    var row = document.createElement('div');
                    row.className = 'fan-legend-row-static';
                    var rLeft = document.createElement('span');
                    rLeft.className = 'fan-legend-left';
                    var rSwatch = document.createElement('span');
                    rSwatch.className = 'fan-legend-swatch';
                    rSwatch.style.backgroundColor = hslCss(rows[r].hsl);
                    var rName = document.createElement('span');
                    rName.className = 'fan-legend-name';
                    rName.textContent = rows[r].label;
                    rLeft.appendChild(rSwatch);
                    rLeft.appendChild(rName);

                    var rCnt = document.createElement('span');
                    rCnt.className = 'fan-legend-count';
                    rCnt.textContent = String(rows[r].count);

                    row.appendChild(rLeft);
                    row.appendChild(rCnt);
                    legendListEl.appendChild(row);
                }

                if (legendFooterEl && tag.url) {
                    var a = document.createElement('a');
                    a.href = tag.url;
                    a.className = 'fan-legend-link';
                    a.textContent = 'View tag page →';
                    legendFooterEl.appendChild(a);
                    legendFooterEl.hidden = false;
                }
                legendEl.hidden = false;
                return;
            }

            // Exclusive TagGroup multi-color legend
            if (state.colorMode === 'group' && state.selectedGroupId !== null) {
                var grpObj = groupById.get(state.selectedGroupId);
                if (!grpObj) {
                    legendEl.hidden = true;
                    return;
                }
                if (legendTitleEl) {
                    legendTitleEl.textContent = grpObj.name;
                }
                var grpTheme = getFanTheme();
                var entries = getVisibleGroupStats(grpObj.id);
                for (var i = 0; i < entries.length; i++) {
                    (function (entry) {
                        var btn = document.createElement('button');
                        btn.type = 'button';
                        btn.className = 'fan-legend-item' + (state.selectedGroupTagKey === entry.key ? ' is-selected' : '');

                        var left = document.createElement('span');
                        left.className = 'fan-legend-left';
                        var swatch = document.createElement('span');
                        swatch.className = 'fan-legend-swatch';
                        swatch.style.backgroundColor = hslCss(
                            themeHsl(entry.hsl.h, entry.hsl.s, entry.hsl.l, grpTheme, !entry.tag)
                        );
                        var nm = document.createElement('span');
                        nm.className = 'fan-legend-name';
                        nm.textContent = entry.label;
                        left.appendChild(swatch);
                        left.appendChild(nm);

                        var cnt = document.createElement('span');
                        cnt.className = 'fan-legend-count';
                        cnt.textContent = String(entry.count);

                        btn.appendChild(left);
                        btn.appendChild(cnt);
                        btn.addEventListener('click', function () {
                            state.selectedGroupTagKey = (state.selectedGroupTagKey === entry.key) ? null : entry.key;
                            updateLegend();
                            scheduleRender();
                        });
                        legendListEl.appendChild(btn);
                    })(entries[i]);
                }
                legendEl.hidden = false;
                return;
            }
            legendEl.hidden = true;
        }

        function setColorMode(mode, targetId) {
            if (mode === 'tag') {
                var targetTag = tagById.get(targetId);
                if (!targetTag) return;
                state.colorMode = 'tag';
                state.selectedTagId = targetTag.id;
                state.selectedGroupId = null;
                state.selectedGroupTagKey = null;
                if (colorLabel) {
                    colorLabel.textContent = 'Tag: ' + targetTag.name;
                }
            } else if (mode === 'group') {
                var targetGroup = groupById.get(targetId);
                if (!targetGroup) return;
                if (!groupPalettes.has(targetGroup.id)) {
                    randomizeGroupColors(targetGroup.id);
                }
                state.colorMode = 'group';
                state.selectedGroupId = targetGroup.id;
                state.selectedGroupTagKey = null;
                state.selectedTagId = null;
                if (colorLabel) {
                    colorLabel.textContent = 'By ' + targetGroup.name;
                }
            } else {
                if (!COLOR_LABELS[mode]) return;
                state.colorMode = mode;
                state.selectedTagId = null;
                state.selectedGroupId = null;
                state.selectedGroupTagKey = null;
                if (colorLabel) {
                    colorLabel.textContent = COLOR_LABELS[mode];
                }
            }
            buildColorMenu();
            updateLegend();
            scheduleRender();
        }

        function toggleMenu(btn, menu) {
            var willOpen = menu.hidden;
            closeAllMenus();
            if (willOpen) {
                menu.hidden = false;
                btn.setAttribute('aria-expanded', 'true');
            }
        }

        function buildGenerationsMenu() {
            if (!genMenu || !genLabel) return;
            genMenu.textContent = '';
            var minGen = Math.min(2, maxGenerations);
            for (var g = maxGenerations; g >= minGen; g--) {
                var item = document.createElement('button');
                item.type = 'button';
                item.className = 'fan-menu-item' + (g === state.generations ? ' is-active' : '');
                item.setAttribute('role', 'menuitemradio');
                item.setAttribute('data-gen', String(g));
                item.setAttribute('aria-checked', g === state.generations ? 'true' : 'false');

                var left = document.createElement('span');
                left.textContent = g + (g === 1 ? ' generation' : ' generations');

                var right = document.createElement('span');
                right.className = 'fan-menu-right';
                var cnt = document.createElement('span');
                cnt.className = 'fan-menu-sub';
                cnt.textContent = String(cumulativeCounts[g]);
                var chk = document.createElement('span');
                chk.className = 'fan-menu-check';
                chk.textContent = '✓';
                right.appendChild(cnt);
                right.appendChild(chk);

                item.appendChild(left);
                item.appendChild(right);
                genMenu.appendChild(item);
            }
            updateGenerationsUI();
        }

        function updateGenerationsUI() {
            if (genLabel) {
                genLabel.textContent = state.generations + (state.generations === 1 ? ' generation' : ' generations');
            }
            if (genMenu) {
                var items = genMenu.querySelectorAll('.fan-menu-item');
                for (var i = 0; i < items.length; i++) {
                    var isAct = parseInt(items[i].getAttribute('data-gen'), 10) === state.generations;
                    items[i].classList.toggle('is-active', isAct);
                    items[i].setAttribute('aria-checked', isAct ? 'true' : 'false');
                }
            }
            updateCountBadge();
        }

        function setGenerations(genCount, shouldFit) {
            var clamped = Math.max(1, Math.min(maxGenerations, genCount));
            state.generations = clamped;
            updateGenerationsUI();
            buildColorMenu();
            updateLegend();
            if (shouldFit) {
                fitToScreen(true);
            } else {
                scheduleRender();
            }
        }

        function setAngleDeg(deg) {
            if (!ANGLE_LABELS[deg]) return;
            state.angleDeg = deg;
            if (angleLabel) {
                angleLabel.textContent = ANGLE_LABELS[deg];
            }
            if (angleMenu) {
                var items = angleMenu.querySelectorAll('.fan-menu-item');
                for (var i = 0; i < items.length; i++) {
                    var isAct = parseInt(items[i].getAttribute('data-angle'), 10) === deg;
                    items[i].classList.toggle('is-active', isAct);
                    items[i].setAttribute('aria-checked', isAct ? 'true' : 'false');
                }
            }
            fitToScreen(true);
        }

        // ---- Search ----
        function runSearch(rawQuery) {
            var q = (rawQuery || '').trim().toLowerCase();
            state.searchQuery = q;
            state.searchMatches.clear();
            state.focusedIndex = null;

            if (searchClear) {
                searchClear.hidden = !q;
            }
            if (!q) {
                if (searchResultsEl) {
                    searchResultsEl.hidden = true;
                    searchResultsEl.textContent = '';
                }
                scheduleRender();
                return;
            }

            var terms = q.split(/\s+/).filter(Boolean);
            var matched = [];
            for (var i = 0; i < nodes.length; i++) {
                var n = nodes[i];
                if (n.private) continue;
                var hay = (n.name + ' ' + n.years + ' #' + n.index).toLowerCase();
                var ok = true;
                for (var t = 0; t < terms.length; t++) {
                    if (hay.indexOf(terms[t]) === -1) {
                        ok = false;
                        break;
                    }
                }
                if (ok) {
                    state.searchMatches.add(n.index);
                    matched.push(n);
                }
            }

            if (searchResultsEl) {
                searchResultsEl.textContent = '';
                if (!matched.length) {
                    var empty = document.createElement('div');
                    empty.className = 'fan-search-empty';
                    empty.textContent = 'No matching ancestors';
                    searchResultsEl.appendChild(empty);
                } else {
                    var cap = Math.min(matched.length, 30);
                    for (var m = 0; m < cap; m++) {
                        (function (targetNode) {
                            var row = document.createElement('button');
                            row.type = 'button';
                            row.className = 'fan-search-item';

                            var nm = document.createElement('span');
                            nm.className = 'fan-search-name';
                            nm.textContent = targetNode.name;

                            var meta = document.createElement('span');
                            meta.className = 'fan-search-meta';
                            meta.textContent = (targetNode.years ? targetNode.years + ' · ' : '') + 'Gen ' + (targetNode.level + 1);

                            row.appendChild(nm);
                            row.appendChild(meta);
                            row.addEventListener('click', function () {
                                focusNode(targetNode);
                                searchResultsEl.hidden = true;
                            });
                            searchResultsEl.appendChild(row);
                        })(matched[m]);
                    }
                    if (matched.length > cap) {
                        var more = document.createElement('div');
                        more.className = 'fan-search-empty';
                        more.textContent = '+' + (matched.length - cap) + ' more matches';
                        searchResultsEl.appendChild(more);
                    }
                }
                searchResultsEl.hidden = false;
                if (fanSearchKb) fanSearchKb.reset(matches.length > 0);
            }
            scheduleRender();
        }

        // ---- PNG Export ----
        function exportPng() {
            var visMaxLevel = getVisibleMaxLevel();
            var bounds = computeBounds(visMaxLevel, state.angleDeg);
            var pad = 64;
            var legendEntries = [];
            if (state.colorMode === 'group' && state.selectedGroupId !== null) {
                legendEntries = getVisibleGroupStats(state.selectedGroupId);
            } else if (state.colorMode === 'tag' && state.selectedTagId !== null) {
                var activeTag = tagById.get(state.selectedTagId);
                if (activeTag) {
                    var tStats = getVisibleTagCounts();
                    var tCnt = tStats.counts.get(activeTag.id) || 0;
                    legendEntries = [
                        { label: 'Tag: ' + activeTag.name, count: tCnt, hsl: tagHighlightHsl },
                        { label: 'Not tagged', count: Math.max(0, tStats.visibleTotal - tCnt), hsl: tagUntaggedHsl },
                    ];
                }
            }
            var legendH = legendEntries.length ? 42 : 0;
            var footerH = 44 + legendH;
            var maxDim = 2400;
            var aspect = bounds.width / Math.max(1, bounds.height);
            var outW, outH;
            if (aspect >= 1) {
                outW = maxDim;
                outH = Math.round((maxDim - pad * 2) / aspect) + pad * 2 + footerH;
            } else {
                outH = maxDim;
                outW = Math.round((maxDim - pad * 2 - footerH) * aspect) + pad * 2;
            }

            var off = document.createElement('canvas');
            off.width = outW;
            off.height = outH;
            var octx = off.getContext('2d');

            var drawScale = Math.min((outW - pad * 2) / bounds.width, (outH - pad * 2 - footerH) / bounds.height);
            var cx = (bounds.minX + bounds.maxX) * 0.5;
            var cy = (bounds.minY + bounds.maxY) * 0.5;
            var panX = outW * 0.5 - cx * drawScale;
            var panY = pad + (outH - pad * 2 - footerH) * 0.5 - cy * drawScale;

            drawFanToContext(octx, outW, outH, panX, panY, drawScale, visMaxLevel, state.angleDeg, null, null, null);

            // Optional horizontal legend strip in exported PNG
            var exportTheme = getFanTheme();
            if (legendEntries.length) {
                octx.save();
                octx.font = '500 18px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
                octx.textBaseline = 'middle';
                octx.textAlign = 'left';
                var items = legendEntries.slice(0, 12);
                var gap = 22;
                var box = 14;
                var totalW = 0;
                var widths = [];
                for (var li = 0; li < items.length; li++) {
                    var txt = items[li].label + ' (' + items[li].count + ')';
                    var tw = box + 7 + octx.measureText(txt).width;
                    var isNeutralEntry = (items[li].key === UNKNOWN_GROUP_KEY || items[li].label === 'Not tagged');
                    widths.push({
                        txt: txt,
                        w: tw,
                        hsl: themeHsl(items[li].hsl.h, items[li].hsl.s, items[li].hsl.l, exportTheme, isNeutralEntry),
                    });
                    totalW += tw + (li > 0 ? gap : 0);
                }
                var lx = Math.max(pad, (outW - totalW) * 0.5);
                var ly = outH - footerH + legendH * 0.45;
                for (var lj = 0; lj < widths.length; lj++) {
                    var it = widths[lj];
                    if (lx + it.w > outW - pad) break;
                    octx.fillStyle = hslCss(it.hsl);
                    octx.fillRect(lx, ly - box * 0.5, box, box);
                    octx.strokeStyle = exportTheme.exportSwatchBorder;
                    octx.lineWidth = 1;
                    octx.strokeRect(lx, ly - box * 0.5, box, box);
                    octx.fillStyle = exportTheme.exportLegendText;
                    octx.fillText(it.txt, lx + box + 7, ly);
                    lx += it.w + gap;
                }
                octx.restore();
            }

            // Subtle archival caption at bottom
            octx.fillStyle = exportTheme.exportCaption;
            octx.font = '500 22px Georgia, "Times New Roman", serif';
            octx.textAlign = 'center';
            octx.textBaseline = 'middle';
            var caption = data.tree.name + '  ·  ' + data.root.name + '  (' + state.generations + ' generations)';
            octx.fillText(caption, outW * 0.5, outH - 22);

            var safeName = (data.root.name || data.tree.name || 'fan-chart')
                .toLowerCase()
                .replace(/[^a-z0-9]+/g, '-')
                .replace(/^-+|-+$/g, '');
            var link = document.createElement('a');
            link.download = 'fan-chart-' + (safeName || 'tree') + '.png';
            link.href = off.toDataURL('image/png');
            document.body.appendChild(link);
            link.click();
            document.body.removeChild(link);
        }

        // ---- Pointer, Wheel & Click Events ----
        canvas.addEventListener('gesturestart', function (evt) { evt.preventDefault(); }, { passive: false });
        canvas.addEventListener('gesturechange', function (evt) { evt.preventDefault(); }, { passive: false });

        canvas.addEventListener('wheel', function (evt) {
            evt.preventDefault();
            var rect = canvas.getBoundingClientRect();
            var sx = evt.clientX - rect.left;
            var sy = evt.clientY - rect.top;
            // Smooth exponential factor works nicely for both mouse wheel and trackpad pinch
            var delta = evt.deltaY;
            if (evt.deltaMode === 1) delta *= 18;
            else if (evt.deltaMode === 2) delta *= 240;
            var clamped = Math.max(-180, Math.min(180, delta));
            var factor = Math.exp(-clamped * 0.0022);
            zoomAround(sx, sy, factor);
        }, { passive: false });

        canvas.addEventListener('pointerdown', function (evt) {
            if (evt.pointerType === 'mouse' && evt.button !== 0) return;

            closeAllMenus();
            if (searchResultsEl) searchResultsEl.hidden = true;
            cancelAnimation();

            if (canvas.setPointerCapture) {
                try { canvas.setPointerCapture(evt.pointerId); } catch (err) { /* ignore */ }
            }
            var rect = canvas.getBoundingClientRect();
            var sx = evt.clientX - rect.left;
            var sy = evt.clientY - rect.top;
            pointers.set(evt.pointerId, { x: sx, y: sy });

            if (pointers.size === 1) {
                dragPointerId = evt.pointerId;
                dragStartX = sx;
                dragStartY = sy;
                dragOriginPanX = state.panX;
                dragOriginPanY = state.panY;
                dragMoved = false;
                stage.classList.add('is-dragging');
            } else if (pointers.size === 2) {
                dragPointerId = null;
                dragMoved = true;
                var pts = Array.from(pointers.values());
                pinchStartDist = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y) || 1;
                pinchStartScale = state.scale;
                var midX = (pts[0].x + pts[1].x) * 0.5;
                var midY = (pts[0].y + pts[1].y) * 0.5;
                pinchWorldX = (midX - state.panX) / state.scale;
                pinchWorldY = (midY - state.panY) / state.scale;
            }
        });

        canvas.addEventListener('pointermove', function (evt) {
            var rect = canvas.getBoundingClientRect();
            var sx = evt.clientX - rect.left;
            var sy = evt.clientY - rect.top;

            if (pointers.has(evt.pointerId)) {
                pointers.set(evt.pointerId, { x: sx, y: sy });
            }

            if (pointers.size === 2) {
                var pts = Array.from(pointers.values());
                var dist = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y) || 1;
                var midX = (pts[0].x + pts[1].x) * 0.5;
                var midY = (pts[0].y + pts[1].y) * 0.5;
                var nextScale = Math.max(0.04, Math.min(getMaxScale(), pinchStartScale * (dist / pinchStartDist)));
                state.scale = nextScale;
                state.panX = midX - pinchWorldX * nextScale;
                state.panY = midY - pinchWorldY * nextScale;
                updateZoomReadout();
                updateTooltip(null);
                scheduleRender();
                return;
            }

            if (dragPointerId === evt.pointerId) {
                var dx = sx - dragStartX;
                var dy = sy - dragStartY;
                if (!dragMoved && Math.hypot(dx, dy) > 5) {
                    dragMoved = true;
                    updateTooltip(null);
                }
                if (dragMoved) {
                    state.panX = dragOriginPanX + dx;
                    state.panY = dragOriginPanY + dy;
                    scheduleRender();
                    return;
                }
            }

            // Hover hit-testing (mouse/pen only so touch never leaves a sticky tooltip)
            if (evt.pointerType === 'touch') return;
            var hit = hitTest(sx, sy);
            var changed = (hit && !state.hoveredNode) || (!hit && state.hoveredNode) || (hit && state.hoveredNode && hit.index !== state.hoveredNode.index);
            state.hoveredNode = hit;
            canvas.style.cursor = (hit && hit.url) ? 'pointer' : (dragPointerId !== null ? 'grabbing' : 'grab');
            updateTooltip(hit, sx, sy);
            if (changed) {
                scheduleRender();
            }
        });

        function handlePointerEnd(evt) {
            var wasDragging = (dragPointerId === evt.pointerId);
            var wasMoved = dragMoved;
            pointers.delete(evt.pointerId);
            if (wasDragging) {
                dragPointerId = null;
                stage.classList.remove('is-dragging');
            }
            if (pointers.size === 1) {
                var rem = pointers.entries().next().value;
                dragPointerId = rem[0];
                dragStartX = rem[1].x;
                dragStartY = rem[1].y;
                dragOriginPanX = state.panX;
                dragOriginPanY = state.panY;
                dragMoved = true;
            }

            if (evt.type === 'pointerup' && wasDragging && !wasMoved && evt.button === 0) {
                var rect = canvas.getBoundingClientRect();
                var sx = evt.clientX - rect.left;
                var sy = evt.clientY - rect.top;
                var node = hitTest(sx, sy);
                if (node && node.url) {
                    if (evt.shiftKey && node.fan_url) {
                        window.location.href = node.fan_url;
                    } else if (evt.metaKey || evt.ctrlKey) {
                        window.open(node.url, '_blank', 'noopener');
                    } else {
                        window.location.href = node.url;
                    }
                }
            }
        }

        canvas.addEventListener('pointerup', handlePointerEnd);
        canvas.addEventListener('pointercancel', handlePointerEnd);

        // Middle-click opens person detail page in a new tab
        canvas.addEventListener('auxclick', function (evt) {
            if (evt.button !== 1) return;
            var rect = canvas.getBoundingClientRect();
            var node = hitTest(evt.clientX - rect.left, evt.clientY - rect.top);
            if (node && node.url) {
                evt.preventDefault();
                window.open(node.url, '_blank', 'noopener');
            }
        });

        canvas.addEventListener('pointerleave', function () {
            if (dragPointerId === null && state.hoveredNode) {
                state.hoveredNode = null;
                updateTooltip(null);
                scheduleRender();
            }
        });

        // ---- Toolbar Listeners ----
        if (colorBtn && colorMenu) {
            colorBtn.addEventListener('click', function (evt) {
                evt.stopPropagation();
                toggleMenu(colorBtn, colorMenu);
            });
            colorMenu.addEventListener('click', function (evt) {
                var btn = evt.target.closest('.fan-menu-item');
                if (!btn) return;
                var mode = btn.getAttribute('data-color');
                if (mode === 'tag') {
                    var tid = parseInt(btn.getAttribute('data-tag-id'), 10);
                    if (!isNaN(tid)) {
                        setColorMode('tag', tid);
                    }
                } else if (mode === 'group') {
                    var gid = parseInt(btn.getAttribute('data-group-id'), 10);
                    if (!isNaN(gid)) {
                        setColorMode('group', gid);
                    }
                } else if (mode) {
                    setColorMode(mode);
                }
                closeAllMenus();
            });
        }

        if (shuffleColorsBtn) {
            shuffleColorsBtn.addEventListener('click', function () {
                if (state.colorMode === 'tag') {
                    randomizeTagHighlightColor();
                } else if (state.colorMode === 'group' && state.selectedGroupId !== null) {
                    randomizeGroupColors(state.selectedGroupId);
                }
                updateLegend();
                scheduleRender();
            });
        }

        if (genBtn && genMenu) {
            genBtn.addEventListener('click', function (evt) {
                evt.stopPropagation();
                toggleMenu(genBtn, genMenu);
            });
            genMenu.addEventListener('click', function (evt) {
                var btn = evt.target.closest('.fan-menu-item');
                if (!btn) return;
                var val = parseInt(btn.getAttribute('data-gen'), 10);
                if (!isNaN(val)) {
                    setGenerations(val, true);
                }
                closeAllMenus();
            });
        }

        if (angleBtn && angleMenu) {
            angleBtn.addEventListener('click', function (evt) {
                evt.stopPropagation();
                toggleMenu(angleBtn, angleMenu);
            });
            angleMenu.addEventListener('click', function (evt) {
                var btn = evt.target.closest('.fan-menu-item');
                if (!btn) return;
                var deg = parseInt(btn.getAttribute('data-angle'), 10);
                if (!isNaN(deg)) {
                    setAngleDeg(deg);
                }
                closeAllMenus();
            });
        }

        if (zoomInBtn) {
            zoomInBtn.addEventListener('click', function () {
                zoomAround(state.width * 0.5, state.height * 0.5, 1.35);
            });
        }

        if (zoomOutBtn) {
            zoomOutBtn.addEventListener('click', function () {
                zoomAround(state.width * 0.5, state.height * 0.5, 1 / 1.35);
            });
        }

        if (zoomFitBtn) {
            zoomFitBtn.addEventListener('click', function () {
                fitToScreen(true);
            });
        }

        if (exportBtn) {
            exportBtn.addEventListener('click', exportPng);
        }

        if (fullscreenBtn) {
            fullscreenBtn.addEventListener('click', function () {
                if (document.fullscreenElement) {
                    document.exitFullscreen();
                } else if (stage.requestFullscreen) {
                    stage.requestFullscreen();
                }
            });
            document.addEventListener('fullscreenchange', function () {
                setTimeout(function () { resizeCanvas(false); }, 60);
            });
        }

        var fanSearchKb = (window.TreeHosterViz && window.TreeHosterViz.wireListKeyboard)
            ? window.TreeHosterViz.wireListKeyboard(searchInput, searchResultsEl, {
                itemSelector: 'button.fan-search-item',
                onEscape: function () {
                    searchInput.value = '';
                    runSearch('');
                    searchInput.blur();
                },
            })
            : null;

        if (searchInput) {
            searchInput.addEventListener('input', function () {
                runSearch(searchInput.value);
            });
            searchInput.addEventListener('focus', function () {
                if (searchInput.value.trim()) {
                    runSearch(searchInput.value);
                }
            });
            if (!fanSearchKb) {
                searchInput.addEventListener('keydown', function (evt) {
                    if (evt.key === 'Enter' && state.searchMatches.size > 0) {
                        var firstIdx = state.searchMatches.values().next().value;
                        var target = nodeByIndex.get(firstIdx);
                        if (target) {
                            focusNode(target);
                            if (searchResultsEl) searchResultsEl.hidden = true;
                        }
                    } else if (evt.key === 'Escape') {
                        searchInput.value = '';
                        runSearch('');
                        searchInput.blur();
                    }
                });
            }
        }

        if (searchClear) {
            searchClear.addEventListener('click', function () {
                searchInput.value = '';
                runSearch('');
                searchInput.focus();
            });
        }

        // Global outside-click & keyboard shortcuts
        document.addEventListener('click', function (evt) {
            if (!evt.target.closest('.fan-menu-wrap')) {
                closeAllMenus();
            }
            if (searchResultsEl && !evt.target.closest('.fan-hud-top-right')) {
                searchResultsEl.hidden = true;
            }
        });

        document.addEventListener('keydown', function (evt) {
            if (evt.target && (evt.target.tagName === 'INPUT' || evt.target.tagName === 'TEXTAREA' || evt.target.isContentEditable)) {
                return;
            }
            if (evt.key === '+' || evt.key === '=') {
                evt.preventDefault();
                zoomAround(state.width * 0.5, state.height * 0.5, 1.35);
            } else if (evt.key === '-' || evt.key === '_') {
                evt.preventDefault();
                zoomAround(state.width * 0.5, state.height * 0.5, 1 / 1.35);
            } else if (evt.key === '0') {
                evt.preventDefault();
                fitToScreen(true);
            } else if (evt.key === 'Escape') {
                closeAllMenus();
                if (searchResultsEl) searchResultsEl.hidden = true;
            }
        });

        window.addEventListener('th-theme-change', function () {
            updateLegend();
            scheduleRender();
        });

        var hasUserInteracted = false;
        window.addEventListener('resize', function () {
            resizeCanvas(hasUserInteracted);
        });
        if (typeof ResizeObserver === 'function') {
            var ro = new ResizeObserver(function () {
                var rect = stage.getBoundingClientRect();
                var nextW = Math.max(200, Math.floor(rect.width));
                var nextH = Math.max(200, Math.floor(rect.height));
                if (nextW !== state.width || nextH !== state.height) {
                    resizeCanvas(hasUserInteracted);
                }
            });
            ro.observe(stage);
        }
        canvas.addEventListener('pointerdown', function () { hasUserInteracted = true; }, { passive: true });
        canvas.addEventListener('wheel', function () { hasUserInteracted = true; }, { passive: true });

        // Initial setup (honor optional ?color=group:<slug>, ?color=birth_country, or ?color=tag:<slug>)
        buildGenerationsMenu();
        buildColorMenu();
        try {
            var params = new URLSearchParams(window.location.search);
            var initialColor = params.get('color') || '';
            if (initialColor === 'birth_country') {
                var lobGrp = groupBySlug.get('land-of-birth');
                if (lobGrp) {
                    setColorMode('group', lobGrp.id);
                }
            } else if (initialColor.indexOf('group:') === 0) {
                var gSlug = initialColor.slice(6);
                var matchedGroup = groupBySlug.get(gSlug);
                if (matchedGroup) {
                    setColorMode('group', matchedGroup.id);
                }
            } else if (initialColor.indexOf('tag:') === 0) {
                var slug = initialColor.slice(4);
                var matchedTag = tagBySlug.get(slug);
                if (matchedTag) {
                    setColorMode('tag', matchedTag.id);
                }
            }
        } catch (e) {
            // ignore malformed query strings
        }
        resizeCanvas(false);
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', initFanChart);
    } else {
        initFanChart();
    }
})();
