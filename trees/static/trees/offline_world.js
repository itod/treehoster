/* Built-in offline vector coastline/graticule layer and hybrid basemap manager
 * for TreeHoster's self-hosted Leaflet maps (zero external CDN dependencies). */
(function () {
    'use strict';

    // Simplified WGS84 [lat, lng] landmass outlines for zero-network offline fallback & PNG export
    var LANDMASSES = [
        // Continental Europe (Iberia, France, Low Countries, Germany, Poland, Baltics, Balkans, Italy, Greece)
        [[36.1,-5.4],[37.0,-8.9],[43.3,-9.2],[43.5,-1.8],[47.5,-3.1],[48.6,-4.7],[49.7,-1.9],[51.0,2.0],[53.0,4.8],[53.9,8.6],[55.5,8.2],[57.7,10.6],[55.0,10.0],[54.1,10.8],[54.5,13.5],[54.8,18.4],[54.9,20.5],[57.8,21.8],[59.4,24.7],[60.0,29.8],[60.5,27.8],[65.5,25.0],[68.5,28.5],[70.0,31.0],[67.0,41.0],[65.0,40.0],[68.0,60.0],[60.0,60.0],[47.0,40.0],[45.0,36.5],[46.6,31.0],[44.5,29.0],[41.2,29.0],[40.5,26.2],[40.6,23.0],[37.9,23.7],[36.5,22.4],[39.8,20.0],[43.5,16.4],[45.6,13.8],[44.8,12.5],[41.9,16.1],[40.0,18.4],[38.0,15.7],[40.8,14.2],[44.4,8.9],[43.3,5.4],[42.5,3.2],[38.8,0.1],[36.7,-2.5],[36.1,-5.4]],
        // Scandinavia (Norway & Sweden)
        [[58.0,7.0],[60.4,5.2],[63.4,10.0],[67.3,14.4],[69.7,19.0],[71.1,25.8],[70.0,31.0],[65.5,25.0],[63.8,20.3],[60.5,17.5],[59.3,18.1],[56.2,15.6],[55.4,12.8],[57.7,11.9],[59.9,10.7],[58.0,7.0]],
        // Great Britain
        [[50.1,-5.5],[51.4,-3.2],[53.3,-4.5],[55.0,-5.0],[57.8,-5.8],[58.6,-3.1],[57.1,-2.1],[55.0,-1.4],[52.9,1.7],[51.2,1.4],[50.7,-1.9],[50.1,-5.5]],
        // Ireland
        [[51.5,-9.9],[53.3,-9.9],[55.2,-7.6],[54.6,-5.6],[52.2,-6.4],[51.5,-9.9]],
        // Iceland
        [[64.0,-22.7],[66.1,-23.5],[66.3,-14.5],[64.2,-14.9],[63.4,-19.1],[64.0,-22.7]],
        // Sicily & Sardinia & Corsica
        [[38.2,15.6],[37.0,15.2],[37.5,12.5],[38.1,13.4],[38.2,15.6]],
        [[41.2,9.4],[39.0,9.5],[39.1,8.4],[41.0,8.2],[41.2,9.4]],
        [[42.9,9.4],[41.4,9.2],[41.9,8.7],[42.9,9.4]],
        // North America
        [[25.8,-80.2],[30.5,-81.5],[35.2,-75.6],[40.6,-74.0],[43.6,-70.2],[45.0,-66.9],[47.0,-60.5],[49.0,-64.5],[47.0,-70.7],[50.0,-66.0],[52.0,-55.7],[58.5,-62.5],[62.5,-78.0],[55.0,-82.5],[58.8,-94.0],[68.0,-95.0],[70.0,-130.0],[71.3,-156.8],[65.6,-168.0],[59.0,-162.0],[55.0,-162.0],[60.5,-148.0],[57.0,-135.5],[49.0,-123.0],[40.4,-124.4],[34.4,-120.5],[32.5,-117.1],[23.0,-110.0],[24.0,-107.0],[19.0,-104.3],[15.0,-92.5],[8.5,-83.0],[9.0,-79.5],[15.5,-83.5],[21.4,-87.0],[19.0,-96.0],[26.0,-97.2],[29.5,-94.5],[29.1,-89.3],[30.3,-85.0],[25.1,-81.0],[25.8,-80.2]],
        // Newfoundland
        [[46.6,-53.1],[51.6,-55.6],[49.5,-58.0],[47.6,-59.3],[46.6,-53.1]],
        // Greenland
        [[60.0,-44.0],[66.0,-53.5],[76.0,-68.0],[82.5,-34.0],[74.0,-19.0],[65.5,-37.5],[60.0,-44.0]],
        // Cuba
        [[21.8,-84.9],[23.1,-82.4],[20.2,-74.2],[19.8,-77.7],[21.8,-84.9]],
        // South America
        [[10.5,-75.5],[11.5,-62.0],[5.0,-52.0],[0.0,-49.0],[-5.8,-35.2],[-13.0,-38.5],[-23.0,-43.2],[-34.9,-54.9],[-41.0,-65.0],[-54.8,-68.0],[-46.0,-75.0],[-33.0,-71.6],[-18.4,-70.3],[-4.8,-81.3],[4.0,-77.5],[10.5,-75.5]],
        // Africa
        [[35.8,-5.8],[37.1,10.2],[32.9,13.2],[31.2,29.9],[30.0,32.5],[22.0,37.0],[12.5,43.3],[11.8,51.3],[2.0,45.3],[-10.5,40.5],[-26.0,33.0],[-34.8,20.0],[-33.9,18.4],[-17.2,11.8],[-5.0,11.9],[4.0,9.2],[5.5,0.0],[4.8,-7.5],[14.7,-17.5],[27.5,-13.2],[35.8,-5.8]],
        // Madagascar
        [[-12.0,49.3],[-25.5,46.9],[-25.0,44.0],[-15.7,46.3],[-12.0,49.3]],
        // Asia (Anatolia, Arabia, India, SE Asia, East Asia, Siberia)
        [[41.2,29.0],[41.5,41.5],[45.0,39.0],[47.0,40.0],[60.0,60.0],[68.0,60.0],[73.5,82.0],[77.5,104.0],[71.0,136.0],[69.5,178.0],[60.0,165.0],[51.0,156.5],[54.5,140.0],[43.0,134.0],[38.0,128.5],[35.1,129.0],[37.5,126.5],[40.0,122.0],[37.5,118.5],[31.2,121.8],[22.3,114.2],[20.0,106.0],[11.5,109.2],[8.6,105.0],[13.5,100.5],[1.3,103.8],[7.0,99.5],[16.8,96.2],[22.0,91.0],[16.0,81.0],[8.1,77.5],[20.0,72.8],[24.8,67.0],[25.3,56.4],[29.5,48.5],[26.0,50.5],[22.5,59.8],[12.8,45.0],[29.5,35.0],[31.5,34.5],[36.8,36.2],[36.2,29.0],[41.2,29.0]],
        // Japan
        [[31.4,130.6],[34.0,136.0],[35.6,140.8],[41.3,141.3],[43.3,145.6],[45.4,141.7],[39.0,139.8],[35.5,133.5],[33.5,130.0],[31.4,130.6]],
        // Australia
        [[-12.4,130.8],[-12.5,136.8],[-15.5,136.5],[-17.5,141.0],[-10.8,142.5],[-20.0,148.5],[-28.0,153.5],[-37.5,150.0],[-38.2,144.7],[-35.0,136.0],[-31.6,129.0],[-34.0,115.0],[-22.0,114.0],[-17.0,122.2],[-12.4,130.8]],
        // New Zealand
        [[-34.5,172.7],[-37.8,178.5],[-41.3,175.3],[-40.9,174.9],[-37.0,174.5],[-34.5,172.7]],
        [[-41.0,173.8],[-46.6,168.4],[-45.8,166.5],[-41.5,171.8],[-41.0,173.8]],
    ];

    function getOfflinePalette(themeName) {
        if (themeName === 'dark') {
            return {
                sea: '#1b2229',
                land: '#2a2926',
                coast: '#5c584e',
                graticule: 'rgba(180, 175, 162, 0.14)',
                graticuleLabel: 'rgba(185, 178, 165, 0.55)',
            };
        }
        if (themeName === 'sepia') {
            return {
                sea: '#e3d9c3',
                land: '#f3ead6',
                coast: '#9d8968',
                graticule: 'rgba(122, 101, 68, 0.18)',
                graticuleLabel: 'rgba(101, 85, 62, 0.65)',
            };
        }
        return {
            sea: '#e6edf2',
            land: '#f7f5ef',
            coast: '#a59e90',
            graticule: 'rgba(110, 104, 94, 0.16)',
            graticuleLabel: 'rgba(94, 88, 78, 0.6)',
        };
    }

    function drawVectorBaseToCanvas(ctx, map, themeName) {
        if (!ctx || !map) return;
        var size = map.getSize();
        if (!size || size.x <= 0 || size.y <= 0) return;

        var pal = getOfflinePalette(themeName);

        ctx.save();
        // Ocean background
        ctx.fillStyle = pal.sea;
        ctx.fillRect(0, 0, size.x, size.y);

        // Adaptive graticule grid
        var zoom = map.getZoom();
        var step = zoom <= 3 ? 20 : (zoom <= 5 ? 10 : (zoom <= 7 ? 5 : (zoom <= 9 ? 2 : 1)));
        var bounds = map.getBounds();
        var minLat = Math.max(-80, Math.floor(bounds.getSouth() / step) * step);
        var maxLat = Math.min(80, Math.ceil(bounds.getNorth() / step) * step);
        var minLng = Math.floor(bounds.getWest() / step) * step;
        var maxLng = Math.ceil(bounds.getEast() / step) * step;

        ctx.strokeStyle = pal.graticule;
        ctx.lineWidth = 1;
        ctx.beginPath();
        for (var lat = minLat; lat <= maxLat; lat += step) {
            var p1 = map.latLngToContainerPoint([lat, bounds.getWest()]);
            var p2 = map.latLngToContainerPoint([lat, bounds.getEast()]);
            ctx.moveTo(0, p1.y);
            ctx.lineTo(size.x, p2.y);
        }
        for (var lng = minLng; lng <= maxLng; lng += step) {
            var q1 = map.latLngToContainerPoint([bounds.getNorth(), lng]);
            var q2 = map.latLngToContainerPoint([bounds.getSouth(), lng]);
            ctx.moveTo(q1.x, 0);
            ctx.lineTo(q2.x, size.y);
        }
        ctx.stroke();

        // Landmass polygons (wrapped -360 / 0 / +360)
        ctx.fillStyle = pal.land;
        ctx.strokeStyle = pal.coast;
        ctx.lineWidth = zoom >= 7 ? 1.5 : 1.1;
        ctx.lineJoin = 'round';

        var offsets = [0];
        if (bounds.getWest() < -170) offsets.push(-360);
        if (bounds.getEast() > 170) offsets.push(360);

        for (var oi = 0; oi < offsets.length; oi++) {
            var lngOff = offsets[oi];
            for (var i = 0; i < LANDMASSES.length; i++) {
                var poly = LANDMASSES[i];
                ctx.beginPath();
                for (var j = 0; j < poly.length; j++) {
                    var pt = map.latLngToContainerPoint([poly[j][0], poly[j][1] + lngOff]);
                    if (j === 0) ctx.moveTo(pt.x, pt.y);
                    else ctx.lineTo(pt.x, pt.y);
                }
                ctx.closePath();
                ctx.fill();
                ctx.stroke();
            }
        }

        // Subtle degree labels along left edge
        ctx.fillStyle = pal.graticuleLabel;
        ctx.font = '10px system-ui, -apple-system, sans-serif';
        ctx.textBaseline = 'bottom';
        for (var glat = minLat; glat <= maxLat; glat += step) {
            var lp = map.latLngToContainerPoint([glat, bounds.getWest()]);
            if (lp.y > 18 && lp.y < size.y - 22) {
                var latTxt = Math.abs(glat) + '\u00b0' + (glat >= 0 ? 'N' : 'S');
                ctx.fillText(latTxt, 6, lp.y - 2);
            }
        }
        ctx.restore();
    }

    function createOfflineVectorLayer(L, getThemeName) {
        var OfflineLayer = L.Layer.extend({
            onAdd: function (map) {
                this._map = map;
                this._canvas = L.DomUtil.create('canvas', 'th-offline-canvas leaflet-zoom-animated');
                this._canvas.style.pointerEvents = 'none';
                var pane = map.getPane('tilePane');
                pane.appendChild(this._canvas);
                map.on('moveend zoomend resize viewreset', this._redraw, this);
                this._redraw();
            },
            onRemove: function (map) {
                map.off('moveend zoomend resize viewreset', this._redraw, this);
                if (this._canvas && this._canvas.parentNode) {
                    this._canvas.parentNode.removeChild(this._canvas);
                }
                this._canvas = null;
                this._map = null;
            },
            redraw: function () {
                this._redraw();
            },
            _redraw: function () {
                if (!this._map || !this._canvas) return;
                var map = this._map;
                var size = map.getSize();
                if (!size || size.x <= 0 || size.y <= 0) return;

                var dpr = Math.min(window.devicePixelRatio || 1, 2);
                var topLeft = map.containerPointToLayerPoint([0, 0]);
                L.DomUtil.setPosition(this._canvas, topLeft);
                this._canvas.width = Math.round(size.x * dpr);
                this._canvas.height = Math.round(size.y * dpr);
                this._canvas.style.width = size.x + 'px';
                this._canvas.style.height = size.y + 'px';

                var ctx = this._canvas.getContext('2d');
                ctx.save();
                ctx.scale(dpr, dpr);
                var themeName = typeof getThemeName === 'function' ? getThemeName() : 'light';
                drawVectorBaseToCanvas(ctx, map, themeName);
                ctx.restore();
            },
        });
        return new OfflineLayer();
    }

    function currentThemeName() {
        if (window.TreeHosterTheme && typeof window.TreeHosterTheme.get === 'function') {
            return window.TreeHosterTheme.get();
        }
        return (document.documentElement && document.documentElement.getAttribute('data-theme')) || 'light';
    }

    function createBasemapManager(L, map, tileConfig, opts) {
        opts = opts || {};
        tileConfig = tileConfig || {};
        var offlineOnly = Boolean(tileConfig.offline_only);
        var manageOverlays = opts.manageHistoricalOverlays !== false;
        var activeMode = offlineOnly
            ? 'offline'
            : (opts.initialMode || tileConfig.default_basemap || 'archival');
        var activeLayer = null;
        var managedBordersLayer = null;
        var managedLabelsLayer = null;
        var failedTiles = 0;
        var loadedTiles = 0;
        var fallbackTriggered = false;

        function syncManagedOverlays(mode) {
            if (!manageOverlays || !window.TreeHosterHistorical) return;
            var want = (mode === 'historical_atlas');
            if (want) {
                if (!managedBordersLayer) {
                    managedBordersLayer = window.TreeHosterHistorical.createBordersLayer(L, currentThemeName);
                }
                if (!managedLabelsLayer) {
                    managedLabelsLayer = window.TreeHosterHistorical.createHistoricalLabelsLayer(
                        L,
                        opts.getTreePlaces || function () { return []; },
                        currentThemeName
                    );
                }
                if (!map.hasLayer(managedBordersLayer)) managedBordersLayer.addTo(map);
                if (!map.hasLayer(managedLabelsLayer)) managedLabelsLayer.addTo(map);
            } else {
                if (managedBordersLayer && map.hasLayer(managedBordersLayer)) {
                    map.removeLayer(managedBordersLayer);
                }
                if (managedLabelsLayer && map.hasLayer(managedLabelsLayer)) {
                    map.removeLayer(managedLabelsLayer);
                }
            }
        }

        function buildLayer(mode) {
            if (mode === 'offline' || offlineOnly) {
                return createOfflineVectorLayer(L, currentThemeName);
            }
            var theme = currentThemeName();
            var url = '';
            var attribution = '';
            var className = '';
            var maxZoom = 18;
            var maxNativeZoom = null;

            if (mode === 'historical_atlas') {
                url = tileConfig.relief_url || tileConfig.light_url || tileConfig.osm_url;
                className = theme === 'dark' ? 'th-tile-historical-atlas-dark' : 'th-tile-historical-atlas';
                maxZoom = 16;
                maxNativeZoom = 13;
                attribution = 'Tiles &copy; Esri &mdash; World Shaded Relief | 1914 Borders: Historical Basemaps';
            } else if (mode === 'archival') {
                if (theme === 'dark') {
                    if (tileConfig.dark_url) {
                        url = tileConfig.dark_url;
                        className = 'th-tile-dark-native';
                    } else {
                        url = tileConfig.light_url || tileConfig.osm_url;
                        className = 'th-tile-archival-dark';
                    }
                } else {
                    url = tileConfig.light_url || tileConfig.osm_url;
                    className = 'th-tile-archival';
                }
                attribution = url.indexOf('arcgisonline.com') !== -1
                    ? 'Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ, TomTom, Intermap, USGS'
                    : '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors';
            } else if (mode === 'osm') {
                url = tileConfig.osm_url;
                attribution = '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors';
            } else if (mode === 'topo') {
                url = tileConfig.topo_url;
                maxZoom = 18;
                attribution = url.indexOf('arcgisonline.com') !== -1
                    ? 'Tiles &copy; Esri &mdash; World Topographic Map'
                    : 'Map data: &copy; OpenStreetMap contributors, SRTM | Style: &copy; <a href="https://opentopomap.org" target="_blank" rel="noopener">OpenTopoMap</a>';
            } else if (mode === 'historical' && tileConfig.historical_url) {
                url = tileConfig.historical_url;
                attribution = tileConfig.historical_attribution || 'Historical Map Tiles';
            }

            if (!url) {
                return createOfflineVectorLayer(L, currentThemeName);
            }

            var tileOpts = {
                maxZoom: maxZoom,
                attribution: attribution,
                className: className,
            };
            if (maxNativeZoom != null) {
                tileOpts.maxNativeZoom = maxNativeZoom;
            }

            var layer = L.tileLayer(url, tileOpts);

            layer.on('tileload', function () {
                loadedTiles += 1;
            });
            layer.on('tileerror', function () {
                failedTiles += 1;
                if (!fallbackTriggered && loadedTiles === 0 && failedTiles >= 6) {
                    fallbackTriggered = true;
                    setMode('offline');
                    if (typeof opts.onAutoFallback === 'function') {
                        opts.onAutoFallback();
                    }
                }
            });
            return layer;
        }

        function setMode(mode) {
            if (offlineOnly) mode = 'offline';
            activeMode = mode;
            failedTiles = 0;
            loadedTiles = 0;
            if (activeLayer) {
                map.removeLayer(activeLayer);
            }
            activeLayer = buildLayer(mode);
            activeLayer.addTo(map);
            syncManagedOverlays(activeMode);
            if (typeof opts.onChange === 'function') {
                opts.onChange(activeMode);
            }
        }

        function onThemeUpdated() {
            if (activeMode === 'archival' || activeMode === 'historical_atlas') {
                setMode(activeMode);
            } else if (activeMode === 'offline' && activeLayer && typeof activeLayer.redraw === 'function') {
                activeLayer.redraw();
            }
            if (managedBordersLayer && map.hasLayer(managedBordersLayer)) {
                managedBordersLayer.redraw();
            }
            if (managedLabelsLayer && map.hasLayer(managedLabelsLayer)) {
                managedLabelsLayer.redraw();
            }
        }

        window.addEventListener('th-theme-change', onThemeUpdated);
        setMode(activeMode);

        return {
            setMode: setMode,
            getMode: function () { return activeMode; },
            isOfflineOnly: function () { return offlineOnly; },
            destroy: function () {
                window.removeEventListener('th-theme-change', onThemeUpdated);
            },
        };
    }

    window.TreeHosterOfflineMap = {
        drawVectorBaseToCanvas: drawVectorBaseToCanvas,
        createOfflineVectorLayer: createOfflineVectorLayer,
        createBasemapManager: createBasemapManager,
    };
})();
