import re
import unicodedata
from collections import Counter, defaultdict

from trees.geo import (
    code_to_country,
    country_to_code,
    get_birth_locations_for_people,
    normalize_birth_country,
    sync_exclusive_country_group,
)


# Countries treated as immigration destinations (not ancestral surname origins)
# during Tier 2 genealogical birth-country fallback.
_NEW_WORLD_COUNTRIES = frozenset({
    'United States',
    'Canada',
    'Australia',
    'New Zealand',
})

_UNKNOWN_SURNAME_TOKENS = frozenset({
    '',
    '?',
    'unknown',
    'unk',
    'nn',
    'n.n.',
    'none',
    'mrs',
})

# Tier 1: Default surname -> 3-letter country code overrides (case/diacritic-insensitive).
# Country codes match COUNTRY_LOB_CODES in trees/geo.py ('ger', 'eng', 'swi', 'sco', 'ire', 'fra', etc.).
# Kept empty in open-source core; pass tree-specific overrides via `sync_surname_origin_tags(..., overrides=...)`
# or via an ImportPlugin's `get_surname_origin_overrides()` hook.
SURNAME_ORIGIN_OVERRIDES = {}


def normalize_surname(family_name):
    """Normalize a family name for dictionary lookup and grouping."""
    if not family_name:
        return ''
    raw = str(family_name).strip()
    if not raw:
        return ''
    # Drop parenthetical annotations like "(maiden)" or "(?)"
    raw = re.sub(r'\([^)]*\)', ' ', raw)
    raw = raw.replace('ß', 'ss').replace('ẞ', 'ss')
    # Strip diacritics (ä -> a, ö -> o, ü -> u, é -> e, etc.)
    folded = unicodedata.normalize('NFKD', raw)
    folded = ''.join(ch for ch in folded if not unicodedata.combining(ch))
    folded = folded.lower()
    # Keep letters, spaces, and hyphens
    folded = re.sub(r'[^a-z\s-]', ' ', folded)
    folded = re.sub(r'\s+', ' ', folded).strip(' -')
    if folded in _UNKNOWN_SURNAME_TOKENS:
        return ''
    return folded


def _normalize_country_code(val):
    if not val:
        return None
    raw = str(val).strip()
    if not raw:
        return None
    low = raw.lower()
    # Already a known 3-letter code or short code
    if len(low) <= 4 and low.isalpha():
        return low
    return country_to_code(raw)


def _build_normalized_overrides(overrides):
    normalized = {}
    for key, val in overrides.items():
        norm_key = normalize_surname(key)
        code = _normalize_country_code(val)
        if not norm_key or not code:
            continue
        normalized[norm_key] = code
        collapsed = norm_key.replace(' ', '').replace('-', '')
        if collapsed and collapsed not in normalized:
            normalized[collapsed] = code
    return normalized


_NORMALIZED_DEFAULT_OVERRIDES = _build_normalized_overrides(SURNAME_ORIGIN_OVERRIDES)


def origin_country_to_sur_tag_name(country_or_code):
    code = _normalize_country_code(country_or_code)
    if not code:
        return None
    return f'sur::{code}'


def _extract_birth_year(person):
    if person.birth_date:
        return person.birth_date.year
    if person.year_range:
        match = re.match(r'^(\d{4})', str(person.year_range).strip())
        if match:
            return int(match.group(1))
    return 9999


def build_surname_birth_country_fallback(people, birth_locations, extra_geo_region_rules=None):
    """Map normalized surnames to the earliest non-New-World birth country code seen in the tree."""
    candidates_by_surname = defaultdict(list)
    for person in people:
        norm = normalize_surname(person.family_name)
        if not norm:
            continue
        loc = birth_locations.get(person.id)
        if not loc:
            continue
        country = normalize_birth_country(loc, extra_region_rules=extra_geo_region_rules)
        if not country or country in _NEW_WORLD_COUNTRIES:
            continue
        code = country_to_code(country)
        if not code:
            continue
        year = _extract_birth_year(person)
        candidates_by_surname[norm].append((year, code))
        collapsed = norm.replace(' ', '').replace('-', '')
        if collapsed and collapsed != norm:
            candidates_by_surname[collapsed].append((year, code))

    fallback = {}
    for norm, items in candidates_by_surname.items():
        min_year = min(y for y, _ in items)
        earliest_codes = Counter(c for y, c in items if y == min_year)
        # Prefer highest count at earliest year, then alphabetical for determinism
        best_code = sorted(earliest_codes.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        fallback[norm] = best_code
    return fallback


def classify_surname_origin(family_name, fallback_by_surname=None, overrides=None):
    """Classify a surname to a 3-letter country code using Tier 1 overrides, then Tier 2 fallback."""
    norm = normalize_surname(family_name)
    if not norm:
        return None

    override_map = (
        _NORMALIZED_DEFAULT_OVERRIDES
        if overrides is None
        else _build_normalized_overrides(overrides)
    )
    collapsed = norm.replace(' ', '').replace('-', '')

    # Tier 1: Explicit override map
    if norm in override_map:
        return override_map[norm]
    if collapsed in override_map:
        return override_map[collapsed]
    parts = [p for p in re.split(r'[\s-]+', norm) if p]
    if len(parts) > 1:
        for part in parts:
            if part in override_map:
                return override_map[part]

    # Tier 2: Earliest non-New-World birth country code for this surname in the tree
    if fallback_by_surname:
        if norm in fallback_by_surname:
            return _normalize_country_code(fallback_by_surname[norm])
        if collapsed in fallback_by_surname:
            return _normalize_country_code(fallback_by_surname[collapsed])

    return None


def sync_surname_origin_tags(tree, overrides=None, extra_geo_region_rules=None):
    """Create/attach idempotent `sur::*` TagGroup, Tag, and TagMembership records for all people in `tree`."""
    from trees.models import Person, TagGroup

    group, _ = TagGroup.objects.get_or_create(
        tree=tree,
        slug='surname-origin',
        defaults={
            'name': 'Origin of Surname',
            'prefix': 'sur',
            'is_exclusive': True,
            'sort_order': 200,
        },
    )

    people = list(
        Person.objects.filter(tree=tree).only('id', 'family_name', 'birth_date', 'year_range')
    )
    birth_locations = get_birth_locations_for_people([p.id for p in people])
    fallback_by_surname = build_surname_birth_country_fallback(
        people,
        birth_locations,
        extra_geo_region_rules=extra_geo_region_rules,
    )

    person_country_map = {}
    unclassified_counts = Counter()
    display_surname_by_norm = {}
    unclassified_people = 0

    for person in people:
        norm = normalize_surname(person.family_name)
        if not norm:
            continue
        code = classify_surname_origin(
            person.family_name,
            fallback_by_surname=fallback_by_surname,
            overrides=overrides,
        )
        if code:
            person_country_map[person.id] = code_to_country(code)
        else:
            unclassified_people += 1
            unclassified_counts[norm] += 1
            display_surname_by_norm.setdefault(norm, (person.family_name or '').strip())

    result = sync_exclusive_country_group(tree, group, person_country_map)
    unclassified_surnames = [
        (display_surname_by_norm[norm], count)
        for norm, count in sorted(unclassified_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    result['classified_people'] = len(person_country_map)
    result['unclassified_people'] = unclassified_people
    result['unclassified_surnames'] = unclassified_surnames
    return result
