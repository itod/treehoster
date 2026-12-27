"""Pure-Python data builders for TreeHoster's interactive tree & subtree visualizations.

Powers:
  1. Interactive Hourglass / Pedigree Chart (`build_hourglass_data`)
  2. Descendant Tree / Collapsible Dropline Chart (`build_descendants_data`)
  3. Generational Lifespan Timeline (`build_timeline_data`)
  4. Pedigree Completeness & Collapse ("Implex") Matrix (`build_completeness_data`)

All builders batch-fetch in O(1) queries, honor `can_view_private` visibility rules,
and emit JSON-serializable dicts consumed via Django's `json_script` template tag.
"""

from collections import Counter, defaultdict, deque
import datetime
import re
import unicodedata

from django.conf import settings
from django.db.models import Q
from django.urls import reverse
from django.utils.text import slugify
from django.utils.translation import gettext as _

from .geocoding import canonical_place_key, find_nearby_places
from .models import (
    Citation,
    CitationImage,
    Event,
    EventCitation,
    FamilyMembership,
    MapBasemap,
    Person,
    PersonCitation,
    Place,
    Tag,
    TagGroup,
    TagMembership,
    Transcription,
    Visibility,
    Website,
)


YEAR_RE = re.compile(r'\b(1[0-9]{3}|20[0-9]{2})\b')


def format_years(year_range):
    if not year_range:
        return ''
    raw = str(year_range).strip()
    if '-' not in raw:
        return '' if raw == '?' else raw
    birth_part, death_part = [p.strip() for p in raw.split('-', 1)]
    has_birth = bool(birth_part and birth_part != '?')
    has_death = bool(death_part and death_part != '?')
    if has_birth and has_death:
        return f'{birth_part}–{death_part}'
    if has_birth:
        return f'b. {birth_part}'
    if has_death:
        return f'd. {death_part}'
    return ''


def _parse_year_pair(person):
    """Return (birth_year, death_year) as ints or None."""
    b_yr = person.birth_date.year if person.birth_date else None
    d_yr = person.death_date.year if person.death_date else None
    raw = str(person.year_range or '').strip()
    if '-' in raw:
        b_str, d_str = [p.strip() for p in raw.split('-', 1)]
        if b_yr is None and re.fullmatch(r'\d{4}', b_str):
            b_yr = int(b_str)
        if d_yr is None and re.fullmatch(r'\d{4}', d_str):
            d_yr = int(d_str)
    return b_yr, d_yr


def _extract_event_year(evt):
    if evt.date:
        return evt.date.year
    if evt.date_text:
        m = YEAR_RE.search(str(evt.date_text))
        if m:
            return int(m.group(1))
    return None


def _quadrant_from_index(index):
    """Return quadrant 0..3 for an Ahnentafel index >= 2 (or -1 for root index 1)."""
    if not index or index <= 1:
        return -1
    if index == 2:
        return 0
    if index == 3:
        return 2
    idx = int(index)
    while idx >= 8:
        idx >>= 1
    return idx - 4  # 4->0 (PGF), 5->1 (PGM), 6->2 (MGF), 7->3 (MGM)


def _serialize_tag_metadata(tree, person_ids):
    """Batch-load TagGroups, Tags, and TagMemberships for `person_ids` in `tree`."""
    tree_tag_groups = list(TagGroup.objects.filter(tree=tree).order_by('sort_order', 'name'))
    tree_tags = list(Tag.objects.select_related('group').filter(tree=tree).order_by('name'))
    tag_ids_by_person = defaultdict(list)
    if person_ids and tree_tags:
        for pid, tid in TagMembership.objects.filter(
            person_id__in=person_ids,
            tag__tree=tree,
        ).values_list('person_id', 'tag_id'):
            tag_ids_by_person[pid].append(tid)

    groups_payload = [
        {
            'id': g.id,
            'name': g.name,
            'slug': g.slug,
            'prefix': g.prefix or '',
            'is_exclusive': bool(g.is_exclusive),
            'url': g.get_fan_url(),
        }
        for g in tree_tag_groups
    ]
    tags_payload = [
        {
            'id': t.id,
            'name': t.name,
            'label': t.display_label,
            'slug': t.slug,
            'group_id': t.group_id,
            'url': t.get_absolute_url(),
        }
        for t in tree_tags
    ]
    return groups_payload, tags_payload, tag_ids_by_person


def _serialize_person(person, can_view_private, tag_ids=None):
    is_private = (not can_view_private) and (person.visibility == Visibility.PRIVATE)
    if is_private:
        return {
            'id': None,
            'given': '',
            'family': '',
            'name': str(_('Private')),
            'years': '',
            'gender': 'unknown',
            'tag_ids': [],
            'url': None,
            'fan_url': None,
            'hourglass_url': None,
            'descendants_url': None,
            'timeline_url': None,
            'completeness_url': None,
            'evidence_url': None,
            'private': True,
        }
    parts = [p.strip() for p in (person.given_name, person.family_name, person.suffix) if p and p.strip()]
    full_name = ' '.join(parts) or str(_('Unknown'))
    return {
        'id': person.id,
        'given': (person.given_name or '').strip(),
        'family': (person.family_name or '').strip(),
        'name': full_name,
        'years': format_years(person.year_range),
        'gender': person.gender_code,
        'tag_ids': list(tag_ids) if tag_ids else [],
        'url': person.get_absolute_url(),
        'fan_url': person.get_fan_url(),
        'hourglass_url': person.get_hourglass_url(),
        'descendants_url': person.get_descendants_url(),
        'timeline_url': person.get_timeline_url(),
        'completeness_url': person.get_completeness_url(),
        'evidence_url': person.get_evidence_url(),
        'private': False,
    }


def _load_tree_graph_with_people(tree):
    """Load all people, parent/child family edges, and marriage years for `tree` in 3 queries."""
    people_by_id = {
        p.id: p
        for p in Person.objects.filter(tree=tree).only(
            'id', 'tree_id', 'given_name', 'family_name', 'suffix',
            'year_range', 'birth_date', 'death_date', 'gender_code',
            'status_code', 'visibility',
        )
    }

    parents_by_family = defaultdict(dict)        # fam_id -> {'father': pid, 'mother': pid}
    children_by_family = defaultdict(list)       # fam_id -> [child_pid, ...]
    bio_family_by_child = {}                     # child_pid -> fam_id (biological primary)
    families_by_parent = defaultdict(list)       # parent_pid -> [fam_id, ...]

    memberships = FamilyMembership.objects.filter(
        person__tree_id=tree.id,
        family_id__isnull=False,
    ).order_by('priority', 'id').values_list(
        'family_id', 'person_id', 'role_code', 'relationship_type_code'
    )

    seen_fam_parent = set()
    seen_fam_child = set()
    for fam_id, pid, role_code, rel_type in memberships:
        if pid not in people_by_id:
            continue
        if role_code in ('father', 'mother'):
            parents_by_family[fam_id][role_code] = pid
            if (pid, fam_id) not in seen_fam_parent:
                seen_fam_parent.add((pid, fam_id))
                families_by_parent[pid].append(fam_id)
        elif role_code == 'child':
            if (fam_id, pid) not in seen_fam_child:
                seen_fam_child.add((fam_id, pid))
                children_by_family[fam_id].append(pid)
            if rel_type == 'biological' and pid not in bio_family_by_child:
                bio_family_by_child[pid] = fam_id

    # Sort children inside each family chronologically by birth_year then id
    def _birth_sort_key(pid):
        b_yr, _ = _parse_year_pair(people_by_id[pid])
        return (b_yr if b_yr is not None else 9999, pid)

    for fam_id, c_list in children_by_family.items():
        c_list.sort(key=_birth_sort_key)

    # Marriage years by family_id
    marriage_year_by_family = {}
    for fam_id, dt, dt_txt in Event.objects.filter(
        tree=tree,
        family_id__isnull=False,
        event_type_code='marriage',
    ).values_list('family_id', 'date', 'date_text'):
        yr = dt.year if dt else None
        if yr is None and dt_txt:
            m = YEAR_RE.search(str(dt_txt))
            if m:
                yr = int(m.group(1))
        if yr is not None and fam_id not in marriage_year_by_family:
            marriage_year_by_family[fam_id] = yr

    # Order each parent's families by marriage year, then earliest child birth year
    for pid, fam_ids in families_by_parent.items():
        def _fam_sort_key(fid):
            myr = marriage_year_by_family.get(fid)
            if myr is not None:
                return (myr, fid)
            kids = children_by_family.get(fid) or []
            if kids:
                kyr, _ = _parse_year_pair(people_by_id[kids[0]])
                if kyr is not None:
                    return (kyr, fid)
            return (9999, fid)
        fam_ids.sort(key=_fam_sort_key)

    return {
        'people_by_id': people_by_id,
        'parents_by_family': parents_by_family,
        'children_by_family': children_by_family,
        'bio_family_by_child': bio_family_by_child,
        'families_by_parent': families_by_parent,
        'marriage_year_by_family': marriage_year_by_family,
    }


def _count_visible_descendants(pid, graph, can_view_private):
    people_by_id = graph['people_by_id']
    families_by_parent = graph['families_by_parent']
    children_by_family = graph['children_by_family']

    visited = {pid}
    queue = deque([pid])
    count = 0
    while queue:
        cur = queue.popleft()
        for fid in families_by_parent.get(cur, ()):
            for cid in children_by_family.get(fid, ()):
                if cid in visited:
                    continue
                visited.add(cid)
                child = people_by_id.get(cid)
                if child and (can_view_private or child.visibility != Visibility.PRIVATE):
                    count += 1
                    queue.append(cid)
    return count


def pick_default_descendant_root(tree, can_view_private, graph=None):
    """Choose the best default root for `tree/<id>/descendants/`.

    Uses `tree.root_person` if they have at least one visible descendant; otherwise
    (e.g. on an upstream-pruned showcase) selects the visible progenitor with the
    most descendants (tie-breaking by earliest birth year).
    """
    if graph is None:
        graph = _load_tree_graph_with_people(tree)
    people_by_id = graph['people_by_id']

    for preferred_id in (tree.root_person_id, tree.me_person_id):
        if not preferred_id or preferred_id not in people_by_id:
            continue
        pref = people_by_id[preferred_id]
        if not can_view_private and pref.visibility == Visibility.PRIVATE:
            continue
        if _count_visible_descendants(pref.id, graph, can_view_private) > 0:
            return pref

    # Otherwise pick the visible progenitor with the largest descendant count
    best_person = None
    best_key = None
    for pid, person in people_by_id.items():
        if not can_view_private and person.visibility == Visibility.PRIVATE:
            continue
        # Only consider people who have at least one child
        has_child = any(graph['children_by_family'].get(fid) for fid in graph['families_by_parent'].get(pid, ()))
        if not has_child:
            continue
        desc_count = _count_visible_descendants(pid, graph, can_view_private)
        if desc_count <= 0:
            continue
        b_yr, _ = _parse_year_pair(person)
        # Prefer progenitors without parents in the tree (true roots), then max descendants, then earliest birth
        is_progenitor = 0 if pid not in graph['bio_family_by_child'] else 1
        # Male/female tie-break avoids picking two spouses inconsistently (prefer father/male first, lower id)
        gender_tie = 0 if person.gender_code == 'male' else 1
        sort_key = (-desc_count, is_progenitor, b_yr if b_yr is not None else 9999, gender_tie, pid)
        if best_key is None or sort_key < best_key:
            best_key = sort_key
            best_person = person

    if best_person is not None:
        return best_person

    if tree.root_person_id and tree.root_person_id in people_by_id:
        p = people_by_id[tree.root_person_id]
        if can_view_private or p.visibility != Visibility.PRIVATE:
            return p
    return None


# ---------------------------------------------------------------------------
# 1. Interactive Hourglass / Pedigree Chart
# ---------------------------------------------------------------------------

def build_hourglass_data(tree, focus_person, can_view_private, max_anc_gen=6, max_desc_gen=6):
    graph = _load_tree_graph_with_people(tree)
    people_by_id = graph['people_by_id']
    parents_by_family = graph['parents_by_family']
    children_by_family = graph['children_by_family']
    bio_family_by_child = graph['bio_family_by_child']
    families_by_parent = graph['families_by_parent']
    marriage_year_by_family = graph['marriage_year_by_family']

    referenced_ids = {focus_person.id}

    # Walk ancestors recursively (up to max_anc_gen)
    anc_seen_counts = defaultdict(int)
    max_anc_seen = 0

    def _collect_anc_ids(pid, level, path_ids):
        nonlocal max_anc_seen
        referenced_ids.add(pid)
        anc_seen_counts[pid] += 1
        if level > max_anc_seen:
            max_anc_seen = level
        if level >= max_anc_gen:
            return
        fam_id = bio_family_by_child.get(pid)
        if not fam_id:
            return
        p_map = parents_by_family.get(fam_id, {})
        for role in ('father', 'mother'):
            par_id = p_map.get(role)
            if par_id and par_id in people_by_id and par_id not in path_ids:
                _collect_anc_ids(par_id, level + 1, path_ids | {par_id})

    _collect_anc_ids(focus_person.id, 0, {focus_person.id})

    # Walk descendants recursively (up to max_desc_gen)
    max_desc_seen = 0

    def _collect_desc_ids(pid, level, path_ids):
        nonlocal max_desc_seen
        referenced_ids.add(pid)
        if level > max_desc_seen:
            max_desc_seen = level
        if level >= max_desc_gen:
            return
        for fam_id in families_by_parent.get(pid, ()):
            p_map = parents_by_family.get(fam_id, {})
            for spouse_id in p_map.values():
                if spouse_id != pid and spouse_id in people_by_id:
                    referenced_ids.add(spouse_id)
            for cid in children_by_family.get(fam_id, ()):
                if cid in people_by_id and cid not in path_ids:
                    _collect_desc_ids(cid, level + 1, path_ids | {cid})

    _collect_desc_ids(focus_person.id, 0, {focus_person.id})

    # Also collect siblings of focus_person (for quick context)
    sibling_ids = []
    focus_bio_fam = bio_family_by_child.get(focus_person.id)
    if focus_bio_fam:
        for cid in children_by_family.get(focus_bio_fam, ()):
            if cid != focus_person.id and cid in people_by_id:
                sibling_ids.append(cid)
                referenced_ids.add(cid)

    groups_payload, tags_payload, tag_ids_by_person = _serialize_tag_metadata(tree, referenced_ids)

    def _p_dict(pid):
        return _serialize_person(people_by_id[pid], can_view_private, tag_ids_by_person.get(pid))

    def _build_anc_node(pid, index, level, path_ids):
        node = _p_dict(pid)
        node['index'] = index
        node['level'] = level
        node['quadrant'] = _quadrant_from_index(index)
        node['is_repeat'] = anc_seen_counts[pid] > 1 and level > 0
        node['father'] = None
        node['mother'] = None
        if level < max_anc_gen:
            fam_id = bio_family_by_child.get(pid)
            if fam_id:
                p_map = parents_by_family.get(fam_id, {})
                fid = p_map.get('father')
                if fid and fid in people_by_id and fid not in path_ids:
                    node['father'] = _build_anc_node(fid, index * 2, level + 1, path_ids | {fid})
                mid = p_map.get('mother')
                if mid and mid in people_by_id and mid not in path_ids:
                    node['mother'] = _build_anc_node(mid, index * 2 + 1, level + 1, path_ids | {mid})
        return node

    def _build_desc_node(pid, level, path_ids):
        node = _p_dict(pid)
        node['level'] = level
        families_out = []
        if level < max_desc_gen:
            for fam_id in families_by_parent.get(pid, ()):
                p_map = parents_by_family.get(fam_id, {})
                spouse_id = next((sid for sid in p_map.values() if sid != pid and sid in people_by_id), None)
                kids_out = []
                for cid in children_by_family.get(fam_id, ()):
                    if cid in people_by_id and cid not in path_ids:
                        kids_out.append(_build_desc_node(cid, level + 1, path_ids | {cid}))
                if spouse_id is not None or kids_out:
                    families_out.append({
                        'family_id': fam_id,
                        'marriage_year': marriage_year_by_family.get(fam_id),
                        'spouse': _p_dict(spouse_id) if spouse_id is not None else None,
                        'children': kids_out,
                    })
        node['families'] = families_out
        return node

    anc_tree = _build_anc_node(focus_person.id, 1, 0, {focus_person.id})
    desc_tree = _build_desc_node(focus_person.id, 0, {focus_person.id})
    siblings_out = [_p_dict(sid) for sid in sibling_ids]
    focus_summary = _p_dict(focus_person.id)

    return {
        'tree': {
            'id': tree.id,
            'name': tree.name,
            'url': tree.get_absolute_url(),
        },
        'focus': focus_summary,
        'root_viz_url': tree.get_hourglass_url() if (tree.root_person_id or (can_view_private and tree.me_person_id)) else None,
        'is_root_person': bool(tree.root_person_id and focus_person.id == tree.root_person_id),
        'max_anc_gen': max_anc_seen,
        'max_desc_gen': max_desc_seen,
        'tag_groups': groups_payload,
        'tags': tags_payload,
        'ancestors': anc_tree,
        'descendants': desc_tree,
        'siblings': siblings_out,
    }


# ---------------------------------------------------------------------------
# 2. Descendant Tree / Collapsible Dropline Chart
# ---------------------------------------------------------------------------

def build_descendants_data(tree, progenitor, can_view_private, max_gen=12, graph=None):
    if graph is None:
        graph = _load_tree_graph_with_people(tree)
    people_by_id = graph['people_by_id']
    parents_by_family = graph['parents_by_family']
    children_by_family = graph['children_by_family']
    families_by_parent = graph['families_by_parent']
    marriage_year_by_family = graph['marriage_year_by_family']

    referenced_ids = {progenitor.id}
    max_gen_seen = 0
    unique_desc_ids = set()

    def _collect_ids(pid, level, path_ids):
        nonlocal max_gen_seen
        referenced_ids.add(pid)
        if level > 0:
            unique_desc_ids.add(pid)
        if level > max_gen_seen:
            max_gen_seen = level
        if level >= max_gen:
            return
        for fam_id in families_by_parent.get(pid, ()):
            p_map = parents_by_family.get(fam_id, {})
            for sid in p_map.values():
                if sid != pid and sid in people_by_id:
                    referenced_ids.add(sid)
            for cid in children_by_family.get(fam_id, ()):
                if cid in people_by_id and cid not in path_ids:
                    _collect_ids(cid, level + 1, path_ids | {cid})

    _collect_ids(progenitor.id, 0, {progenitor.id})
    groups_payload, tags_payload, tag_ids_by_person = _serialize_tag_metadata(tree, referenced_ids)

    def _p_dict(pid):
        return _serialize_person(people_by_id[pid], can_view_private, tag_ids_by_person.get(pid))

    def _build_node(pid, level, path_ids):
        node = _p_dict(pid)
        node['level'] = level
        families_out = []
        if level < max_gen:
            for fam_id in families_by_parent.get(pid, ()):
                p_map = parents_by_family.get(fam_id, {})
                spouse_id = next((sid for sid in p_map.values() if sid != pid and sid in people_by_id), None)
                kids_out = []
                for cid in children_by_family.get(fam_id, ()):
                    if cid in people_by_id and cid not in path_ids:
                        kids_out.append(_build_node(cid, level + 1, path_ids | {cid}))
                if spouse_id is not None or kids_out:
                    families_out.append({
                        'family_id': fam_id,
                        'marriage_year': marriage_year_by_family.get(fam_id),
                        'spouse': _p_dict(spouse_id) if spouse_id is not None else None,
                        'children': kids_out,
                    })
        node['families'] = families_out
        return node

    tree_root = _build_node(progenitor.id, 0, {progenitor.id})

    # Build top progenitor candidates for the instant Progenitor Switcher in the HUD
    candidates = []
    for pid, person in people_by_id.items():
        if not can_view_private and person.visibility == Visibility.PRIVATE:
            continue
        has_child = any(children_by_family.get(fid) for fid in families_by_parent.get(pid, ()))
        if not has_child:
            continue
        desc_cnt = _count_visible_descendants(pid, graph, can_view_private)
        if desc_cnt <= 0:
            continue
        b_yr, _ = _parse_year_pair(person)
        parts = [p.strip() for p in (person.given_name, person.family_name, person.suffix) if p and p.strip()]
        candidates.append((
            -desc_cnt,
            b_yr if b_yr is not None else 9999,
            pid,
            {
                'id': pid,
                'name': ' '.join(parts) or str(_('Unknown')),
                'years': format_years(person.year_range),
                'descendants_count': desc_cnt,
                'url': person.get_descendants_url(),
            },
        ))
    candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    progenitor_candidates = [item[3] for item in candidates[:60]]

    root_summary = _p_dict(progenitor.id)
    return {
        'tree': {
            'id': tree.id,
            'name': tree.name,
            'url': tree.get_absolute_url(),
        },
        'root': root_summary,
        'default_viz_url': tree.get_descendants_url(),
        'max_gen': max_gen_seen,
        'total_descendants': len(unique_desc_ids),
        'tag_groups': groups_payload,
        'tags': tags_payload,
        'tree_root': tree_root,
        'progenitor_candidates': progenitor_candidates,
    }


# ---------------------------------------------------------------------------
# 3. Generational Lifespan Timeline ("Gantt Chart of Lives")
# ---------------------------------------------------------------------------

TIMELINE_EVENT_TYPES = ('birth', 'baptism', 'marriage', 'departure', 'arrival', 'death', 'burial')


def _walk_ancestor_slots(focus_id, graph, max_gen=14):
    """Walk biological ancestors from `focus_id` returning {ahnentafel_index: (person, level)}.

    Preserves all pedigree-collapse duplicate slots (same person at multiple indices)
    while guarding against cycles along any single lineage path.
    """
    people_by_id = graph['people_by_id']
    bio_family_by_child = graph['bio_family_by_child']
    parents_by_family = graph['parents_by_family']

    slots = {}
    if focus_id not in people_by_id:
        return slots

    queue = deque([(focus_id, 1, 0, {focus_id})])
    while queue:
        pid, idx, lvl, path_ids = queue.popleft()
        if idx in slots:
            continue
        slots[idx] = (people_by_id[pid], lvl)
        if lvl >= max_gen:
            continue
        fam_id = bio_family_by_child.get(pid)
        if not fam_id:
            continue
        p_map = parents_by_family.get(fam_id, {})
        fid = p_map.get('father')
        if fid and fid in people_by_id and fid not in path_ids:
            queue.append((fid, idx * 2, lvl + 1, path_ids | {fid}))
        mid = p_map.get('mother')
        if mid and mid in people_by_id and mid not in path_ids:
            queue.append((mid, idx * 2 + 1, lvl + 1, path_ids | {mid}))
    return slots


def build_timeline_data(tree, focus_person, can_view_private, max_all_people=600):
    # 1. Collect ancestor levels & Ahnentafel indices for focus_person (if any)
    graph = _load_tree_graph_with_people(tree)
    ancestor_info = {}  # pid -> (min_level, min_index)
    if focus_person:
        for idx, (anc_person, lvl) in _walk_ancestor_slots(focus_person.id, graph).items():
            prev = ancestor_info.get(anc_person.id)
            if prev is None or lvl < prev[0] or (lvl == prev[0] and idx < prev[1]):
                ancestor_info[anc_person.id] = (lvl, idx)

    # 2. Fetch visible people in tree
    people_qs = Person.objects.filter(tree=tree).only(
        'id', 'tree_id', 'given_name', 'family_name', 'suffix',
        'year_range', 'birth_date', 'death_date', 'gender_code',
        'status_code', 'visibility',
    )
    if not can_view_private:
        people_qs = people_qs.exclude(visibility=Visibility.PRIVATE)
    visible_people = list(people_qs)
    visible_by_id = {p.id: p for p in visible_people}

    # 3. Batch-load key dated person events + family marriage events
    events_by_person = defaultdict(list)
    if visible_by_id:
        for evt in Event.objects.filter(
            tree=tree,
            person_id__in=visible_by_id.keys(),
            event_type_code__in=TIMELINE_EVENT_TYPES,
        ).only('person_id', 'event_type_code', 'date', 'date_text', 'location'):
            yr = _extract_event_year(evt)
            if yr is not None:
                events_by_person[evt.person_id].append({
                    'type': evt.event_type_code,
                    'year': yr,
                    'date_text': (evt.date_text or str(yr)).strip(),
                    'location': (evt.location or '').strip(),
                })

        # Family marriage events mapped to both parents
        parents_by_fam = defaultdict(list)
        for fid, pid in FamilyMembership.objects.filter(
            person_id__in=visible_by_id.keys(),
            family_id__isnull=False,
            role_code__in=('father', 'mother'),
        ).values_list('family_id', 'person_id'):
            parents_by_fam[fid].append(pid)

        if parents_by_fam:
            for evt in Event.objects.filter(
                tree=tree,
                family_id__in=parents_by_fam.keys(),
                event_type_code='marriage',
            ).only('family_id', 'event_type_code', 'date', 'date_text', 'location'):
                yr = _extract_event_year(evt)
                if yr is not None:
                    ev_dict = {
                        'type': 'marriage',
                        'year': yr,
                        'date_text': (evt.date_text or str(yr)).strip(),
                        'location': (evt.location or '').strip(),
                    }
                    for pid in parents_by_fam.get(evt.family_id, ()):
                        events_by_person[pid].append(ev_dict)

    current_year = datetime.date.today().year
    dated_rows = []
    undated_count = 0

    for person in visible_people:
        b_yr, d_yr = _parse_year_pair(person)
        p_events = events_by_person.get(person.id, [])
        p_events.sort(key=lambda e: e['year'])

        # Fill missing birth/death from baptism/burial events if available
        if b_yr is None:
            bap = next((e['year'] for e in p_events if e['type'] in ('birth', 'baptism')), None)
            if bap is not None:
                b_yr = bap
        if d_yr is None:
            bur = next((e['year'] for e in p_events if e['type'] in ('death', 'burial')), None)
            if bur is not None:
                d_yr = bur

        start_est = False
        end_est = False
        if b_yr is not None and d_yr is not None:
            start_yr, end_yr = b_yr, max(d_yr, b_yr)
        elif b_yr is not None:
            start_yr = b_yr
            end_yr = current_year if person.status_code == 'living' else min(b_yr + 65, current_year)
            end_est = True
        elif d_yr is not None:
            end_yr = d_yr
            start_yr = d_yr - 60
            start_est = True
        elif p_events:
            start_yr = p_events[0]['year'] - 20
            end_yr = min(p_events[-1]['year'] + 25, current_year)
            start_est = True
            end_est = True
        else:
            undated_count += 1
            continue

        anc = ancestor_info.get(person.id)
        dated_rows.append((
            0 if anc is not None else 1,
            start_yr,
            person.id,
            {
                'person': person,
                'birth_year': b_yr,
                'death_year': d_yr,
                'start_year': start_yr,
                'end_year': end_yr,
                'start_estimated': start_est,
                'end_estimated': end_est,
                'is_ancestor': anc is not None,
                'level': anc[0] if anc is not None else None,
                'index': anc[1] if anc is not None else None,
                'quadrant': _quadrant_from_index(anc[1]) if anc is not None else -1,
                'events': p_events,
            },
        ))

    # Always keep all dated direct ancestors, plus earliest dated relatives up to max_all_people
    dated_rows.sort(key=lambda r: (r[0], r[1], r[2]))
    anc_rows = [r for r in dated_rows if r[0] == 0]
    non_anc_rows = [r for r in dated_rows if r[0] == 1]
    remaining_budget = max(0, max_all_people - len(anc_rows))
    kept_rows = anc_rows + non_anc_rows[:remaining_budget]
    truncated_count = max(0, len(non_anc_rows) - remaining_budget)

    kept_ids = {r[3]['person'].id for r in kept_rows}
    if focus_person and focus_person.id in visible_by_id:
        kept_ids.add(focus_person.id)
    groups_payload, tags_payload, tag_ids_by_person = _serialize_tag_metadata(tree, kept_ids)

    people_payload = []
    min_year = None
    max_year = None
    for _, _, _, info in kept_rows:
        person = info['person']
        p_dict = _serialize_person(person, can_view_private, tag_ids_by_person.get(person.id))
        p_dict.update({
            'birth_year': info['birth_year'],
            'death_year': info['death_year'],
            'start_year': info['start_year'],
            'end_year': info['end_year'],
            'start_estimated': info['start_estimated'],
            'end_estimated': info['end_estimated'],
            'is_ancestor': info['is_ancestor'],
            'level': info['level'],
            'index': info['index'],
            'quadrant': info['quadrant'],
            'events': info['events'],
        })
        people_payload.append(p_dict)
        if min_year is None or info['start_year'] < min_year:
            min_year = info['start_year']
        if max_year is None or info['end_year'] > max_year:
            max_year = info['end_year']

    focus_summary = (
        _serialize_person(focus_person, can_view_private, tag_ids_by_person.get(focus_person.id))
        if focus_person
        else None
    )

    return {
        'tree': {
            'id': tree.id,
            'name': tree.name,
            'url': tree.get_absolute_url(),
        },
        'focus': focus_summary,
        'root_viz_url': tree.get_timeline_url() if (tree.root_person_id or (can_view_private and tree.me_person_id)) else None,
        'is_root_person': bool(focus_person and tree.root_person_id and focus_person.id == tree.root_person_id),
        'tag_groups': groups_payload,
        'tags': tags_payload,
        'people': people_payload,
        'min_year': min_year or 1700,
        'max_year': max_year or current_year,
        'total_undated': undated_count,
        'truncated_count': truncated_count,
    }


# ---------------------------------------------------------------------------
# 4. Pedigree Completeness & Collapse ("Implex") Matrix
# ---------------------------------------------------------------------------

def build_completeness_data(tree, focus_person, can_view_private, max_matrix_gen=7):
    graph = _load_tree_graph_with_people(tree)
    slot_by_index = _walk_ancestor_slots(focus_person.id, graph, max_gen=14)
    max_level = max((lvl for _, lvl in slot_by_index.values()), default=0)

    if 1 not in slot_by_index:
        slot_by_index[1] = (focus_person, 0)

    # Count occurrences of each person_id across ancestor slots (level >= 1)
    slots_by_person = defaultdict(list)  # pid -> [(index, level), ...]
    all_person_ids = {focus_person.id}
    for idx, (person, lvl) in sorted(slot_by_index.items()):
        all_person_ids.add(person.id)
        if lvl >= 1:
            slots_by_person[person.id].append((idx, lvl))

    groups_payload, tags_payload, tag_ids_by_person = _serialize_tag_metadata(tree, all_person_ids)

    # Per-generation stats (level 1..max_level)
    generations = []
    total_known_slots = 0
    seen_unique_overall = set()
    complete_through_gen = 0
    still_complete = True

    for lvl in range(1, max_level + 1):
        possible = 1 << lvl
        lvl_slots = [(idx, p) for idx, (p, l) in slot_by_index.items() if l == lvl]
        filled = len(lvl_slots)
        total_known_slots += filled

        lvl_unique_ids = set()
        lvl_collapsed = 0
        for idx, p in lvl_slots:
            if p.id in lvl_unique_ids or p.id in seen_unique_overall:
                lvl_collapsed += 1
            lvl_unique_ids.add(p.id)
            seen_unique_overall.add(p.id)

        unique_in_gen = filled - lvl_collapsed
        unknown = max(0, possible - filled)
        coverage_pct = round((filled / possible) * 100.0, 1) if possible else 0.0

        if still_complete and filled == possible:
            complete_through_gen = lvl
        else:
            still_complete = False

        generations.append({
            'level': lvl,
            'possible_slots': possible,
            'filled_slots': filled,
            'unique_slots': unique_in_gen,
            'collapsed_slots': lvl_collapsed,
            'unknown_slots': unknown,
            'coverage_pct': coverage_pct,
        })

    total_unique = len(seen_unique_overall)
    total_collapsed = max(0, total_known_slots - total_unique)
    implex_pct = round((total_collapsed / total_known_slots) * 100.0, 1) if total_known_slots else 0.0

    # Matrix slots (generations 1..min(max_level, max_matrix_gen))
    matrix_max_gen = min(max_level, max_matrix_gen)
    matrix_slots = {}
    for idx, (person, lvl) in sorted(slot_by_index.items()):
        if lvl < 1 or lvl > matrix_max_gen:
            continue
        p_dict = _serialize_person(person, can_view_private, tag_ids_by_person.get(person.id))
        occ = len(slots_by_person.get(person.id, ()))
        p_dict.update({
            'index': idx,
            'level': lvl,
            'quadrant': _quadrant_from_index(idx),
            'is_repeat': occ > 1,
            'repeat_count': occ,
        })
        matrix_slots[str(idx)] = p_dict

    # Pedigree collapse list (people appearing in >= 2 ancestor slots)
    collapse_people = []
    for pid, occ_list in slots_by_person.items():
        if len(occ_list) < 2:
            continue
        person = slot_by_index[occ_list[0][0]][0]
        p_dict = _serialize_person(person, can_view_private, tag_ids_by_person.get(pid))
        occ_sorted = sorted(occ_list, key=lambda pair: (pair[1], pair[0]))
        collapse_people.append({
            **p_dict,
            'count': len(occ_sorted),
            'min_level': occ_sorted[0][1],
            'slots': [{'index': i, 'level': l} for i, l in occ_sorted],
        })
    collapse_people.sort(key=lambda item: (-item['count'], item['min_level'], item['slots'][0]['index']))

    # Brick walls: known ancestors (level >= 0) missing father, mother, or both
    brick_walls = []
    seen_brick_person = set()
    for idx, (person, lvl) in sorted(slot_by_index.items(), key=lambda kv: (kv[1][1], kv[0])):
        if lvl == 0:
            continue
        has_father = (idx * 2) in slot_by_index
        has_mother = (idx * 2 + 1) in slot_by_index
        if has_father and has_mother:
            continue
        if person.id in seen_brick_person:
            continue
        seen_brick_person.add(person.id)
        p_dict = _serialize_person(person, can_view_private, tag_ids_by_person.get(person.id))
        if p_dict['private']:
            continue
        if not has_father and not has_mother:
            missing_code = 'both'
            missing_label = str(_('Both parents'))
        elif not has_father:
            missing_code = 'father'
            missing_label = str(_('Father'))
        else:
            missing_code = 'mother'
            missing_label = str(_('Mother'))
        brick_walls.append({
            **p_dict,
            'index': idx,
            'level': lvl,
            'missing_code': missing_code,
            'missing_label': missing_label,
        })

    focus_summary = _serialize_person(focus_person, can_view_private, tag_ids_by_person.get(focus_person.id))

    return {
        'tree': {
            'id': tree.id,
            'name': tree.name,
            'url': tree.get_absolute_url(),
        },
        'focus': focus_summary,
        'root_viz_url': tree.get_completeness_url() if (tree.root_person_id or (can_view_private and tree.me_person_id)) else None,
        'is_root_person': bool(tree.root_person_id and focus_person.id == tree.root_person_id),
        'tag_groups': groups_payload,
        'tags': tags_payload,
        'summary': {
            'max_generation': max_level,
            'matrix_max_gen': matrix_max_gen,
            'total_known_slots': total_known_slots,
            'total_unique_ancestors': total_unique,
            'total_collapsed_slots': total_collapsed,
            'implex_pct': implex_pct,
            'complete_through_gen': complete_through_gen,
            'repeated_ancestors_count': len(collapse_people),
            'brick_walls_count': len(brick_walls),
        },
        'generations': generations,
        'matrix_slots': matrix_slots,
        'collapse_people': collapse_people,
        'brick_walls': brick_walls,
    }


# ---------------------------------------------------------------------------
# Shared Helpers for Group B (Locality Normalization & Archival Evidence)
# ---------------------------------------------------------------------------

GENERIC_REGION_NAMES = frozenset({
    'usa', 'us', 'united states', 'united states of america', 'america',
    'germany', 'deutschland', 'prussia', 'preussen', 'westpreussen', 'west prussia',
    'ostpreussen', 'east prussia', 'france', 'alsace', 'elsass', 'england',
    'wales', 'scotland', 'ireland', 'switzerland', 'canada', 'poland', 'russia',
    'ohio', 'pennsylvania', 'new york', 'illinois', 'minnesota', 'indiana',
    'michigan', 'wisconsin', 'virginia', 'maryland', 'connecticut', 'massachusetts',
    'california', 'texas', 'iowa', 'kansas', 'nebraska', 'missouri', 'kentucky',
    'unknown', 'none',
})


def _norm_loc_key(name):
    s = (name or '').replace('ß', 'ss').replace('ẞ', 'ss')
    s = unicodedata.normalize('NFKD', s)
    s = ''.join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r'[^a-z0-9]+', ' ', s.lower()).strip()


def _is_edit_dist_one(a, b):
    if abs(len(a) - len(b)) > 1:
        return False
    if a == b:
        return True
    if len(a) == len(b):
        return sum(c1 != c2 for c1, c2 in zip(a, b)) == 1
    shorter, longer = (a, b) if len(a) < len(b) else (b, a)
    i = j = diffs = 0
    while i < len(shorter) and j < len(longer):
        if shorter[i] != longer[j]:
            diffs += 1
            if diffs > 1:
                return False
            j += 1
        else:
            i += 1
            j += 1
    return True


def _extract_raw_town(location_str):
    """Extract the leading town/village segment from an Event.location string."""
    if not location_str:
        return None
    raw = str(location_str).strip()
    if not raw or raw in ('?', '-', 'Unknown'):
        return None
    parts = [p.strip(' ?.,;') for p in raw.split(',') if p.strip(' ?.,;')]
    if not parts:
        return None
    first = parts[0]
    # Strip US Census Ward suffixes ("Akron Ward 2" -> "Akron")
    first = re.sub(r'\s+Ward\s+\d+[a-z]?$', '', first, flags=re.IGNORECASE).strip()
    first = re.sub(r'\s+Twp\.?$', '', first, flags=re.IGNORECASE).strip()
    if not first or len(first) < 2:
        return None
    norm = _norm_loc_key(first)
    if not norm or norm in GENERIC_REGION_NAMES:
        return None
    return first


def _build_locality_normalizer(raw_locations):
    """Build a canonical town-name resolver merging diacritic/ß and single-letter spelling drift."""
    town_counts = Counter()
    key_variants = defaultdict(Counter)
    raw_by_town = defaultdict(Counter)

    for raw in raw_locations:
        town = _extract_raw_town(raw)
        if not town:
            continue
        k = _norm_loc_key(town)
        town_counts[k] += 1
        key_variants[k][town] += 1
        raw_by_town[k][raw] += 1

    # Merge minor single-word spelling drift (e.g. Steinselz -> Steinseltz) into more frequent canonical key
    ordered_keys = [k for k, _ in town_counts.most_common()]
    canonical_key = {}
    for k in ordered_keys:
        merged_into = None
        if ' ' not in k and len(k) >= 8:
            for prev_k in canonical_key.values():
                if ' ' not in prev_k and len(prev_k) >= 8 and prev_k[:5] == k[:5] and prev_k[-1] == k[-1]:
                    if _is_edit_dist_one(k, prev_k):
                        merged_into = prev_k
                        break
        canonical_key[k] = merged_into or k

    # Pick the cleanest display spelling for each canonical key (preferring diacritics/ß when tied or close)
    display_by_key = {}
    merged_variants = defaultdict(Counter)
    merged_raws = defaultdict(Counter)
    for k, variants in key_variants.items():
        ck = canonical_key[k]
        merged_variants[ck].update(variants)
        merged_raws[ck].update(raw_by_town[k])

    for ck, variants in merged_variants.items():
        # Prefer the most common form, with a slight preference for German ß/umlauts over ASCII fallback
        best_label = max(
            variants.items(),
            key=lambda kv: (kv[1] * (1.25 if any(ord(ch) > 127 for ch in kv[0]) else 1.0), kv[1], kv[0]),
        )[0]
        display_by_key[ck] = best_label

    best_raw_by_label = {}
    for ck, raw_counter in merged_raws.items():
        best_raw_by_label[display_by_key[ck]] = raw_counter.most_common(1)[0][0]

    def resolve(location_str):
        town = _extract_raw_town(location_str)
        if not town:
            return None
        k = _norm_loc_key(town)
        ck = canonical_key.get(k, k)
        return display_by_key.get(ck, town)

    return resolve, best_raw_by_label


def compute_person_evidence_map(tree, person_ids):
    """Batch-compute archival citation/scan/transcription strength for every person in `person_ids`.

    Returns dict[person_id] -> {
        'tier': 0..3,  # 0=Uncited, 1=Cited/Scan Only, 2=Transcribed, 3=Transcribed & Translated
        'citation_count': int,
        'image_count': int,
        'transcription_count': int,
        'languages': list[str],
    }
    """
    pid_set = set(person_ids or ())
    if not pid_set:
        return {}

    cites_by_person = defaultdict(set)

    # 1. Direct PersonCitation links
    for pid, cid in PersonCitation.objects.filter(
        person_id__in=pid_set,
        citation__tree=tree,
    ).values_list('person_id', 'citation_id'):
        cites_by_person[pid].add(cid)

    # 2. Person-event EventCitation links
    for pid, cid in EventCitation.objects.filter(
        event__tree=tree,
        event__person_id__in=pid_set,
    ).values_list('event__person_id', 'citation_id'):
        cites_by_person[pid].add(cid)

    # 3. Family-event EventCitation links (marriages/divorces attributed to both parents)
    parents_by_fam = defaultdict(list)
    for fid, pid in FamilyMembership.objects.filter(
        person_id__in=pid_set,
        family_id__isnull=False,
        role_code__in=('father', 'mother'),
    ).values_list('family_id', 'person_id'):
        parents_by_fam[fid].append(pid)

    if parents_by_fam:
        for fid, cid in EventCitation.objects.filter(
            event__tree=tree,
            event__family_id__in=parents_by_fam.keys(),
        ).values_list('event__family_id', 'citation_id'):
            for pid in parents_by_fam.get(fid, ()):
                cites_by_person[pid].add(cid)

    all_cite_ids = set()
    for cset in cites_by_person.values():
        all_cite_ids.update(cset)

    images_by_cite = Counter()
    trans_by_cite = defaultdict(list)  # cid -> [(lang_code, trans_type_code), ...]
    if all_cite_ids:
        for cid in CitationImage.objects.filter(citation_id__in=all_cite_ids).values_list('citation_id', flat=True):
            images_by_cite[cid] += 1
        for cid, lang_code, ttype_code in Transcription.objects.filter(
            citation_id__in=all_cite_ids
        ).values_list('citation_id', 'language_code', 'transcription_type_code'):
            trans_by_cite[cid].append((lang_code, ttype_code))

    result = {}
    for pid in pid_set:
        cids = cites_by_person.get(pid)
        if not cids:
            result[pid] = {
                'tier': 0,
                'citation_count': 0,
                'image_count': 0,
                'transcription_count': 0,
                'languages': [],
            }
            continue
        img_cnt = sum(images_by_cite.get(cid, 0) for cid in cids)
        trans_cnt = 0
        langs = set()
        has_translation = False
        for cid in cids:
            t_list = trans_by_cite.get(cid, ())
            trans_cnt += len(t_list)
            c_langs = set()
            for lc, ttc in t_list:
                if lc:
                    langs.add(lc)
                    c_langs.add(lc)
                if ttc == 'translation':
                    has_translation = True
            if len(c_langs) >= 2:
                has_translation = True

        if trans_cnt > 0 and has_translation:
            tier = 3
        elif trans_cnt > 0:
            tier = 2
        else:
            tier = 1

        result[pid] = {
            'tier': tier,
            'citation_count': len(cids),
            'image_count': img_cnt,
            'transcription_count': trans_cnt,
            'languages': sorted(langs),
        }
    return result


# ---------------------------------------------------------------------------
# 5. Generational Origin Flow (Sankey / Alluvial Diagram)
# ---------------------------------------------------------------------------

def build_origin_flow_data(tree, focus_person, can_view_private, max_gen=7):
    graph = _load_tree_graph_with_people(tree)
    slot_by_index = _walk_ancestor_slots(focus_person.id, graph, max_gen=max_gen)
    max_level = max((lvl for _, lvl in slot_by_index.values()), default=0)

    person_ids = {p.id for p, _ in slot_by_index.values()}
    groups_payload, tags_payload, tag_ids_by_person = _serialize_tag_metadata(tree, person_ids)

    # Fetch birth/baptism (fallback: any) location per ancestor for Town/Village flow dimension
    raw_locs_by_person = {}
    all_raw_locs = []
    if person_ids:
        evts = list(
            Event.objects.filter(
                tree=tree,
                person_id__in=person_ids,
                event_type_code__in=('birth', 'baptism', 'residence', 'death', 'burial'),
            ).exclude(location__isnull=True).exclude(location='').values_list(
                'person_id', 'event_type_code', 'location'
            )
        )
        priority = {'birth': 0, 'baptism': 1, 'residence': 2, 'death': 3, 'burial': 4}
        best_loc = {}
        for pid, etype, loc in evts:
            all_raw_locs.append(loc)
            pr = priority.get(etype, 9)
            if pid not in best_loc or pr < best_loc[pid][0]:
                best_loc[pid] = (pr, loc)
        for pid, (_, loc) in best_loc.items():
            raw_locs_by_person[pid] = loc

    resolve_town, _ = _build_locality_normalizer(all_raw_locs)

    slots_payload = []
    for idx, (person, lvl) in sorted(slot_by_index.items()):
        p_dict = _serialize_person(person, can_view_private, tag_ids_by_person.get(person.id))
        town = None if p_dict['private'] else resolve_town(raw_locs_by_person.get(person.id))
        slots_payload.append({
            **p_dict,
            'index': idx,
            'level': lvl,
            'child_index': idx >> 1 if idx > 1 else None,
            'village': town or '',
        })

    focus_summary = _serialize_person(focus_person, can_view_private, tag_ids_by_person.get(focus_person.id))
    return {
        'tree': {
            'id': tree.id,
            'name': tree.name,
            'url': tree.get_absolute_url(),
        },
        'focus': focus_summary,
        'root_viz_url': tree.get_origin_flow_url() if (tree.root_person_id or (can_view_private and tree.me_person_id)) else None,
        'is_root_person': bool(tree.root_person_id and focus_person.id == tree.root_person_id),
        'max_gen': max_level,
        'tag_groups': groups_payload,
        'tags': tags_payload,
        'slots': slots_payload,
    }


# ---------------------------------------------------------------------------
# 6. Archival Evidence / Citation Heatmap
# ---------------------------------------------------------------------------

def build_evidence_data(tree, focus_person, can_view_private, max_matrix_gen=7):
    graph = _load_tree_graph_with_people(tree)
    people_by_id = graph['people_by_id']

    visible_people = [
        p for p in people_by_id.values()
        if can_view_private or p.visibility != Visibility.PRIVATE
    ]
    visible_ids = {p.id for p in visible_people}

    evidence_map = compute_person_evidence_map(tree, visible_ids)

    slot_by_index = {}
    ancestor_info = {}  # pid -> (min_level, min_index)
    if focus_person:
        slot_by_index = _walk_ancestor_slots(focus_person.id, graph, max_gen=12)
        for idx, (anc_p, lvl) in slot_by_index.items():
            prev = ancestor_info.get(anc_p.id)
            if prev is None or lvl < prev[0] or (lvl == prev[0] and idx < prev[1]):
                ancestor_info[anc_p.id] = (lvl, idx)

    max_level = max((lvl for _, lvl in slot_by_index.values()), default=0)
    matrix_max_gen = min(max_level, max_matrix_gen)

    # Tree-wide citation/image/transcription totals
    total_citations = Citation.objects.filter(tree=tree).count()
    total_images = CitationImage.objects.filter(citation__tree=tree).count()
    total_transcriptions = Transcription.objects.filter(citation__tree=tree).count()

    tier_counts = {0: 0, 1: 0, 2: 0, 3: 0}
    anc_tier_counts = {0: 0, 1: 0, 2: 0, 3: 0}
    people_rows = []
    for p in visible_people:
        ev = evidence_map.get(p.id, {'tier': 0, 'citation_count': 0, 'image_count': 0, 'transcription_count': 0, 'languages': []})
        tier = ev['tier']
        tier_counts[tier] += 1
        anc = ancestor_info.get(p.id)
        if anc is not None:
            anc_tier_counts[tier] += 1
        p_dict = _serialize_person(p, can_view_private)
        p_dict.update({
            'is_ancestor': anc is not None,
            'level': anc[0] if anc is not None else None,
            'index': anc[1] if anc is not None else None,
            'tier': tier,
            'citation_count': ev['citation_count'],
            'image_count': ev['image_count'],
            'transcription_count': ev['transcription_count'],
            'languages': ev['languages'],
        })
        people_rows.append(p_dict)

    people_rows.sort(
        key=lambda r: (
            0 if r['is_ancestor'] else 1,
            r['level'] if r['level'] is not None else 999,
            r['index'] if r['index'] is not None else 999999,
            r['name'] or '',
        )
    )

    matrix_slots = {}
    for idx, (person, lvl) in sorted(slot_by_index.items()):
        if lvl > matrix_max_gen:
            continue
        p_dict = _serialize_person(person, can_view_private)
        ev = (
            {'tier': 0, 'citation_count': 0, 'image_count': 0, 'transcription_count': 0, 'languages': []}
            if p_dict['private']
            else evidence_map.get(person.id, {'tier': 0, 'citation_count': 0, 'image_count': 0, 'transcription_count': 0, 'languages': []})
        )
        p_dict.update({
            'index': idx,
            'level': lvl,
            'tier': ev['tier'],
            'citation_count': ev['citation_count'],
            'image_count': ev['image_count'],
            'transcription_count': ev['transcription_count'],
            'languages': ev['languages'],
        })
        matrix_slots[str(idx)] = p_dict

    total_visible = len(visible_people)
    documented_count = tier_counts[1] + tier_counts[2] + tier_counts[3]
    documented_pct = round((documented_count / total_visible) * 100.0, 1) if total_visible else 0.0
    anc_total = sum(anc_tier_counts.values())
    anc_documented = anc_tier_counts[1] + anc_tier_counts[2] + anc_tier_counts[3]
    anc_documented_pct = round((anc_documented / anc_total) * 100.0, 1) if anc_total else 0.0

    focus_summary = _serialize_person(focus_person, can_view_private) if focus_person else None

    default_root_id = tree.root_person_id or (tree.me_person_id if can_view_private else None)

    return {
        'tree': {
            'id': tree.id,
            'name': tree.name,
            'url': tree.get_absolute_url(),
        },
        'focus': focus_summary,
        'root_viz_url': tree.get_evidence_url() if default_root_id else None,
        'is_root_person': bool(focus_person and default_root_id and focus_person.id == default_root_id),
        'summary': {
            'total_visible': total_visible,
            'documented_count': documented_count,
            'documented_pct': documented_pct,
            'ancestor_count': anc_total,
            'ancestor_documented': anc_documented,
            'ancestor_documented_pct': anc_documented_pct,
            'tier_0': tier_counts[0],
            'tier_1': tier_counts[1],
            'tier_2': tier_counts[2],
            'tier_3': tier_counts[3],
            'total_citations': total_citations,
            'total_images': total_images,
            'total_transcriptions': total_transcriptions,
            'matrix_max_gen': matrix_max_gen,
        },
        'matrix_slots': matrix_slots,
        'people': people_rows,
    }


# ---------------------------------------------------------------------------
# 7. Village Intermarriage & Migration Chord / Network Diagram
# ---------------------------------------------------------------------------

def build_migrations_data(tree, focus_person, can_view_private):
    graph = _load_tree_graph_with_people(tree)
    people_by_id = graph['people_by_id']
    parents_by_family = graph['parents_by_family']
    children_by_family = graph['children_by_family']

    visible_ids = {
        pid for pid, p in people_by_id.items()
        if can_view_private or p.visibility != Visibility.PRIVATE
    }

    # Fetch all person & family events with non-empty locations
    person_events = list(
        Event.objects.filter(
            tree=tree,
            person_id__in=visible_ids,
        ).exclude(location__isnull=True).exclude(location='').values_list(
            'person_id', 'event_type_code', 'date', 'date_text', 'location'
        )
    )
    family_events = list(
        Event.objects.filter(
            tree=tree,
            family_id__isnull=False,
            event_type_code='marriage',
        ).exclude(location__isnull=True).exclude(location='').values_list(
            'family_id', 'date', 'date_text', 'location'
        )
    )

    all_raw_locs = [loc for _, _, _, _, loc in person_events] + [loc for _, _, _, loc in family_events]
    resolve_town, best_raw_by_label = _build_locality_normalizer(all_raw_locs)

    # Track per-village event statistics and each person's primary birth/death/arrival towns
    village_stats = defaultdict(lambda: {'events': 0, 'births': 0, 'marriages': 0, 'deaths': 0, 'people_ids': set()})
    birth_town_by_person = {}  # pid -> (priority, town)
    end_town_by_person = {}    # pid -> (priority, town, year)

    birth_prio = {'birth': 0, 'baptism': 1}
    end_prio = {'death': 0, 'burial': 1, 'arrival': 2, 'residence': 3}

    for pid, etype, dt, dt_txt, loc in person_events:
        town = resolve_town(loc)
        if not town:
            continue
        vs = village_stats[town]
        vs['events'] += 1
        vs['people_ids'].add(pid)
        if etype in ('birth', 'baptism'):
            vs['births'] += 1
        elif etype in ('death', 'burial'):
            vs['deaths'] += 1

        if etype in birth_prio:
            pr = birth_prio[etype]
            if pid not in birth_town_by_person or pr < birth_town_by_person[pid][0]:
                birth_town_by_person[pid] = (pr, town)
        if etype in end_prio:
            pr = end_prio[etype]
            yr = dt.year if dt else None
            if yr is None and dt_txt:
                m = YEAR_RE.search(str(dt_txt))
                if m:
                    yr = int(m.group(1))
            if pid not in end_town_by_person or pr < end_town_by_person[pid][0]:
                end_town_by_person[pid] = (pr, town, yr)

    for fid, dt, dt_txt, loc in family_events:
        p_map = parents_by_family.get(fid, {})
        if not any(pid in visible_ids for pid in p_map.values()):
            continue
        town = resolve_town(loc)
        if not town:
            continue
        vs = village_stats[town]
        vs['events'] += 1
        vs['marriages'] += 1
        for pid in p_map.values():
            if pid in visible_ids:
                vs['people_ids'].add(pid)

    def _mini_person(pid):
        p = people_by_id[pid]
        parts = [x.strip() for x in (p.given_name, p.family_name, p.suffix) if x and x.strip()]
        return {
            'id': pid,
            'name': ' '.join(parts) or str(_('Unknown')),
            'years': format_years(p.year_range),
            'url': p.get_absolute_url(),
        }

    # Edge builders: dict[(src, dst)] -> list[sample_records]
    pc_edges = defaultdict(list)       # Parent birth town -> Child birth town
    marriage_edges = defaultdict(list) # Spouse A birth town <-> Spouse B birth town
    lifetime_edges = defaultdict(list) # Person birth town -> Death/Arrival town

    # 1. Parent -> Child & Intermarriage edges
    for fid, p_map in parents_by_family.items():
        father_id = p_map.get('father') if p_map.get('father') in visible_ids else None
        mother_id = p_map.get('mother') if p_map.get('mother') in visible_ids else None

        # Intermarriage between father's birth town and mother's birth town
        if father_id and mother_id:
            ft = birth_town_by_person.get(father_id, (None, None))[1]
            mt = birth_town_by_person.get(mother_id, (None, None))[1]
            if ft and mt:
                a, b = (ft, mt) if ft <= mt else (mt, ft)
                marriage_edges[(a, b)].append({
                    'label': f"{_mini_person(father_id)['name']} & {_mini_person(mother_id)['name']}",
                    'url': people_by_id[father_id].get_absolute_url(),
                    'year': graph['marriage_year_by_family'].get(fid),
                })

        # Parent birth town -> Child birth town
        parent_ids = [pid for pid in (father_id, mother_id) if pid]
        for cid in children_by_family.get(fid, ()):
            if cid not in visible_ids:
                continue
            ct = birth_town_by_person.get(cid, (None, None))[1]
            if not ct:
                continue
            seen_parent_towns = set()
            for pid in parent_ids:
                pt = birth_town_by_person.get(pid, (None, None))[1]
                if pt and pt not in seen_parent_towns:
                    seen_parent_towns.add(pt)
                    c_info = _mini_person(cid)
                    p_info = _mini_person(pid)
                    pc_edges[(pt, ct)].append({
                        'label': f"{p_info['name']} \u2192 {c_info['name']}",
                        'url': c_info['url'],
                        'year': _parse_year_pair(people_by_id[cid])[0],
                    })

    # 2. Lifetime moves (birth town -> death/arrival town)
    for pid in visible_ids:
        bt = birth_town_by_person.get(pid, (None, None))[1]
        et_info = end_town_by_person.get(pid)
        if bt and et_info and et_info[1]:
            et = et_info[1]
            p_info = _mini_person(pid)
            lifetime_edges[(bt, et)].append({
                'label': p_info['name'] + (f" ({p_info['years']})" if p_info['years'] else ''),
                'url': p_info['url'],
                'year': et_info[2],
            })

    def _serialize_edges(edge_map, kind):
        out = []
        for (src, dst), samples in edge_map.items():
            samples_sorted = sorted(samples, key=lambda s: (s['year'] or 9999, s['label']))
            out.append({
                'source': src,
                'target': dst,
                'kind': kind,
                'count': len(samples_sorted),
                'cross_town': src != dst,
                'samples': samples_sorted[:25],
            })
        out.sort(key=lambda e: (-e['count'], e['source'], e['target']))
        return out

    villages_payload = []
    for v_name, vs in village_stats.items():
        raw_loc = best_raw_by_label.get(v_name, v_name)
        loc_url = reverse('trees:location.detail', args=[tree.slug, raw_loc])
        villages_payload.append({
            'name': v_name,
            'events': vs['events'],
            'births': vs['births'],
            'marriages': vs['marriages'],
            'deaths': vs['deaths'],
            'people_count': len(vs['people_ids']),
            'location_url': loc_url,
        })
    villages_payload.sort(key=lambda v: (-v['events'], -v['people_count'], v['name']))

    focus_summary = _serialize_person(focus_person, can_view_private) if focus_person else None
    return {
        'tree': {
            'id': tree.id,
            'name': tree.name,
            'url': tree.get_absolute_url(),
        },
        'focus': focus_summary,
        'villages': villages_payload,
        'edges': {
            'parent_child': _serialize_edges(pc_edges, 'parent_child'),
            'marriage': _serialize_edges(marriage_edges, 'marriage'),
            'lifetime': _serialize_edges(lifetime_edges, 'lifetime'),
        },
    }


# ---------------------------------------------------------------------------
# 8. Geographic Mapping & Geocoding Builders
# ---------------------------------------------------------------------------

LIFEPATH_EVENT_ORDER = {
    'birth': 10,
    'baptism': 20,
    'christening': 21,
    'emigration': 30,
    'departure': 31,
    'immigration': 35,
    'arrival': 36,
    'marriage': 40,
    'residence': 50,
    'census': 55,
    'military': 60,
    'occupation': 62,
    'death': 80,
    'burial': 90,
}


def get_map_tile_config():
    """Return client-safe tile provider configuration honoring MAP_OFFLINE_ONLY and Website.default_basemap."""
    offline_only = bool(getattr(settings, 'MAP_OFFLINE_ONLY', False))
    historical_url = (getattr(settings, 'MAP_TILE_HISTORICAL_URL', '') or '').strip()
    historical_attr = (getattr(settings, 'MAP_TILE_HISTORICAL_ATTRIBUTION', '') or '').strip()
    relief_url = (getattr(settings, 'MAP_TILE_RELIEF_URL', '') or '').strip()

    valid_basemaps = {choice for choice, _ in MapBasemap.choices}
    if historical_url:
        valid_basemaps.add('historical')

    default_basemap = ''
    try:
        active_site = Website.get_active()
        if active_site and getattr(active_site, 'default_basemap', ''):
            default_basemap = active_site.default_basemap.strip().lower()
    except Exception:
        default_basemap = ''

    if not default_basemap:
        default_basemap = (getattr(settings, 'MAP_DEFAULT_BASEMAP', '') or '').strip().lower()
    if default_basemap not in valid_basemaps:
        default_basemap = MapBasemap.ARCHIVAL
    if offline_only:
        default_basemap = MapBasemap.OFFLINE

    return {
        'offline_only': offline_only,
        'default_basemap': default_basemap,
        'light_url': '' if offline_only else getattr(settings, 'MAP_TILE_LIGHT_URL', ''),
        'dark_url': '' if offline_only else getattr(settings, 'MAP_TILE_DARK_URL', ''),
        'osm_url': '' if offline_only else getattr(settings, 'MAP_TILE_OSM_URL', ''),
        'topo_url': '' if offline_only else getattr(settings, 'MAP_TILE_TOPO_URL', ''),
        'relief_url': '' if offline_only else relief_url,
        'historical_url': '' if offline_only else historical_url,
        'historical_attribution': historical_attr,
    }


def _serialize_place_summary(place):
    return {
        'id': place.id,
        'name': place.name,
        'short_name': place.display_short,
        'locality': place.locality or '',
        'county': place.county or '',
        'region': place.region or '',
        'country': place.country or '',
        'lat': float(place.latitude) if place.latitude is not None else None,
        'lng': float(place.longitude) if place.longitude is not None else None,
        'precision': place.precision,
        'geocode_source': place.geocode_source or '',
        'gov_id': place.gov_id or '',
        'location_url': place.get_absolute_url(),
        'map_url': place.get_map_url(),
        'change_url': place.get_change_url(),
    }


def build_map_data(tree, focus_person, can_view_private):
    """Build complete interactive ancestor map payload (geocoded places, events, flows, tags)."""
    graph = _load_tree_graph_with_people(tree)
    people_by_id = graph['people_by_id']
    parents_by_family = graph['parents_by_family']
    children_by_family = graph['children_by_family']

    visible_ids = {
        pid for pid, p in people_by_id.items()
        if can_view_private or p.visibility != Visibility.PRIVATE
    }

    ancestor_level_by_person = {}
    if focus_person and focus_person.id in visible_ids:
        slot_by_index = _walk_ancestor_slots(focus_person.id, graph, max_gen=14)
        for idx, (anc_person, lvl) in slot_by_index.items():
            if anc_person.id not in ancestor_level_by_person or lvl < ancestor_level_by_person[anc_person.id]:
                ancestor_level_by_person[anc_person.id] = lvl
        ancestor_level_by_person.setdefault(focus_person.id, 0)

    all_places = list(Place.objects.filter(tree=tree).order_by('country', 'region', 'name'))
    places_by_id = {pl.id: pl for pl in all_places}

    # Fetch all person & family events linked to a Place
    person_events = list(
        Event.objects.select_related('event_type').filter(
            tree=tree,
            person_id__in=visible_ids,
            place_id__isnull=False,
        ).only(
            'id', 'person_id', 'place_id', 'event_type_code', 'event_type__name',
            'date', 'date_text', 'location',
        )
    )
    family_events = list(
        Event.objects.select_related('event_type').filter(
            tree=tree,
            family_id__isnull=False,
            place_id__isnull=False,
        ).only(
            'id', 'family_id', 'place_id', 'event_type_code', 'event_type__name',
            'date', 'date_text', 'location',
        )
    )

    involved_person_ids = set()
    if focus_person and focus_person.id in visible_ids:
        involved_person_ids.add(focus_person.id)
    for evt in person_events:
        involved_person_ids.add(evt.person_id)
    for evt in family_events:
        for pid in parents_by_family.get(evt.family_id, {}).values():
            if pid in visible_ids:
                involved_person_ids.add(pid)

    groups_payload, tags_payload, tag_ids_by_person = _serialize_tag_metadata(tree, involved_person_ids)

    def _person_label(pid):
        p = people_by_id[pid]
        parts = [x.strip() for x in (p.given_name, p.family_name, p.suffix) if x and x.strip()]
        return ' '.join(parts) or str(_('Unknown'))

    def _clean_surname(pid):
        p = people_by_id.get(pid)
        if not p or not p.family_name:
            return ''
        s = p.family_name.strip()
        if not s or s.lower() in ('?', 'unknown', 'nn', 'n.n.', 'unk', 'unnamed'):
            return ''
        return s

    events_by_place = defaultdict(list)
    visible_place_ids = set()
    surname_event_counts = Counter()
    surname_place_ids = defaultdict(set)
    min_year = None
    max_year = None
    event_types_seen = {}

    # Also track birth/end Place IDs per person for geographic migration arcs
    birth_place_by_person = {}  # pid -> (priority, place_id, year)
    end_place_by_person = {}    # pid -> (priority, place_id, year)
    birth_prio = {'birth': 0, 'baptism': 1}
    end_prio = {'death': 0, 'burial': 1, 'arrival': 2, 'residence': 3}

    for evt in person_events:
        pl = places_by_id.get(evt.place_id)
        if pl is None:
            continue
        visible_place_ids.add(pl.id)
        if not pl.has_coords:
            continue
        pid = evt.person_id
        yr = _extract_event_year(evt)
        if yr is not None:
            if min_year is None or yr < min_year:
                min_year = yr
            if max_year is None or yr > max_year:
                max_year = yr

        etype = evt.event_type_code
        elabel = evt.event_type.name if evt.event_type_code else etype.title()
        event_types_seen[etype] = elabel

        anc_lvl = ancestor_level_by_person.get(pid)
        p = people_by_id[pid]
        surname = _clean_surname(pid)
        if surname:
            surname_event_counts[surname] += 1
            surname_place_ids[surname].add(pl.id)
        events_by_place[pl.id].append({
            'id': evt.id,
            'type': etype,
            'type_label': elabel,
            'year': yr,
            'date_text': (evt.date_text or (str(yr) if yr else '')).strip(),
            'person_id': pid,
            'person_ids': [pid],
            'person_name': _person_label(pid),
            'person_surname': surname,
            'surnames': [surname] if surname else [],
            'person_years': format_years(p.year_range),
            'person_url': p.get_absolute_url(),
            'person_map_url': p.get_map_url(),
            'is_ancestor': anc_lvl is not None,
            'level': anc_lvl,
            'tag_ids': tag_ids_by_person.get(pid, []),
        })

        if etype in birth_prio:
            pr = birth_prio[etype]
            if pid not in birth_place_by_person or pr < birth_place_by_person[pid][0]:
                birth_place_by_person[pid] = (pr, pl.id, yr)
        if etype in end_prio:
            pr = end_prio[etype]
            if pid not in end_place_by_person or pr < end_place_by_person[pid][0]:
                end_place_by_person[pid] = (pr, pl.id, yr)

    for evt in family_events:
        pl = places_by_id.get(evt.place_id)
        if pl is None:
            continue
        p_map = parents_by_family.get(evt.family_id, {})
        vis_parents = [pid for pid in (p_map.get('father'), p_map.get('mother')) if pid in visible_ids]
        if not vis_parents:
            continue
        visible_place_ids.add(pl.id)
        if not pl.has_coords:
            continue

        yr = _extract_event_year(evt)
        if yr is not None:
            if min_year is None or yr < min_year:
                min_year = yr
            if max_year is None or yr > max_year:
                max_year = yr

        etype = evt.event_type_code
        elabel = evt.event_type.name if evt.event_type_code else etype.title()
        event_types_seen[etype] = elabel

        names = ' & '.join(_person_label(pid) for pid in vis_parents)
        primary_pid = vis_parents[0]
        is_anc = any(pid in ancestor_level_by_person for pid in vis_parents)
        anc_lvls = [ancestor_level_by_person[pid] for pid in vis_parents if pid in ancestor_level_by_person]
        merged_tags = sorted({tid for pid in vis_parents for tid in tag_ids_by_person.get(pid, ())})
        fam_surnames = []
        for pid in vis_parents:
            sn = _clean_surname(pid)
            if sn and sn not in fam_surnames:
                fam_surnames.append(sn)
        for sn in fam_surnames:
            surname_event_counts[sn] += 1
            surname_place_ids[sn].add(pl.id)
        events_by_place[pl.id].append({
            'id': evt.id,
            'type': etype,
            'type_label': elabel,
            'year': yr,
            'date_text': (evt.date_text or (str(yr) if yr else '')).strip(),
            'person_id': primary_pid,
            'person_ids': list(vis_parents),
            'person_name': names,
            'person_surname': fam_surnames[0] if fam_surnames else '',
            'surnames': fam_surnames,
            'person_years': '',
            'person_url': people_by_id[primary_pid].get_absolute_url(),
            'person_map_url': people_by_id[primary_pid].get_map_url(),
            'is_ancestor': is_anc,
            'level': min(anc_lvls) if anc_lvls else None,
            'tag_ids': merged_tags,
        })

    # Serialize geocoded places that have at least one visible event
    places_payload = []
    for pl in all_places:
        evts = events_by_place.get(pl.id)
        if not evts:
            continue
        evts.sort(key=lambda e: (e['year'] or 9999, e['person_name']))
        p_dict = _serialize_place_summary(pl)
        p_dict['event_count'] = len(evts)
        p_dict['ancestor_event_count'] = sum(1 for e in evts if e['is_ancestor'])
        p_dict['events'] = evts
        places_payload.append(p_dict)
    places_payload.sort(key=lambda p: (-p['event_count'], p['name']))

    # Geographic migration arcs (between distinct geocoded places)
    pc_flows = defaultdict(list)
    marr_flows = defaultdict(list)
    life_flows = defaultdict(list)

    for fid, p_map in parents_by_family.items():
        father_id = p_map.get('father') if p_map.get('father') in visible_ids else None
        mother_id = p_map.get('mother') if p_map.get('mother') in visible_ids else None

        if father_id and mother_id:
            fp = birth_place_by_person.get(father_id)
            mp = birth_place_by_person.get(mother_id)
            if fp and mp and fp[1] != mp[1]:
                a, b = (fp[1], mp[1]) if fp[1] < mp[1] else (mp[1], fp[1])
                is_anc = (father_id in ancestor_level_by_person) or (mother_id in ancestor_level_by_person)
                m_surnames = sorted({sn for sn in (_clean_surname(father_id), _clean_surname(mother_id)) if sn})
                marr_flows[(a, b)].append({
                    'label': f"{_person_label(father_id)} & {_person_label(mother_id)}",
                    'url': people_by_id[father_id].get_absolute_url(),
                    'year': graph['marriage_year_by_family'].get(fid),
                    'is_ancestor': is_anc,
                    'surnames': m_surnames,
                })

        parent_ids = [pid for pid in (father_id, mother_id) if pid]
        for cid in children_by_family.get(fid, ()):
            if cid not in visible_ids:
                continue
            cp = birth_place_by_person.get(cid)
            if not cp:
                continue
            seen_src = set()
            for pid in parent_ids:
                pp = birth_place_by_person.get(pid)
                if pp and pp[1] != cp[1] and pp[1] not in seen_src:
                    seen_src.add(pp[1])
                    is_anc = (cid in ancestor_level_by_person) and (pid in ancestor_level_by_person)
                    pc_surnames = sorted({sn for sn in (_clean_surname(pid), _clean_surname(cid)) if sn})
                    pc_flows[(pp[1], cp[1])].append({
                        'label': f"{_person_label(pid)} \u2192 {_person_label(cid)}",
                        'url': people_by_id[cid].get_absolute_url(),
                        'year': cp[2] or _parse_year_pair(people_by_id[cid])[0],
                        'is_ancestor': is_anc,
                        'surnames': pc_surnames,
                    })

    for pid in visible_ids:
        bp = birth_place_by_person.get(pid)
        ep = end_place_by_person.get(pid)
        if bp and ep and bp[1] != ep[1]:
            sn = _clean_surname(pid)
            life_flows[(bp[1], ep[1])].append({
                'label': _person_label(pid),
                'url': people_by_id[pid].get_absolute_url(),
                'person_id': pid,
                'year': ep[2] or bp[2],
                'is_ancestor': pid in ancestor_level_by_person,
                'surnames': [sn] if sn else [],
            })

    def _serialize_geo_flows(flow_map, kind):
        out = []
        for (src_id, dst_id), samples in flow_map.items():
            src_pl = places_by_id.get(src_id)
            dst_pl = places_by_id.get(dst_id)
            if not (src_pl and dst_pl and src_pl.has_coords and dst_pl.has_coords):
                continue
            samples_sorted = sorted(samples, key=lambda s: (s['year'] or 9999, s['label']))
            years = [s['year'] for s in samples_sorted if s['year'] is not None]
            flow_surnames = sorted({sn for s in samples_sorted for sn in s.get('surnames', ())})
            out.append({
                'kind': kind,
                'src_id': src_id,
                'dst_id': dst_id,
                'src_name': src_pl.display_short,
                'dst_name': dst_pl.display_short,
                'src_lat': float(src_pl.latitude),
                'src_lng': float(src_pl.longitude),
                'dst_lat': float(dst_pl.latitude),
                'dst_lng': float(dst_pl.longitude),
                'count': len(samples_sorted),
                'ancestor_count': sum(1 for s in samples_sorted if s['is_ancestor']),
                'min_year': min(years) if years else None,
                'max_year': max(years) if years else None,
                'surnames': flow_surnames,
                'samples': samples_sorted[:25],
            })
        out.sort(key=lambda f: (-f['count'], f['src_name'], f['dst_name']))
        return out

    mapped_visible = sum(1 for pid in visible_place_ids if places_by_id[pid].has_coords)
    unmapped_visible = len(visible_place_ids) - mapped_visible

    focus_summary = (
        _serialize_person(focus_person, can_view_private, tag_ids_by_person.get(focus_person.id))
        if focus_person
        else None
    )

    event_type_list = [
        {'code': code, 'label': label}
        for code, label in sorted(
            event_types_seen.items(),
            key=lambda kv: (LIFEPATH_EVENT_ORDER.get(kv[0], 70), kv[1]),
        )
    ]

    surnames_payload = [
        {
            'name': sname,
            'count': cnt,
            'place_count': len(surname_place_ids[sname]),
        }
        for sname, cnt in sorted(
            surname_event_counts.items(),
            key=lambda kv: (-kv[1], -len(surname_place_ids[kv[0]]), kv[0].lower()),
        )
    ]

    default_root_id = tree.root_person_id or (tree.me_person_id if can_view_private else None)

    people_directory = []
    for pid in visible_ids:
        p = people_by_id[pid]
        people_directory.append({
            'id': pid,
            'name': _person_label(pid),
            'years': format_years(p.year_range),
            'map_url': p.get_map_url(),
            'is_ancestor': pid in ancestor_level_by_person,
        })
    people_directory.sort(key=lambda r: (0 if r['is_ancestor'] else 1, r['name'].lower(), r['years']))

    return {
        'tree': {
            'id': tree.id,
            'name': tree.name,
            'slug': tree.slug or slugify(tree.name) or f'tree-{tree.id}',
            'url': tree.get_absolute_url(),
            'places_url': tree.get_places_url(),
        },
        'focus': focus_summary,
        'root_viz_url': tree.get_map_url() if default_root_id else None,
        'is_root_person': bool(focus_person and default_root_id and focus_person.id == default_root_id),
        'tile_config': get_map_tile_config(),
        'tag_groups': groups_payload,
        'tags': tags_payload,
        'event_types': event_type_list,
        'surnames': surnames_payload,
        'people': people_directory,
        'places': places_payload,
        'flows': {
            'parent_child': _serialize_geo_flows(pc_flows, 'parent_child'),
            'marriage': _serialize_geo_flows(marr_flows, 'marriage'),
            'lifetime': _serialize_geo_flows(life_flows, 'lifetime'),
        },
        'min_year': min_year or 1650,
        'max_year': max_year or datetime.date.today().year,
        'mapped_places': mapped_visible,
        'unmapped_places': unmapped_visible,
        'total_places': len(visible_place_ids),
    }


def build_person_lifepath_data(person, can_view_private):
    """Build chronological geocoded life-path stops for a person's detail mini-map."""
    if not person or (not can_view_private and person.visibility == Visibility.PRIVATE):
        return None

    fam_ids = list(
        FamilyMembership.objects.filter(
            person=person,
            family_id__isnull=False,
            role_code__in=('father', 'mother'),
        ).values_list('family_id', flat=True)
    )

    events = list(
        Event.objects.select_related('event_type', 'place').filter(
            tree=person.tree,
            place__isnull=False,
            place__latitude__isnull=False,
            place__longitude__isnull=False,
        ).filter(
            Q(person=person) | (Q(family_id__in=fam_ids) if fam_ids else Q(pk__in=[]))
        )
    )
    if not events:
        return None

    stops_raw = []
    for evt in events:
        pl = evt.place
        if not pl or not pl.has_coords:
            continue
        yr = _extract_event_year(evt)
        sort_date = evt.date or (datetime.date(yr, 1, 1) if yr else datetime.date(9999, 12, 31))
        type_order = LIFEPATH_EVENT_ORDER.get(evt.event_type_code, 70)
        stops_raw.append((
            sort_date,
            type_order,
            evt.id,
            {
                'event_id': evt.id,
                'event_type': evt.event_type_code,
                'event_label': evt.event_type.name if evt.event_type_code else evt.event_type_code.title(),
                'year': yr,
                'date_text': (evt.date_text or (str(yr) if yr else '')).strip(),
                'place_id': pl.id,
                'place_name': pl.name,
                'short_name': pl.display_short,
                'lat': float(pl.latitude),
                'lng': float(pl.longitude),
                'precision': pl.precision,
                'location_url': pl.get_absolute_url(),
                'map_url': pl.get_map_url(),
            },
        ))

    if not stops_raw:
        return None

    stops_raw.sort(key=lambda r: (r[0], r[1], r[2]))
    stops = []
    for idx, (_, _, _, item) in enumerate(stops_raw, start=1):
        item['step'] = idx
        stops.append(item)

    distinct_place_ids = {s['place_id'] for s in stops}
    first_short = stops[0]['short_name']
    last_short = stops[-1]['short_name']
    years = [s['year'] for s in stops if s.get('year') is not None]
    if years:
        y_min, y_max = min(years), max(years)
        year_span = f'{y_min}\u2013{y_max}' if y_min != y_max else str(y_min)
    else:
        year_span = ''

    if len(distinct_place_ids) > 1 and first_short != last_short:
        route_core = f'{first_short} \u2192 {last_short}'
    else:
        route_core = first_short
    route_text = f'{route_core} ({year_span})' if year_span else route_core

    return {
        'mode': 'lifepath',
        'person_id': person.id,
        'person_map_url': person.get_map_url(),
        'tile_config': get_map_tile_config(),
        'summary_route': {
            'first_short_name': first_short,
            'last_short_name': last_short,
            'distinct_places_count': len(distinct_place_ids),
            'year_span': year_span,
            'route_text': route_text,
        },
        'stops': stops,
    }


def build_location_map_data(tree, location_name, can_view_private, radius_km=35.0, limit=12):
    """Build locator map + nearby geocoded places payload for Location Detail."""
    place = Place.objects.filter(tree=tree, name=location_name).first()
    if place is None:
        ckey = canonical_place_key(location_name)
        if ckey:
            place = Place.objects.filter(tree=tree, canonical_key=ckey).first()

    if place is None:
        return None, None, []

    if not place.has_coords:
        return place, None, []

    # Compute visible event counts per place so private-only places are excluded
    vis_filter = Q(tree=tree, place_id__isnull=False)
    if not can_view_private:
        vis_filter &= (Q(person__isnull=True) | ~Q(person__visibility=Visibility.PRIVATE))

    place_event_counts = Counter(
        Event.objects.filter(vis_filter).values_list('place_id', flat=True)
    )
    candidate_places = list(
        Place.objects.filter(
            tree=tree,
            id__in=place_event_counts.keys(),
            latitude__isnull=False,
            longitude__isnull=False,
        )
    )
    nearby_pairs = find_nearby_places(place, candidate_places, radius_km=radius_km, limit=limit)

    nearby_list = []
    for item in nearby_pairs:
        other = item['place']
        dist_km = item['distance_km']
        dist_mi = item['distance_mi']
        nearby_list.append({
            'id': other.id,
            'name': other.name,
            'short_name': other.display_short,
            'lat': float(other.latitude),
            'lng': float(other.longitude),
            'distance_km': dist_km,
            'distance_mi': dist_mi,
            'event_count': place_event_counts.get(other.id, 0),
            'location_url': other.get_absolute_url(),
            'map_url': other.get_map_url(),
        })

    payload = {
        'mode': 'location',
        'place': _serialize_place_summary(place),
        'nearby': nearby_list,
        'tile_config': get_map_tile_config(),
    }
    return place, payload, nearby_list


# ---------------------------------------------------------------------------
# 8. "Time Machine" Living-Family Scrubber (Year Snapshot View)
# ---------------------------------------------------------------------------

TIME_MACHINE_EVENT_TYPES = (
    'birth', 'baptism', 'marriage', 'emigration', 'immigration', 'arrival',
    'residence', 'census', 'military', 'occupation', 'death', 'burial',
)

TIME_MACHINE_EVENT_LABELS = {
    'birth': 'Born',
    'baptism': 'Baptized',
    'marriage': 'Married',
    'emigration': 'Emigrated',
    'immigration': 'Immigrated',
    'arrival': 'Arrived',
    'residence': 'Resided',
    'census': 'Census',
    'military': 'Military',
    'occupation': 'Occupation',
    'death': 'Died',
    'burial': 'Buried',
}


def build_time_machine_data(tree, focus_person, can_view_private):
    """Build year-by-year living-family scrubber payload for `tree`."""
    graph = _load_tree_graph_with_people(tree)
    people_by_id = graph['people_by_id']

    visible_people = [
        p for p in people_by_id.values()
        if can_view_private or p.visibility != Visibility.PRIVATE
    ]
    visible_by_id = {p.id: p for p in visible_people}

    ancestor_info = {}  # pid -> (min_level, min_index)
    if focus_person and focus_person.id in visible_by_id:
        for idx, (anc_p, lvl) in _walk_ancestor_slots(focus_person.id, graph, max_gen=14).items():
            if anc_p.id not in visible_by_id:
                continue
            prev = ancestor_info.get(anc_p.id)
            if prev is None or lvl < prev[0] or (lvl == prev[0] and idx < prev[1]):
                ancestor_info[anc_p.id] = (lvl, idx)

    # Batch-load person events and family marriage events
    raw_events_by_person = defaultdict(list)
    all_raw_locs = []
    if visible_by_id:
        for evt in Event.objects.filter(
            tree=tree,
            person_id__in=visible_by_id.keys(),
            event_type_code__in=TIME_MACHINE_EVENT_TYPES,
        ).select_related('place').only(
            'person_id', 'event_type_code', 'date', 'date_text', 'location',
            'place__name', 'place__locality', 'place__region', 'place__country',
        ):
            loc_str = (evt.place.name if evt.place_id else (evt.location or '')).strip()
            if loc_str:
                all_raw_locs.append(loc_str)
            raw_events_by_person[evt.person_id].append((
                _extract_event_year(evt),
                evt.event_type_code,
                (evt.date_text or '').strip(),
                loc_str,
                None,
            ))

        parents_by_fam = defaultdict(list)
        for fid, pid in FamilyMembership.objects.filter(
            person_id__in=visible_by_id.keys(),
            family_id__isnull=False,
            role_code__in=('father', 'mother'),
        ).values_list('family_id', 'person_id'):
            parents_by_fam[fid].append(pid)

        if parents_by_fam:
            for evt in Event.objects.filter(
                tree=tree,
                family_id__in=parents_by_fam.keys(),
                event_type_code='marriage',
            ).select_related('place').only(
                'family_id', 'event_type_code', 'date', 'date_text', 'location',
                'place__name', 'place__locality', 'place__region', 'place__country',
            ):
                yr = _extract_event_year(evt)
                if yr is None:
                    continue
                loc_str = (evt.place.name if evt.place_id else (evt.location or '')).strip()
                if loc_str:
                    all_raw_locs.append(loc_str)
                spouses = parents_by_fam.get(evt.family_id, [])
                for pid in spouses:
                    other_id = next((s for s in spouses if s != pid), None)
                    raw_events_by_person[pid].append((
                        yr,
                        'marriage',
                        (evt.date_text or str(yr)).strip(),
                        loc_str,
                        other_id,
                    ))

    normalize_loc, _raw_loc_map = _build_locality_normalizer(all_raw_locs)
    tag_groups, tags, tag_ids_by_person = _serialize_tag_metadata(tree, list(visible_by_id.keys()))

    current_year = datetime.date.today().year
    people_payload = []
    undated_count = 0
    year_pop_counter = Counter()
    event_year_counter = Counter()

    for person in visible_people:
        b_yr, d_yr = _parse_year_pair(person)
        p_raw_evts = raw_events_by_person.get(person.id, [])

        dated_evts = []
        fallback_town = ''
        for yr, etype, dtext, loc_str, spouse_id in p_raw_evts:
            town = (normalize_loc(loc_str) or '') if loc_str else ''
            if town and not fallback_town and etype in ('birth', 'baptism', 'residence', 'census', 'marriage'):
                fallback_town = town
            if yr is not None:
                dated_evts.append({
                    'year': yr,
                    'type': etype,
                    'label': TIME_MACHINE_EVENT_LABELS.get(etype, etype.title()),
                    'date_text': dtext or str(yr),
                    'town': town,
                    'location': loc_str,
                    'spouse_id': spouse_id,
                })
        dated_evts.sort(key=lambda e: (e['year'], 0 if e['type'] == 'birth' else (9 if e['type'] == 'death' else 5)))

        if not fallback_town:
            fallback_town = next((e['town'] for e in dated_evts if e['town']), '')

        if b_yr is None:
            b_yr = next((e['year'] for e in dated_evts if e['type'] in ('birth', 'baptism')), None)
        if d_yr is None:
            d_yr = next((e['year'] for e in dated_evts if e['type'] in ('death', 'burial')), None)

        start_est = False
        end_est = False
        if b_yr is not None and d_yr is not None:
            start_yr, end_yr = b_yr, max(d_yr, b_yr)
        elif b_yr is not None:
            start_yr = b_yr
            end_yr = current_year if person.status_code == 'living' else min(b_yr + 65, current_year)
            end_est = True
        elif d_yr is not None:
            end_yr = d_yr
            start_yr = d_yr - 60
            start_est = True
        elif dated_evts:
            start_yr = dated_evts[0]['year'] - 20
            end_yr = min(dated_evts[-1]['year'] + 25, current_year)
            start_est = True
            end_est = True
        else:
            undated_count += 1
            continue

        # Build compact chronological location changes [[year, town], ...]
        places_seq = []
        for e in dated_evts:
            if e['town']:
                if not places_seq or places_seq[-1][1] != e['town']:
                    places_seq.append([e['year'], e['town']])
            event_year_counter[e['year']] += 1

        # Compact milestone events (avoid duplicate birth/death if same year as baptism/burial)
        compact_evts = []
        seen_ev_keys = set()
        for e in dated_evts:
            ek = (e['year'], e['type'], e['town'])
            if ek in seen_ev_keys:
                continue
            seen_ev_keys.add(ek)
            spouse_name = ''
            if e['spouse_id'] and e['spouse_id'] in visible_by_id:
                sp = visible_by_id[e['spouse_id']]
                spouse_name = ' '.join(p.strip() for p in (sp.given_name, sp.family_name) if p and p.strip())
            compact_evts.append({
                'y': e['year'],
                't': e['type'],
                'l': e['label'],
                'loc': e['town'] or e['location'],
                'sp': spouse_name,
            })

        anc = ancestor_info.get(person.id)
        p_parts = [s.strip() for s in (person.given_name, person.family_name, person.suffix) if s and s.strip()]
        full_name = ' '.join(p_parts) or str(_('Unknown'))

        for yr in range(max(1000, start_yr), min(current_year, end_yr) + 1):
            year_pop_counter[yr] += 1

        people_payload.append({
            'id': person.id,
            'name': full_name,
            'family': (person.family_name or '').strip() or str(_('Unknown')),
            'years': format_years(person.year_range),
            'gender': person.gender_code,
            'url': person.get_absolute_url(),
            'time_machine_url': person.get_time_machine_url(),
            'fan_url': person.get_fan_url(),
            'map_url': person.get_map_url(),
            'start': start_yr,
            'end': end_yr,
            'start_est': start_est,
            'end_est': end_est,
            'birth_year': b_yr,
            'death_year': d_yr,
            'is_ancestor': anc is not None,
            'level': anc[0] if anc is not None else None,
            'index': anc[1] if anc is not None else None,
            'quadrant': _quadrant_from_index(anc[1]) if anc is not None else -1,
            'tag_ids': tag_ids_by_person.get(person.id, []),
            'primary_town': fallback_town,
            'places': places_seq,
            'events': compact_evts,
        })

    people_payload.sort(key=lambda r: (r['start'], r['family'].lower(), r['name'].lower()))

    if people_payload:
        min_year = min(p['start'] for p in people_payload)
        max_year = min(current_year, max(p['end'] for p in people_payload))
        peak_year = max(year_pop_counter.items(), key=lambda kv: (kv[1], kv[0]))[0] if year_pop_counter else min_year
        busiest_event_year = max(event_year_counter.items(), key=lambda kv: (kv[1], kv[0]))[0] if event_year_counter else peak_year
    else:
        min_year = 1800
        max_year = current_year
        peak_year = 1900
        busiest_event_year = 1900

    focus_birth_year = None
    focus_summary = None
    if focus_person and focus_person.id in visible_by_id:
        focus_summary = _serialize_person(focus_person, can_view_private, tag_ids=tag_ids_by_person.get(focus_person.id))
        fb, _fd = _parse_year_pair(focus_person)
        if fb and min_year <= fb <= max_year:
            focus_birth_year = fb

    # Default initial year: focus person's birth year if near rich family density, else peak year
    default_year = peak_year
    if focus_birth_year is not None and year_pop_counter.get(focus_birth_year, 0) >= max(3, int(year_pop_counter.get(peak_year, 0) * 0.35)):
        default_year = focus_birth_year

    people_picker = sorted(
        (
            {
                'id': p['id'],
                'name': p['name'],
                'years': p['years'],
                'gender': p['gender'],
                'url': p['time_machine_url'],
            }
            for p in people_payload
        ),
        key=lambda x: (x['name'].lower(), x['years']),
    )

    default_root_id = tree.root_person_id or (tree.me_person_id if can_view_private else None)
    year_url_template = reverse('trees:year.detail', args=[tree.slug, 1850])

    return {
        'tree': {
            'id': tree.id,
            'name': tree.name,
            'slug': tree.slug,
            'url': tree.get_absolute_url(),
        },
        'focus': focus_summary,
        'root_viz_url': tree.get_time_machine_url() if default_root_id else None,
        'is_root_person': bool(focus_person and default_root_id and focus_person.id == default_root_id),
        'year_url_template': year_url_template,
        'range': {
            'min_year': min_year,
            'max_year': max_year,
            'peak_year': peak_year,
            'peak_count': year_pop_counter.get(peak_year, 0),
            'busiest_event_year': busiest_event_year,
            'focus_birth_year': focus_birth_year,
            'default_year': default_year,
            'dated_people': len(people_payload),
            'undated_people': undated_count,
        },
        'tag_groups': tag_groups,
        'tags': tags,
        'people': people_payload,
        'people_picker': people_picker,
    }


# ---------------------------------------------------------------------------
# 9. Lineage Stripes ("Genealogy Stratigraphy" / Ancestor Tapestry)
# ---------------------------------------------------------------------------

def build_stripes_data(tree, focus_person, can_view_private, max_gen=10):
    """Build stratified ancestor tapestry payload for `tree` rooted at `focus_person`."""
    graph = _load_tree_graph_with_people(tree)
    people_by_id = graph['people_by_id']

    visible_people = [
        p for p in people_by_id.values()
        if can_view_private or p.visibility != Visibility.PRIVATE
    ]
    visible_ids = {p.id for p in visible_people}

    slot_by_index = {}
    if focus_person and focus_person.id in visible_ids:
        slot_by_index = _walk_ancestor_slots(focus_person.id, graph, max_gen=max_gen)

    slot_person_ids = sorted({
        p.id for p, _lvl in slot_by_index.values()
        if can_view_private or p.visibility != Visibility.PRIVATE
    })

    tag_groups, tags, tag_ids_by_person = _serialize_tag_metadata(tree, slot_person_ids)
    evidence_map = compute_person_evidence_map(tree, slot_person_ids)

    # Batch-load primary/birth towns for slot ancestors
    raw_town_by_pid = {}
    all_raw_locs = []
    if slot_person_ids:
        evt_priority = {'birth': 0, 'baptism': 1, 'marriage': 2, 'residence': 3, 'census': 4, 'death': 5, 'burial': 6}
        best_rank = {}
        for evt in Event.objects.filter(
            tree=tree,
            person_id__in=slot_person_ids,
            event_type_code__in=tuple(evt_priority.keys()),
        ).select_related('place').only('person_id', 'event_type_code', 'location', 'place__name'):
            loc_str = (evt.place.name if evt.place_id else (evt.location or '')).strip()
            if not loc_str:
                continue
            rank = evt_priority.get(evt.event_type_code, 9)
            if rank < best_rank.get(evt.person_id, 99):
                best_rank[evt.person_id] = rank
                raw_town_by_pid[evt.person_id] = loc_str
                all_raw_locs.append(loc_str)

    normalize_loc, _raw_loc_map = _build_locality_normalizer(all_raw_locs)
    town_by_pid = {pid: (normalize_loc(loc) or '') for pid, loc in raw_town_by_pid.items()}

    # Count pedigree-collapse occurrences across slots
    slot_counts_by_pid = Counter(p.id for p, _lvl in slot_by_index.values())
    town_counts = Counter()
    group_hit_counts = Counter()
    tag_group_by_tid = {t['id']: t['group_id'] for t in tags if t.get('group_id') is not None}

    slots_payload = {}
    max_populated_gen = 0
    unique_visible_pids = set()
    documented_unique = 0

    for idx, (person, lvl) in sorted(slot_by_index.items()):
        if lvl > max_gen:
            continue
        is_private = (not can_view_private) and (person.visibility == Visibility.PRIVATE)
        if is_private:
            slots_payload[str(idx)] = {
                'index': idx,
                'level': lvl,
                'quadrant': _quadrant_from_index(idx),
                'name': str(_('Private')),
                'years': '',
                'gender': 'unknown',
                'tag_ids': [],
                'town': '',
                'tier': 0,
                'citation_count': 0,
                'implex_count': 1,
                'url': None,
                'stripes_url': None,
                'fan_url': None,
                'map_url': None,
                'private': True,
            }
            if lvl > max_populated_gen:
                max_populated_gen = lvl
            continue

        max_populated_gen = max(max_populated_gen, lvl)
        p_tids = tag_ids_by_person.get(person.id, [])
        ev = evidence_map.get(person.id, {'tier': 0, 'citation_count': 0, 'image_count': 0, 'transcription_count': 0})
        town = town_by_pid.get(person.id, '')

        if person.id not in unique_visible_pids:
            unique_visible_pids.add(person.id)
            if ev['tier'] > 0:
                documented_unique += 1
        if town:
            town_counts[town] += 1
        for tid in p_tids:
            gid = tag_group_by_tid.get(tid)
            if gid is not None:
                group_hit_counts[gid] += 1

        parts = [s.strip() for s in (person.given_name, person.family_name, person.suffix) if s and s.strip()]
        full_name = ' '.join(parts) or str(_('Unknown'))

        slots_payload[str(idx)] = {
            'id': person.id,
            'index': idx,
            'level': lvl,
            'quadrant': _quadrant_from_index(idx),
            'name': full_name,
            'family': (person.family_name or '').strip(),
            'years': format_years(person.year_range),
            'gender': person.gender_code,
            'tag_ids': p_tids,
            'town': town,
            'tier': ev['tier'],
            'citation_count': ev['citation_count'],
            'implex_count': slot_counts_by_pid.get(person.id, 1),
            'url': person.get_absolute_url(),
            'stripes_url': person.get_stripes_url(),
            'fan_url': person.get_fan_url(),
            'map_url': person.get_map_url(),
            'private': False,
        }

    top_towns = [name for name, _cnt in town_counts.most_common(12)]

    # Pick the richest default color mode: lob::* -> sur::* -> evidence -> quadrant
    default_color_mode = 'quadrant'
    lob_group = next((g for g in tag_groups if (g.get('prefix') or '').lower() == 'lob::'), None)
    sur_group = next((g for g in tag_groups if (g.get('prefix') or '').lower() == 'sur::'), None)
    if lob_group and group_hit_counts.get(lob_group['id'], 0) > 0:
        default_color_mode = f'group:{lob_group["id"]}'
    elif sur_group and group_hit_counts.get(sur_group['id'], 0) > 0:
        default_color_mode = f'group:{sur_group["id"]}'
    elif documented_unique > 0:
        default_color_mode = 'evidence'

    unique_count = len(unique_visible_pids)
    implex_slots = sum(1 for s in slots_payload.values() if s.get('implex_count', 1) > 1)
    default_gens = min(max(max_populated_gen, 4), 8)

    focus_summary = (
        _serialize_person(focus_person, can_view_private, tag_ids=tag_ids_by_person.get(focus_person.id))
        if focus_person and focus_person.id in visible_ids
        else None
    )
    default_root_id = tree.root_person_id or (tree.me_person_id if can_view_private else None)

    people_picker = sorted(
        (
            {
                'id': p.id,
                'name': ' '.join(s.strip() for s in (p.given_name, p.family_name) if s and s.strip()) or str(_('Unknown')),
                'years': format_years(p.year_range),
                'gender': p.gender_code,
                'url': p.get_stripes_url(),
            }
            for p in visible_people
        ),
        key=lambda x: (x['name'].lower(), x['years']),
    )

    return {
        'tree': {
            'id': tree.id,
            'name': tree.name,
            'slug': tree.slug,
            'url': tree.get_absolute_url(),
        },
        'focus': focus_summary,
        'root_viz_url': tree.get_stripes_url() if default_root_id else None,
        'is_root_person': bool(focus_person and default_root_id and focus_person.id == default_root_id),
        'default_color_mode': default_color_mode,
        'default_gens': default_gens,
        'max_populated_gen': max_populated_gen,
        'max_gen': max_gen,
        'summary': {
            'unique_ancestors': unique_count,
            'filled_slots': len(slots_payload),
            'implex_slots': implex_slots,
            'documented_count': documented_unique,
            'documented_pct': round((documented_unique / unique_count) * 100.0, 1) if unique_count else 0.0,
        },
        'tag_groups': tag_groups,
        'tags': tags,
        'top_towns': top_towns,
        'slots': slots_payload,
        'people_picker': people_picker,
    }


# ---------------------------------------------------------------------------
# 10. Full-Subtree Force-Directed Family Constellation
# ---------------------------------------------------------------------------

def build_constellation_data(tree, focus_person, can_view_private, max_nodes=2500):
    """Build full-subtree force-directed graph payload with BFS hop/generation metadata."""
    graph = _load_tree_graph_with_people(tree)
    people_by_id = graph['people_by_id']
    parents_by_family = graph['parents_by_family']
    children_by_family = graph['children_by_family']

    visible_ids = {
        pid for pid, p in people_by_id.items()
        if can_view_private or p.visibility != Visibility.PRIVATE
    }

    # Build undirected parent & spouse adjacency among visible people
    adj = defaultdict(list)  # pid -> list[(other_pid, kind, gen_delta)]
    edge_pairs = []
    seen_edges = set()

    for fam_id, par_map in parents_by_family.items():
        par_ids = [pid for pid in par_map.values() if pid in visible_ids]
        # Spouse edge between co-parents
        if len(par_ids) >= 2:
            for i in range(len(par_ids)):
                for j in range(i + 1, len(par_ids)):
                    p1, p2 = par_ids[i], par_ids[j]
                    if p1 == p2:
                        continue
                    a, b = (p1, p2) if p1 < p2 else (p2, p1)
                    ek = ('s', a, b)
                    if ek not in seen_edges:
                        seen_edges.add(ek)
                        edge_pairs.append((a, b, 'spouse'))
                        adj[a].append((b, 'spouse', 0))
                        adj[b].append((a, 'spouse', 0))

        # Parent -> child edges
        for child_id in children_by_family.get(fam_id, ()):
            if child_id not in visible_ids:
                continue
            for par_id in par_ids:
                if par_id == child_id:
                    continue
                ek = ('p', par_id, child_id)
                if ek not in seen_edges:
                    seen_edges.add(ek)
                    edge_pairs.append((par_id, child_id, 'parent'))
                    adj[child_id].append((par_id, 'parent', 1))
                    adj[par_id].append((child_id, 'parent', -1))

    # BFS from focus_person for hop distance and signed generational offset
    focus_id = focus_person.id if (focus_person and focus_person.id in visible_ids) else None
    if focus_id is None and visible_ids:
        # Fallback to highest-degree visible person
        focus_id = max(visible_ids, key=lambda pid: len(adj.get(pid, ())))

    hop_by_pid = {}
    gen_offset_by_pid = {}
    if focus_id is not None:
        hop_by_pid[focus_id] = 0
        gen_offset_by_pid[focus_id] = 0
        q = deque([focus_id])
        while q:
            cur = q.popleft()
            cur_hop = hop_by_pid[cur]
            cur_gen = gen_offset_by_pid[cur]
            for nxt, _kind, g_delta in adj.get(cur, ()):
                if nxt not in hop_by_pid:
                    hop_by_pid[nxt] = cur_hop + 1
                    gen_offset_by_pid[nxt] = cur_gen + g_delta
                    q.append(nxt)

    # Cap extreme trees (> max_nodes) by prioritizing closest hops to focus_person
    if len(visible_ids) > max_nodes:
        ordered_ids = sorted(
            visible_ids,
            key=lambda pid: (hop_by_pid.get(pid, 9999), -len(adj.get(pid, ())), pid),
        )[:max_nodes]
        included_ids = set(ordered_ids)
    else:
        included_ids = visible_ids

    ancestor_info = {}
    if focus_id is not None:
        for idx, (anc_p, lvl) in _walk_ancestor_slots(focus_id, graph, max_gen=14).items():
            if anc_p.id not in included_ids:
                continue
            prev = ancestor_info.get(anc_p.id)
            if prev is None or lvl < prev[0] or (lvl == prev[0] and idx < prev[1]):
                ancestor_info[anc_p.id] = (lvl, idx)

    tag_groups, tags, tag_ids_by_person = _serialize_tag_metadata(tree, list(included_ids))
    tag_group_by_tid = {t['id']: t['group_id'] for t in tags if t.get('group_id') is not None}
    group_hit_counts = Counter()

    surname_counts = Counter()
    nodes_payload = []
    for pid in sorted(included_ids):
        p = people_by_id[pid]
        fam = (p.family_name or '').strip()
        if fam:
            surname_counts[fam] += 1
        p_tids = tag_ids_by_person.get(pid, [])
        for tid in p_tids:
            gid = tag_group_by_tid.get(tid)
            if gid is not None:
                group_hit_counts[gid] += 1

        anc = ancestor_info.get(pid)
        b_yr, _d_yr = _parse_year_pair(p)
        parts = [s.strip() for s in (p.given_name, p.family_name, p.suffix) if s and s.strip()]
        full_name = ' '.join(parts) or str(_('Unknown'))
        deg = sum(1 for nxt, _ek, _gd in adj.get(pid, ()) if nxt in included_ids)

        nodes_payload.append({
            'id': pid,
            'name': full_name,
            'family': fam or str(_('Unknown')),
            'years': format_years(p.year_range),
            'birth_year': b_yr,
            'gender': p.gender_code,
            'hop': hop_by_pid.get(pid),
            'level': gen_offset_by_pid.get(pid),
            'is_ancestor': anc is not None,
            'quadrant': _quadrant_from_index(anc[1]) if anc is not None else -1,
            'tag_ids': p_tids,
            'degree': deg,
            'url': p.get_absolute_url(),
            'constellation_url': p.get_constellation_url(),
            'fan_url': p.get_fan_url(),
            'map_url': p.get_map_url(),
        })

    edges_payload = [
        {'s': a, 't': b, 'k': kind}
        for a, b, kind in edge_pairs
        if a in included_ids and b in included_ids
    ]

    top_surnames = [name for name, _cnt in surname_counts.most_common(12)]

    # Pick rich default color mode: sur::* -> lob::* -> generation
    default_color_mode = 'generation'
    sur_group = next((g for g in tag_groups if (g.get('prefix') or '').lower() == 'sur::'), None)
    lob_group = next((g for g in tag_groups if (g.get('prefix') or '').lower() == 'lob::'), None)
    if sur_group and group_hit_counts.get(sur_group['id'], 0) > 0:
        default_color_mode = f'group:{sur_group["id"]}'
    elif lob_group and group_hit_counts.get(lob_group['id'], 0) > 0:
        default_color_mode = f'group:{lob_group["id"]}'

    focus_obj = people_by_id.get(focus_id) if focus_id is not None else None
    focus_summary = (
        _serialize_person(focus_obj, can_view_private, tag_ids=tag_ids_by_person.get(focus_obj.id))
        if focus_obj is not None
        else None
    )
    default_root_id = tree.root_person_id or (tree.me_person_id if can_view_private else None)
    default_scope = 'all' if len(nodes_payload) <= 650 else 'neighborhood'

    return {
        'tree': {
            'id': tree.id,
            'name': tree.name,
            'slug': tree.slug,
            'url': tree.get_absolute_url(),
        },
        'focus': focus_summary,
        'root_viz_url': tree.get_constellation_url() if default_root_id else None,
        'is_root_person': bool(focus_obj and default_root_id and focus_obj.id == default_root_id),
        'default_scope': default_scope,
        'default_color_mode': default_color_mode,
        'relation_url_template': reverse('trees:person.relation', args=[tree.slug, 111111, 222222]),
        'summary': {
            'total_visible': len(visible_ids),
            'node_count': len(nodes_payload),
            'edge_count': len(edges_payload),
            'truncated': len(visible_ids) > len(nodes_payload),
        },
        'tag_groups': tag_groups,
        'tags': tags,
        'top_surnames': top_surnames,
        'nodes': nodes_payload,
        'edges': edges_payload,
    }



