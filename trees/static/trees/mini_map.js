/* Shared lightweight Leaflet mini-map helper for:
 *   1. Person Detail Life-Path Map (mode: "lifepath", lazy-mounted on <details> expand)
 *   2. Location Detail Locator & Nearby Places Map (mode: "location")
 *   3. Place Edit Click-to-Repin Map (mode: "picker")
 */
(function () {
    'use strict';

    if (!window.L || !window.TreeHosterOfflineMap) return;
    var L = window.L;
    var OfflineMap = window.TreeHosterOfflineMap;

    function escapeHtml(str) {
        return String(str == null ? '' : str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    function initLifepath(container, data) {
        var stops = data.stops || [];
        if (!stops.length) return;

        var map = null;
        var latLngs = [];
        var pathPts = [];

        function mountMap() {
            if (map) return;

            map = L.map(container, {
                zoomControl: true,
                scrollWheelZoom: false,
                minZoom: 2,
                maxZoom: 16,
            });

            var uniquePlaces = [];
            var seenPlaceIds = {};
            stops.forEach(function (st) {
                if (!seenPlaceIds[st.place_id]) {
                    seenPlaceIds[st.place_id] = true;
                    uniquePlaces.push({
                        lat: st.lat,
                        lng: st.lng,
                        short_name: st.short_name,
                        precision: st.precision,
                    });
                }
            });

            OfflineMap.createBasemapManager(L, map, data.tile_config, {
                getTreePlaces: function () { return uniquePlaces; },
            });

            // Group stops at identical coordinates so popups show all steps cleanly
            var byCoord = {};
            latLngs = [];
            stops.forEach(function (st) {
                latLngs.push([st.lat, st.lng]);
                var key = st.lat.toFixed(5) + ',' + st.lng.toFixed(5);
                if (!byCoord[key]) byCoord[key] = [];
                byCoord[key].push(st);
            });

            // Draw chronological dashed journey line across distinct consecutive stops
            pathPts = [];
            stops.forEach(function (st) {
                var prev = pathPts.length ? pathPts[pathPts.length - 1] : null;
                if (!prev || Math.abs(prev[0] - st.lat) > 0.0001 || Math.abs(prev[1] - st.lng) > 0.0001) {
                    pathPts.push([st.lat, st.lng]);
                }
            });
            if (pathPts.length >= 2) {
                L.polyline(pathPts, {
                    color: '#8b3a2b',
                    weight: 2.5,
                    opacity: 0.78,
                    dashArray: '6 5',
                }).addTo(map);
            }

            Object.keys(byCoord).forEach(function (k) {
                var group = byCoord[k];
                var first = group[0];
                var badgeText = group.length === 1
                    ? String(first.step)
                    : (group[0].step + '\u2013' + group[group.length - 1].step);
                var icon = L.divIcon({
                    className: 'th-step-pin-icon',
                    html: '<span class="th-step-pin">' + escapeHtml(badgeText) + '</span>',
                    iconSize: [24, 24],
                    iconAnchor: [12, 12],
                });
                var popup = '<div class="th-map-popup"><div class="th-map-popup-title">' + escapeHtml(first.short_name) + '</div>';
                popup += '<ul class="th-map-popup-list">';
                group.forEach(function (s) {
                    popup += '<li><span class="th-map-popup-yr">#' + s.step + (s.year ? (' \u00b7 ' + s.year) : '') + '</span> ' +
                        '<strong>' + escapeHtml(s.event_label) + '</strong></li>';
                });
                popup += '</ul>';
                popup += '<div class="th-map-popup-actions"><a href="' + escapeHtml(first.location_url) + '">Location Detail</a> &middot; <a href="' + escapeHtml(first.map_url) + '">Full Map</a></div></div>';

                L.marker([first.lat, first.lng], { icon: icon })
                    .bindPopup(popup, { maxWidth: 260 })
                    .addTo(map);
            });

            fitLifepath();
        }

        function fitLifepath() {
            if (!map) return;
            if (pathPts.length === 1) {
                map.setView(pathPts[0], 10);
            } else if (latLngs.length) {
                map.fitBounds(L.latLngBounds(latLngs).pad(0.25), { maxZoom: 11 });
            }
        }

        // Lazy-initialize when inside a collapsed <details> so zero tiles load until expanded
        var details = container.closest('details');
        if (details) {
            if (details.open) {
                mountMap();
            }
            details.addEventListener('toggle', function () {
                if (details.open) {
                    if (!map) {
                        mountMap();
                        setTimeout(function () {
                            if (map) {
                                map.invalidateSize();
                                fitLifepath();
                            }
                        }, 50);
                    } else {
                        setTimeout(function () {
                            map.invalidateSize();
                            fitLifepath();
                        }, 40);
                    }
                }
            });
        } else {
            mountMap();
        }
    }

    function initLocation(container, data) {
        var pl = data.place;
        if (!pl || pl.lat == null || pl.lng == null) return;

        var map = L.map(container, {
            zoomControl: true,
            scrollWheelZoom: false,
            minZoom: 2,
            maxZoom: 17,
        });

        var nearby = data.nearby || [];
        var labelPlaces = [pl].concat(nearby);
        OfflineMap.createBasemapManager(L, map, data.tile_config, {
            getTreePlaces: function () { return labelPlaces; },
        });

        var boundsPts = [[pl.lat, pl.lng]];
        nearby.forEach(function (nb) {
            boundsPts.push([nb.lat, nb.lng]);
            var nbIcon = L.divIcon({
                className: 'th-map-pin-icon',
                html: '<span class="th-nearby-dot"></span>',
                iconSize: [12, 12],
                iconAnchor: [6, 6],
            });
            var distText = nb.distance_km + ' km' + (nb.distance_mi != null ? (' (' + nb.distance_mi + ' mi)') : '');
            var nbPopup = '<div class="th-map-popup"><div class="th-map-popup-title">' + escapeHtml(nb.short_name) + '</div>' +
                '<div class="th-map-popup-meta">' + escapeHtml(distText) + ' away &middot; ' + nb.event_count + ' events</div>' +
                '<div class="th-map-popup-actions"><a href="' + escapeHtml(nb.location_url) + '">View Events</a></div></div>';
            L.marker([nb.lat, nb.lng], { icon: nbIcon, title: nb.short_name })
                .bindPopup(nbPopup)
                .addTo(map);
        });

        var mainIcon = L.divIcon({
            className: 'th-step-pin-icon',
            html: '<span class="th-step-pin th-step-pin-main">\u25cf</span>',
            iconSize: [24, 24],
            iconAnchor: [12, 12],
        });
        L.marker([pl.lat, pl.lng], { icon: mainIcon, title: pl.name })
            .bindPopup('<div class="th-map-popup"><div class="th-map-popup-title">' + escapeHtml(pl.name) + '</div></div>')
            .addTo(map);

        if (boundsPts.length === 1) {
            map.setView([pl.lat, pl.lng], 11);
        } else {
            map.fitBounds(L.latLngBounds(boundsPts).pad(0.2), { maxZoom: 12 });
        }
    }

    function initPicker(container, data) {
        var latInput = document.getElementById('id_latitude');
        var lngInput = document.getElementById('id_longitude');
        var clearBtn = document.getElementById('th-picker-clear');

        var startLat = data.lat != null ? data.lat : 48.5;
        var startLng = data.lng != null ? data.lng : 10.0;
        var startZoom = data.lat != null ? 11 : 4;

        var map = L.map(container, {
            zoomControl: true,
            minZoom: 2,
            maxZoom: 18,
        }).setView([startLat, startLng], startZoom);
        OfflineMap.createBasemapManager(L, map, data.tile_config);

        var marker = null;

        function placeMarker(lat, lng, updateInputs) {
            if (marker) {
                marker.setLatLng([lat, lng]);
            } else {
                marker = L.marker([lat, lng], { draggable: true }).addTo(map);
                marker.on('dragend', function () {
                    var pos = marker.getLatLng();
                    if (latInput) latInput.value = pos.lat.toFixed(6);
                    if (lngInput) lngInput.value = pos.lng.toFixed(6);
                });
            }
            if (updateInputs) {
                if (latInput) latInput.value = lat.toFixed(6);
                if (lngInput) lngInput.value = lng.toFixed(6);
            }
        }

        if (data.lat != null && data.lng != null) {
            placeMarker(data.lat, data.lng, false);
        }

        map.on('click', function (ev) {
            placeMarker(ev.latlng.lat, ev.latlng.lng, true);
        });

        function syncFromInputs() {
            if (!latInput || !lngInput) return;
            var la = parseFloat(latInput.value);
            var lo = parseFloat(lngInput.value);
            if (!isNaN(la) && !isNaN(lo) && la >= -90 && la <= 90 && lo >= -180 && lo <= 180) {
                placeMarker(la, lo, false);
                map.panTo([la, lo]);
            }
        }
        if (latInput) latInput.addEventListener('change', syncFromInputs);
        if (lngInput) lngInput.addEventListener('change', syncFromInputs);

        if (clearBtn) {
            clearBtn.addEventListener('click', function () {
                if (marker) {
                    map.removeLayer(marker);
                    marker = null;
                }
                if (latInput) latInput.value = '';
                if (lngInput) lngInput.value = '';
            });
        }
    }

    function boot() {
        var nodes = document.querySelectorAll('[data-th-minimap]');
        for (var i = 0; i < nodes.length; i++) {
            var el = nodes[i];
            var scriptId = el.getAttribute('data-th-minimap');
            var scriptEl = scriptId ? document.getElementById(scriptId) : null;
            if (!scriptEl) continue;
            var payload = JSON.parse(scriptEl.textContent);
            if (payload.mode === 'lifepath') initLifepath(el, payload);
            else if (payload.mode === 'location') initLocation(el, payload);
            else if (payload.mode === 'picker') initPicker(el, payload);
        }
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', boot);
    } else {
        boot();
    }
})();
