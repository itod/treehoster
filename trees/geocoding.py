"""Pure-Python geocoding, historical gazetteer lookup, and place synchronization for TreeHoster.

Design principles:
  - Offline, deterministic builds: `sync_tree_places()` reads ONLY from optional
    `ImportPlugin.get_place_overrides()`, a local JSON cache (`place_coords.json`),
    and GEDCOM `MAP` (`LATI`/`LONG`) tags — zero network calls during `import_tree`
    or `build_deployment`.
  - On-demand geocoding (`manage.py geocode_places`): queries GOV Historic Gazetteer
    (`gov.genealogy.net`, ideal for historical German/Prussian/Alsatian/Austrian
    villages) and OpenStreetMap Nominatim (polite 1.1s rate limit) with progressive
    precision fallback, persisting results back to `place_coords.json`.
"""

from collections import Counter
import json
import math
from pathlib import Path
import re
import time
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.db import transaction

from trees.geo import normalize_birth_country
from trees.models import Event, Place, PlacePrecision


USER_AGENT = 'TreeHoster-Geocoder/1.0 (open-source genealogy research software)'

# Generic regional bounding boxes (min_lat, max_lat, min_lon, max_lon) for disambiguating
# duplicate village names (e.g. Rosenberg in West Prussia vs Baden, Rohrbach in Pfalz vs Austria).
REGION_BBOXES = {
    'alsace': (47.35, 49.15, 6.80, 8.30),
    'elsass': (47.35, 49.15, 6.80, 8.30),
    'bas-rhin': (48.10, 49.15, 6.90, 8.30),
    'haut-rhin': (47.40, 48.35, 6.80, 7.65),
    'pfalz': (48.95, 49.85, 7.10, 8.55),
    'palatinate': (48.95, 49.85, 7.10, 8.55),
    'rhineland-palatinate': (48.95, 50.95, 6.10, 8.55),
    'baden': (47.50, 49.80, 7.50, 9.90),
    'westpreussen': (52.90, 54.90, 16.80, 20.10),
    'west prussia': (52.90, 54.90, 16.80, 20.10),
    'westpr': (52.90, 54.90, 16.80, 20.10),
    'ostpreussen': (53.20, 55.90, 19.30, 22.90),
    'east prussia': (53.20, 55.90, 19.30, 22.90),
    'preussen': (52.00, 55.90, 14.00, 22.90),
    'prussia': (52.00, 55.90, 14.00, 22.90),
    'rosenberg': (53.40, 53.95, 19.00, 19.80),
    'elbing': (53.95, 54.45, 19.05, 19.75),
    'marienwerder': (53.50, 54.00, 18.70, 19.45),
    'danzig': (54.00, 54.65, 18.20, 19.35),
    'switzerland': (45.80, 47.85, 5.95, 10.50),
    'france': (42.30, 51.10, -5.00, 8.30),
    'germany': (47.20, 55.90, 5.80, 22.90),
    'poland': (49.00, 54.90, 14.10, 24.20),
    'austria': (46.35, 49.05, 9.50, 17.20),
}

US_STATE_NAMES = frozenset({
    'alabama', 'alaska', 'arizona', 'arkansas', 'california', 'colorado', 'connecticut',
    'delaware', 'florida', 'georgia', 'hawaii', 'idaho', 'illinois', 'indiana', 'iowa',
    'kansas', 'kentucky', 'louisiana', 'maine', 'maryland', 'massachusetts', 'michigan',
    'minnesota', 'mississippi', 'missouri', 'montana', 'nebraska', 'nevada', 'new hampshire',
    'new jersey', 'new mexico', 'new york', 'north carolina', 'north dakota', 'ohio',
    'oklahoma', 'oregon', 'pennsylvania', 'rhode island', 'south carolina', 'south dakota',
    'tennessee', 'texas', 'utah', 'vermont', 'virginia', 'washington', 'west virginia',
    'wisconsin', 'wyoming', 'district of columbia',
})

GOV_PREFERRED_COUNTRIES = frozenset({'Germany', 'Poland', 'Austria', 'Switzerland', 'France'})


def parse_gedcom_coord(value):
    """Parse GEDCOM `LATI`/`LONG` coordinate strings like `N49.010`, `W81.519`, or `-81.519`."""
    if value is None:
        return None
    raw = str(value).strip().upper()
    if not raw:
        return None
    sign = 1.0
    if raw[0] in ('N', 'E', '+'):
        raw = raw[1:].strip()
    elif raw[0] in ('S', 'W', '-'):
        sign = -1.0
        raw = raw[1:].strip()
    try:
        num = float(raw)
    except ValueError:
        return None
    val = sign * num
    if not (-180.0 <= val <= 180.0):
        return None
    return round(val, 6)


def _ascii_fold(text):
    s = (text or '').replace('ß', 'ss').replace('ẞ', 'ss')
    s = unicodedata.normalize('NFKD', s)
    s = ''.join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r'\s+', ' ', s).strip().lower()


def _clean_part(part):
    s = (part or '').strip(' ?.,;')
    s = re.sub(r'\s+Ward\s+\d+[a-z]?$', '', s, flags=re.IGNORECASE).strip()
    s = re.sub(r'\s+District\s+\d+$', '', s, flags=re.IGNORECASE).strip()
    return s


def canonical_place_key(location_str):
    """Build a normalized deduplication key for an Event.location string."""
    if not location_str:
        return ''
    raw_parts = [_clean_part(p) for p in str(location_str).split(',')]
    cleaned = []
    for p in raw_parts:
        f = _ascii_fold(p)
        f = re.sub(r'[^a-z0-9 ]+', ' ', f)
        f = re.sub(r'\s+', ' ', f).strip()
        if f:
            cleaned.append(f)
    return ', '.join(cleaned)


def parse_place_components(location_str, extra_geo_rules=None):
    """Parse an Event.location string into `(locality, county, region, country)`."""
    raw = (location_str or '').strip()
    if not raw:
        return '', '', '', ''

    parts = [_clean_part(p) for p in raw.split(',') if _clean_part(p)]
    country = normalize_birth_country(raw, extra_region_rules=extra_geo_rules) or ''
    if not parts:
        return '', '', '', country

    if len(parts) == 1:
        p0 = parts[0]
        p0_low = _ascii_fold(p0)
        if p0_low in US_STATE_NAMES:
            return '', '', p0, 'United States'
        if country and _ascii_fold(country) == p0_low or p0_low in ('usa', 'us', 'germany', 'deutschland', 'france', 'england', 'scotland', 'ireland', 'switzerland', 'poland', 'prussia', 'america'):
            return '', '', '', country or p0
        return p0, '', '', country

    if len(parts) == 2:
        p0, p1 = parts
        p1_low = _ascii_fold(p1)
        if p1_low in US_STATE_NAMES:
            return p0, '', p1, 'United States'
        return p0, '', p1, country

    if len(parts) == 3:
        p0, p1, p2 = parts
        p2_low = _ascii_fold(p2)
        if p2_low in US_STATE_NAMES:
            return p0, p1, p2, 'United States'
        return p0, '', p1, country or p2

    # 4+ segments: locality, county/district, region/state, country
    return parts[0], parts[1], parts[2], country or parts[-1]


def load_place_cache(path):
    """Load persisted geocoding JSON cache (`{canonical_key: {...}}`)."""
    if not path:
        return {}
    p = Path(path).expanduser()
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_place_cache(path, cache_data):
    """Write sorted human-editable geocoding JSON cache atomically."""
    p = Path(path).expanduser()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + '.tmp')
    tmp.write_text(
        json.dumps(cache_data, indent=2, ensure_ascii=False, sort_keys=True) + '\n',
        encoding='utf-8',
    )
    tmp.replace(p)


def sync_tree_places(
    tree,
    *,
    gedcom_coords=None,
    cache_paths=None,
    overrides=None,
    extra_geo_rules=None,
):
    """Offline, idempotent sync of `Place` rows and `Event.place` FKs for `tree`.

    Coordinate priority:
      1. `overrides` (from `ImportPlugin.get_place_overrides()`)
      2. Persisted JSON caches (`cache_paths`, e.g., `<data_dir>/place_coords.json`)
      3. `gedcom_coords` (`{raw_location: (lat, lng)}` from GEDCOM `MAP` tags)
      4. Existing manually-pinned coordinates already on `Place` in DB
    """
    merged_cache = {}
    for cp in (cache_paths or ()):
        merged_cache.update(load_place_cache(cp))

    norm_overrides = {}
    for k, v in (overrides or {}).items():
        if not isinstance(v, dict):
            continue
        ck = canonical_place_key(k)
        if ck:
            norm_overrides[ck] = v
        norm_overrides[k] = v

    gedcom_by_key = {}
    for raw_loc, coords in (gedcom_coords or {}).items():
        if coords and coords[0] is not None and coords[1] is not None:
            ck = canonical_place_key(raw_loc)
            if ck and ck not in gedcom_by_key:
                gedcom_by_key[ck] = coords

    # Group all non-empty Event.location strings by canonical_place_key
    events = list(
        Event.objects.filter(tree=tree)
        .exclude(location__isnull=True)
        .exclude(location='')
        .only('id', 'location', 'place_id')
    )
    raw_counts_by_key = {}
    for evt in events:
        ck = canonical_place_key(evt.location)
        if not ck:
            continue
        raw_counts_by_key.setdefault(ck, Counter())[evt.location.strip()] += 1

    existing_places = {p.canonical_key: p for p in Place.objects.filter(tree=tree)}
    place_by_key = {}
    created_count = 0
    geocoded_count = 0

    with transaction.atomic():
        for ck, raw_counter in raw_counts_by_key.items():
            # Prefer most frequent raw spelling (tie-breaking toward diacritic-rich names)
            best_name = max(
                raw_counter.items(),
                key=lambda kv: (kv[1] * (1.15 if any(ord(c) > 127 for c in kv[0]) else 1.0), kv[1], kv[0]),
            )[0]
            locality, county, region, country = parse_place_components(best_name, extra_geo_rules=extra_geo_rules)

            lat = None
            lng = None
            precision = PlacePrecision.UNKNOWN
            source = ''
            gov_id = ''

            entry = norm_overrides.get(ck) or norm_overrides.get(best_name)
            if entry and entry.get('lat') is not None and entry.get('lng') is not None:
                lat = float(entry['lat'])
                lng = float(entry['lng'])
                precision = entry.get('precision') or PlacePrecision.VILLAGE
                source = entry.get('source') or 'manual'
                gov_id = entry.get('gov_id') or ''
            elif ck in merged_cache and merged_cache[ck].get('lat') is not None and merged_cache[ck].get('lng') is not None:
                ce = merged_cache[ck]
                lat = float(ce['lat'])
                lng = float(ce['lng'])
                precision = ce.get('precision') or PlacePrecision.VILLAGE
                source = ce.get('source') or 'cache'
                gov_id = ce.get('gov_id') or ''
            elif ck in gedcom_by_key:
                lat, lng = gedcom_by_key[ck]
                precision = PlacePrecision.EXACT
                source = 'gedcom'

            place = existing_places.get(ck)
            if place is None:
                place = Place.objects.create(
                    tree=tree,
                    name=best_name,
                    canonical_key=ck,
                    locality=locality[:120],
                    county=county[:120],
                    region=region[:120],
                    country=country[:120],
                    latitude=lat,
                    longitude=lng,
                    precision=precision,
                    geocode_source=source,
                    gov_id=gov_id[:64],
                )
                created_count += 1
            else:
                changed = False
                if not place.locality and locality:
                    place.locality = locality[:120]
                    changed = True
                if not place.county and county:
                    place.county = county[:120]
                    changed = True
                if not place.region and region:
                    place.region = region[:120]
                    changed = True
                if not place.country and country:
                    place.country = country[:120]
                    changed = True
                # Update coordinates from override/cache unless manually pinned in DB
                if lat is not None and lng is not None and (place.geocode_source != 'manual' or source == 'manual'):
                    if place.latitude != lat or place.longitude != lng or place.geocode_source != source:
                        place.latitude = lat
                        place.longitude = lng
                        place.precision = precision
                        place.geocode_source = source
                        if gov_id:
                            place.gov_id = gov_id[:64]
                        changed = True
                if changed:
                    place.save()

            if place.has_coords:
                geocoded_count += 1
            place_by_key[ck] = place

        # Bulk-link Event.place_id
        events_to_update = []
        for evt in events:
            ck = canonical_place_key(evt.location)
            target_place = place_by_key.get(ck)
            if target_place and evt.place_id != target_place.id:
                evt.place_id = target_place.id
                events_to_update.append(evt)
        if events_to_update:
            Event.objects.bulk_update(events_to_update, ['place_id'], batch_size=500)

    return {
        'places_total': len(place_by_key),
        'places_created': created_count,
        'places_geocoded': geocoded_count,
        'events_linked': len(events_to_update),
    }


# ---------------------------------------------------------------------------
# Online Geocoding Providers (GOV Historic Gazetteer + OSM Nominatim)
# ---------------------------------------------------------------------------

def _http_get_json(url, timeout=12):
    req = Request(url, headers={'User-Agent': USER_AGENT, 'Accept': 'application/json'})
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode('utf-8'))


def _pick_region_bbox(raw_location, county, region, country):
    hay = _ascii_fold(' '.join(x for x in (county, region, raw_location, country) if x))
    # Check most specific regions first
    for key in (
        'rosenberg', 'elbing', 'marienwerder', 'danzig',
        'bas-rhin', 'haut-rhin', 'elsass', 'alsace', 'pfalz', 'palatinate',
        'rhineland-palatinate', 'baden',
        'westpreussen', 'west prussia', 'westpr', 'ostpreussen', 'east prussia', 'preussen', 'prussia',
        'switzerland', 'austria', 'france', 'poland', 'germany',
    ):
        if key in hay:
            return REGION_BBOXES[key]
    return None


def _in_bbox(lat, lon, bbox):
    if bbox is None:
        return True
    return bbox[0] <= lat <= bbox[1] and bbox[2] <= lon <= bbox[3]


def geocode_via_gov(locality, *, county='', region='', country='', raw_location='', timeout=12):
    """Query GOV Historic Gazetteer (`gov.genealogy.net`) for historical European villages."""
    if not locality:
        return None
    bbox = _pick_region_bbox(raw_location, county, region, country)
    query_variants = [locality]
    if 'Gross ' in locality:
        query_variants.append(locality.replace('Gross ', 'Groß '))
    if 'ss' in locality and 'ß' not in locality:
        query_variants.append(locality.replace('ss', 'ß'))

    for qname in query_variants:
        url = 'https://gov.genealogy.net/api/searchByNameAndType?' + urlencode({'placename': qname})
        try:
            items = _http_get_json(url, timeout=timeout)
        except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError):
            return None
        if not isinstance(items, list) or not items:
            continue

        # Collect candidates with valid coordinates
        candidates = []
        q_fold = _ascii_fold(qname)
        for item in items:
            pos = item.get('position') or {}
            lat = pos.get('lat')
            lon = pos.get('lon')
            if lat is None or lon is None:
                continue
            try:
                lat_f, lon_f = float(lat), float(lon)
            except (TypeError, ValueError):
                continue
            if not _in_bbox(lat_f, lon_f, bbox):
                continue
            # Prefer exact name match and populated-place objects over tiny administrative nodes
            names = [n.get('value', '') for n in (item.get('name') or []) if isinstance(n, dict)]
            exact = any(_ascii_fold(nm) == q_fold for nm in names)
            has_pop = bool(item.get('population'))
            score = (2 if exact else 0) + (1 if has_pop else 0)
            candidates.append((score, lat_f, lon_f, item.get('id', ''), names[0] if names else qname))

        if candidates:
            candidates.sort(key=lambda c: -c[0])
            _, lat_f, lon_f, gov_id, disp = candidates[0]
            return {
                'lat': round(lat_f, 6),
                'lng': round(lon_f, 6),
                'precision': PlacePrecision.VILLAGE,
                'source': 'gov',
                'gov_id': str(gov_id),
                'display_name': disp,
            }
    return None


def _nominatim_query(query_str, timeout=12):
    url = 'https://nominatim.openstreetmap.org/search?' + urlencode({
        'q': query_str,
        'format': 'json',
        'limit': 3,
        'addressdetails': 0,
    })
    try:
        items = _http_get_json(url, timeout=timeout)
    except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError):
        return None
    if isinstance(items, list) and items:
        return items
    return None


def geocode_via_nominatim(raw_location, locality, county, region, country, *, rate_limit_sec=1.05, timeout=12):
    """Query OSM Nominatim with progressive precision fallback."""
    bbox = _pick_region_bbox(raw_location, county, region, country)
    # Build ordered (query_string, precision) fallback ladder
    attempts = []
    seen_q = set()

    def add_attempt(parts, precision):
        q = ', '.join(p for p in parts if p)
        if q and q.lower() not in seen_q:
            seen_q.add(q.lower())
            attempts.append((q, precision))

    # Map historical German province hints for modern OSM lookup
    osm_country = country
    raw_low = _ascii_fold(raw_location)
    if any(k in raw_low for k in ('westpreussen', 'west prussia', 'westpr', 'ostpreussen', 'east prussia', 'rosenberg', 'elbing', 'marienwerder', 'danzig')):
        osm_country = 'Poland'
    elif any(k in raw_low for k in ('elsass', 'alsace', 'bas-rhin', 'haut-rhin')):
        osm_country = 'France'

    if locality:
        if county and region and osm_country:
            add_attempt([locality, county, region, osm_country], PlacePrecision.VILLAGE)
        if region and osm_country:
            add_attempt([locality, region, osm_country], PlacePrecision.VILLAGE)
        if osm_country:
            add_attempt([locality, osm_country], PlacePrecision.VILLAGE)
        add_attempt([raw_location], PlacePrecision.VILLAGE)
    if county and region and osm_country:
        add_attempt([f'{county} County' if osm_country == 'United States' else county, region, osm_country], PlacePrecision.COUNTY)
    if region and osm_country:
        add_attempt([region, osm_country], PlacePrecision.REGION)
    elif country:
        add_attempt([country], PlacePrecision.COUNTRY)

    for idx, (q, prec) in enumerate(attempts):
        if idx > 0 and rate_limit_sec > 0:
            time.sleep(rate_limit_sec)
        items = _nominatim_query(q, timeout=timeout)
        if not items:
            continue
        # Prefer first result falling inside expected region bbox
        chosen = None
        for it in items:
            try:
                lat_f, lon_f = float(it['lat']), float(it['lon'])
            except (KeyError, TypeError, ValueError):
                continue
            if _in_bbox(lat_f, lon_f, bbox):
                chosen = (lat_f, lon_f, it.get('display_name', q))
                break
        if chosen is None and bbox is None:
            try:
                chosen = (float(items[0]['lat']), float(items[0]['lon']), items[0].get('display_name', q))
            except (KeyError, TypeError, ValueError):
                chosen = None
        if chosen:
            return {
                'lat': round(chosen[0], 6),
                'lng': round(chosen[1], 6),
                'precision': prec,
                'source': 'nominatim',
                'gov_id': '',
                'display_name': chosen[2][:240],
                'query': q,
            }
    return None


def geocode_place_record(place, *, provider='auto', rate_limit_sec=1.05):
    """Geocode a single `Place` using GOV (European historical) + Nominatim fallback."""
    use_gov = provider in ('auto', 'gov') and bool(place.locality) and (
        place.country in GOV_PREFERRED_COUNTRIES
        or any(k in _ascii_fold(place.name) for k in ('elsass', 'alsace', 'pfalz', 'preussen', 'prussia', 'deutschland', 'germany', 'baden', 'bayern'))
    )
    if use_gov:
        res = geocode_via_gov(
            place.locality,
            county=place.county,
            region=place.region,
            country=place.country,
            raw_location=place.name,
        )
        if res:
            return res
        if provider == 'gov':
            return None

    if provider in ('auto', 'nominatim'):
        return geocode_via_nominatim(
            place.name,
            place.locality,
            place.county,
            place.region,
            place.country,
            rate_limit_sec=rate_limit_sec,
        )
    return None


# ---------------------------------------------------------------------------
# Haversine Distance & Nearby Places
# ---------------------------------------------------------------------------

def haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance in kilometers between two WGS84 coordinates."""
    r = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2.0) ** 2
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def find_nearby_places(target_place, candidate_places, *, radius_km=35.0, limit=12):
    """Return nearest geocoded places in the same tree within `radius_km`, sorted closest-first."""
    if not target_place or not target_place.has_coords:
        return []
    nearby = []
    seen_coords = set()
    for p in candidate_places:
        if p.id == target_place.id or not p.has_coords:
            continue
        dist_km = haversine_km(target_place.latitude, target_place.longitude, p.latitude, p.longitude)
        if dist_km < 0.25 or dist_km > radius_km:
            continue
        # Collapse identical coordinates (e.g. two spelling entries at same spot)
        coord_key = (round(p.latitude, 3), round(p.longitude, 3))
        if coord_key in seen_coords:
            continue
        seen_coords.add(coord_key)
        nearby.append({
            'place': p,
            'distance_km': round(dist_km, 1),
            'distance_mi': round(dist_km * 0.621371, 1),
        })
    nearby.sort(key=lambda item: (item['distance_km'], item['place'].name))
    return nearby[:limit]
