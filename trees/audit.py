"""Visibility-aware Data Quality & Research Audit engine for TreeHoster.

Runs fast, batch-loaded consistency checks across a single Tree:
- Chronological & biological plausibility (death before birth, implausible
  lifespan, parent age at child's birth, post-death births/marriages/events)
- Potential duplicate people (same normalized surname + first given name & close
  birth year)
- Archival documentation gaps (unlinked citations, scan-only citations needing
  transcription, undocumented direct ancestors)
- Completeness & geographic gaps (direct ancestor brick walls, ungeocoded
  places, people missing birth years)
"""

from collections import defaultdict
import re

from django.db.models import Count, Q

from trees.models import (
    Citation,
    Event,
    EventCitation,
    FamilyMembership,
    Person,
    PersonCitation,
    Place,
    Visibility,
)


POST_DEATH_EVENT_TYPES = frozenset({'burial', 'probate', 'cremation', 'will'})
MIN_PARENT_AGE = 14
MAX_MOTHER_AGE = 55
MAX_FATHER_AGE = 75
MAX_LIFESPAN = 115

_NON_ALPHA_RE = re.compile(r'[^a-z0-9]+')


def _year_of(dt):
    return dt.year if dt else None


def _norm_token(value):
    if not value:
        return ''
    return _NON_ALPHA_RE.sub('', str(value).strip().lower())


def _first_given(given_name):
    if not given_name:
        return ''
    parts = str(given_name).strip().split()
    return _norm_token(parts[0]) if parts else ''


def build_tree_audit(tree, *, can_view_private: bool = False):
    """Compute a complete, visibility-safe research audit dict for ``tree``."""
    person_qs = Person.objects.filter(tree=tree).select_related('gender')
    if not can_view_private:
        person_qs = person_qs.exclude(visibility=Visibility.PRIVATE)
    people = list(person_qs.order_by('id'))
    people_by_id = {p.id: p for p in people}
    visible_ids = set(people_by_id.keys())

    # Batch load biological family memberships involving visible people
    fam_parents = defaultdict(dict)   # family_id -> {'father': Person, 'mother': Person}
    fam_children = defaultdict(list)  # family_id -> [Person, ...]
    parent_roles_for_child = defaultdict(set)  # child_id -> {'father', 'mother'}

    memberships = (
        FamilyMembership.objects.filter(
            person_id__in=visible_ids,
            family_id__isnull=False,
        )
        .values_list('family_id', 'person_id', 'role_code', 'relationship_type_code')
    )
    for fam_id, pid, role_code, rel_type in memberships:
        p = people_by_id.get(pid)
        if not p:
            continue
        if role_code in ('father', 'mother'):
            fam_parents[fam_id][role_code] = p
        elif role_code == 'child' and (rel_type in (None, '', 'biological')):
            fam_children[fam_id].append(p)

    for fam_id, children in fam_children.items():
        parents = fam_parents.get(fam_id, {})
        for child in children:
            if 'father' in parents:
                parent_roles_for_child[child.id].add('father')
            if 'mother' in parents:
                parent_roles_for_child[child.id].add('mother')

    # Batch load events for visible people and families
    person_events = defaultdict(list)
    family_events = defaultdict(list)
    events_qs = (
        Event.objects.filter(tree=tree)
        .select_related('event_type')
        .order_by('date', 'id')
    )
    for evt in events_qs:
        if evt.person_id and evt.person_id in visible_ids:
            person_events[evt.person_id].append(evt)
        elif evt.family_id and evt.family_id in fam_parents:
            family_events[evt.family_id].append(evt)

    # Derive best birth/death date per visible person (model fields or primary event fallback)
    birth_date_by_id = {}
    death_date_by_id = {}
    for p in people:
        b = p.birth_date
        d = p.death_date
        if not b or not d:
            for evt in person_events.get(p.id, ()):
                if evt.event_type_code == 'birth' and evt.date and not b:
                    b = evt.date
                elif evt.event_type_code == 'death' and evt.date and not d:
                    d = evt.date
        birth_date_by_id[p.id] = b
        death_date_by_id[p.id] = d

    # ------------------------------------------------------------------
    # 1. Chronological & Biological Plausibility Issues
    # ------------------------------------------------------------------
    chronology_issues = []

    def add_issue(severity, code, summary, detail, person=None, related_person=None, event=None):
        chronology_issues.append({
            'severity': severity,  # 'error' or 'warning'
            'code': code,
            'summary': summary,
            'detail': detail,
            'person': person,
            'related_person': related_person,
            'event': event,
        })

    for p in people:
        b = birth_date_by_id.get(p.id)
        d = death_date_by_id.get(p.id)
        if b and d:
            if d < b:
                add_issue(
                    'error',
                    'death_before_birth',
                    'Death before birth',
                    f'Born {b.isoformat()}, died {d.isoformat()}.',
                    person=p,
                )
            else:
                age_years = (d - b).days / 365.2425
                if age_years > MAX_LIFESPAN:
                    add_issue(
                        'warning',
                        'implausible_lifespan',
                        f'Lifespan exceeds {MAX_LIFESPAN} years',
                        f'Calculated age {int(age_years)} ({b.year}–{d.year}).',
                        person=p,
                    )

        for evt in person_events.get(p.id, ()):
            if not evt.date:
                continue
            if evt.event_type_code in ('birth', 'death'):
                continue
            if b and evt.date < b:
                add_issue(
                    'warning',
                    'event_before_birth',
                    f'{evt.event_type.name} before birth',
                    f'{evt.event_type.name} dated {evt.date.isoformat()} precedes birth ({b.isoformat()}).',
                    person=p,
                    event=evt,
                )
            elif d and evt.event_type_code not in POST_DEATH_EVENT_TYPES and (evt.date - d).days > 366:
                add_issue(
                    'warning',
                    'event_after_death',
                    f'{evt.event_type.name} after death',
                    f'{evt.event_type.name} dated {evt.date.isoformat()} occurs after death ({d.isoformat()}).',
                    person=p,
                    event=evt,
                )

    # Parent-child & marriage chronology checks
    for fam_id, parents in fam_parents.items():
        children = fam_children.get(fam_id, ())
        for child in children:
            cb = birth_date_by_id.get(child.id)
            if not cb:
                continue
            for role_code, parent in parents.items():
                pb = birth_date_by_id.get(parent.id)
                pd = death_date_by_id.get(parent.id)
                role_label = 'Mother' if role_code == 'mother' else 'Father'
                if pb:
                    parent_age = (cb - pb).days / 365.2425
                    if parent_age < MIN_PARENT_AGE:
                        add_issue(
                            'error',
                            'parent_too_young',
                            f'{role_label} under {MIN_PARENT_AGE} at child’s birth',
                            f'{parent.name} was ~{int(parent_age)} when {child.name} was born ({cb.year}).',
                            person=parent,
                            related_person=child,
                        )
                    else:
                        max_age = MAX_MOTHER_AGE if role_code == 'mother' else MAX_FATHER_AGE
                        if parent_age > max_age:
                            add_issue(
                                'warning',
                                'parent_too_old',
                                f'{role_label} over {max_age} at child’s birth',
                                f'{parent.name} was ~{int(parent_age)} when {child.name} was born ({cb.year}).',
                                person=parent,
                                related_person=child,
                            )
                if pd:
                    posthumous_allowance = 0 if role_code == 'mother' else 300
                    if (cb - pd).days > posthumous_allowance:
                        add_issue(
                            'error',
                            'child_after_parent_death',
                            f'Child born after {role_label.lower()}’s death',
                            f'{child.name} born {cb.isoformat()}, after {parent.name} died {pd.isoformat()}.',
                            person=parent,
                            related_person=child,
                        )

        for evt in family_events.get(fam_id, ()):
            if evt.event_type_code != 'marriage' or not evt.date:
                continue
            for parent in parents.values():
                pb = birth_date_by_id.get(parent.id)
                pd = death_date_by_id.get(parent.id)
                if pb and evt.date < pb:
                    add_issue(
                        'error',
                        'marriage_before_birth',
                        'Marriage before spouse’s birth',
                        f'Marriage ({evt.date.isoformat()}) precedes {parent.name}’s birth ({pb.isoformat()}).',
                        person=parent,
                        event=evt,
                    )
                elif pd and evt.date > pd:
                    add_issue(
                        'error',
                        'marriage_after_death',
                        'Marriage after spouse’s death',
                        f'Marriage ({evt.date.isoformat()}) occurs after {parent.name}’s death ({pd.isoformat()}).',
                        person=parent,
                        event=evt,
                    )

    chronology_issues.sort(key=lambda item: (0 if item['severity'] == 'error' else 1, item['code']))

    # ------------------------------------------------------------------
    # 2. Potential Duplicate People
    # ------------------------------------------------------------------
    duplicate_candidates = []
    buckets = defaultdict(list)
    for p in people:
        fam_key = _norm_token(p.family_name)
        giv_key = _first_given(p.given_name)
        if not fam_key or not giv_key:
            continue
        buckets[(fam_key, giv_key)].append(p)

    seen_pairs = set()
    for _key, group in buckets.items():
        if len(group) < 2:
            continue
        for idx, p1 in enumerate(group):
            y1 = _year_of(birth_date_by_id.get(p1.id))
            for p2 in group[idx + 1:]:
                if p1.gender_code != p2.gender_code and 'unknown' not in (p1.gender_code, p2.gender_code):
                    continue
                y2 = _year_of(birth_date_by_id.get(p2.id))
                reason = None
                if y1 is not None and y2 is not None:
                    diff = abs(y1 - y2)
                    if diff <= 2:
                        reason = 'Same name & birth year' if diff == 0 else f'Same name, birth years {diff} yr apart'
                elif _norm_token(p1.given_name) == _norm_token(p2.given_name) and len(_norm_token(p1.given_name)) >= 4:
                    reason = 'Identical full name (missing birth year)'
                if reason:
                    pair_key = (min(p1.id, p2.id), max(p1.id, p2.id))
                    if pair_key not in seen_pairs:
                        seen_pairs.add(pair_key)
                        duplicate_candidates.append({
                            'person_a': p1,
                            'person_b': p2,
                            'reason': reason,
                        })

    # ------------------------------------------------------------------
    # 3. Documentation & Citation Gaps
    # ------------------------------------------------------------------
    pc_vis_q = Q() if can_view_private else ~Q(person_citation_set__person__visibility=Visibility.PRIVATE)
    ec_vis_q = (
        Q()
        if can_view_private
        else (Q(event_citation_set__event__person__isnull=True) | ~Q(event_citation_set__event__person__visibility=Visibility.PRIVATE))
    )
    annotated_citations = list(
        Citation.objects.filter(tree=tree)
        .select_related('source')
        .annotate(
            transcription_count=Count('transcription_set', distinct=True),
            image_count=Count('image_set', distinct=True),
            person_count=Count('person_citation_set', filter=pc_vis_q, distinct=True),
            event_count=Count('event_citation_set', filter=ec_vis_q, distinct=True),
        )
        .order_by('source__name', 'date', 'id')
    )
    unlinked_citations = [
        c for c in annotated_citations if c.person_count == 0 and c.event_count == 0
    ]
    scan_only_citations = [
        c for c in annotated_citations if c.image_count > 0 and c.transcription_count == 0
    ]

    # Direct ancestors lacking any primary/linked citations
    cited_person_ids = set(
        PersonCitation.objects.filter(person_id__in=visible_ids).values_list('person_id', flat=True)
    )
    cited_person_ids.update(
        EventCitation.objects.filter(event__person_id__in=visible_ids).values_list('event__person_id', flat=True)
    )
    # Also count family event citations (e.g., marriage records) as documenting the spouses
    cited_family_ids = set(
        EventCitation.objects.filter(event__tree=tree, event__family_id__isnull=False)
        .values_list('event__family_id', flat=True)
    )
    for fam_id in cited_family_ids:
        for parent in fam_parents.get(fam_id, {}).values():
            cited_person_ids.add(parent.id)

    direct_ancestors = sorted(
        [p for p in people if p.direct_ancestor_index is not None],
        key=lambda p: (p.direct_ancestor_level or 0, p.direct_ancestor_index or 0),
    )
    undocumented_ancestors = [
        p for p in direct_ancestors if p.id not in cited_person_ids
    ]

    # ------------------------------------------------------------------
    # 4. Completeness & Geographic Gaps
    # ------------------------------------------------------------------
    brick_walls = []
    for p in direct_ancestors:
        roles = parent_roles_for_child.get(p.id, set())
        missing = []
        if 'father' not in roles:
            missing.append('Father')
        if 'mother' not in roles:
            missing.append('Mother')
        if missing:
            brick_walls.append({
                'person': p,
                'generation': p.direct_ancestor_level or 0,
                'missing_label': ' & '.join(missing),
                'both_missing': len(missing) == 2,
                'is_cited': p.id in cited_person_ids,
            })

    evt_vis_q = Q(event_set__tree=tree)
    if not can_view_private:
        evt_vis_q &= (Q(event_set__person__isnull=True) | ~Q(event_set__person__visibility=Visibility.PRIVATE))
    unmapped_places = list(
        Place.objects.filter(tree=tree, latitude__isnull=True)
        .annotate(event_count=Count('event_set', filter=evt_vis_q, distinct=True))
        .filter(event_count__gt=0)
        .order_by('-event_count', 'name')
    )

    missing_birth_people = [p for p in people if birth_date_by_id.get(p.id) is None]
    missing_birth_people.sort(
        key=lambda p: (
            0 if p.direct_ancestor_index is not None else 1,
            p.direct_ancestor_level if p.direct_ancestor_level is not None else 999,
            (p.family_name or '').lower(),
            (p.given_name or '').lower(),
        )
    )

    error_count = sum(1 for i in chronology_issues if i['severity'] == 'error')
    warning_count = sum(1 for i in chronology_issues if i['severity'] == 'warning')

    return {
        'summary': {
            'total_people': len(people),
            'direct_ancestors_count': len(direct_ancestors),
            'chronology_total': len(chronology_issues),
            'chronology_errors': error_count,
            'chronology_warnings': warning_count,
            'duplicates_count': len(duplicate_candidates),
            'unlinked_citations_count': len(unlinked_citations),
            'scan_only_citations_count': len(scan_only_citations),
            'undocumented_ancestors_count': len(undocumented_ancestors),
            'brick_walls_count': len(brick_walls),
            'unmapped_places_count': len(unmapped_places),
            'missing_birth_count': len(missing_birth_people),
        },
        'chronology_issues': chronology_issues,
        'duplicate_candidates': duplicate_candidates,
        'unlinked_citations': unlinked_citations,
        'scan_only_citations': scan_only_citations,
        'undocumented_ancestors': undocumented_ancestors,
        'brick_walls': brick_walls,
        'unmapped_places': unmapped_places,
        'missing_birth_people': missing_birth_people[:50],
        'missing_birth_truncated': len(missing_birth_people) > 50,
    }
