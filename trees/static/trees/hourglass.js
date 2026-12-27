/* Interactive Hourglass / Pedigree Chart (Ancestors Left, Spouses & Descendants Right). */
(function () {
    'use strict';

    var dataEl = document.getElementById('hourglass-chart-data');
    if (!dataEl || !window.TreeHosterViz) return;

    var Viz = window.TreeHosterViz;
    var DATA = JSON.parse(dataEl.textContent);

    var stageEl = document.getElementById('hg-stage');
    var canvas = document.getElementById('hg-canvas');
    var ctx = canvas.getContext('2d');
    var tooltipEl = document.getElementById('hg-tooltip');
    var actionCardEl = document.getElementById('hg-action-card');
    var countBadge = document.getElementById('hg-count-badge');

    var colorBtn = document.getElementById('hg-color-btn');
    var colorLabel = document.getElementById('hg-color-label');
    var colorMenu = document.getElementById('hg-color-menu');
    var depthBtn = document.getElementById('hg-depth-btn');
    var depthLabel = document.getElementById('hg-depth-label');
    var depthMenu = document.getElementById('hg-depth-menu');
    var legendEl = document.getElementById('hg-legend');
    var legendTitle = document.getElementById('hg-legend-title');
    var legendList = document.getElementById('hg-legend-list');
    var shuffleBtn = document.getElementById('hg-shuffle-colors');
    var searchInput = document.getElementById('hg-search-input');
    var searchClear = document.getElementById('hg-search-clear');
    var searchResults = document.getElementById('hg-search-results');

    var CARD_W = 166;
    var CARD_H = 52;
    var FOCUS_W = 190;
    var FOCUS_H = 62;
    var SPOUSE_GAP = 8;
    var COL_GAP = 56;
    var ROW_GAP = 16;

    var state = {
        theme: Viz.getTheme(),
        colorMode: 'gender',
        maxAncDepth: Math.min(Math.max(DATA.max_anc_gen || 3, 2), 4),
        maxDescDepth: Math.min(Math.max(DATA.max_desc_gen || 3, 2), 4),
        collapsedKeys: {}, // key -> true
        scale: 1,
        tx: 0,
        ty: 0,
        dragging: false,
        dragStartX: 0,
        dragStartY: 0,
        dragMoved: false,
        hoveredBox: null,
        selectedBox: null,
        searchQuery: '',
        matchKeys: {},
        boxes: [], // rendered hitboxes
        connectors: [],
        bounds: { minX: -200, maxX: 200, minY: -200, maxY: 200 },
    };

    var colorEngine = Viz.createColorEngine(DATA.tag_groups, DATA.tags);
    var popovers = Viz.wirePopovers([
        { btn: colorBtn, menu: colorMenu },
        { btn: depthBtn, menu: depthMenu },
    ]);

    var BASE_COLOR_OPTIONS = [
        { value: 'gender', label: 'By Gender' },
        { value: 'quadrant', label: 'By Lineage Branch' },
        { value: 'generation', label: 'By Generation' },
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

    function refreshDepthMenu() {
        if (!depthMenu) return;
        depthMenu.innerHTML = '';
        var maxPossible = Math.max(DATA.max_anc_gen || 1, DATA.max_desc_gen || 1, 2);
        var current = Math.max(state.maxAncDepth, state.maxDescDepth);
        if (depthLabel) depthLabel.textContent = current + ' Gen' + (current === 1 ? '' : 's');
        for (var g = 2; g <= Math.min(maxPossible, 6); g++) {
            (function (genVal) {
                var btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'fan-menu-item' + (genVal === current ? ' is-active' : '');
                btn.setAttribute('role', 'menuitemradio');
                btn.setAttribute('aria-checked', genVal === current ? 'true' : 'false');
                var sp = document.createElement('span');
                sp.textContent = genVal + ' Generations';
                var chk = document.createElement('span');
                chk.className = 'fan-menu-check';
                chk.textContent = '\u2713';
                btn.appendChild(sp);
                btn.appendChild(chk);
                btn.addEventListener('click', function () {
                    state.maxAncDepth = genVal;
                    state.maxDescDepth = genVal;
                    popovers.closeAll(null);
                    refreshDepthMenu();
                    rebuildAndFit();
                });
                depthMenu.appendChild(btn);
            })(g);
        }
    }

    // ---- Layout Engine ----

    function computeAncSubtreeHeight(node, depth) {
        if (!node) return 0;
        var key = 'anc:' + node.index;
        var hasParents = (node.father || node.mother) && depth < state.maxAncDepth;
        if (!hasParents || state.collapsedKeys[key]) {
            return CARD_H + ROW_GAP;
        }
        var fh = node.father ? computeAncSubtreeHeight(node.father, depth + 1) : 0;
        var mh = node.mother ? computeAncSubtreeHeight(node.mother, depth + 1) : 0;
        return Math.max(CARD_H + ROW_GAP, fh + mh);
    }

    function descSpouseCount(node) {
        var count = 0;
        (node.families || []).slice(0, 2).forEach(function (f) {
            if (f.spouse) count += 1;
        });
        return count;
    }

    function descUnitVisualHeight(node) {
        var spCnt = descSpouseCount(node);
        return CARD_H + (spCnt > 0 ? spCnt * (Math.round(CARD_H * 0.68) + 4) : 0);
    }

    function computeDescUnitHeight(node, depth) {
        if (!node) return 0;
        var unitH = descUnitVisualHeight(node);
        var key = 'desc:' + (node.id || 'p') + ':' + depth;
        var allKids = [];
        if (depth < state.maxDescDepth && !state.collapsedKeys[key]) {
            (node.families || []).forEach(function (f) {
                (f.children || []).forEach(function (c) { allKids.push(c); });
            });
        }
        if (!allKids.length) {
            return unitH + ROW_GAP;
        }
        var kidsH = 0;
        allKids.forEach(function (k) { kidsH += computeDescUnitHeight(k, depth + 1); });
        return Math.max(unitH + ROW_GAP, kidsH);
    }

    function layoutGraph() {
        var boxes = [];
        var connectors = [];
        var focus = DATA.focus;
        var focusBox = {
            key: 'focus',
            side: 'focus',
            person: focus,
            x: -FOCUS_W / 2,
            y: -FOCUS_H / 2,
            w: FOCUS_W,
            h: FOCUS_H,
            hasHiddenChildren: false,
            toggleKey: null,
        };
        boxes.push(focusBox);

        // --- LEFT SIDE: Ancestors ---
        var ancRoot = DATA.ancestors;
        if (ancRoot && (ancRoot.father || ancRoot.mother)) {
            var leftParents = [];
            if (ancRoot.father) leftParents.push(ancRoot.father);
            if (ancRoot.mother) leftParents.push(ancRoot.mother);

            var totalLeftH = 0;
            var parentHeights = leftParents.map(function (p) {
                var h = computeAncSubtreeHeight(p, 1);
                totalLeftH += h;
                return h;
            });

            var curY = -totalLeftH / 2;
            leftParents.forEach(function (par, idx) {
                var h = parentHeights[idx];
                var centerY = curY + h / 2;
                placeAncestor(par, 1, -FOCUS_W / 2 - COL_GAP - CARD_W, centerY, focusBox.x, 0, boxes, connectors);
                curY += h;
            });
        }

        // --- RIGHT SIDE: Focus Spouses + Descendants ---
        var descRoot = DATA.descendants;
        var focusFamilies = (descRoot && descRoot.families) ? descRoot.families : [];
        if (focusFamilies.length) {
            // Render focus spouse(s) neatly beneath focus card
            var sy = focusBox.y + focusBox.h + SPOUSE_GAP;
            focusFamilies.forEach(function (fam, fIdx) {
                if (fam.spouse) {
                    boxes.push({
                        key: 'focus-spouse:' + fIdx,
                        side: 'spouse',
                        person: fam.spouse,
                        marriageYear: fam.marriage_year,
                        x: -FOCUS_W / 2 + 12,
                        y: sy,
                        w: FOCUS_W - 24,
                        h: Math.round(CARD_H * 0.78),
                        toggleKey: null,
                    });
                    sy += Math.round(CARD_H * 0.78) + SPOUSE_GAP;
                }
            });

            // Collect children of focus across families
            var focusKids = [];
            focusFamilies.forEach(function (fam) {
                (fam.children || []).forEach(function (c) { focusKids.push(c); });
            });
            if (focusKids.length && state.maxDescDepth >= 1) {
                var totalRightH = 0;
                var kidHeights = focusKids.map(function (k) {
                    var h = computeDescUnitHeight(k, 1);
                    totalRightH += h;
                    return h;
                });
                var ry = -totalRightH / 2;
                focusKids.forEach(function (kid, idx) {
                    var h = kidHeights[idx];
                    var centerY = ry + h / 2;
                    placeDescendant(kid, 1, FOCUS_W / 2 + COL_GAP, centerY, focusBox.x + focusBox.w, 0, boxes, connectors);
                    ry += h;
                });
            }
        }

        // Compute bounds
        var minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
        boxes.forEach(function (b) {
            if (b.x < minX) minX = b.x;
            if (b.x + b.w > maxX) maxX = b.x + b.w;
            if (b.y < minY) minY = b.y;
            if (b.y + b.h > maxY) maxY = b.y + b.h;
        });
        state.boxes = boxes;
        state.connectors = connectors;
        state.bounds = {
            minX: isFinite(minX) ? minX - 60 : -300,
            maxX: isFinite(maxX) ? maxX + 60 : 300,
            minY: isFinite(minY) ? minY - 60 : -200,
            maxY: isFinite(maxY) ? maxY + 60 : 200,
        };
        if (countBadge) {
            countBadge.textContent = boxes.length + ' shown';
        }
    }

    function placeAncestor(node, depth, x, centerY, childLeftX, childCenterY, boxes, connectors) {
        var key = 'anc:' + node.index;
        var hasParents = Boolean((node.father || node.mother) && depth < state.maxAncDepth);
        var isCollapsed = Boolean(state.collapsedKeys[key]);
        var box = {
            key: key,
            side: 'ancestor',
            person: node,
            x: x,
            y: centerY - CARD_H / 2,
            w: CARD_W,
            h: CARD_H,
            toggleKey: hasParents ? key : null,
            isCollapsed: isCollapsed,
            toggleSide: 'left',
        };
        boxes.push(box);
        connectors.push({
            x1: childLeftX,
            y1: childCenterY,
            x2: box.x + box.w,
            y2: centerY,
            side: 'ancestor',
        });

        if (hasParents && !isCollapsed) {
            var nextParents = [];
            if (node.father) nextParents.push(node.father);
            if (node.mother) nextParents.push(node.mother);
            var totalH = 0;
            var heights = nextParents.map(function (p) {
                var h = computeAncSubtreeHeight(p, depth + 1);
                totalH += h;
                return h;
            });
            var curY = centerY - totalH / 2;
            nextParents.forEach(function (par, i) {
                var h = heights[i];
                placeAncestor(par, depth + 1, x - COL_GAP - CARD_W, curY + h / 2, box.x, centerY, boxes, connectors);
                curY += h;
            });
        }
    }

    function placeDescendant(node, depth, x, centerY, parentRightX, parentCenterY, boxes, connectors) {
        var key = 'desc:' + (node.id || 'p') + ':' + depth + ':' + Math.round(centerY);
        var collapseKey = 'desc:' + (node.id || 'p') + ':' + depth;
        var allKids = [];
        (node.families || []).forEach(function (f) {
            (f.children || []).forEach(function (c) { allKids.push(c); });
        });
        var hasKids = allKids.length > 0 && depth < state.maxDescDepth;
        var isCollapsed = Boolean(state.collapsedKeys[collapseKey]);

        var unitH = descUnitVisualHeight(node);
        var topY = centerY - unitH / 2;
        var cardMidY = topY + CARD_H / 2;

        var box = {
            key: key,
            side: 'descendant',
            person: node,
            x: x,
            y: topY,
            w: CARD_W,
            h: CARD_H,
            toggleKey: hasKids ? collapseKey : null,
            isCollapsed: isCollapsed,
            toggleSide: 'right',
            hiddenChildCount: allKids.length,
        };
        boxes.push(box);
        connectors.push({
            x1: parentRightX,
            y1: parentCenterY,
            x2: box.x,
            y2: cardMidY,
            side: 'descendant',
        });

        // Spouse pill(s) tucked directly under descendant card (within unitH)
        var sy = box.y + box.h + 4;
        (node.families || []).slice(0, 2).forEach(function (fam, fIdx) {
            if (fam.spouse) {
                boxes.push({
                    key: key + ':sp:' + fIdx,
                    side: 'spouse',
                    person: fam.spouse,
                    marriageYear: fam.marriage_year,
                    x: x + 8,
                    y: sy,
                    w: CARD_W - 16,
                    h: Math.round(CARD_H * 0.68),
                    toggleKey: null,
                });
                sy += Math.round(CARD_H * 0.68) + 4;
            }
        });

        if (hasKids && !isCollapsed) {
            var totalH = 0;
            var heights = allKids.map(function (k) {
                var h = computeDescUnitHeight(k, depth + 1);
                totalH += h;
                return h;
            });
            var curY = centerY - totalH / 2;
            allKids.forEach(function (kid, i) {
                var h = heights[i];
                placeDescendant(kid, depth + 1, x + CARD_W + COL_GAP, curY + h / 2, box.x + box.w, cardMidY, boxes, connectors);
                curY += h;
            });
        }
    }

    // ---- Rendering ----

    function resizeCanvas() {
        var rect = stageEl.getBoundingClientRect();
        var dpr = Math.min(window.devicePixelRatio || 1, 2);
        canvas.width = Math.max(1, Math.round(rect.width * dpr));
        canvas.height = Math.max(1, Math.round(rect.height * dpr));
        canvas.style.width = rect.width + 'px';
        canvas.style.height = rect.height + 'px';
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        render();
    }

    function fitToView() {
        var rect = stageEl.getBoundingClientRect();
        var bw = Math.max(200, state.bounds.maxX - state.bounds.minX);
        var bh = Math.max(200, state.bounds.maxY - state.bounds.minY);
        var padX = 48;
        var padY = 90;
        var sx = (rect.width - padX * 2) / bw;
        var sy = (rect.height - padY * 2) / bh;
        state.scale = Math.max(0.22, Math.min(1.15, Math.min(sx, sy)));
        var cx = (state.bounds.minX + state.bounds.maxX) / 2;
        var cy = (state.bounds.minY + state.bounds.maxY) / 2;
        state.tx = rect.width / 2 - cx * state.scale;
        state.ty = rect.height / 2 - cy * state.scale;
        updateZoomLabel();
        render();
    }

    function updateZoomLabel() {
        var pctEl = document.getElementById('hg-zoom-fit');
        if (pctEl) pctEl.textContent = Math.round(state.scale * 100) + '%';
    }

    function drawOnContext(targetCtx, width, height, scale, tx, ty, theme) {
        targetCtx.save();
        targetCtx.fillStyle = theme.bg;
        targetCtx.fillRect(0, 0, width, height);

        targetCtx.translate(tx, ty);
        targetCtx.scale(scale, scale);

        // Direction guide labels cleanly above the chart bounds so branch lines never cross them
        var guideY = Math.min(-FOCUS_H / 2 - 26, state.bounds.minY + 34);
        targetCtx.font = '600 11px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
        targetCtx.fillStyle = theme.textMuted;
        targetCtx.textAlign = 'right';
        targetCtx.fillText('\u2190 ANCESTORS', -FOCUS_W / 2 - 20, guideY);
        targetCtx.textAlign = 'left';
        targetCtx.fillText('DESCENDANTS \u2192', FOCUS_W / 2 + 20, guideY);

        // Connectors (smooth horizontal cubic Bézier)
        targetCtx.lineWidth = 1.5;
        targetCtx.strokeStyle = theme.connector;
        state.connectors.forEach(function (c) {
            var mx = (c.x1 + c.x2) / 2;
            targetCtx.beginPath();
            targetCtx.moveTo(c.x1, c.y1);
            targetCtx.bezierCurveTo(mx, c.y1, mx, c.y2, c.x2, c.y2);
            targetCtx.stroke();
        });

        // Boxes
        var legendCounts = {};
        state.boxes.forEach(function (b) {
            var col = colorEngine.fillForPerson(b.person, state.colorMode, theme, { lightness: b.side === 'spouse' ? 91 : 88 });
            if (b.side !== 'spouse' && col.key && col.label) {
                if (!legendCounts[col.key]) {
                    legendCounts[col.key] = { key: col.key, label: col.label, fill: col.fill, stroke: col.stroke, count: 0 };
                }
                legendCounts[col.key].count += 1;
            }

            var isHovered = state.hoveredBox === b;
            var isMatch = Boolean(state.matchKeys[b.key]);

            Viz.drawRoundedRect(targetCtx, b.x, b.y, b.w, b.h, b.side === 'focus' ? 9 : 6);
            targetCtx.fillStyle = b.side === 'focus' ? theme.surface : col.fill;
            targetCtx.fill();

            targetCtx.lineWidth = isMatch ? 2.5 : (b.side === 'focus' ? 2.4 : (isHovered ? 2 : 1.2));
            targetCtx.strokeStyle = isMatch ? theme.matchStroke : (b.side === 'focus' ? theme.focusStroke : (isHovered ? theme.borderStrong : col.stroke));
            targetCtx.stroke();

            // Subtle inner double-border for focus person
            if (b.side === 'focus') {
                Viz.drawRoundedRect(targetCtx, b.x + 3.5, b.y + 3.5, b.w - 7, b.h - 7, 6);
                targetCtx.lineWidth = 0.8;
                targetCtx.strokeStyle = theme.border;
                targetCtx.stroke();
            }

            // Text
            var padX = 10;
            var maxTextW = b.w - padX * 2;
            targetCtx.textAlign = 'left';
            targetCtx.textBaseline = 'middle';

            var nameFont = b.side === 'focus'
                ? '600 13.5px Georgia, "Times New Roman", serif'
                : (b.side === 'spouse' ? '500 11px Georgia, "Times New Roman", serif' : '600 12px Georgia, "Times New Roman", serif');
            targetCtx.font = nameFont;
            targetCtx.fillStyle = b.person.private ? theme.textPrivate : theme.text;
            var prefix = b.side === 'spouse' ? (b.marriageYear ? 'm. ' + b.marriageYear + ' ' : 'm. ') : '';
            var displayName = Viz.truncateText(targetCtx, prefix + (b.person.name || 'Unknown'), maxTextW);
            targetCtx.fillText(displayName, b.x + padX, b.y + b.h * (b.person.years ? 0.37 : 0.5));

            if (b.person.years) {
                targetCtx.font = '400 10.5px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
                targetCtx.fillStyle = theme.textMuted;
                targetCtx.fillText(Viz.truncateText(targetCtx, b.person.years, maxTextW), b.x + padX, b.y + b.h * 0.72);
            }

            // Collapse/expand toggle badge on outer edge
            if (b.toggleKey) {
                var txPos = b.toggleSide === 'left' ? b.x : b.x + b.w;
                var tyPos = b.y + b.h / 2;
                targetCtx.beginPath();
                targetCtx.arc(txPos, tyPos, 8.5, 0, Math.PI * 2);
                targetCtx.fillStyle = theme.surface;
                targetCtx.fill();
                targetCtx.lineWidth = 1.2;
                targetCtx.strokeStyle = theme.borderStrong;
                targetCtx.stroke();
                targetCtx.font = '700 11px -apple-system, BlinkMacSystemFont, sans-serif';
                targetCtx.fillStyle = theme.text;
                targetCtx.textAlign = 'center';
                targetCtx.textBaseline = 'middle';
                targetCtx.fillText(b.isCollapsed ? '+' : '\u2212', txPos, tyPos + 0.5);
            }
        });

        targetCtx.restore();
        return legendCounts;
    }

    function render() {
        var rect = stageEl.getBoundingClientRect();
        var legendCounts = drawOnContext(ctx, rect.width, rect.height, state.scale, state.tx, state.ty, state.theme);
        colorEngine.renderLegend(legendEl, legendTitle, legendList, state.colorMode, legendCounts, state.theme);
    }

    function rebuildAndFit() {
        layoutGraph();
        fitToView();
    }

    // ---- Hit Testing & Interaction ----

    function screenToWorld(clientX, clientY) {
        var rect = canvas.getBoundingClientRect();
        return {
            x: (clientX - rect.left - state.tx) / state.scale,
            y: (clientY - rect.top - state.ty) / state.scale,
            sx: clientX - rect.left,
            sy: clientY - rect.top,
        };
    }

    function hitTestToggle(wx, wy, isTouch) {
        var r = isTouch ? Math.min(30, Math.max(16, 20 / Math.max(state.scale, 0.45))) : 11;
        var r2 = r * r;
        for (var i = state.boxes.length - 1; i >= 0; i--) {
            var b = state.boxes[i];
            if (!b.toggleKey) continue;
            var txPos = b.toggleSide === 'left' ? b.x : b.x + b.w;
            var tyPos = b.y + b.h / 2;
            var dx = wx - txPos;
            var dy = wy - tyPos;
            if (dx * dx + dy * dy <= r2) return b;
        }
        return null;
    }

    function hitTestBox(wx, wy) {
        for (var i = state.boxes.length - 1; i >= 0; i--) {
            var b = state.boxes[i];
            if (wx >= b.x && wx <= b.x + b.w && wy >= b.y && wy <= b.y + b.h) {
                return b;
            }
        }
        return null;
    }

    function showActionCard(box, sx, sy) {
        if (tooltipEl) tooltipEl.hidden = true;
        if (!actionCardEl || !box || !box.person || box.person.private) {
            if (actionCardEl) actionCardEl.hidden = true;
            return;
        }
        var p = box.person;
        actionCardEl.innerHTML = '';
        var title = document.createElement('div');
        title.className = 'viz-action-title';
        title.textContent = p.name;
        actionCardEl.appendChild(title);
        if (p.years) {
            var sub = document.createElement('div');
            sub.className = 'viz-action-sub';
            sub.textContent = p.years;
            actionCardEl.appendChild(sub);
        }
        var links = document.createElement('div');
        links.className = 'viz-action-links';
        function addLink(href, text, primary) {
            if (!href) return;
            var a = document.createElement('a');
            a.href = href;
            a.className = primary ? 'btn btn-primary btn-sm' : 'btn btn-secondary btn-sm';
            a.textContent = text;
            links.appendChild(a);
        }
        addLink(p.url, 'Profile', true);
        if (box.side !== 'focus') addLink(p.hourglass_url, 'Center Here', false);
        addLink(p.fan_url, 'Fan Chart', false);
        addLink(p.descendants_url, 'Descendants', false);
        actionCardEl.appendChild(links);

        var rect = stageEl.getBoundingClientRect();
        actionCardEl.hidden = false;
        var left = Math.min(rect.width - 230, Math.max(12, sx + 12));
        var top = Math.min(rect.height - 130, Math.max(58, sy + 12));
        actionCardEl.style.left = left + 'px';
        actionCardEl.style.top = top + 'px';
    }

    Viz.wireCanvasPanZoom(canvas, {
        stageEl: stageEl,
        minScale: 0.2,
        maxScale: 2.6,
        getTransform: function () {
            return { tx: state.tx, ty: state.ty, scale: state.scale };
        },
        setTransform: function (tx, ty, scale) {
            state.tx = tx;
            state.ty = ty;
            state.scale = scale;
            if (tooltipEl) tooltipEl.hidden = true;
            updateZoomLabel();
            render();
        },
        onInteractionStart: function () {
            if (actionCardEl) actionCardEl.hidden = true;
            if (tooltipEl) tooltipEl.hidden = true;
        },
        onHover: function (sx, sy, ev) {
            var pt = screenToWorld(ev.clientX, ev.clientY);
            var tog = hitTestToggle(pt.x, pt.y, false);
            if (tog) {
                canvas.style.cursor = 'pointer';
                if (tooltipEl) tooltipEl.hidden = true;
                return;
            }
            var hit = hitTestBox(pt.x, pt.y);
            if (hit !== state.hoveredBox) {
                state.hoveredBox = hit;
                render();
            }
            canvas.style.cursor = hit ? 'pointer' : 'grab';
            var actionOpen = actionCardEl && !actionCardEl.hidden;
            if (hit && tooltipEl && !actionOpen) {
                tooltipEl.textContent = hit.person.name + (hit.person.years ? ' (' + hit.person.years + ')' : '') + (hit.person.private ? '' : ' — click for actions');
                tooltipEl.style.left = Math.min(stageEl.clientWidth - 260, Math.max(12, pt.sx + 14)) + 'px';
                tooltipEl.style.top = Math.max(12, pt.sy - 32) + 'px';
                tooltipEl.hidden = false;
            } else if (tooltipEl) {
                tooltipEl.hidden = true;
            }
        },
        onLeave: function () {
            if (state.hoveredBox) {
                state.hoveredBox = null;
                render();
            }
            if (tooltipEl) tooltipEl.hidden = true;
        },
        onTap: function (info) {
            var pt = screenToWorld(info.clientX, info.clientY);
            var tog = hitTestToggle(pt.x, pt.y, info.pointerType === 'touch');
            if (tog) {
                state.collapsedKeys[tog.toggleKey] = !state.collapsedKeys[tog.toggleKey];
                layoutGraph();
                render();
                return;
            }
            var hit = hitTestBox(pt.x, pt.y);
            if (hit) {
                showActionCard(hit, pt.sx, pt.sy);
            } else if (actionCardEl) {
                actionCardEl.hidden = true;
            }
        },
    });

    function zoomBy(factor) {
        var rect = stageEl.getBoundingClientRect();
        var cx = rect.width / 2;
        var cy = rect.height / 2;
        var nextScale = Math.max(0.2, Math.min(2.6, state.scale * factor));
        state.tx = cx - (cx - state.tx) * (nextScale / state.scale);
        state.ty = cy - (cy - state.ty) * (nextScale / state.scale);
        state.scale = nextScale;
        updateZoomLabel();
        render();
    }

    var zoomInBtn = document.getElementById('hg-zoom-in');
    var zoomOutBtn = document.getElementById('hg-zoom-out');
    var zoomFitBtn = document.getElementById('hg-zoom-fit');
    var expandBtn = document.getElementById('hg-expand-btn');
    var exportBtn = document.getElementById('hg-export-btn');
    var fsBtn = document.getElementById('hg-fullscreen-btn');

    if (zoomInBtn) zoomInBtn.addEventListener('click', function () { zoomBy(1.22); });
    if (zoomOutBtn) zoomOutBtn.addEventListener('click', function () { zoomBy(1 / 1.22); });
    if (zoomFitBtn) zoomFitBtn.addEventListener('click', fitToView);
    if (expandBtn) expandBtn.addEventListener('click', function () {
        state.collapsedKeys = {};
        rebuildAndFit();
    });
    if (shuffleBtn) shuffleBtn.addEventListener('click', function () {
        colorEngine.shuffle();
        render();
    });
    if (exportBtn) exportBtn.addEventListener('click', function () {
        var bw = Math.max(400, state.bounds.maxX - state.bounds.minX);
        var bh = Math.max(300, state.bounds.maxY - state.bounds.minY);
        var expScale = Math.min(2.5, Math.max(1.2, 2400 / Math.max(bw, bh)));
        var off = document.createElement('canvas');
        off.width = Math.round(bw * expScale);
        off.height = Math.round(bh * expScale);
        var octx = off.getContext('2d');
        drawOnContext(octx, off.width, off.height, expScale, -state.bounds.minX * expScale, -state.bounds.minY * expScale, state.theme);
        Viz.downloadCanvasPng(off, 'hourglass-' + (DATA.focus.name || 'tree').toLowerCase().replace(/[^a-z0-9]+/g, '-') + '.png');
    });
    Viz.wireFullscreen(fsBtn, stageEl, resizeCanvas);

    // Search
    var hgSearchKb = Viz.wireListKeyboard(searchInput, searchResults, {
        itemSelector: 'button.fan-search-item',
        onEscape: function () {
            if (searchResults) searchResults.hidden = true;
            if (searchInput) searchInput.blur();
        },
    });

    function runSearch() {
        var q = (searchInput ? searchInput.value : '').trim().toLowerCase();
        state.searchQuery = q;
        state.matchKeys = {};
        if (searchClear) searchClear.hidden = !q;
        if (!q || !searchResults) {
            if (searchResults) searchResults.hidden = true;
            hgSearchKb.reset(false);
            render();
            return;
        }
        var matches = state.boxes.filter(function (b) {
            return b.person && !b.person.private && (b.person.name || '').toLowerCase().indexOf(q) !== -1;
        });
        matches.forEach(function (m) { state.matchKeys[m.key] = true; });
        searchResults.innerHTML = '';
        if (!matches.length) {
            var empty = document.createElement('div');
            empty.className = 'fan-search-empty';
            empty.textContent = 'No matches shown';
            searchResults.appendChild(empty);
        } else {
            matches.slice(0, 12).forEach(function (m) {
                var item = document.createElement('button');
                item.type = 'button';
                item.className = 'fan-search-item';
                item.textContent = m.person.name + (m.person.years ? ' (' + m.person.years + ')' : '');
                item.addEventListener('click', function () {
                    var rect = stageEl.getBoundingClientRect();
                    state.scale = Math.max(state.scale, 1.0);
                    state.tx = rect.width / 2 - (m.x + m.w / 2) * state.scale;
                    state.ty = rect.height / 2 - (m.y + m.h / 2) * state.scale;
                    updateZoomLabel();
                    searchResults.hidden = true;
                    render();
                });
                searchResults.appendChild(item);
            });
        }
        searchResults.hidden = false;
        hgSearchKb.reset(matches.length > 0);
        render();
    }

    if (searchInput) searchInput.addEventListener('input', runSearch);
    if (searchClear) searchClear.addEventListener('click', function () {
        searchInput.value = '';
        runSearch();
    });

    Viz.onThemeChange(function (t) {
        state.theme = t;
        render();
    });

    window.addEventListener('resize', resizeCanvas);

    refreshColorMenu();
    refreshDepthMenu();
    layoutGraph();
    resizeCanvas();
    fitToView();
})();
