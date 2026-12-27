from collections import defaultdict

from django.db import transaction
from django.utils.text import slugify


_US_STATES = {
    'alabama', 'alaska', 'arizona', 'arkansas', 'california', 'colorado', 'connecticut',
    'delaware', 'district of columbia', 'florida', 'georgia', 'hawaii', 'idaho', 'illinois',
    'indiana', 'iowa', 'kansas', 'kentucky', 'louisiana', 'maine', 'maryland', 'massachusetts',
    'michigan', 'minnesota', 'mississippi', 'missouri', 'montana', 'nebraska', 'nevada',
    'new hampshire', 'new jersey', 'new mexico', 'new york', 'north carolina', 'north dakota',
    'ohio', 'oklahoma', 'oregon', 'pennsylvania', 'rhode island', 'south carolina',
    'south dakota', 'tennessee', 'texas', 'utah', 'vermont', 'virginia', 'washington',
    'west virginia', 'west virgina', 'wisconsin', 'wyoming',
    # Common 2-letter abbreviations that appear standalone as trailing tokens
    'ct', 'wv', 'pa', 'ny', 'oh', 'va', 'md', 'ma', 'il', 'mn', 'ia', 'vt', 'nj', 'de',
    'in', 'mi', 'wi', 'ca', 'tx', 'fl', 'nc', 'sc', 'tn', 'ky', 'mo', 'ks', 'ne', 'nd', 'sd',
}

_GERMANY_REGION_MARKERS = (
    'alsace', 'elsaß', 'elsass', 'bas-rhin', 'haut-rhin',
    'westpreußen', 'westpreussen', 'west preussen', 'west prussia', 'westpr',
    'ostpreußen', 'ostpreussen', 'east prussia', 'ostpr',
    'königsberg', 'konigsberg',
)

_GERMANY_TOKENS = {
    'germany', 'deutschland', 'deutschlan', 'allemagne', 'federal republic of germany',
    'preußen', 'preussen', 'prussia', 'bavaria', 'bayern', 'bavaria / bayern',
    'baden', 'württemberg', 'wurttemberg', 'hesse', 'hessen', 'hesse-darmstadt',
    'pfalz', 'palatinate', 'rheinland-pfalz', 'rhineland-palatinate', 'saarland',
    'saxony', 'sachsen', 'silesia', 'schlesien', 'pomerania', 'pommern',
    'hanover', 'hannover', 'westphalia', 'westfalen', 'brandenburg',
    'mecklenburg', 'thuringia', 'thüringen', 'swabia', 'schwaben',
    'alsace-lorraine', 'alsace germany',
}

_COUNTRY_ALIASES = {
    'usa': 'United States',
    'u.s.a.': 'United States',
    'u.s.': 'United States',
    'us': 'United States',
    'united states': 'United States',
    'united states of america': 'United States',
    'colonial america': 'United States',
    'american colonies': 'United States',
    'england': 'England',
    'wales': 'England',
    'united kingdom': 'England',
    'great britain': 'England',
    'uk': 'England',
    'scotland': 'Scotland',
    'ireland': 'Ireland',
    'ir': 'Ireland',
    'éire': 'Ireland',
    'eire': 'Ireland',
    'switzerland': 'Switzerland',
    'schweiz': 'Switzerland',
    'suisse': 'Switzerland',
    'france': 'France',
    'canada': 'Canada',
    'belgium': 'Belgium',
    'belgien': 'Belgium',
    'belgique': 'Belgium',
    'poland': 'Poland',
    'polen': 'Poland',
    'polska': 'Poland',
    'austria': 'Austria',
    'österreich': 'Austria',
    'osterreich': 'Austria',
    'austria-hungary': 'Austria',
    'austria- hungary': 'Austria',
    'hungary': 'Hungary',
    'ungarn': 'Hungary',
    'netherlands': 'Netherlands',
    'the netherlands': 'Netherlands',
    'holland': 'Netherlands',
    'sweden': 'Sweden',
    'norway': 'Norway',
    'denmark': 'Denmark',
    'italy': 'Italy',
    'spain': 'Spain',
    'portugal': 'Portugal',
    'czech republic': 'Czech Republic',
    'czechia': 'Czech Republic',
    'bohemia': 'Czech Republic',
    'slovakia': 'Slovakia',
    'russia': 'Russia',
    'ukraine': 'Ukraine',
    'luxembourg': 'Luxembourg',
    'australia': 'Australia',
    'new zealand': 'New Zealand',
    'mexico': 'Mexico',
}

# Intuitive English 3-letter codes for country-scoped tags (`lob::*`, `sur::*`)
COUNTRY_LOB_CODES = {
    'Germany': 'ger',
    'United States': 'usa',
    'England': 'eng',
    'Switzerland': 'swi',
    'Scotland': 'sco',
    'Ireland': 'ire',
    'France': 'fra',
    'Canada': 'can',
    'Hungary': 'hun',
    'Austria': 'aut',
    'Belgium': 'bel',
    'Poland': 'pol',
    'Netherlands': 'net',
    'Sweden': 'swe',
    'Norway': 'nor',
    'Denmark': 'den',
    'Italy': 'ita',
    'Spain': 'spa',
    'Portugal': 'por',
    'Czech Republic': 'cze',
    'Slovakia': 'svk',
    'Russia': 'rus',
    'Ukraine': 'ukr',
    'Luxembourg': 'lux',
    'Australia': 'aus',
    'New Zealand': 'nzl',
    'Mexico': 'mex',
}

CODE_TO_COUNTRY = {code: country for country, code in COUNTRY_LOB_CODES.items()}


def normalize_birth_country(location, extra_region_rules=None):
    """Normalize a free-text birth/baptism place string to a canonical country name.

    `extra_region_rules` is an optional `{canonical_country: (lowercase_marker, ...)}`
    mapping supplied by user importer plugins for village/county-level overrides.
    """
    if not location:
        return None
    raw = str(location).strip().strip('?').strip()
    if not raw:
        return None
    low = raw.lower()

    # 1. User-supplied plugin region/village rules take highest priority
    if extra_region_rules:
        for country_name, markers in extra_region_rules.items():
            for marker in markers:
                if marker and marker.lower() in low:
                    return country_name

    # 2. Alsace & East/West Prussia always count as Germany (even if followed by France/Poland)
    for marker in _GERMANY_REGION_MARKERS:
        if marker in low:
            return 'Germany'

    # 3. Inspect comma-separated tokens from most general (right) to most specific (left)
    parts = [p.strip().strip('?').strip() for p in raw.split(',') if p.strip().strip('?').strip()]
    if not parts:
        return None

    for part in reversed(parts):
        pl = part.lower()
        if pl in _GERMANY_TOKENS:
            return 'Germany'
        if pl in _COUNTRY_ALIASES:
            return _COUNTRY_ALIASES[pl]
        if pl in _US_STATES:
            return 'United States'

    # 4. Partial-phrase fallback on trailing token
    last_low = parts[-1].lower()
    if 'germany' in last_low or 'deutschland' in last_low or 'prussia' in last_low or 'preuß' in last_low:
        return 'Germany'
    if 'england' in last_low or 'wales' in last_low:
        return 'England'
    if 'united states' in last_low or 'usa' in last_low:
        return 'United States'

    return parts[-1].title() if parts[-1].isupper() else parts[-1]


def country_to_code(country):
    if not country:
        return None
    code = COUNTRY_LOB_CODES.get(country)
    if not code:
        cleaned = slugify(country).replace('-', '')
        if not cleaned:
            return None
        code = cleaned[:3]
    return code


def code_to_country(code):
    if not code:
        return None
    raw = str(code).strip()
    if not raw:
        return None
    low = raw.lower()
    if low in CODE_TO_COUNTRY:
        return CODE_TO_COUNTRY[low]
    if raw in COUNTRY_LOB_CODES:
        return raw
    return raw.title()


def birth_country_to_lob_tag_name(country):
    code = country_to_code(country)
    if not code:
        return None
    return f'lob::{code}'


def get_birth_locations_for_people(person_ids):
    """Return {person_id: location} preferring primary birth location, falling back to baptism."""
    from trees.models import Event

    if not person_ids:
        return {}
    birth_loc = {}
    baptism_loc = {}
    loc_events = Event.objects.filter(
        person_id__in=person_ids,
        event_type_code__in=('birth', 'baptism'),
    ).exclude(
        location__isnull=True,
    ).exclude(
        location='',
    ).order_by('priority', 'id').values('person_id', 'event_type_code', 'location')

    for evt in loc_events:
        pid = evt['person_id']
        if evt['event_type_code'] == 'birth':
            if pid not in birth_loc:
                birth_loc[pid] = evt['location']
        elif pid not in baptism_loc:
            baptism_loc[pid] = evt['location']

    result = {}
    for pid in person_ids:
        loc = birth_loc.get(pid) or baptism_loc.get(pid)
        if loc:
            result[pid] = loc
    return result


def sync_exclusive_country_group(tree, group, person_country_map):
    """Idempotently sync an exclusive country-coded TagGroup (e.g. `lob::*`, `sur::*`) for `tree`."""
    from trees.models import Tag, TagMembership

    people_by_code = defaultdict(list)
    label_by_code = {}
    for pid, country in person_country_map.items():
        code = country_to_code(country)
        if code:
            people_by_code[code].append(pid)
            label_by_code.setdefault(code, country)

    tags_created = 0
    memberships_created = 0
    memberships_removed = 0
    counts_by_tag = {}

    with transaction.atomic():
        tag_by_code = {}
        for code in sorted(people_by_code.keys()):
            tag_name = group.format_tag_name(code)
            slug = group.format_tag_slug(code)
            label = label_by_code[code]
            atid = f'@{tag_name.upper()}@'[:20]
            tag, created = Tag.objects.get_or_create(
                tree=tree,
                slug=slug,
                defaults={
                    'group': group,
                    'atid': atid,
                    'name': tag_name,
                    'label': label,
                },
            )
            if created:
                tag.clean()
                tags_created += 1
            else:
                dirty_fields = []
                if tag.group_id != group.id:
                    tag.group = group
                    dirty_fields.append('group')
                if tag.name != tag_name:
                    tag.name = tag_name
                    dirty_fields.append('name')
                if tag.label != label:
                    tag.label = label
                    dirty_fields.append('label')
                if dirty_fields:
                    tag.clean()
                    tag.save(update_fields=dirty_fields)
            tag_by_code[code] = tag

        desired_tag_by_person = {}
        for code, pids in sorted(people_by_code.items()):
            tag = tag_by_code[code]
            counts_by_tag[tag.name] = len(pids)
            for pid in pids:
                desired_tag_by_person[pid] = tag.id

        existing_memberships = list(
            TagMembership.objects.filter(
                tag__group_id=group.id,
                person_id__in=desired_tag_by_person.keys(),
            ).values_list('id', 'person_id', 'tag_id')
        )

        stale_ids = []
        existing_pairs = set()
        for mem_id, pid, tid in existing_memberships:
            if group.is_exclusive and desired_tag_by_person.get(pid) != tid:
                stale_ids.append(mem_id)
            else:
                existing_pairs.add((pid, tid))

        if stale_ids:
            memberships_removed, _ = TagMembership.objects.filter(id__in=stale_ids).delete()

        to_create = []
        for pid, tid in desired_tag_by_person.items():
            if (pid, tid) not in existing_pairs:
                to_create.append(TagMembership(person_id=pid, tag_id=tid))
                existing_pairs.add((pid, tid))

        if to_create:
            TagMembership.objects.bulk_create(to_create)
            memberships_created = len(to_create)

    return {
        'group': group,
        'tags_created': tags_created,
        'memberships_created': memberships_created,
        'memberships_removed': memberships_removed,
        'counts_by_tag': counts_by_tag,
    }


def sync_land_of_birth_tags(tree, extra_region_rules=None):
    """Create/attach idempotent `lob::*` TagGroup, Tag, and TagMembership records for all people in `tree`."""
    from trees.models import Person, TagGroup

    group, _ = TagGroup.objects.get_or_create(
        tree=tree,
        slug='land-of-birth',
        defaults={
            'name': 'Land of Birth',
            'prefix': 'lob',
            'is_exclusive': True,
            'sort_order': 100,
        },
    )

    person_ids = list(Person.objects.filter(tree=tree).values_list('id', flat=True))
    locations = get_birth_locations_for_people(person_ids)

    person_country_map = {}
    for pid, loc in locations.items():
        country = normalize_birth_country(loc, extra_region_rules=extra_region_rules)
        if country:
            person_country_map[pid] = country

    return sync_exclusive_country_group(tree, group, person_country_map)
