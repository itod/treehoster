/* Interactive Village Intermarriage & Migration Chord Diagram. */
(function () {
    'use strict';

    var dataEl = document.getElementById('migrations-chart-data');
    if (!dataEl || !window.TreeHosterViz) return;

    var Viz = window.TreeHosterViz;
    var DATA = JSON.parse(dataEl.textContent);

    var svgHost = document.getElementById('mig-svg-host');
    var modeSelect = document.getElementById('mig-mode-select');
    var topNSelect = document.getElementById('mig-topn-select');
    var crossOnlyToggle = document.getElementById('mig-cross-toggle');
    var shuffleBtn = document.getElementById('mig-shuffle-btn');
    var exportBtn = document.getElementById('mig-export-btn');
    var tooltipEl = document.getElementById('mig-tooltip');
    var detailTitle = document.getElementById('mig-detail-title');
    var detailMeta = document.getElementById('mig-detail-meta');
    var detailLocLink = document.getElementById('mig-detail-loc-link');
    var detailList = document.getElementById('mig-detail-list');
    var statsBadge = document.getElementById('mig-stats-badge');

    var PALETTE = [
        [206, 36], [34, 42], [134, 30], [350, 34], [268, 28],
        [176, 32], [48, 40], [16, 38], [232, 30], [96, 30],
        [310, 28], [192, 34], [26, 36], [154, 28], [332, 30],
        [62, 32], [286, 26], [116, 26], [10, 34], [218, 30],
    ];

    var villageByName = {};
    (DATA.villages || []).forEach(function (v) { villageByName[v.name] = v; });

    var state = {
        theme: Viz.getTheme(),
        mode: 'all', // 'all' | 'parent_child' | 'marriage' | 'lifetime'
        topN: 12,
        crossOnly: true,
        seedOffset: 0,
        hoveredVillage: null,
        hoveredEdgeKey: null,
        selectedVillage: null,
        selectedEdgeKey: null,
    };

    function activeEdges() {
        var edgesObj = DATA.edges || {};
        var raw = [];
        if (state.mode === 'all') {
            raw = (edgesObj.parent_child || []).concat(edgesObj.marriage || [], edgesObj.lifetime || []);
        } else {
            raw = edgesObj[state.mode] || [];
        }

        // Merge same (source, target) across kinds when mode === 'all'
        var merged = {};
        raw.forEach(function (e) {
            if (state.crossOnly && !e.cross_town) return;
            var k = e.source + '||' + e.target;
            if (!merged[k]) {
                merged[k] = {
                    key: k,
                    source: e.source,
                    target: e.target,
                    count: 0,
                    cross_town: e.cross_town,
                    samples: [],
                };
            }
            merged[k].count += e.count;
            (e.samples || []).forEach(function (s) {
                if (merged[k].samples.length < 30) {
                    merged[k].samples.push({ label: s.label, url: s.url, year: s.year, kind: e.kind });
                }
            });
        });

        var list = Object.keys(merged).map(function (k) { return merged[k]; });

        // Rank villages by total degree in active edges so topN shows the most connected towns
        var degree = {};
        list.forEach(function (e) {
            degree[e.source] = (degree[e.source] || 0) + e.count;
            if (e.target !== e.source) {
                degree[e.target] = (degree[e.target] || 0) + e.count;
            }
        });

        var topNames = Object.keys(degree).sort(function (a, b) {
            return (degree[b] - degree[a]) || a.localeCompare(b);
        }).slice(0, state.topN);

        var allowed = {};
        topNames.forEach(function (n) { allowed[n] = true; });

        var filteredEdges = list.filter(function (e) {
            return allowed[e.source] && allowed[e.target];
        });
        filteredEdges.sort(function (a, b) { return b.count - a.count; });

        return {
            villages: topNames,
            edges: filteredEdges,
            degree: degree,
        };
    }

    function colorForVillage(index, theme) {
        var hs = PALETTE[(index + state.seedOffset) % PALETTE.length];
        return {
            fill: Viz.hslCss(Viz.themeHsl(hs[0], hs[1], 72, theme, false)),
            stroke: Viz.hslCss(Viz.themeHsl(hs[0], Math.min(54, hs[1] + 12), theme.isDark ? 48 : 50, theme, false)),
        };
    }

    function polarToXY(cx, cy, r, angleRad) {
        return {
            x: cx + r * Math.cos(angleRad),
            y: cy + r * Math.sin(angleRad),
        };
    }

    function showEdgeDetail(edge) {
        if (!detailTitle || !detailList) return;
        detailTitle.textContent = edge.source + (edge.cross_town ? ' \u2192 ' + edge.target : ' (within village)');
        if (detailMeta) detailMeta.textContent = edge.count + ' recorded connection' + (edge.count === 1 ? '' : 's');
        if (detailLocLink) detailLocLink.hidden = true;
        detailList.innerHTML = '';
        var kindNames = { parent_child: 'Parent\u2192Child', marriage: 'Marriage', lifetime: 'Move' };
        (edge.samples || []).forEach(function (s) {
            var li = document.createElement('li');
            var a = document.createElement('a');
            a.href = s.url;
            a.textContent = s.label;
            li.appendChild(a);
            var tag = document.createElement('span');
            tag.className = 'viz-slot-chip ms-1';
            tag.textContent = (kindNames[s.kind] || s.kind) + (s.year ? ' ' + s.year : '');
            li.appendChild(tag);
            detailList.appendChild(li);
        });
    }

    function showVillageDetail(vName, edges) {
        if (!detailTitle || !detailList) return;
        var v = villageByName[vName];
        detailTitle.textContent = vName;
        if (detailMeta && v) {
            detailMeta.textContent = v.events + ' events (' + v.births + ' births, ' + v.marriages + ' marriages, ' + v.deaths + ' deaths) \u00b7 ' + v.people_count + ' people';
        }
        if (detailLocLink) {
            if (v && v.location_url) {
                detailLocLink.href = v.location_url;
                detailLocLink.hidden = false;
            } else {
                detailLocLink.hidden = true;
            }
        }
        detailList.innerHTML = '';
        var related = edges.filter(function (e) { return e.source === vName || e.target === vName; });
        related.forEach(function (e) {
            var li = document.createElement('li');
            var other = e.source === vName ? e.target : e.source;
            var dir = e.source === vName ? '\u2192' : '\u2190';
            var btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'viz-flow-link-btn';
            btn.textContent = (e.cross_town ? (dir + ' ' + other) : 'Within ' + vName) + ' (' + e.count + ')';
            btn.addEventListener('click', function () {
                state.selectedEdgeKey = e.key;
                state.selectedVillage = null;
                showEdgeDetail(e);
                render();
            });
            li.appendChild(btn);
            detailList.appendChild(li);
        });
    }

    function render() {
        if (!svgHost) return;
        var model = activeEdges();
        var theme = state.theme;
        var svgNS = 'http://www.w3.org/2000/svg';

        var totalConnections = model.edges.reduce(function (acc, e) { return acc + e.count; }, 0);
        if (statsBadge) {
            statsBadge.textContent = model.villages.length + ' villages \u00b7 ' + totalConnections + ' connections';
        }

        if (!model.villages.length || !model.edges.length) {
            svgHost.innerHTML = '<p class="text-muted p-4">No inter-village connections found for this filter. Try unchecking "Cross-town moves only" or switching connection mode.</p>';
            return;
        }

        var size = 760;
        var cx = size / 2;
        var cy = size / 2;
        var outerR = 235;
        var innerR = 217;
        var padAngle = 0.045;
        var totalPad = padAngle * model.villages.length;
        var availAngle = Math.max(0.5, Math.PI * 2 - totalPad);

        // Compute endpoint weight per village strictly from filtered edges
        var endpointWeight = {};
        model.villages.forEach(function (v) { endpointWeight[v] = 0; });
        model.edges.forEach(function (e) {
            endpointWeight[e.source] += e.count;
            endpointWeight[e.target] += e.count;
        });
        var sumWeight = Object.keys(endpointWeight).reduce(function (a, k) { return a + endpointWeight[k]; }, 0) || 1;

        var arcs = {};
        var curAngle = -Math.PI / 2;
        model.villages.forEach(function (vName, idx) {
            var span = (endpointWeight[vName] / sumWeight) * availAngle;
            arcs[vName] = {
                name: vName,
                index: idx,
                startAngle: curAngle,
                endAngle: curAngle + span,
                midAngle: curAngle + span / 2,
                cursorAngle: curAngle,
                weight: endpointWeight[vName],
                color: colorForVillage(idx, theme),
            };
            curAngle += span + padAngle;
        });

        var svg = document.createElementNS(svgNS, 'svg');
        svg.setAttribute('viewBox', '0 0 ' + size + ' ' + size);
        svg.setAttribute('class', 'viz-chord-svg');
        svg.setAttribute('role', 'img');
        svg.setAttribute('aria-label', 'Village Intermarriage and Migration Chord Diagram');

        var bg = document.createElementNS(svgNS, 'rect');
        bg.setAttribute('x', '0');
        bg.setAttribute('y', '0');
        bg.setAttribute('width', String(size));
        bg.setAttribute('height', String(size));
        bg.setAttribute('fill', theme.surface);
        svg.appendChild(bg);

        var chordEls = [];
        var arcEls = [];

        function applyHighlights() {
            var fv = state.hoveredVillage || state.selectedVillage;
            var fe = state.hoveredEdgeKey || state.selectedEdgeKey;
            chordEls.forEach(function (item) {
                var isEmph = (!fv && !fe) ||
                    (fe && fe === item.edge.key) ||
                    (fv && (item.edge.source === fv || item.edge.target === fv));
                item.el.setAttribute('fill-opacity', isEmph ? ((fv || fe) ? '0.80' : '0.46') : '0.07');
                item.el.setAttribute('stroke-opacity', isEmph ? '0.45' : '0.05');
            });
            arcEls.forEach(function (item) {
                item.arcEl.setAttribute('stroke-width', (fv === item.name) ? '2.2' : '1');
                item.lblEl.setAttribute('fill', fv === item.name ? theme.accent : theme.text);
            });
        }

        // Draw chord ribbons
        var chordGroup = document.createElementNS(svgNS, 'g');
        model.edges.forEach(function (e) {
            var aSrc = arcs[e.source];
            var aDst = arcs[e.target];
            if (!aSrc || !aDst) return;

            var srcSpan = (e.count / Math.max(1, aSrc.weight)) * (aSrc.endAngle - aSrc.startAngle);
            var s0 = aSrc.cursorAngle;
            var s1 = s0 + srcSpan;
            aSrc.cursorAngle = s1;

            var d0, d1;
            if (e.source === e.target) {
                d0 = s0;
                d1 = s1;
            } else {
                var dstSpan = (e.count / Math.max(1, aDst.weight)) * (aDst.endAngle - aDst.startAngle);
                d0 = aDst.cursorAngle;
                d1 = d0 + dstSpan;
                aDst.cursorAngle = d1;
            }

            var pS0 = polarToXY(cx, cy, innerR - 2, s0);
            var pS1 = polarToXY(cx, cy, innerR - 2, s1);
            var pD0 = polarToXY(cx, cy, innerR - 2, d0);
            var pD1 = polarToXY(cx, cy, innerR - 2, d1);

            var pathD;
            if (e.source === e.target) {
                pathD = 'M ' + pS0.x.toFixed(1) + ' ' + pS0.y.toFixed(1) +
                    ' A ' + (innerR - 2) + ' ' + (innerR - 2) + ' 0 0 1 ' + pS1.x.toFixed(1) + ' ' + pS1.y.toFixed(1) +
                    ' Q ' + cx + ' ' + cy + ' ' + pS0.x.toFixed(1) + ' ' + pS0.y.toFixed(1) + ' Z';
            } else {
                pathD = 'M ' + pS0.x.toFixed(1) + ' ' + pS0.y.toFixed(1) +
                    ' A ' + (innerR - 2) + ' ' + (innerR - 2) + ' 0 0 1 ' + pS1.x.toFixed(1) + ' ' + pS1.y.toFixed(1) +
                    ' Q ' + cx + ' ' + cy + ' ' + pD0.x.toFixed(1) + ' ' + pD0.y.toFixed(1) +
                    ' A ' + (innerR - 2) + ' ' + (innerR - 2) + ' 0 0 1 ' + pD1.x.toFixed(1) + ' ' + pD1.y.toFixed(1) +
                    ' Q ' + cx + ' ' + cy + ' ' + pS0.x.toFixed(1) + ' ' + pS0.y.toFixed(1) + ' Z';
            }

            var ribbon = document.createElementNS(svgNS, 'path');
            ribbon.setAttribute('d', pathD);
            ribbon.setAttribute('fill', aSrc.color.fill);
            ribbon.setAttribute('stroke', aSrc.color.stroke);
            ribbon.setAttribute('stroke-width', '0.7');
            ribbon.style.cursor = 'pointer';

            chordEls.push({ el: ribbon, edge: e });

            ribbon.addEventListener('mouseenter', function (ev) {
                state.hoveredEdgeKey = e.key;
                applyHighlights();
                if (tooltipEl) {
                    tooltipEl.textContent = e.source + (e.cross_town ? ' \u2192 ' + e.target : ' (within village)') +
                        '\n' + e.count + ' connection' + (e.count === 1 ? '' : 's') + ' (click to inspect)';
                    tooltipEl.style.left = Math.min(window.innerWidth - 280, Math.max(12, ev.clientX + 14)) + 'px';
                    tooltipEl.style.top = Math.max(12, ev.clientY - 40) + 'px';
                    tooltipEl.hidden = false;
                }
            });
            ribbon.addEventListener('mouseleave', function () {
                state.hoveredEdgeKey = null;
                if (tooltipEl) tooltipEl.hidden = true;
                applyHighlights();
            });
            ribbon.addEventListener('click', function () {
                state.selectedEdgeKey = e.key;
                state.selectedVillage = null;
                showEdgeDetail(e);
                applyHighlights();
            });
            chordGroup.appendChild(ribbon);
        });
        svg.appendChild(chordGroup);

        // Draw outer village arcs & radial labels
        var arcGroup = document.createElementNS(svgNS, 'g');
        model.villages.forEach(function (vName) {
            var a = arcs[vName];
            var largeArc = (a.endAngle - a.startAngle) > Math.PI ? 1 : 0;
            var o0 = polarToXY(cx, cy, outerR, a.startAngle);
            var o1 = polarToXY(cx, cy, outerR, a.endAngle);
            var i1 = polarToXY(cx, cy, innerR, a.endAngle);
            var i0 = polarToXY(cx, cy, innerR, a.startAngle);

            var arcD = 'M ' + o0.x.toFixed(1) + ' ' + o0.y.toFixed(1) +
                ' A ' + outerR + ' ' + outerR + ' 0 ' + largeArc + ' 1 ' + o1.x.toFixed(1) + ' ' + o1.y.toFixed(1) +
                ' L ' + i1.x.toFixed(1) + ' ' + i1.y.toFixed(1) +
                ' A ' + innerR + ' ' + innerR + ' 0 ' + largeArc + ' 0 ' + i0.x.toFixed(1) + ' ' + i0.y.toFixed(1) +
                ' Z';

            var arcPath = document.createElementNS(svgNS, 'path');
            arcPath.setAttribute('d', arcD);
            arcPath.setAttribute('fill', a.color.fill);
            arcPath.setAttribute('stroke', a.color.stroke);
            arcPath.style.cursor = 'pointer';

            arcPath.addEventListener('mouseenter', function (ev) {
                state.hoveredVillage = vName;
                applyHighlights();
                if (tooltipEl) {
                    var vInfo = villageByName[vName];
                    tooltipEl.textContent = vName + (vInfo ? '\n' + vInfo.events + ' events \u00b7 ' + vInfo.people_count + ' people' : '') + ' (click to inspect)';
                    tooltipEl.style.left = Math.min(window.innerWidth - 280, Math.max(12, ev.clientX + 14)) + 'px';
                    tooltipEl.style.top = Math.max(12, ev.clientY - 40) + 'px';
                    tooltipEl.hidden = false;
                }
            });
            arcPath.addEventListener('mouseleave', function () {
                state.hoveredVillage = null;
                if (tooltipEl) tooltipEl.hidden = true;
                applyHighlights();
            });
            arcPath.addEventListener('click', function () {
                state.selectedVillage = vName;
                state.selectedEdgeKey = null;
                showVillageDetail(vName, model.edges);
                applyHighlights();
            });
            arcGroup.appendChild(arcPath);

            // Outer radial label (auto-flipped on left half so text is always upright)
            var lblPt = polarToXY(cx, cy, outerR + 14, a.midAngle);
            var deg = (a.midAngle * 180) / Math.PI;
            var onLeft = Math.cos(a.midAngle) < 0;
            var rotDeg = onLeft ? deg + 180 : deg;
            var lbl = document.createElementNS(svgNS, 'text');
            lbl.setAttribute('x', lblPt.x.toFixed(1));
            lbl.setAttribute('y', lblPt.y.toFixed(1));
            lbl.setAttribute('text-anchor', onLeft ? 'end' : 'start');
            lbl.setAttribute('dominant-baseline', 'middle');
            lbl.setAttribute('transform', 'rotate(' + rotDeg.toFixed(1) + ' ' + lblPt.x.toFixed(1) + ' ' + lblPt.y.toFixed(1) + ')');
            lbl.setAttribute('class', 'viz-chord-lbl');
            lbl.style.cursor = 'pointer';
            lbl.textContent = vName;
            lbl.addEventListener('click', function () {
                state.selectedVillage = vName;
                state.selectedEdgeKey = null;
                showVillageDetail(vName, model.edges);
                applyHighlights();
            });
            arcGroup.appendChild(lbl);
            arcEls.push({ name: vName, arcEl: arcPath, lblEl: lbl });
        });
        svg.appendChild(arcGroup);
        applyHighlights();

        svgHost.innerHTML = '';
        svgHost.appendChild(svg);

        // Default detail panel on initial load
        if (!state.selectedVillage && !state.selectedEdgeKey && model.villages.length) {
            showVillageDetail(model.villages[0], model.edges);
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
            c.width = 1520;
            c.height = 1520;
            var cx = c.getContext('2d');
            cx.drawImage(img, 0, 0, c.width, c.height);
            URL.revokeObjectURL(url);
            Viz.downloadCanvasPng(c, 'village-network-' + (DATA.tree.name || 'tree').toLowerCase().replace(/[^a-z0-9]+/g, '-') + '.png');
        };
        img.src = url;
    }

    if (modeSelect) modeSelect.addEventListener('change', function () {
        state.mode = modeSelect.value;
        state.selectedVillage = null;
        state.selectedEdgeKey = null;
        render();
    });
    if (topNSelect) topNSelect.addEventListener('change', function () {
        state.topN = Number(topNSelect.value) || 12;
        state.selectedVillage = null;
        state.selectedEdgeKey = null;
        render();
    });
    if (crossOnlyToggle) crossOnlyToggle.addEventListener('change', function () {
        state.crossOnly = Boolean(crossOnlyToggle.checked);
        state.selectedVillage = null;
        state.selectedEdgeKey = null;
        render();
    });
    if (shuffleBtn) shuffleBtn.addEventListener('click', function () {
        state.seedOffset = (state.seedOffset + 3) % PALETTE.length;
        render();
    });
    if (exportBtn) exportBtn.addEventListener('click', exportSvgPng);

    Viz.onThemeChange(function (t) {
        state.theme = t;
        render();
    });

    render();
})();
