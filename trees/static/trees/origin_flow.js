/* Interactive Generational Origin Flow (Sankey / Alluvial Diagram). */
(function () {
    'use strict';

    var dataEl = document.getElementById('origin-flow-data');
    if (!dataEl || !window.TreeHosterViz) return;

    var Viz = window.TreeHosterViz;
    var DATA = JSON.parse(dataEl.textContent);

    var svgHost = document.getElementById('of-svg-host');
    var dimSelect = document.getElementById('of-dim-select');
    var genSelect = document.getElementById('of-gen-select');
    var weightSelect = document.getElementById('of-weight-select');
    var topNSelect = document.getElementById('of-topn-select');
    var topNWrap = document.getElementById('of-topn-wrap');
    var shuffleBtn = document.getElementById('of-shuffle-btn');
    var exportBtn = document.getElementById('of-export-btn');
    var legendWrap = document.getElementById('of-legend');
    var tooltipEl = document.getElementById('of-tooltip');
    var detailPanel = document.getElementById('of-detail-panel');
    var detailTitle = document.getElementById('of-detail-title');
    var detailList = document.getElementById('of-detail-list');
    var detailClose = document.getElementById('of-detail-close');

    var PALETTE = [
        [206, 36], [34, 42], [134, 30], [350, 34], [268, 28],
        [176, 32], [48, 40], [16, 38], [232, 30], [96, 30],
        [310, 28], [192, 34], [26, 36], [154, 28], [332, 30],
    ];

    var tagsById = {};
    (DATA.tags || []).forEach(function (t) { tagsById[String(t.id)] = t; });

    var state = {
        theme: Viz.getTheme(),
        dimension: 'village', // 'village' | 'group:<id>'
        maxGen: Math.min(Math.max(DATA.max_gen || 4, 2), 6),
        weightMode: 'share', // 'share' (2^-g) | 'count'
        topN: 10,
        seedOffset: 0,
        pinnedKey: null,
        hoveredKey: null,
    };

    // Populate dimension dropdown
    if (dimSelect) {
        (DATA.tag_groups || []).forEach(function (g) {
            var opt = document.createElement('option');
            opt.value = 'group:' + g.id;
            opt.textContent = g.name;
            dimSelect.appendChild(opt);
        });
        // If there are very few villages, default to first TagGroup (e.g. Land of Birth)
        var knownVillages = {};
        (DATA.slots || []).forEach(function (s) { if (s.village) knownVillages[s.village] = true; });
        if (Object.keys(knownVillages).length < 2 && DATA.tag_groups && DATA.tag_groups.length) {
            state.dimension = 'group:' + DATA.tag_groups[0].id;
            dimSelect.value = state.dimension;
        }
    }

    // Populate generation depth dropdown
    if (genSelect) {
        genSelect.innerHTML = '';
        var maxP = Math.max(DATA.max_gen || 2, 2);
        for (var g = 2; g <= Math.min(maxP, 7); g++) {
            var opt = document.createElement('option');
            opt.value = String(g);
            opt.textContent = g + ' Generations';
            if (g === state.maxGen) opt.selected = true;
            genSelect.appendChild(opt);
        }
    }

    function rawCategoryForSlot(slot) {
        if (!slot || slot.private) return 'Private';
        if (state.dimension === 'village') {
            return slot.village || 'Unknown';
        }
        if (state.dimension.indexOf('group:') === 0) {
            var gid = state.dimension.slice(6);
            var tids = slot.tag_ids || [];
            for (var i = 0; i < tids.length; i++) {
                var t = tagsById[String(tids[i])];
                if (t && String(t.group_id) === gid) {
                    return t.label || t.name;
                }
            }
            return 'Unclassified';
        }
        return 'Unknown';
    }

    function buildAlluvialModel() {
        var slots = (DATA.slots || []).filter(function (s) { return s.level <= state.maxGen; });
        var slotByIndex = {};
        slots.forEach(function (s) { slotByIndex[s.index] = s; });

        // Rank categories across all included slots so topN collapsing is stable across columns
        var catCounts = {};
        slots.forEach(function (s) {
            var c = rawCategoryForSlot(s);
            catCounts[c] = (catCounts[c] || 0) + 1;
        });

        var sortedCats = Object.keys(catCounts).filter(function (c) {
            return c !== 'Unknown' && c !== 'Unclassified' && c !== 'Private';
        }).sort(function (a, b) {
            return (catCounts[b] - catCounts[a]) || a.localeCompare(b);
        });

        var allowedTop = null;
        if (state.dimension === 'village' && sortedCats.length > state.topN) {
            allowedTop = {};
            sortedCats.slice(0, state.topN).forEach(function (c) { allowedTop[c] = true; });
        }

        function catOf(slot) {
            var raw = rawCategoryForSlot(slot);
            if (allowedTop && raw !== 'Unknown' && raw !== 'Private' && !allowedTop[raw]) {
                return 'Other Towns';
            }
            return raw;
        }

        // Order all distinct categories for deterministic colors & stacking
        var finalCatsSet = {};
        slots.forEach(function (s) { finalCatsSet[catOf(s)] = (finalCatsSet[catOf(s)] || 0) + 1; });
        var catOrder = Object.keys(finalCatsSet).sort(function (a, b) {
            var special = { 'Other Towns': 1, 'Unknown': 2, 'Unclassified': 2, 'Private': 3 };
            var sa = special[a] || 0;
            var sb = special[b] || 0;
            if (sa !== sb) return sa - sb;
            return (finalCatsSet[b] - finalCatsSet[a]) || a.localeCompare(b);
        });

        var catColorIndex = {};
        catOrder.forEach(function (c, i) { catColorIndex[c] = i; });

        // Build columns from oldest generation (maxGen) on left -> Gen 0 (Focus) on right
        var colLevels = [];
        for (var lvl = state.maxGen; lvl >= 0; lvl--) {
            colLevels.push(lvl);
        }

        var nodesByCol = {}; // lvl -> { cat: { lvl, cat, weight, people: [] } }
        colLevels.forEach(function (lvl) { nodesByCol[lvl] = {}; });

        slots.forEach(function (s) {
            var c = catOf(s);
            var w = state.weightMode === 'share' ? (1 / Math.pow(2, s.level)) : 1;
            if (!nodesByCol[s.level][c]) {
                nodesByCol[s.level][c] = { level: s.level, cat: c, weight: 0, people: [] };
            }
            nodesByCol[s.level][c].weight += w;
            nodesByCol[s.level][c].people.push(s);
        });

        // Build links from parent (lvl) -> child (lvl - 1)
        var linksMap = {}; // "lvl|srcCat|dstCat" -> { srcLvl, dstLvl, srcCat, dstCat, weight, pairs: [] }
        slots.forEach(function (s) {
            if (s.level <= 0 || s.child_index == null) return;
            var childSlot = slotByIndex[s.child_index];
            if (!childSlot) return;
            var srcCat = catOf(s);
            var dstCat = catOf(childSlot);
            var key = s.level + '|' + srcCat + '|' + dstCat;
            var w = state.weightMode === 'share' ? (1 / Math.pow(2, s.level)) : 1;
            if (!linksMap[key]) {
                linksMap[key] = {
                    key: key,
                    srcLvl: s.level,
                    dstLvl: s.level - 1,
                    srcCat: srcCat,
                    dstCat: dstCat,
                    weight: 0,
                    pairs: [],
                };
            }
            linksMap[key].weight += w;
            linksMap[key].pairs.push({ parent: s, child: childSlot });
        });

        return {
            colLevels: colLevels,
            catOrder: catOrder,
            catColorIndex: catColorIndex,
            finalCatsCounts: finalCatsSet,
            nodesByCol: nodesByCol,
            links: Object.keys(linksMap).map(function (k) { return linksMap[k]; }),
        };
    }

    function colorForCategory(cat, catColorIndex, theme) {
        if (cat === 'Unknown' || cat === 'Unclassified' || cat === 'Private' || cat === 'Other Towns') {
            return {
                fill: Viz.hslCss(Viz.themeHsl(38, 8, 82, theme, true)),
                stroke: theme.border,
            };
        }
        var idx = (catColorIndex[cat] || 0) + state.seedOffset;
        var hs = PALETTE[idx % PALETTE.length];
        return {
            fill: Viz.hslCss(Viz.themeHsl(hs[0], hs[1], 74, theme, false)),
            stroke: Viz.hslCss(Viz.themeHsl(hs[0], Math.min(54, hs[1] + 10), theme.isDark ? 48 : 52, theme, false)),
        };
    }

    function showDetailPanel(title, peopleItems) {
        if (!detailPanel || !detailTitle || !detailList) return;
        detailTitle.textContent = title;
        detailList.innerHTML = '';
        peopleItems.forEach(function (it) {
            var li = document.createElement('li');
            if (it.parent && it.child) {
                var pEl = it.parent.url ? document.createElement('a') : document.createElement('span');
                if (it.parent.url) pEl.href = it.parent.url;
                pEl.textContent = it.parent.name + (it.parent.years ? ' (' + it.parent.years + ')' : '');
                var cEl = it.child.url ? document.createElement('a') : document.createElement('span');
                if (it.child.url) cEl.href = it.child.url;
                cEl.textContent = it.child.name + (it.child.years ? ' (' + it.child.years + ')' : '');
                li.appendChild(pEl);
                li.appendChild(document.createTextNode(' \u2192 '));
                li.appendChild(cEl);
            } else {
                var a = it.url ? document.createElement('a') : document.createElement('span');
                if (it.url) a.href = it.url;
                a.textContent = it.name + (it.years ? ' (' + it.years + ')' : '');
                li.appendChild(a);
            }
            detailList.appendChild(li);
        });
        detailPanel.hidden = false;
    }

    function render() {
        if (!svgHost) return;
        if (topNWrap) topNWrap.hidden = state.dimension !== 'village';

        var model = buildAlluvialModel();
        var theme = state.theme;
        var svgNS = 'http://www.w3.org/2000/svg';

        var W = 1080;
        var H = 520;
        var padL = 24;
        var padR = 148;
        var padTop = 44;
        var padBot = 24;
        var nodeW = 20;
        var nodeGap = 8;

        var numCols = model.colLevels.length;
        var usableW = W - padL - padR - nodeW;
        var colX = {};
        model.colLevels.forEach(function (lvl, i) {
            colX[lvl] = padL + (numCols > 1 ? (usableW * i) / (numCols - 1) : usableW / 2);
        });

        var usableH = H - padTop - padBot;

        // Compute scale per column (or uniform scale in count mode)
        var maxColWeight = 0;
        model.colLevels.forEach(function (lvl) {
            var sum = 0;
            Object.keys(model.nodesByCol[lvl]).forEach(function (c) { sum += model.nodesByCol[lvl][c].weight; });
            if (sum > maxColWeight) maxColWeight = sum;
        });

        var nodeRects = {}; // "lvl|cat" -> { x, y, w, h, node, outY, inY }
        model.colLevels.forEach(function (lvl) {
            var cats = model.catOrder.filter(function (c) { return Boolean(model.nodesByCol[lvl][c]); });
            var colWeight = cats.reduce(function (acc, c) { return acc + model.nodesByCol[lvl][c].weight; }, 0);
            var denom = state.weightMode === 'share' ? Math.max(colWeight, 0.0001) : Math.max(maxColWeight, 1);
            var totalGaps = Math.max(0, cats.length - 1) * nodeGap;
            var availH = Math.max(80, usableH - totalGaps);
            var totalBarH = (colWeight / denom) * availH;
            var curY = padTop + (usableH - (totalBarH + totalGaps)) / 2;

            cats.forEach(function (c) {
                var n = model.nodesByCol[lvl][c];
                var h = Math.max(6, (n.weight / denom) * availH);
                nodeRects[lvl + '|' + c] = {
                    key: 'node:' + lvl + '|' + c,
                    x: colX[lvl],
                    y: curY,
                    w: nodeW,
                    h: h,
                    node: n,
                    outY: curY,
                    inY: curY,
                };
                curY += h + nodeGap;
            });
        });

        // Sort links consistently by source category order, then target category order
        model.links.sort(function (a, b) {
            return (b.srcLvl - a.srcLvl) ||
                ((model.catColorIndex[a.srcCat] || 0) - (model.catColorIndex[b.srcCat] || 0)) ||
                ((model.catColorIndex[a.dstCat] || 0) - (model.catColorIndex[b.dstCat] || 0));
        });

        var svg = document.createElementNS(svgNS, 'svg');
        svg.setAttribute('viewBox', '0 0 ' + W + ' ' + H);
        svg.setAttribute('class', 'viz-sankey-svg');
        svg.setAttribute('role', 'img');
        svg.setAttribute('aria-label', 'Generational Origin Flow Alluvial Diagram');

        // Background rect for clean PNG export
        var bgRect = document.createElementNS(svgNS, 'rect');
        bgRect.setAttribute('x', '0');
        bgRect.setAttribute('y', '0');
        bgRect.setAttribute('width', String(W));
        bgRect.setAttribute('height', String(H));
        bgRect.setAttribute('fill', theme.surface);
        svg.appendChild(bgRect);

        // Column headers
        model.colLevels.forEach(function (lvl) {
            var hdr = document.createElementNS(svgNS, 'text');
            hdr.setAttribute('x', String(colX[lvl] + nodeW / 2));
            hdr.setAttribute('y', '24');
            hdr.setAttribute('text-anchor', 'middle');
            hdr.setAttribute('class', 'viz-sankey-col-hdr');
            hdr.setAttribute('fill', theme.textMuted);
            hdr.textContent = lvl === 0 ? 'Root' : 'Gen ' + lvl;
            svg.appendChild(hdr);
        });

        var linkEls = [];
        var nodeEls = [];

        function applyHighlights() {
            var activeKey = state.hoveredKey || state.pinnedKey;
            linkEls.forEach(function (item) {
                var isRelated = !activeKey ||
                    activeKey === item.ribbonKey ||
                    activeKey === item.srcKey ||
                    activeKey === item.dstKey;
                item.el.setAttribute('fill-opacity', isRelated ? (activeKey ? '0.78' : '0.48') : '0.10');
                item.el.setAttribute('stroke-opacity', isRelated ? '0.35' : '0.06');
            });
            nodeEls.forEach(function (item) {
                var isEmph = !activeKey || activeKey === item.nodeKey;
                item.el.setAttribute('stroke-width', activeKey === item.nodeKey ? '2' : '1');
                item.el.setAttribute('opacity', isEmph ? '1' : '0.45');
            });
        }

        // Draw alluvial ribbons first
        var linkGroup = document.createElementNS(svgNS, 'g');
        model.links.forEach(function (lk) {
            var srcR = nodeRects[lk.srcLvl + '|' + lk.srcCat];
            var dstR = nodeRects[lk.dstLvl + '|' + lk.dstCat];
            if (!srcR || !dstR) return;

            var srcH = Math.max(2, (lk.weight / Math.max(srcR.node.weight, 0.0001)) * srcR.h);
            var dstH = Math.max(2, (lk.weight / Math.max(dstR.node.weight, 0.0001)) * dstR.h);

            var y0Top = srcR.outY;
            var y0Bot = Math.min(srcR.y + srcR.h, y0Top + srcH);
            srcR.outY = y0Bot;

            var y1Top = dstR.inY;
            var y1Bot = Math.min(dstR.y + dstR.h, y1Top + dstH);
            dstR.inY = y1Bot;

            var x0 = srcR.x + srcR.w;
            var x1 = dstR.x;
            var mx = (x0 + x1) / 2;

            var d = 'M ' + x0.toFixed(1) + ' ' + y0Top.toFixed(1) +
                ' C ' + mx.toFixed(1) + ' ' + y0Top.toFixed(1) + ', ' + mx.toFixed(1) + ' ' + y1Top.toFixed(1) + ', ' + x1.toFixed(1) + ' ' + y1Top.toFixed(1) +
                ' L ' + x1.toFixed(1) + ' ' + y1Bot.toFixed(1) +
                ' C ' + mx.toFixed(1) + ' ' + y1Bot.toFixed(1) + ', ' + mx.toFixed(1) + ' ' + y0Bot.toFixed(1) + ', ' + x0.toFixed(1) + ' ' + y0Bot.toFixed(1) +
                ' Z';

            var col = colorForCategory(lk.srcCat, model.catColorIndex, theme);
            var ribbonKey = 'link:' + lk.key;

            var path = document.createElementNS(svgNS, 'path');
            path.setAttribute('d', d);
            path.setAttribute('fill', col.fill);
            path.setAttribute('stroke', col.stroke);
            path.setAttribute('stroke-width', '0.6');
            path.style.cursor = 'pointer';

            linkEls.push({ el: path, ribbonKey: ribbonKey, srcKey: srcR.key, dstKey: dstR.key });

            path.addEventListener('mouseenter', function (ev) {
                state.hoveredKey = ribbonKey;
                applyHighlights();
                if (tooltipEl) {
                    tooltipEl.textContent = 'Gen ' + lk.srcLvl + ' ' + lk.srcCat + ' \u2192 Gen ' + lk.dstLvl + ' ' + lk.dstCat +
                        '\n' + lk.pairs.length + ' parent\u2192child link' + (lk.pairs.length === 1 ? '' : 's') + ' (click to inspect)';
                    tooltipEl.style.left = Math.min(window.innerWidth - 290, Math.max(12, ev.clientX + 14)) + 'px';
                    tooltipEl.style.top = Math.max(12, ev.clientY - 40) + 'px';
                    tooltipEl.hidden = false;
                }
            });
            path.addEventListener('mouseleave', function () {
                state.hoveredKey = null;
                if (tooltipEl) tooltipEl.hidden = true;
                applyHighlights();
            });
            path.addEventListener('click', function () {
                state.pinnedKey = state.pinnedKey === ribbonKey ? null : ribbonKey;
                showDetailPanel(
                    'Gen ' + lk.srcLvl + ' ' + lk.srcCat + ' \u2192 Gen ' + lk.dstLvl + ' ' + lk.dstCat + ' (' + lk.pairs.length + ')',
                    lk.pairs
                );
                applyHighlights();
            });
            linkGroup.appendChild(path);
        });
        svg.appendChild(linkGroup);

        // Draw generation category bars + labels (all labels consistently placed to the right)
        var nodeGroup = document.createElementNS(svgNS, 'g');
        Object.keys(nodeRects).forEach(function (rk) {
            var r = nodeRects[rk];
            var col = colorForCategory(r.node.cat, model.catColorIndex, theme);

            var rect = document.createElementNS(svgNS, 'rect');
            rect.setAttribute('x', r.x.toFixed(1));
            rect.setAttribute('y', r.y.toFixed(1));
            rect.setAttribute('width', String(r.w));
            rect.setAttribute('height', r.h.toFixed(1));
            rect.setAttribute('rx', '3');
            rect.setAttribute('fill', col.fill);
            rect.setAttribute('stroke', col.stroke);
            rect.style.cursor = 'pointer';

            nodeEls.push({ el: rect, nodeKey: r.key });

            rect.addEventListener('mouseenter', function (ev) {
                state.hoveredKey = r.key;
                applyHighlights();
                if (tooltipEl) {
                    tooltipEl.textContent = (r.node.level === 0 ? 'Root' : 'Gen ' + r.node.level) + ': ' + r.node.cat +
                        '\n' + r.node.people.length + ' ancestor slot' + (r.node.people.length === 1 ? '' : 's') + ' (click to list)';
                    tooltipEl.style.left = Math.min(window.innerWidth - 280, Math.max(12, ev.clientX + 14)) + 'px';
                    tooltipEl.style.top = Math.max(12, ev.clientY - 40) + 'px';
                    tooltipEl.hidden = false;
                }
            });
            rect.addEventListener('mouseleave', function () {
                state.hoveredKey = null;
                if (tooltipEl) tooltipEl.hidden = true;
                applyHighlights();
            });
            rect.addEventListener('click', function () {
                state.pinnedKey = state.pinnedKey === r.key ? null : r.key;
                showDetailPanel(
                    (r.node.level === 0 ? 'Root' : 'Generation ' + r.node.level) + ' \u2014 ' + r.node.cat + ' (' + r.node.people.length + ')',
                    r.node.people
                );
                applyHighlights();
            });
            nodeGroup.appendChild(rect);

            // Place label consistently to the right of each bar (zero cross-column collisions)
            if (r.h >= 14) {
                var lbl = document.createElementNS(svgNS, 'text');
                lbl.setAttribute('x', String(r.x + r.w + 6));
                lbl.setAttribute('y', (r.y + r.h / 2 + 4).toFixed(1));
                lbl.setAttribute('text-anchor', 'start');
                lbl.setAttribute('class', 'viz-sankey-node-lbl');
                lbl.setAttribute('fill', theme.text);
                lbl.style.pointerEvents = 'none';
                var shortLbl = r.node.cat.length > 16 ? r.node.cat.slice(0, 15) + '\u2026' : r.node.cat;
                lbl.textContent = shortLbl + ' (' + r.node.people.length + ')';
                nodeGroup.appendChild(lbl);
            }
        });
        svg.appendChild(nodeGroup);
        applyHighlights();

        svgHost.innerHTML = '';
        svgHost.appendChild(svg);

        // Render legend
        if (legendWrap) {
            legendWrap.innerHTML = '';
            model.catOrder.forEach(function (c) {
                var col = colorForCategory(c, model.catColorIndex, theme);
                var pill = document.createElement('span');
                pill.className = 'viz-comp-legend-pill';
                var sw = document.createElement('span');
                sw.className = 'fan-legend-swatch';
                sw.style.backgroundColor = col.fill;
                sw.style.borderColor = col.stroke;
                pill.appendChild(sw);
                pill.appendChild(document.createTextNode(c + ' (' + model.finalCatsCounts[c] + ')'));
                legendWrap.appendChild(pill);
            });
        }
    }

    function exportSvgPng() {
        var svgEl = svgHost ? svgHost.querySelector('svg') : null;
        if (!svgEl) return;
        var xml = new XMLSerializer().serializeToString(svgEl);
        var blob = new Blob([xml], { type: 'image/svg+xml;charset=utf-8' });
        var url = URL.createObjectURL(blob);
        var img = new Image();
        img.onload = function () {
            var c = document.createElement('canvas');
            c.width = 2080;
            c.height = 1040;
            var cx = c.getContext('2d');
            cx.drawImage(img, 0, 0, c.width, c.height);
            URL.revokeObjectURL(url);
            Viz.downloadCanvasPng(c, 'origin-flow-' + (DATA.focus.name || 'tree').toLowerCase().replace(/[^a-z0-9]+/g, '-') + '.png');
        };
        img.src = url;
    }

    if (dimSelect) dimSelect.addEventListener('change', function () {
        state.dimension = dimSelect.value;
        state.pinnedKey = null;
        if (detailPanel) detailPanel.hidden = true;
        render();
    });
    if (genSelect) genSelect.addEventListener('change', function () {
        state.maxGen = Number(genSelect.value) || 6;
        state.pinnedKey = null;
        render();
    });
    if (weightSelect) weightSelect.addEventListener('change', function () {
        state.weightMode = weightSelect.value;
        render();
    });
    if (topNSelect) topNSelect.addEventListener('change', function () {
        state.topN = Number(topNSelect.value) || 10;
        render();
    });
    if (shuffleBtn) shuffleBtn.addEventListener('click', function () {
        state.seedOffset = (state.seedOffset + 3) % PALETTE.length;
        render();
    });
    if (exportBtn) exportBtn.addEventListener('click', exportSvgPng);
    if (detailClose) detailClose.addEventListener('click', function () {
        state.pinnedKey = null;
        if (detailPanel) detailPanel.hidden = true;
        render();
    });

    Viz.onThemeChange(function (t) {
        state.theme = t;
        render();
    });

    render();
})();
