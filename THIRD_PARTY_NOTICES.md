# Third-Party Notices

TreeHoster bundles the following third-party front-end asset directly in the repository so deployments run with zero external JavaScript or CSS CDNs:

## Leaflet 1.9.4

- **Location**: `trees/static/trees/vendor/leaflet/leaflet.js`, `trees/static/trees/vendor/leaflet/leaflet.css`
- **Project**: https://leafletjs.com/
- **Copyright**: (c) 2010–2023 Vladimir Agafonkin, (c) 2010–2011 CloudMade
- **License**: BSD-2-Clause (`https://github.com/Leaflet/Leaflet/blob/main/LICENSE`)

Redistribution and use in source and binary forms, with or without modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this list of conditions, and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright notice, this list of conditions, and the following disclaimer in the documentation and/or other materials provided with the distribution.

This software is provided by the copyright holders and contributors "as is" and any express or implied warranties, including the implied warranties of merchantability and fitness for a particular purpose, are disclaimed.

## Optional External Map Tile Providers

When `MAP_OFFLINE_ONLY=0` (default), interactive maps display on-map attribution for whichever tile layer the user selects:

- **OpenStreetMap** (`© OpenStreetMap contributors`, ODbL)
- **Esri / ArcGIS World Topographic & Shaded Relief** (`Tiles © Esri`)
- **Historical Map Overlays** (attribution configured per tile layer or via `MAP_TILE_HISTORICAL_ATTRIBUTION`)

When `MAP_OFFLINE_ONLY=1`, TreeHoster makes zero external tile requests and renders its built-in simplified vector coastlines offline.
