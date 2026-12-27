/* Interactive Descendant Tree (Canvas Dropline Diagram + Collapsible Indented Outline + Progenitor Switcher). */
(function () {
    'use strict';

    var dataEl = document.getElementById('descendants-chart-data');
    if (!dataEl || !window.TreeHosterViz) return;

    var Viz = window.TreeHosterViz;
    var DATA = JSON.parse(dataEl.textContent);

    var stageEl = document.getElementById('desc-stage');
    var canvas = document.getElementById('desc-canvas');
    var ctx = canvas.getContext('2d');
    var outlineWrap = document.getElementById('desc-outline-wrap');
    var outlineListEl = document.getElementById('desc-outline-list');
    var tooltipEl = document.getElementById('desc-tooltip');
    var actionCardEl = document.getElementById('desc-action-card');
    var countBadge = document.getElementById('desc-count-badge');

    var modeBtn = document.getElementById('desc-mode-btn');
    var modeLabel = document.getElementById('desc-mode-label');
    var colorBtn = document.getElementById('desc-color-btn');
    var colorLabel = document.getElementById('desc-color-label');
    var colorMenu = document.getElementById('desc-color-menu');
    var genBtn = document.getElementById('desc-gen-btn');
    var genLabel = document.getElementById('desc-gen-label');
    var genMenu = document.getElementById('desc-gen-menu');
    var progBtn = document.getElementById('desc-prog-btn');
    var progMenu = document.getElementById('desc-prog-menu');
    var progSearch = document.getElementById('desc-prog-search');
    var progList = document.getElementById('desc-prog-list');
    var legendEl = document.getElementById('desc-legend');
    var legendTitle = document.getElementById('desc-legend-title');
    var legendList = document.getElementById('desc-legend-list');
    var shuffleBtn = document.getElementById('desc-shuffle-colors');
    var searchInput = document.getElementById('desc-search-input');
    var searchClear = document.getElementById('desc-search-clear');
    var searchResults = document.getElementById('desc-search-results');
    var zoomGroup = document.getElementById('desc-zoom-group');
    var exportBtn = document.getElementById('desc-export-btn');

    var BOX_W = 156;
    var BOX_H = 50;
    var SPOUSE_H = 34;
    var H_GAP = 22;
    var V_GAP = 56;

    var state = {
        theme: Viz.getTheme(),
        viewMode: 'tree', // 'tree' | 'outline'
        colorMode: 'generation',
        maxGen: Math.min(Math.max(DATA.max_gen || 4, 2), 6),
        collapsedIds: {},
        scale: 1,
        tx: 0,
        ty: 0,
        dragging: false,
        dragStartX: 0,
        dragStartY: 0,
        dragMoved: false,
        hoveredBox: null,
        matchKeys: {},
        boxes: [],
        connectors: [],
        bounds: { minX: -200, maxX: 200, minY: 0, maxY: 300 },
    };

    var colorEngine = Viz.createColorEngine(DATA.tag_groups, DATA.tags);
    var popovers = Viz.wirePopovers([
        { btn: colorBtn, menu: colorMenu },
        { btn: genBtn, menu: genMenu },
        { btn: progBtn, menu: progMenu },
    ]);

    var BASE_COLOR_OPTIONS = [
        { value: 'generation', label: 'By Generation' },
        { value: 'gender', label: 'By Gender' },
    ];

    function refreshColorMenu() {
        colorEngine.populateColorMenu(colorMenu, BASE_COLOR_OPTIONS, state.colorMode, function (val, lbl) {
            state.colorMode = val;
            if (colorLabel) colorLabel.textContent = lbl;
            popovers.closeAll(null);
            refreshColorMenu();
            renderCurrentMode();
        });
    }

    function refreshGenMenu() {
        if (!genMenu) return;
        genMenu.innerHTML = '';
        var maxPossible = Math.max(DATA.max_gen || 1, 2);
        if (genLabel) genLabel.textContent = state.maxGen + ' Gen' + (state.maxGen === 1 ? '' : 's');
        for (var g = 1; g <= Math.min(maxPossible, 12); g++) {
            (function (genVal) {
                var btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'fan-menu-item' + (genVal === state.maxGen ? ' is-active' : '');
                btn.setAttribute('role', 'menuitemradio');
                btn.setAttribute('aria-checked', genVal === state.maxGen ? 'true' : 'false');
                var sp = document.createElement('span');
                sp.textContent = genVal + ' Generation' + (genVal === 1 ? '' : 's');
                var chk = document.createElement('span');
                chk.className = 'fan-menu-check';
                chk.textContent = '\u2713';
                btn.appendChild(sp);
                btn.appendChild(chk);
                btn.addEventListener('click', function () {
                    state.maxGen = genVal;
                    popovers.closeAll(null);
                    refreshGenMenu();
                    rebuildAndFit();
                });
                genMenu.appendChild(btn);
            })(g);
        }
    }

    var progKb = Viz.wireListKeyboard(progSearch, progList, {
        itemSelector: 'a.fan-menu-item',
        onEscape: function () {
            popovers.closeAll(null);
            if (progBtn) progBtn.focus();
        },
    });

    function populateProgenitors(filterText) {
        if (!progList) return;
        var q = (filterText || '').trim().toLowerCase();
        var list = (DATA.progenitor_candidates || []).filter(function (c) {
            return !q || c.name.toLowerCase().indexOf(q) !== -1 || (c.years || '').toLowerCase().indexOf(q) !== -1;
        });
        progList.innerHTML = '';
        if (!list.length) {
            var empty = document.createElement('div');
            empty.className = 'fan-search-empty';
            empty.textContent = 'No matching ancestors';
            progList.appendChild(empty);
            progKb.reset(false);
            return;
        }
        list.slice(0, 35).forEach(function (c) {
            var a = document.createElement('a');
            a.href = c.url;
            a.className = 'fan-menu-item' + (DATA.root && c.id === DATA.root.id ? ' is-active' : '');
            var left = document.createElement('span');
            left.textContent = c.name + (c.years ? ' (' + c.years + ')' : '');
            var right = document.createElement('span');
            right.className = 'viz-prog-count';
            right.textContent = c.descendants_count + ' desc.';
            a.appendChild(left);
            a.appendChild(right);
            progList.appendChild(a);
        });
        progKb.reset(Boolean(q));
    }

    if (progSearch) {
        progSearch.addEventListener('input', function () {
            populateProgenitors(progSearch.value);
        });
    }
    if (progBtn && progSearch) {
        progBtn.addEventListener('click', function () {
            setTimeout(function () {
                if (progMenu && !progMenu.hidden) {
                    progSearch.focus();
                    progKb.reset(Boolean(progSearch.value.trim()));
                }
            }, 20);
        });
    }

    // ---- Top-Down Canvas Tree Layout ----

    function allChildrenOf(node) {
        var kids = [];
        (node.families || []).forEach(function (f) {
            (f.children || []).forEach(function (c) { kids.push(c); });
        });
        return kids;
    }

    function nodeKey(node, path) {
        return path + ':' + (node.id || 'p');
    }

    function measureWidth(node, depth, path) {
        var key = nodeKey(node, path);
        var kids = (depth < state.maxGen && !state.collapsedIds[key]) ? allChildrenOf(node) : [];
        if (!kids.length) return BOX_W + H_GAP;
        var sum = 0;
        kids.forEach(function (k, idx) {
            sum += measureWidth(k, depth + 1, path + '.' + idx);
        });
        return Math.max(BOX_W + H_GAP, sum);
    }

    function layoutTree() {
        var boxes = [];
        var connectors = [];
        var root = DATA.tree_root;
        if (!root) return;

        function place(node, depth, centerX, y, path) {
            var key = nodeKey(node, path);
            var kids = allChildrenOf(node);
            var hasKids = kids.length > 0 && depth < state.maxGen;
            var isCollapsed = Boolean(state.collapsedIds[key]);

            var box = {
                key: key,
                person: node,
                level: depth,
                x: centerX - BOX_W / 2,
                y: y,
                w: BOX_W,
                h: BOX_H,
                toggleKey: hasKids ? key : null,
                isCollapsed: isCollapsed,
                childCount: kids.length,
                isSpouse: false,
            };
            boxes.push(box);

            var bottomY = y + BOX_H;
            var spouseOffset = y + BOX_H + 4;
            (node.families || []).slice(0, 2).forEach(function (fam, fIdx) {
                if (fam.spouse) {
                    boxes.push({
                        key: key + ':sp:' + fIdx,
                        person: fam.spouse,
                        level: depth,
                        marriageYear: fam.marriage_year,
                        x: centerX - (BOX_W - 14) / 2,
                        y: spouseOffset,
                        w: BOX_W - 14,
                        h: SPOUSE_H,
                        toggleKey: null,
                        isSpouse: true,
                    });
                    bottomY = spouseOffset + SPOUSE_H;
                    spouseOffset += SPOUSE_H + 4;
                }
            });
            box.unitBottomY = bottomY;

            if (hasKids && !isCollapsed) {
                var widths = kids.map(function (k, idx) { return measureWidth(k, depth + 1, path + '.' + idx); });
                var totalW = widths.reduce(function (a, b) { return a + b; }, 0);
                var startX = centerX - totalW / 2;
                var childY = bottomY + V_GAP;
                var midY = bottomY + V_GAP * 0.5;

                // Vertical stem down from parent unit
                connectors.push({ type: 'line', x1: centerX, y1: bottomY, x2: centerX, y2: midY });

                var firstChildX = null;
                var lastChildX = null;
                kids.forEach(function (kid, idx) {
                    var cx = startX + widths[idx] / 2;
                    if (firstChildX === null) firstChildX = cx;
                    lastChildX = cx;
                    connectors.push({ type: 'line', x1: cx, y1: midY, x2: cx, y2: childY });
                    place(kid, depth + 1, cx, childY, path + '.' + idx);
                    startX += widths[idx];
                });
                if (firstChildX !== null && lastChildX !== null && firstChildX !== lastChildX) {
                    connectors.push({ type: 'line', x1: firstChildX, y1: midY, x2: lastChildX, y2: midY });
                }
            }
        }

        place(root, 0, 0, 0, '0');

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
            minX: isFinite(minX) ? minX - 60 : -200,
            maxX: isFinite(maxX) ? maxX + 60 : 200,
            minY: isFinite(minY) ? minY - 60 : -60,
            maxY: isFinite(maxY) ? maxY + 60 : 300,
        };
        if (countBadge) {
            countBadge.textContent = DATA.total_descendants + ' descendant' + (DATA.total_descendants === 1 ? '' : 's');
        }
    }

    function drawOnContext(targetCtx, width, height, scale, tx, ty, theme) {
        targetCtx.save();
        targetCtx.fillStyle = theme.bg;
        targetCtx.fillRect(0, 0, width, height);
        targetCtx.translate(tx, ty);
        targetCtx.scale(scale, scale);

        targetCtx.strokeStyle = theme.connector;
        targetCtx.lineWidth = 1.5;
        state.connectors.forEach(function (c) {
            targetCtx.beginPath();
            targetCtx.moveTo(c.x1, c.y1);
            targetCtx.lineTo(c.x2, c.y2);
            targetCtx.stroke();
        });

        var legendCounts = {};
        state.boxes.forEach(function (b) {
            var col = colorEngine.fillForPerson(b.person, state.colorMode, theme, { lightness: b.isSpouse ? 91 : 88 });
            if (!b.isSpouse && col.key && col.label) {
                if (!legendCounts[col.key]) {
                    legendCounts[col.key] = { key: col.key, label: col.label, fill: col.fill, stroke: col.stroke, count: 0 };
                }
                legendCounts[col.key].count += 1;
            }
            var isHovered = state.hoveredBox === b;
            var isMatch = Boolean(state.matchKeys[b.key]);

            Viz.drawRoundedRect(targetCtx, b.x, b.y, b.w, b.h, b.level === 0 && !b.isSpouse ? 8 : 6);
            targetCtx.fillStyle = col.fill;
            targetCtx.fill();
            targetCtx.lineWidth = isMatch ? 2.5 : (b.level === 0 && !b.isSpouse ? 2.2 : (isHovered ? 2 : 1.2));
            targetCtx.strokeStyle = isMatch ? theme.matchStroke : (b.level === 0 && !b.isSpouse ? theme.focusStroke : (isHovered ? theme.borderStrong : col.stroke));
            targetCtx.stroke();

            var padX = 9;
            var maxW = b.w - padX * 2;
            targetCtx.textAlign = 'left';
            targetCtx.textBaseline = 'middle';
            targetCtx.font = b.isSpouse ? '500 10.5px Georgia, serif' : '600 12px Georgia, serif';
            targetCtx.fillStyle = b.person.private ? theme.textPrivate : theme.text;
            var prefix = b.isSpouse ? (b.marriageYear ? 'm. ' + b.marriageYear + ' ' : 'm. ') : '';
            targetCtx.fillText(Viz.truncateText(targetCtx, prefix + (b.person.name || 'Unknown'), maxW), b.x + padX, b.y + b.h * (b.person.years ? 0.36 : 0.5));
            if (b.person.years) {
                targetCtx.font = '400 10px -apple-system, BlinkMacSystemFont, sans-serif';
                targetCtx.fillStyle = theme.textMuted;
                targetCtx.fillText(Viz.truncateText(targetCtx, b.person.years, maxW), b.x + padX, b.y + b.h * 0.72);
            }
        });

        // Draw collapse/expand toggle circles in a second pass so spouse cards never obscure them
        state.boxes.forEach(function (b) {
            if (!b.toggleKey) return;
            var cx = b.x + b.w / 2;
            var cy = b.unitBottomY || (b.y + b.h);
            targetCtx.beginPath();
            targetCtx.arc(cx, cy, 8.5, 0, Math.PI * 2);
            targetCtx.fillStyle = theme.surface;
            targetCtx.fill();
            targetCtx.lineWidth = 1.2;
            targetCtx.strokeStyle = theme.borderStrong;
            targetCtx.stroke();
            targetCtx.font = '700 10.5px -apple-system, BlinkMacSystemFont, sans-serif';
            targetCtx.fillStyle = theme.text;
            targetCtx.textAlign = 'center';
            targetCtx.textBaseline = 'middle';
            targetCtx.fillText(b.isCollapsed ? ('+' + b.childCount) : '\u2212', cx, cy + 0.5);
        });

        targetCtx.restore();
        return legendCounts;
    }

    function renderCanvas() {
        var rect = stageEl.getBoundingClientRect();
        var legendCounts = drawOnContext(ctx, rect.width, rect.height, state.scale, state.tx, state.ty, state.theme);
        colorEngine.renderLegend(legendEl, legendTitle, legendList, state.colorMode, legendCounts, state.theme);
    }

    // ---- Indented Archival Outline Mode ----

    function renderOutline() {
        if (!outlineListEl) return;
        outlineListEl.innerHTML = '';
        var legendCounts = {};

        function buildNodeEl(node, depth, path) {
            var key = nodeKey(node, path);
            var li = document.createElement('li');
            li.className = 'viz-outline-item';

            var row = document.createElement('div');
            row.className = 'viz-outline-row';
            if (state.matchKeys[key]) row.classList.add('is-match');

            var kids = allChildrenOf(node);
            var hasKids = kids.length > 0 && depth < state.maxGen;
            var isCollapsed = Boolean(state.collapsedIds[key]);

            if (hasKids) {
                var tog = document.createElement('button');
                tog.type = 'button';
                tog.className = 'viz-outline-toggle';
                tog.textContent = isCollapsed ? '\u25b8' : '\u25be';
                tog.setAttribute('aria-label', isCollapsed ? 'Expand branch' : 'Collapse branch');
                tog.addEventListener('click', function () {
                    state.collapsedIds[key] = !state.collapsedIds[key];
                    renderOutline();
                });
                row.appendChild(tog);
            } else {
                var spacer = document.createElement('span');
                spacer.className = 'viz-outline-spacer';
                row.appendChild(spacer);
            }

            var col = colorEngine.fillForPerson(node, state.colorMode, state.theme, {});
            if (col.key && col.label) {
                if (!legendCounts[col.key]) legendCounts[col.key] = { key: col.key, label: col.label, fill: col.fill, stroke: col.stroke, count: 0 };
                legendCounts[col.key].count += 1;
            }
            var dot = document.createElement('span');
            dot.className = 'viz-outline-dot';
            dot.style.backgroundColor = col.fill;
            dot.style.borderColor = col.stroke;
            row.appendChild(dot);

            var genBadge = document.createElement('span');
            genBadge.className = 'viz-outline-gen';
            genBadge.textContent = 'G' + depth;
            row.appendChild(genBadge);

            if (node.url && !node.private) {
                var link = document.createElement('a');
                link.href = node.url;
                link.className = 'viz-outline-name';
                link.textContent = node.name;
                row.appendChild(link);
            } else {
                var span = document.createElement('span');
                span.className = 'viz-outline-name is-private';
                span.textContent = node.name;
                row.appendChild(span);
            }

            if (node.years) {
                var yrs = document.createElement('span');
                yrs.className = 'viz-outline-years';
                yrs.textContent = '(' + node.years + ')';
                row.appendChild(yrs);
            }

            (node.families || []).forEach(function (fam) {
                if (!fam.spouse) return;
                var spWrap = document.createElement('span');
                spWrap.className = 'viz-outline-spouse';
                spWrap.appendChild(document.createTextNode(fam.marriage_year ? ' \u00b7 m. ' + fam.marriage_year + ' ' : ' \u00b7 m. '));
                if (fam.spouse.url && !fam.spouse.private) {
                    var sa = document.createElement('a');
                    sa.href = fam.spouse.url;
                    sa.textContent = fam.spouse.name;
                    spWrap.appendChild(sa);
                } else {
                    spWrap.appendChild(document.createTextNode(fam.spouse.name));
                }
                row.appendChild(spWrap);
            });

            li.appendChild(row);

            if (hasKids && !isCollapsed) {
                var ul = document.createElement('ul');
                ul.className = 'viz-outline-children';
                kids.forEach(function (k, idx) {
                    ul.appendChild(buildNodeEl(k, depth + 1, path + '.' + idx));
                });
                li.appendChild(ul);
            }
            return li;
        }

        if (DATA.tree_root) {
            outlineListEl.appendChild(buildNodeEl(DATA.tree_root, 0, '0'));
        }
        colorEngine.renderLegend(legendEl, legendTitle, legendList, state.colorMode, legendCounts, state.theme);
    }

    function renderCurrentMode() {
        if (state.viewMode === 'tree') {
            canvas.hidden = false;
            if (outlineWrap) outlineWrap.hidden = true;
            if (zoomGroup) zoomGroup.hidden = false;
            if (exportBtn) exportBtn.hidden = false;
            renderCanvas();
        } else {
            canvas.hidden = true;
            if (outlineWrap) outlineWrap.hidden = false;
            if (zoomGroup) zoomGroup.hidden = true;
            if (exportBtn) exportBtn.hidden = true;
            if (actionCardEl) actionCardEl.hidden = true;
            renderOutline();
        }
    }

    function resizeCanvas() {
        var rect = stageEl.getBoundingClientRect();
        var dpr = Math.min(window.devicePixelRatio || 1, 2);
        canvas.width = Math.max(1, Math.round(rect.width * dpr));
        canvas.height = Math.max(1, Math.round(rect.height * dpr));
        canvas.style.width = rect.width + 'px';
        canvas.style.height = rect.height + 'px';
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        if (state.viewMode === 'tree') renderCanvas();
    }

    function fitToView() {
        var rect = stageEl.getBoundingClientRect();
        var bw = Math.max(200, state.bounds.maxX - state.bounds.minX);
        var bh = Math.max(200, state.bounds.maxY - state.bounds.minY);
        var sx = (rect.width - 96) / bw;
        var sy = (rect.height - 170) / bh;
        state.scale = Math.max(0.18, Math.min(1.1, Math.min(sx, sy)));
        var cx = (state.bounds.minX + state.bounds.maxX) / 2;
        state.tx = rect.width / 2 - cx * state.scale;
        state.ty = 84 - state.bounds.minY * state.scale;
        updateZoomLabel();
        renderCurrentMode();
    }

    function updateZoomLabel() {
        var el = document.getElementById('desc-zoom-fit');
        if (el) el.textContent = Math.round(state.scale * 100) + '%';
    }

    function rebuildAndFit() {
        layoutTree();
        if (state.viewMode === 'tree') fitToView();
        else renderOutline();
    }

    // ---- Canvas Interaction ----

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
            var cx = b.x + b.w / 2;
            var cy = b.unitBottomY || (b.y + b.h);
            var dx = wx - cx;
            var dy = wy - cy;
            if (dx * dx + dy * dy <= r2) return b;
        }
        return null;
    }

    function hitTestBox(wx, wy) {
        for (var i = state.boxes.length - 1; i >= 0; i--) {
            var b = state.boxes[i];
            if (wx >= b.x && wx <= b.x + b.w && wy >= b.y && wy <= b.y + b.h) return b;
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
        var t = document.createElement('div');
        t.className = 'viz-action-title';
        t.textContent = p.name;
        actionCardEl.appendChild(t);
        if (p.years) {
            var s = document.createElement('div');
            s.className = 'viz-action-sub';
            s.textContent = p.years;
            actionCardEl.appendChild(s);
        }
        var links = document.createElement('div');
        links.className = 'viz-action-links';
        function addLink(href, label, primary) {
            if (!href) return;
            var a = document.createElement('a');
            a.href = href;
            a.className = primary ? 'btn btn-primary btn-sm' : 'btn btn-secondary btn-sm';
            a.textContent = label;
            links.appendChild(a);
        }
        addLink(p.url, 'Profile', true);
        addLink(p.descendants_url, 'Start Here', false);
        addLink(p.hourglass_url, 'Hourglass', false);
        addLink(p.fan_url, 'Fan Chart', false);
        actionCardEl.appendChild(links);

        var rect = stageEl.getBoundingClientRect();
        actionCardEl.hidden = false;
        actionCardEl.style.left = Math.min(rect.width - 230, Math.max(12, sx + 12)) + 'px';
        actionCardEl.style.top = Math.min(rect.height - 130, Math.max(58, sy + 12)) + 'px';
    }

    Viz.wireCanvasPanZoom(canvas, {
        stageEl: stageEl,
        minScale: 0.15,
        maxScale: 2.6,
        isEnabled: function () { return state.viewMode === 'tree'; },
        getTransform: function () {
            return { tx: state.tx, ty: state.ty, scale: state.scale };
        },
        setTransform: function (tx, ty, scale) {
            state.tx = tx;
            state.ty = ty;
            state.scale = scale;
            if (tooltipEl) tooltipEl.hidden = true;
            updateZoomLabel();
            renderCanvas();
        },
        onInteractionStart: function () {
            if (actionCardEl) actionCardEl.hidden = true;
            if (tooltipEl) tooltipEl.hidden = true;
        },
        onHover: function (sx, sy, ev) {
            var pt = screenToWorld(ev.clientX, ev.clientY);
            if (hitTestToggle(pt.x, pt.y, false)) {
                canvas.style.cursor = 'pointer';
                if (tooltipEl) tooltipEl.hidden = true;
                return;
            }
            var hit = hitTestBox(pt.x, pt.y);
            if (hit !== state.hoveredBox) {
                state.hoveredBox = hit;
                renderCanvas();
            }
            canvas.style.cursor = hit ? 'pointer' : 'grab';
            var actionOpen = actionCardEl && !actionCardEl.hidden;
            if (hit && tooltipEl && !actionOpen) {
                tooltipEl.textContent = hit.person.name + (hit.person.years ? ' (' + hit.person.years + ')' : '');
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
                renderCanvas();
            }
            if (tooltipEl) tooltipEl.hidden = true;
        },
        onTap: function (info) {
            var pt = screenToWorld(info.clientX, info.clientY);
            var tog = hitTestToggle(pt.x, pt.y, info.pointerType === 'touch');
            if (tog) {
                state.collapsedIds[tog.toggleKey] = !state.collapsedIds[tog.toggleKey];
                layoutTree();
                renderCanvas();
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
        var nextScale = Math.max(0.15, Math.min(2.6, state.scale * factor));
        state.tx = cx - (cx - state.tx) * (nextScale / state.scale);
        state.ty = cy - (cy - state.ty) * (nextScale / state.scale);
        state.scale = nextScale;
        updateZoomLabel();
        renderCanvas();
    }

    if (modeBtn) modeBtn.addEventListener('click', function () {
        state.viewMode = state.viewMode === 'tree' ? 'outline' : 'tree';
        if (modeLabel) modeLabel.textContent = state.viewMode === 'tree' ? 'Outline View' : 'Tree Diagram';
        renderCurrentMode();
        if (state.viewMode === 'tree') resizeCanvas();
    });

    var zoomInBtn = document.getElementById('desc-zoom-in');
    var zoomOutBtn = document.getElementById('desc-zoom-out');
    var zoomFitBtn = document.getElementById('desc-zoom-fit');
    var expandBtn = document.getElementById('desc-expand-btn');
    var fsBtn = document.getElementById('desc-fullscreen-btn');

    if (zoomInBtn) zoomInBtn.addEventListener('click', function () { zoomBy(1.22); });
    if (zoomOutBtn) zoomOutBtn.addEventListener('click', function () { zoomBy(1 / 1.22); });
    if (zoomFitBtn) zoomFitBtn.addEventListener('click', fitToView);
    if (expandBtn) expandBtn.addEventListener('click', function () {
        state.collapsedIds = {};
        rebuildAndFit();
    });
    if (shuffleBtn) shuffleBtn.addEventListener('click', function () {
        colorEngine.shuffle();
        renderCurrentMode();
    });
    if (exportBtn) exportBtn.addEventListener('click', function () {
        var bw = Math.max(400, state.bounds.maxX - state.bounds.minX);
        var bh = Math.max(300, state.bounds.maxY - state.bounds.minY);
        var expScale = Math.min(2.4, Math.max(1.1, 2600 / Math.max(bw, bh)));
        var off = document.createElement('canvas');
        off.width = Math.round(bw * expScale);
        off.height = Math.round(bh * expScale);
        var octx = off.getContext('2d');
        drawOnContext(octx, off.width, off.height, expScale, -state.bounds.minX * expScale, -state.bounds.minY * expScale, state.theme);
        Viz.downloadCanvasPng(off, 'descendants-' + (DATA.root.name || 'tree').toLowerCase().replace(/[^a-z0-9]+/g, '-') + '.png');
    });
    Viz.wireFullscreen(fsBtn, stageEl, resizeCanvas);

    // Search
    var descSearchKb = Viz.wireListKeyboard(searchInput, searchResults, {
        itemSelector: 'button.fan-search-item',
        onEscape: function () {
            if (searchResults) searchResults.hidden = true;
            if (searchInput) searchInput.blur();
        },
    });

    function runSearch() {
        var q = (searchInput ? searchInput.value : '').trim().toLowerCase();
        state.matchKeys = {};
        if (searchClear) searchClear.hidden = !q;
        if (!q || !searchResults) {
            if (searchResults) searchResults.hidden = true;
            descSearchKb.reset(false);
            renderCurrentMode();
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
                var btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'fan-search-item';
                btn.textContent = m.person.name + (m.person.years ? ' (' + m.person.years + ')' : '');
                btn.addEventListener('click', function () {
                    if (state.viewMode === 'tree') {
                        var rect = stageEl.getBoundingClientRect();
                        state.scale = Math.max(state.scale, 1.0);
                        state.tx = rect.width / 2 - (m.x + m.w / 2) * state.scale;
                        state.ty = rect.height / 2 - (m.y + m.h / 2) * state.scale;
                        updateZoomLabel();
                    }
                    searchResults.hidden = true;
                    renderCurrentMode();
                });
                searchResults.appendChild(btn);
            });
        }
        searchResults.hidden = false;
        descSearchKb.reset(matches.length > 0);
        renderCurrentMode();
    }
    if (searchInput) searchInput.addEventListener('input', runSearch);
    if (searchClear) searchClear.addEventListener('click', function () {
        searchInput.value = '';
        runSearch();
    });

    Viz.onThemeChange(function (t) {
        state.theme = t;
        renderCurrentMode();
    });

    window.addEventListener('resize', resizeCanvas);

    refreshColorMenu();
    refreshGenMenu();
    populateProgenitors('');
    layoutTree();
    resizeCanvas();
    fitToView();
})();
