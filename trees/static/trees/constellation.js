/* TreeHoster Full-Subtree Force-Directed Family Constellation
 * Zero external dependencies: custom Barnes-Hut Quadtree repulsion (O(N log N)),
 * Hooke family/spouse springs, node dragging, touch pan/pinch-zoom, and instant
 * client-side BFS shortest-path kinship highlighter. */
(function () {
    'use strict';

    var VIZ = window.TreeHosterViz;
    if (!VIZ) return;

    var dataEl = document.getElementById('constellation-chart-data');
    if (!dataEl) return;

    var DATA = JSON.parse(dataEl.textContent || '{}');
    var ALL_NODES = DATA.nodes || [];
    var ALL_EDGES = DATA.edges || [];
    var COLOR_ENGINE = VIZ.createColorEngine(DATA.tag_groups || [], DATA.tags || []);

    var SURNAME_PALETTE = [
        [208, 38], [34, 42], [136, 32], [350, 34], [268, 28],
        [176, 34], [48, 42], [16, 38], [228, 32], [96, 30],
        [312, 30], [192, 34],
    ];
    var TOP_SURNAMES = DATA.top_surnames || [];
    var SURNAME_IDX = {};
    TOP_SURNAMES.forEach(function (s, i) { SURNAME_IDX[s] = i; });

    var stageEl = document.getElementById('con-stage');
    var canvas = document.getElementById('con-canvas');
    var legendEl = document.getElementById('con-legend');
    var hudEl = document.getElementById('con-hud');
    var statsBadgeEl = document.getElementById('con-stats-badge');
    var tooltipEl = document.getElementById('con-tooltip');

    var scopeSelect = document.getElementById('con-scope-select');
    var colorSelect = document.getElementById('con-color-select');
    var labelsSelect = document.getElementById('con-labels-select');
    var spousesToggle = document.getElementById('con-spouses-toggle');
    var pathModeBtn = document.getElementById('con-path-mode-btn');
    var reheatBtn = document.getElementById('con-reheat-btn');
    var fitBtn = document.getElementById('con-fit-btn');
    var exportBtn = document.getElementById('con-export-btn');
    var fullscreenBtn = document.getElementById('con-fullscreen-btn');

    var searchInput = document.getElementById('con-search-input');
    var searchResults = document.getElementById('con-search-results');

    var selEmptyEl = document.getElementById('con-selected-empty');
    var selBodyEl = document.getElementById('con-selected-body');
    var selNameEl = document.getElementById('con-sel-name');
    var selMetaEl = document.getElementById('con-sel-meta');
    var selActionsEl = document.getElementById('con-sel-actions');

    var clearPathBtn = document.getElementById('con-clear-path-btn');
    var pathHintEl = document.getElementById('con-path-hint');
    var pathSummaryEl = document.getElementById('con-path-summary');
    var pathStepsEl = document.getElementById('con-path-steps');
    var pathRelWrap = document.getElementById('con-path-rel-wrap');
    var pathRelLink = document.getElementById('con-path-rel-link');

    // Insert TagGroups at the top of Color dropdown
    if (colorSelect && DATA.tag_groups && DATA.tag_groups.length) {
        var firstOpt = colorSelect.firstChild;
        DATA.tag_groups.forEach(function (g) {
            var opt = document.createElement('option');
            opt.value = 'group:' + g.id;
            opt.textContent = g.name;
            colorSelect.insertBefore(opt, firstOpt);
        });
        colorSelect.value = DATA.default_color_mode || colorSelect.value;
    }
    if (scopeSelect) {
        scopeSelect.value = DATA.default_scope || 'all';
    }

    var state = {
        scope: scopeSelect ? scopeSelect.value : 'all',
        colorMode: colorSelect ? colorSelect.value : 'generation',
        labelMode: 'auto',
        showSpouses: true,
        pathMode: false,

        nodes: [],
        nodeById: {},
        edges: [],
        adj: {},

        selectedId: DATA.focus ? DATA.focus.id : null,
        hoverId: null,
        pathStartId: null,
        pathEndId: null,
        pathNodeSet: new Set(),
        pathEdgeSet: new Set(),
        pathList: [],

        tx: 0,
        ty: 0,
        scale: 1,
        cssW: 800,
        cssH: 580,

        alpha: 0,
        rafId: null,
        dragNode: null,
        dragPointerId: null,
        dragMoved: false,
    };

    function nodeColor(node, theme) {
        if (state.colorMode === 'surname') {
            if (Object.prototype.hasOwnProperty.call(SURNAME_IDX, node.family)) {
                var hs = SURNAME_PALETTE[SURNAME_IDX[node.family] % SURNAME_PALETTE.length];
                return {
                    fill: VIZ.hslCss(VIZ.themeHsl(hs[0], hs[1], theme.isDark ? 52 : 62, theme, false)),
                    stroke: VIZ.hslCss(VIZ.themeHsl(hs[0], hs[1] + 10, theme.isDark ? 68 : 42, theme, false)),
                    key: 'sur:' + node.family,
                    label: node.family,
                };
            }
            return {
                fill: theme.isDark ? '#5a554c' : '#a8a092',
                stroke: theme.borderStrong,
                key: '__other_sur__',
                label: 'Other Surnames',
            };
        }
        var res = COLOR_ENGINE.fillForPerson(node, state.colorMode, theme, { lightness: theme.isDark ? 52 : 66 });
        return res;
    }

    function nodeRadius(node) {
        var r = 5.2 + Math.min(5.5, Math.sqrt(node.degree || 1) * 1.4);
        if (DATA.focus && node.id === DATA.focus.id) r += 2.6;
        return r;
    }

    // -----------------------------------------------------------------------
    // Deterministic seeded initial layout & scope filtering
    // -----------------------------------------------------------------------
    function buildActiveGraph() {
        var focusId = DATA.focus ? DATA.focus.id : null;
        var keptIds = new Set();

        if (state.scope === 'ancestors') {
            var ancIds = new Set();
            ALL_NODES.forEach(function (n) {
                if (n.is_ancestor || n.id === focusId) ancIds.add(n.id);
            });
            ancIds.forEach(function (id) { keptIds.add(id); });
            ALL_EDGES.forEach(function (e) {
                if (e.k === 'spouse' && (ancIds.has(e.s) || ancIds.has(e.t))) {
                    keptIds.add(e.s);
                    keptIds.add(e.t);
                }
            });
            if (!keptIds.size) ALL_NODES.forEach(function (n) { keptIds.add(n.id); });
        } else if (state.scope === 'neighborhood' && focusId != null) {
            ALL_NODES.forEach(function (n) {
                if (n.hop !== null && n.hop !== undefined && n.hop <= 6) keptIds.add(n.id);
            });
            if (keptIds.size < 10) ALL_NODES.forEach(function (n) { keptIds.add(n.id); });
        } else {
            ALL_NODES.forEach(function (n) { keptIds.add(n.id); });
        }

        var nodes = [];
        var nodeById = {};
        var goldenAngle = 2.399963229728653;

        ALL_NODES.forEach(function (raw, idx) {
            if (!keptIds.has(raw.id)) return;
            var hop = raw.hop != null ? raw.hop : 8 + (idx % 5);
            var angle = idx * goldenAngle;
            var dist = raw.id === focusId ? 0 : (36 + hop * 52 + (idx % 7) * 6);
            var n = {
                id: raw.id,
                name: raw.name,
                family: raw.family,
                years: raw.years,
                birth_year: raw.birth_year,
                gender: raw.gender,
                hop: raw.hop,
                level: raw.level,
                is_ancestor: raw.is_ancestor,
                quadrant: raw.quadrant,
                tag_ids: raw.tag_ids || [],
                degree: raw.degree || 0,
                url: raw.url,
                constellation_url: raw.constellation_url,
                fan_url: raw.fan_url,
                map_url: raw.map_url,
                x: Math.cos(angle) * dist,
                y: Math.sin(angle) * dist - (raw.level != null ? raw.level * 14 : 0),
                vx: 0,
                vy: 0,
                r: nodeRadius(raw),
            };
            nodes.push(n);
            nodeById[n.id] = n;
        });

        var edges = [];
        var adj = {};
        nodes.forEach(function (n) { adj[n.id] = []; });

        ALL_EDGES.forEach(function (e) {
            var a = nodeById[e.s];
            var b = nodeById[e.t];
            if (!a || !b) return;
            edges.push({ s: a, t: b, k: e.k, key: e.s + ':' + e.t + ':' + e.k });
            adj[a.id].push({ other: b.id, kind: e.k, dir: e.k === 'parent' ? 'child' : 'spouse', edgeKey: e.s + ':' + e.t + ':' + e.k });
            adj[b.id].push({ other: a.id, kind: e.k, dir: e.k === 'parent' ? 'parent' : 'spouse', edgeKey: e.s + ':' + e.t + ':' + e.k });
        });

        state.nodes = nodes;
        state.nodeById = nodeById;
        state.edges = edges;
        state.adj = adj;

        if (state.selectedId && !nodeById[state.selectedId]) state.selectedId = focusId && nodeById[focusId] ? focusId : null;
        if (state.pathStartId && !nodeById[state.pathStartId]) clearPath();
        if (state.pathEndId && !nodeById[state.pathEndId]) clearPath();

        if (statsBadgeEl) {
            var txt = nodes.length + ' people \u00b7 ' + edges.length + ' links';
            if (DATA.summary && nodes.length < DATA.summary.total_visible) {
                txt += ' (of ' + DATA.summary.total_visible + ' visible)';
            }
            statsBadgeEl.textContent = txt;
        }

        runWarmupAndAnimate();
        renderInspector();
        renderLegend();
    }

    // -----------------------------------------------------------------------
    // Barnes-Hut Quadtree Many-Body Repulsion (O(N log N))
    // -----------------------------------------------------------------------
    function QuadNode(x0, y0, x1, y1) {
        this.x0 = x0;
        this.y0 = y0;
        this.x1 = x1;
        this.y1 = y1;
        this.mass = 0;
        this.cx = 0;
        this.cy = 0;
        this.body = null;
        this.children = null;
    }

    function qtInsert(q, body, depth) {
        if (q.mass === 0) {
            q.body = body;
            q.mass = 1;
            q.cx = body.x;
            q.cy = body.y;
            return;
        }
        if (q.children === null) {
            if (depth > 18) {
                var nm = q.mass + 1;
                q.cx = (q.cx * q.mass + body.x) / nm;
                q.cy = (q.cy * q.mass + body.y) / nm;
                q.mass = nm;
                return;
            }
            var mx = (q.x0 + q.x1) * 0.5;
            var my = (q.y0 + q.y1) * 0.5;
            q.children = [
                new QuadNode(q.x0, q.y0, mx, my),
                new QuadNode(mx, q.y0, q.x1, my),
                new QuadNode(q.x0, my, mx, q.y1),
                new QuadNode(mx, my, q.x1, q.y1),
            ];
            var existing = q.body;
            q.body = null;
            if (existing) {
                var ei = (existing.x >= mx ? 1 : 0) + (existing.y >= my ? 2 : 0);
                qtInsert(q.children[ei], existing, depth + 1);
            }
        }
        var midX = (q.x0 + q.x1) * 0.5;
        var midY = (q.y0 + q.y1) * 0.5;
        var bi = (body.x >= midX ? 1 : 0) + (body.y >= midY ? 2 : 0);
        qtInsert(q.children[bi], body, depth + 1);

        var totalM = q.mass + 1;
        q.cx = (q.cx * q.mass + body.x) / totalM;
        q.cy = (q.cy * q.mass + body.y) / totalM;
        q.mass = totalM;
    }

    function qtApplyForce(q, body, charge, theta, alpha) {
        if (q.mass === 0 || q.body === body) return;
        var dx = body.x - q.cx;
        var dy = body.y - q.cy;
        var distSq = dx * dx + dy * dy + 16;
        var size = q.x1 - q.x0;

        if (q.children === null || (size * size) < theta * theta * distSq) {
            var invDist = 1 / Math.sqrt(distSq);
            var f = (charge * q.mass * alpha) / distSq;
            body.vx += dx * invDist * f;
            body.vy += dy * invDist * f;
            return;
        }
        for (var i = 0; i < 4; i++) {
            if (q.children[i].mass > 0) {
                qtApplyForce(q.children[i], body, charge, theta, alpha);
            }
        }
    }

    function stepPhysics() {
        var nodes = state.nodes;
        var edges = state.edges;
        var n = nodes.length;
        if (n === 0) return;

        var alpha = state.alpha;
        var minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
        for (var i = 0; i < n; i++) {
            if (nodes[i].x < minX) minX = nodes[i].x;
            if (nodes[i].y < minY) minY = nodes[i].y;
            if (nodes[i].x > maxX) maxX = nodes[i].x;
            if (nodes[i].y > maxY) maxY = nodes[i].y;
        }
        var pad = 20;
        var span = Math.max(maxX - minX, maxY - minY, 100) + pad * 2;
        var root = new QuadNode(minX - pad, minY - pad, minX - pad + span, minY - pad + span);
        for (var j = 0; j < n; j++) qtInsert(root, nodes[j], 0);

        var charge = n < 80 ? 540 : (n > 700 ? 190 : 300);
        var theta = n > 700 ? 0.85 : 0.72;
        for (var k = 0; k < n; k++) {
            qtApplyForce(root, nodes[k], charge, theta, alpha);
        }

        // Hooke link springs (couples pull closer than parent-child edges)
        for (var eIdx = 0; eIdx < edges.length; eIdx++) {
            var ed = edges[eIdx];
            if (ed.k === 'spouse' && !state.showSpouses) continue;
            var dx = ed.t.x - ed.s.x;
            var dy = ed.t.y - ed.s.y;
            var dist = Math.hypot(dx, dy) || 0.01;
            var targetLen = ed.k === 'spouse' ? 38 : 78;
            var strength = ed.k === 'spouse' ? 0.22 : 0.11;
            var force = (dist - targetLen) * strength * alpha;
            var fx = (dx / dist) * force;
            var fy = (dy / dist) * force;
            ed.s.vx += fx;
            ed.s.vy += fy;
            ed.t.vx -= fx;
            ed.t.vy -= fy;
        }

        // Gentle center gravity + velocity damping
        var gravity = 0.018 * alpha;
        var damping = 0.78;
        for (var m = 0; m < n; m++) {
            var nd = nodes[m];
            if (nd === state.dragNode) {
                nd.vx = 0;
                nd.vy = 0;
                continue;
            }
            nd.vx -= nd.x * gravity;
            nd.vy -= nd.y * gravity;
            nd.vx *= damping;
            nd.vy *= damping;
            var speed = Math.hypot(nd.vx, nd.vy);
            if (speed > 26) {
                nd.vx = (nd.vx / speed) * 26;
                nd.vy = (nd.vy / speed) * 26;
            }
            nd.x += nd.vx;
            nd.y += nd.vy;
        }

        state.alpha *= 0.968;
    }

    function fitView() {
        var nodes = state.nodes;
        if (!nodes.length) return;
        var minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
        for (var i = 0; i < nodes.length; i++) {
            if (nodes[i].x < minX) minX = nodes[i].x;
            if (nodes[i].y < minY) minY = nodes[i].y;
            if (nodes[i].x > maxX) maxX = nodes[i].x;
            if (nodes[i].y > maxY) maxY = nodes[i].y;
        }
        var pad = 44;
        var bw = Math.max(80, maxX - minX);
        var bh = Math.max(80, maxY - minY);
        var scale = Math.min((state.cssW - pad * 2) / bw, (state.cssH - pad * 2) / bh);
        scale = Math.max(0.12, Math.min(1.45, scale));
        state.scale = scale;
        state.tx = state.cssW * 0.5 - ((minX + maxX) * 0.5) * scale;
        state.ty = state.cssH * 0.5 - ((minY + maxY) * 0.5) * scale;
        draw();
    }

    function centerOnNode(node) {
        if (!node) return;
        var targetScale = Math.max(state.scale, 1.15);
        state.scale = Math.min(2.6, targetScale);
        state.tx = state.cssW * 0.5 - node.x * state.scale;
        state.ty = state.cssH * 0.5 - node.y * state.scale;
        draw();
    }

    function runWarmupAndAnimate() {
        if (state.rafId) {
            cancelAnimationFrame(state.rafId);
            state.rafId = null;
        }
        state.alpha = 1.0;
        var warmTicks = state.nodes.length > 700 ? 45 : 75;
        for (var i = 0; i < warmTicks; i++) stepPhysics();
        fitView();
        startLoop();
    }

    function startLoop() {
        if (state.rafId) return;
        function tick() {
            if (state.alpha > 0.012 || state.dragNode) {
                stepPhysics();
                draw();
                state.rafId = requestAnimationFrame(tick);
            } else {
                state.rafId = null;
                draw();
            }
        }
        state.rafId = requestAnimationFrame(tick);
    }

    // -----------------------------------------------------------------------
    // Shortest-Path BFS across visible parent & spouse edges
    // -----------------------------------------------------------------------
    function clearPath() {
        state.pathStartId = null;
        state.pathEndId = null;
        state.pathNodeSet = new Set();
        state.pathEdgeSet = new Set();
        state.pathList = [];
        renderPathPanel();
        draw();
    }

    function computeShortestPath(startId, endId) {
        state.pathStartId = startId;
        state.pathEndId = endId;
        state.pathNodeSet = new Set();
        state.pathEdgeSet = new Set();
        state.pathList = [];

        if (!startId || !endId || !state.nodeById[startId] || !state.nodeById[endId]) {
            renderPathPanel();
            draw();
            return;
        }
        if (startId === endId) {
            state.pathNodeSet.add(startId);
            state.pathList = [{ id: startId, via: null }];
            renderPathPanel();
            draw();
            return;
        }

        var prev = {};
        var visited = new Set([startId]);
        var queue = [startId];
        var found = false;

        while (queue.length) {
            var cur = queue.shift();
            if (cur === endId) {
                found = true;
                break;
            }
            var nbrs = state.adj[cur] || [];
            for (var i = 0; i < nbrs.length; i++) {
                var nb = nbrs[i];
                if (nb.kind === 'spouse' && !state.showSpouses) continue;
                if (!visited.has(nb.other)) {
                    visited.add(nb.other);
                    prev[nb.other] = { from: cur, dir: nb.dir, edgeKey: nb.edgeKey };
                    queue.push(nb.other);
                }
            }
        }

        if (found) {
            var chain = [];
            var step = endId;
            while (step != null) {
                var pInfo = prev[step];
                chain.push({ id: step, via: pInfo ? pInfo.dir : null });
                state.pathNodeSet.add(step);
                if (pInfo) state.pathEdgeSet.add(pInfo.edgeKey);
                step = pInfo ? pInfo.from : null;
            }
            chain.reverse();
            state.pathList = chain;
        } else {
            state.pathNodeSet.add(startId);
            state.pathNodeSet.add(endId);
        }

        renderPathPanel();
        draw();
    }

    function renderPathPanel() {
        var hasAny = state.pathStartId != null || state.pathEndId != null;
        if (clearPathBtn) clearPathBtn.hidden = !hasAny;
        if (pathStepsEl) pathStepsEl.textContent = '';

        if (!hasAny) {
            if (pathHintEl) pathHintEl.hidden = false;
            if (pathSummaryEl) pathSummaryEl.hidden = true;
            if (pathRelWrap) pathRelWrap.hidden = true;
            return;
        }
        if (pathHintEl) pathHintEl.hidden = true;

        var startN = state.nodeById[state.pathStartId];
        var endN = state.nodeById[state.pathEndId];

        if (startN && !endN) {
            if (pathSummaryEl) {
                pathSummaryEl.hidden = false;
                pathSummaryEl.textContent = 'Start: ' + startN.name + '. Now click a second person in the constellation.';
            }
            if (pathRelWrap) pathRelWrap.hidden = true;
            return;
        }

        if (startN && endN) {
            if (pathSummaryEl) {
                pathSummaryEl.hidden = false;
                if (state.pathList.length > 0) {
                    var hops = state.pathList.length - 1;
                    pathSummaryEl.textContent = hops + (hops === 1 ? ' step' : ' steps') + ' between ' + startN.name + ' and ' + endN.name + ':';
                } else {
                    pathSummaryEl.textContent = 'No connected path found in the current scope between ' + startN.name + ' and ' + endN.name + '.';
                }
            }

            if (pathStepsEl && state.pathList.length > 0) {
                state.pathList.forEach(function (st) {
                    var n = state.nodeById[st.id];
                    if (!n) return;
                    var li = document.createElement('li');
                    li.className = 'th-con-path-item';
                    if (st.via) {
                        var viaSpan = document.createElement('span');
                        viaSpan.className = 'th-con-path-via';
                        viaSpan.textContent = st.via === 'parent' ? '\u2191 parent' : (st.via === 'child' ? '\u2193 child' : '\u2665 spouse');
                        li.appendChild(viaSpan);
                    }
                    var btn = document.createElement('button');
                    btn.type = 'button';
                    btn.className = 'th-con-path-link';
                    btn.textContent = n.name + (n.years ? ' (' + n.years + ')' : '');
                    btn.addEventListener('click', function () {
                        state.selectedId = n.id;
                        renderInspector();
                        centerOnNode(n);
                    });
                    li.appendChild(btn);
                    pathStepsEl.appendChild(li);
                });
            }

            if (pathRelWrap && pathRelLink && DATA.relation_url_template) {
                pathRelLink.href = DATA.relation_url_template
                    .replace('111111', String(startN.id))
                    .replace('222222', String(endN.id));
                pathRelWrap.hidden = false;
            }
        }
    }

    function renderInspector() {
        var node = state.selectedId ? state.nodeById[state.selectedId] : null;
        if (!node) {
            if (selEmptyEl) selEmptyEl.hidden = false;
            if (selBodyEl) selBodyEl.hidden = true;
            return;
        }
        if (selEmptyEl) selEmptyEl.hidden = true;
        if (selBodyEl) selBodyEl.hidden = false;
        if (selNameEl) selNameEl.textContent = node.name;
        if (selMetaEl) {
            var bits = [];
            if (node.years) bits.push(node.years);
            if (node.hop != null) bits.push(node.hop === 0 ? 'Center person' : node.hop + (node.hop === 1 ? ' hop from center' : ' hops from center'));
            bits.push(node.degree + (node.degree === 1 ? ' direct link' : ' direct links'));
            selMetaEl.textContent = bits.join(' \u00b7 ');
        }
        if (selActionsEl) {
            selActionsEl.textContent = '';
            var pathBtn = document.createElement('button');
            pathBtn.type = 'button';
            pathBtn.className = 'btn btn-primary btn-sm';
            pathBtn.textContent = state.pathStartId && state.pathStartId !== node.id && !state.pathEndId
                ? 'Trace Path to Here'
                : 'Start Path Here';
            pathBtn.addEventListener('click', function () {
                if (state.pathStartId && state.pathStartId !== node.id && !state.pathEndId) {
                    computeShortestPath(state.pathStartId, node.id);
                } else {
                    state.pathStartId = node.id;
                    state.pathEndId = null;
                    state.pathNodeSet = new Set([node.id]);
                    state.pathEdgeSet = new Set();
                    state.pathList = [];
                    renderPathPanel();
                    renderInspector();
                    draw();
                }
            });
            selActionsEl.appendChild(pathBtn);

            [
                { label: 'Profile', url: node.url },
                { label: 'Center Graph', url: node.constellation_url },
                { label: 'Fan Chart', url: node.fan_url },
            ].forEach(function (lnk) {
                if (!lnk.url) return;
                var a = document.createElement('a');
                a.className = 'btn btn-secondary btn-sm';
                a.href = lnk.url;
                a.textContent = lnk.label;
                selActionsEl.appendChild(a);
            });
        }
    }

    function renderLegend() {
        if (!legendEl) return;
        var theme = VIZ.getTheme();
        var map = new Map();
        state.nodes.forEach(function (n) {
            var sw = nodeColor(n, theme);
            if (!map.has(sw.key)) map.set(sw.key, { label: sw.label, fill: sw.fill, count: 0 });
            map.get(sw.key).count++;
        });
        var items = Array.from(map.values()).sort(function (a, b) { return b.count - a.count; }).slice(0, 8);
        legendEl.textContent = '';
        if (!items.length) {
            legendEl.hidden = true;
            return;
        }
        legendEl.hidden = false;
        items.forEach(function (it) {
            var sp = document.createElement('span');
            sp.className = 'th-con-legend-item';
            var dot = document.createElement('span');
            dot.className = 'th-con-legend-dot';
            dot.style.backgroundColor = it.fill;
            sp.appendChild(dot);
            sp.appendChild(document.createTextNode(it.label));
            legendEl.appendChild(sp);
        });
    }

    // -----------------------------------------------------------------------
    // Canvas Rendering
    // -----------------------------------------------------------------------
    function resizeCanvas() {
        if (!canvas || !stageEl) return;
        var rect = stageEl.getBoundingClientRect();
        state.cssW = Math.max(300, Math.round(rect.width || 800));
        state.cssH = Math.max(420, Math.round(rect.height || 580));
        var dpr = Math.min(window.devicePixelRatio || 1, 2);
        if (canvas.width !== Math.round(state.cssW * dpr) || canvas.height !== Math.round(state.cssH * dpr)) {
            canvas.width = Math.round(state.cssW * dpr);
            canvas.height = Math.round(state.cssH * dpr);
        }
    }

    function draw() {
        if (!canvas) return;
        resizeCanvas();
        var dpr = Math.min(window.devicePixelRatio || 1, 2);
        var ctx = canvas.getContext('2d');
        var theme = VIZ.getTheme();

        ctx.save();
        ctx.scale(dpr, dpr);
        ctx.fillStyle = theme.bg;
        ctx.fillRect(0, 0, state.cssW, state.cssH);

        ctx.translate(state.tx, state.ty);
        ctx.scale(state.scale, state.scale);

        var hasPath = state.pathNodeSet.size > 0;
        var focusId = DATA.focus ? DATA.focus.id : null;

        // 1. Draw edges
        for (var eIdx = 0; eIdx < state.edges.length; eIdx++) {
            var ed = state.edges[eIdx];
            if (ed.k === 'spouse' && !state.showSpouses) continue;
            var onPath = state.pathEdgeSet.has(ed.key);

            ctx.beginPath();
            ctx.moveTo(ed.s.x, ed.s.y);
            ctx.lineTo(ed.t.x, ed.t.y);

            if (onPath) {
                ctx.strokeStyle = theme.matchStroke;
                ctx.lineWidth = Math.max(2.6, 3.2 / state.scale);
                ctx.setLineDash([]);
                ctx.globalAlpha = 1;
            } else {
                ctx.strokeStyle = ed.k === 'spouse' ? theme.accent : theme.connector;
                ctx.lineWidth = Math.max(0.7, (ed.k === 'spouse' ? 1.3 : 1.0) / Math.sqrt(state.scale));
                ctx.setLineDash(ed.k === 'spouse' ? [3, 2.5] : []);
                ctx.globalAlpha = hasPath ? 0.14 : (ed.k === 'spouse' ? 0.55 : 0.42);
            }
            ctx.stroke();
        }
        ctx.setLineDash([]);

        // 2. Draw nodes
        for (var i = 0; i < state.nodes.length; i++) {
            var nd = state.nodes[i];
            var onPathN = state.pathNodeSet.has(nd.id);
            var isSel = nd.id === state.selectedId;
            var isHover = nd.id === state.hoverId;
            var isFocus = nd.id === focusId;

            var sw = nodeColor(nd, theme);
            ctx.globalAlpha = (hasPath && !onPathN && !isSel && !isHover) ? 0.2 : 1;

            ctx.beginPath();
            ctx.arc(nd.x, nd.y, nd.r, 0, Math.PI * 2);
            ctx.fillStyle = sw.fill;
            ctx.fill();

            ctx.lineWidth = (onPathN || isSel || isFocus || isHover) ? 2.2 : 1.1;
            ctx.strokeStyle = onPathN
                ? theme.matchStroke
                : (isSel || isHover ? theme.focusStroke : (isFocus ? theme.text : sw.stroke));
            ctx.stroke();
        }

        // 3. Draw crisp screen-space labels with overlap suppression
        ctx.restore();
        ctx.save();
        ctx.scale(dpr, dpr);
        var fontSize = 11.5;
        ctx.font = '600 ' + fontSize + 'px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'top';

        // Draw priority nodes first (hover, selected, path, focus), then high-degree hubs
        var labelOrder = state.nodes.slice().sort(function (a, b) {
            var pa = (a.id === state.hoverId ? 4 : 0) + (a.id === state.selectedId ? 3 : 0) + (state.pathNodeSet.has(a.id) ? 2 : 0) + (a.id === focusId ? 1 : 0);
            var pb = (b.id === state.hoverId ? 4 : 0) + (b.id === state.selectedId ? 3 : 0) + (state.pathNodeSet.has(b.id) ? 2 : 0) + (b.id === focusId ? 1 : 0);
            if (pb !== pa) return pb - pa;
            return (b.degree || 0) - (a.degree || 0);
        });

        var placedBoxes = [];
        for (var j = 0; j < labelOrder.length; j++) {
            var ln = labelOrder[j];
            var important = ln.id === state.selectedId || ln.id === state.hoverId || ln.id === focusId || state.pathNodeSet.has(ln.id);
            var showLbl = false;
            if (state.labelMode === 'always') showLbl = true;
            else if (state.labelMode === 'focus') showLbl = important;
            else showLbl = important || (state.scale >= 0.72 && (ln.degree >= 3 || state.scale >= 1.15));

            if (!showLbl) continue;
            var sx = ln.x * state.scale + state.tx;
            var sy = ln.y * state.scale + state.ty;
            if (sx < -80 || sx > state.cssW + 80 || sy < -40 || sy > state.cssH + 40) continue;

            var labelText = ln.name;
            var tw = ctx.measureText(labelText).width;
            var lx = sx - tw * 0.5 - 4;
            var ly = sy + ln.r * state.scale + 4;
            var lw = tw + 8;
            var lh = fontSize + 5;

            // Suppress colliding labels (allow hover/selected to always show)
            if (ln.id !== state.hoverId && ln.id !== state.selectedId && state.labelMode !== 'always') {
                var collides = false;
                for (var bi = 0; bi < placedBoxes.length; bi++) {
                    var box = placedBoxes[bi];
                    if (lx < box.x + box.w + 3 && lx + lw + 3 > box.x && ly < box.y + box.h + 2 && ly + lh + 2 > box.y) {
                        collides = true;
                        break;
                    }
                }
                if (collides) continue;
            }
            placedBoxes.push({ x: lx, y: ly, w: lw, h: lh });

            ctx.fillStyle = theme.bg;
            ctx.globalAlpha = 0.84;
            VIZ.drawRoundedRect(ctx, lx, ly - 1, lw, lh, 4);
            ctx.fill();
            ctx.globalAlpha = 1;
            ctx.fillStyle = important ? theme.text : theme.textMuted;
            ctx.fillText(labelText, sx, ly + 1);
        }

        ctx.restore();

        if (hudEl) {
            hudEl.textContent = state.pathMode
                ? 'Path Mode ON: tap two stars to highlight shortest path'
                : 'Drag stars \u00b7 Pinch/scroll to zoom \u00b7 Shift+Click for path';
        }
    }

    // -----------------------------------------------------------------------
    // Pointer Hit Testing, Node Dragging & Touch Pan/Zoom
    // -----------------------------------------------------------------------
    function screenToWorld(sx, sy) {
        return {
            x: (sx - state.tx) / state.scale,
            y: (sy - state.ty) / state.scale,
        };
    }

    function hitTestNode(sx, sy, extraPad) {
        var w = screenToWorld(sx, sy);
        var pad = (extraPad || 5) / state.scale;
        var best = null;
        var bestDist = Infinity;
        for (var i = 0; i < state.nodes.length; i++) {
            var nd = state.nodes[i];
            var d = Math.hypot(nd.x - w.x, nd.y - w.y);
            if (d <= nd.r + pad && d < bestDist) {
                best = nd;
                bestDist = d;
            }
        }
        return best;
    }

    function showTooltip(node, clientX, clientY) {
        if (!tooltipEl) return;
        if (!node) {
            tooltipEl.hidden = true;
            return;
        }
        tooltipEl.textContent = '';
        var t = document.createElement('div');
        t.className = 'th-tip-title';
        t.textContent = node.name + (node.years ? ' (' + node.years + ')' : '');
        tooltipEl.appendChild(t);
        var m = document.createElement('div');
        m.className = 'th-tip-meta';
        var sw = nodeColor(node, VIZ.getTheme());
        m.textContent = (sw.label ? sw.label + ' \u00b7 ' : '') + node.degree + (node.degree === 1 ? ' link' : ' links');
        tooltipEl.appendChild(m);

        tooltipEl.hidden = false;
        var pad = 12;
        var tw = tooltipEl.offsetWidth || 200;
        var th = tooltipEl.offsetHeight || 56;
        tooltipEl.style.left = Math.max(pad, Math.min(window.innerWidth - tw - pad, clientX + 14)) + 'px';
        tooltipEl.style.top = Math.max(pad, Math.min(window.innerHeight - th - pad, clientY + 14)) + 'px';
    }

    // Intercept single-pointer node drag before pan/zoom consumes it
    canvas.addEventListener('pointerdown', function (ev) {
        if (ev.pointerType === 'mouse' && ev.button !== 0) return;
        var rect = canvas.getBoundingClientRect();
        var sx = ev.clientX - rect.left;
        var sy = ev.clientY - rect.top;
        var hit = hitTestNode(sx, sy, ev.pointerType === 'touch' ? 12 : 6);
        if (hit && !ev.shiftKey && !state.pathMode) {
            state.dragNode = hit;
            state.dragPointerId = ev.pointerId;
            state.dragMoved = false;
            if (canvas.setPointerCapture) {
                try { canvas.setPointerCapture(ev.pointerId); } catch (e) {}
            }
            ev.stopImmediatePropagation();
        }
    }, true);

    canvas.addEventListener('pointermove', function (ev) {
        if (state.dragNode && ev.pointerId === state.dragPointerId) {
            var rect = canvas.getBoundingClientRect();
            var w = screenToWorld(ev.clientX - rect.left, ev.clientY - rect.top);
            if (!state.dragMoved && Math.hypot(w.x - state.dragNode.x, w.y - state.dragNode.y) > 3 / state.scale) {
                state.dragMoved = true;
            }
            state.dragNode.x = w.x;
            state.dragNode.y = w.y;
            state.alpha = Math.max(state.alpha, 0.25);
            startLoop();
            draw();
            ev.stopImmediatePropagation();
        }
    }, true);

    function endNodeDrag(ev) {
        if (!state.dragNode || ev.pointerId !== state.dragPointerId) return;
        var dragged = state.dragNode;
        var moved = state.dragMoved;
        state.dragNode = null;
        state.dragPointerId = null;
        if (!moved && ev.type === 'pointerup') {
            handleNodeClick(dragged, ev.shiftKey);
        }
        ev.stopImmediatePropagation();
    }
    canvas.addEventListener('pointerup', endNodeDrag, true);
    canvas.addEventListener('pointercancel', endNodeDrag, true);

    function handleNodeClick(node, shiftKey) {
        state.selectedId = node.id;
        if (state.pathMode || shiftKey) {
            if (!state.pathStartId || state.pathEndId) {
                state.pathStartId = node.id;
                state.pathEndId = null;
                state.pathNodeSet = new Set([node.id]);
                state.pathEdgeSet = new Set();
                state.pathList = [];
                renderPathPanel();
            } else {
                computeShortestPath(state.pathStartId, node.id);
            }
        }
        renderInspector();
        draw();
    }

    VIZ.wireCanvasPanZoom(canvas, {
        stageEl: stageEl,
        minScale: 0.12,
        maxScale: 3.5,
        isEnabled: function () { return !state.dragNode; },
        getTransform: function () { return { tx: state.tx, ty: state.ty, scale: state.scale }; },
        setTransform: function (tx, ty, scale) {
            state.tx = tx;
            state.ty = ty;
            state.scale = scale;
            draw();
        },
        onHover: function (sx, sy, ev) {
            var hit = hitTestNode(sx, sy, 6);
            var nextId = hit ? hit.id : null;
            if (nextId !== state.hoverId) {
                state.hoverId = nextId;
                canvas.style.cursor = hit ? 'pointer' : 'grab';
                draw();
            }
            showTooltip(hit, ev.clientX, ev.clientY);
        },
        onLeave: function () {
            if (state.hoverId != null) {
                state.hoverId = null;
                draw();
            }
            if (tooltipEl) tooltipEl.hidden = true;
        },
        onTap: function (tap) {
            var hit = hitTestNode(tap.sx, tap.sy, tap.pointerType === 'touch' ? 14 : 6);
            if (hit) {
                handleNodeClick(hit, tap.shiftKey);
            }
        },
    });

    // Controls wiring
    if (scopeSelect) {
        scopeSelect.addEventListener('change', function () {
            state.scope = scopeSelect.value;
            buildActiveGraph();
        });
    }
    if (colorSelect) {
        colorSelect.addEventListener('change', function () {
            state.colorMode = colorSelect.value;
            renderLegend();
            draw();
        });
    }
    if (labelsSelect) {
        labelsSelect.addEventListener('change', function () {
            state.labelMode = labelsSelect.value;
            draw();
        });
    }
    if (spousesToggle) {
        spousesToggle.addEventListener('change', function () {
            state.showSpouses = spousesToggle.checked;
            if (state.pathStartId && state.pathEndId) {
                computeShortestPath(state.pathStartId, state.pathEndId);
            }
            state.alpha = Math.max(state.alpha, 0.35);
            startLoop();
            draw();
        });
    }
    if (pathModeBtn) {
        pathModeBtn.addEventListener('click', function () {
            state.pathMode = !state.pathMode;
            pathModeBtn.setAttribute('aria-pressed', state.pathMode ? 'true' : 'false');
            pathModeBtn.classList.toggle('btn-primary', state.pathMode);
            pathModeBtn.classList.toggle('btn-secondary', !state.pathMode);
            draw();
        });
    }
    if (clearPathBtn) clearPathBtn.addEventListener('click', clearPath);
    if (reheatBtn) {
        reheatBtn.addEventListener('click', function () {
            state.alpha = 0.85;
            startLoop();
        });
    }
    if (fitBtn) fitBtn.addEventListener('click', fitView);
    if (exportBtn) {
        exportBtn.addEventListener('click', function () {
            VIZ.downloadCanvasPng(canvas, (DATA.tree ? DATA.tree.slug : 'family') + '-constellation.png');
        });
    }
    VIZ.wireFullscreen(fullscreenBtn, stageEl, function () { resizeCanvas(); draw(); });

    // Search-in-graph with keyboard navigation
    if (searchInput && searchResults) {
        var kbd = VIZ.wireListKeyboard(searchInput, searchResults, {
            itemSelector: '.viz-ev-focus-item',
            onEscape: function () { searchResults.hidden = true; },
        });
        function updateSearch(q) {
            var ql = (q || '').trim().toLowerCase();
            searchResults.textContent = '';
            if (!ql) {
                searchResults.hidden = true;
                return;
            }
            var shown = 0;
            for (var i = 0; i < state.nodes.length && shown < 25; i++) {
                var n = state.nodes[i];
                if (n.name.toLowerCase().indexOf(ql) === -1 && (n.years || '').toLowerCase().indexOf(ql) === -1) continue;
                var btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'viz-ev-focus-item th-con-search-btn';
                btn.setAttribute('role', 'option');
                var nm = document.createElement('span');
                nm.className = 'viz-ev-focus-name';
                nm.textContent = n.name;
                btn.appendChild(nm);
                if (n.years) {
                    var yr = document.createElement('span');
                    yr.className = 'viz-ev-focus-years';
                    yr.textContent = n.years;
                    btn.appendChild(yr);
                }
                (function (targetNode) {
                    btn.addEventListener('click', function () {
                        searchResults.hidden = true;
                        searchInput.value = targetNode.name;
                        handleNodeClick(targetNode, false);
                        centerOnNode(targetNode);
                    });
                })(n);
                searchResults.appendChild(btn);
                shown++;
            }
            searchResults.hidden = shown === 0;
            kbd.reset(shown > 0);
        }
        searchInput.addEventListener('input', function () { updateSearch(searchInput.value); });
        searchInput.addEventListener('focus', function () { if (searchInput.value.trim()) updateSearch(searchInput.value); });
    }

    VIZ.onThemeChange(function () { renderLegend(); draw(); });
    window.addEventListener('resize', function () { resizeCanvas(); draw(); });

    buildActiveGraph();
})();
