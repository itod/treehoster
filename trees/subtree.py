"""Graph utilities for TreeHoster root-person subtree scoping and build-time pruning.

Both runtime visibility (``Tree.update_person_visibility``) and build-time pruning
(``prune_tree_to_root``) share ``classify_tree_scope`` so they always agree 100%
on which people belong to an ``all``, ``upstream``, or ``downstream`` subtree.
"""

from collections import defaultdict, deque

from django.db import transaction
from django.db.models import Count


def _build_tree_graph(tree):
    """Load the tree's person IDs and family edges in 2 lightweight queries."""
    from .models import FamilyMembership, Person

    all_person_ids = set(
        Person.objects.filter(tree_id=tree.id).values_list('id', flat=True)
    )

    parents_by_family = defaultdict(set)
    children_by_family = defaultdict(set)
    bio_parents_by_child = defaultdict(set)
    families_by_parent = defaultdict(set)
    families_by_child = defaultdict(set)

    memberships = FamilyMembership.objects.filter(
        person__tree_id=tree.id,
        family_id__isnull=False,
    ).values_list('family_id', 'person_id', 'role_code', 'relationship_type_code')

    raw_bio_child_families = defaultdict(set)
    for fam_id, person_id, role_code, rel_type in memberships:
        if role_code in ('father', 'mother'):
            parents_by_family[fam_id].add(person_id)
            families_by_parent[person_id].add(fam_id)
        elif role_code == 'child':
            children_by_family[fam_id].add(person_id)
            families_by_child[person_id].add(fam_id)
            if rel_type == 'biological':
                raw_bio_child_families[person_id].add(fam_id)

    for child_id, fam_ids in raw_bio_child_families.items():
        for fam_id in fam_ids:
            bio_parents_by_child[child_id].update(parents_by_family.get(fam_id, ()))

    return {
        'all_person_ids': all_person_ids,
        'parents_by_family': parents_by_family,
        'children_by_family': children_by_family,
        'bio_parents_by_child': bio_parents_by_child,
        'families_by_parent': families_by_parent,
        'families_by_child': families_by_child,
    }


def _collect_strict_descendants(root_id, graph):
    """Return all strict descendants of ``root_id`` (excluding ``root_id``)."""
    families_by_parent = graph['families_by_parent']
    children_by_family = graph['children_by_family']

    descendants = set()
    queue = deque([root_id])
    visited = {root_id}
    while queue:
        pid = queue.popleft()
        for fam_id in families_by_parent.get(pid, ()):
            for child_id in children_by_family.get(fam_id, ()):
                if child_id not in visited:
                    visited.add(child_id)
                    descendants.add(child_id)
                    queue.append(child_id)
    return descendants


def classify_tree_scope(tree, root_person, scope):
    """Partition all person IDs in ``tree`` into ``(included_ids, excluded_ids)``.

    Scopes:
      - ``'all'``: every person in ``tree`` is included.
      - ``'upstream'``: ``root_person``, all of ``root_person``'s ancestors, and
        all relatives reachable downward from those ancestors (siblings, aunts/uncles,
        cousins, and their spouses) without ever crossing downward through
        ``root_person`` or into ``root_person``'s own spouse/descendant families.
      - ``'downstream'``: ``root_person``, ``root_person``'s spouse(s), all
        descendants of ``root_person``, and descendants' spouses.
    """
    from .models import RootScope

    graph = _build_tree_graph(tree)
    all_ids = graph['all_person_ids']

    if not root_person or scope == RootScope.ALL:
        return set(all_ids), set()

    root_id = root_person.id
    if root_id not in all_ids:
        return set(), set(all_ids)

    parents_by_family = graph['parents_by_family']
    children_by_family = graph['children_by_family']
    families_by_parent = graph['families_by_parent']
    families_by_child = graph['families_by_child']

    if scope == RootScope.UPSTREAM:
        # 1. Walk upward from root_person to collect root_person + all ancestors.
        ancestors = {root_id}
        up_queue = deque([root_id])
        while up_queue:
            pid = up_queue.popleft()
            for fam_id in families_by_child.get(pid, ()):
                for parent_id in parents_by_family.get(fam_id, ()):
                    if parent_id not in ancestors:
                        ancestors.add(parent_id)
                        up_queue.append(parent_id)

        # 2. Hard barrier: block every family where root_person is a father/mother.
        blocked_families = set(families_by_parent.get(root_id, ()))

        # 3. Walk downward from every strict ancestor through non-blocked families.
        included_ids = set(ancestors)
        visited_down = set(ancestors)
        down_queue = deque(ancestors - {root_id})
        while down_queue:
            pid = down_queue.popleft()
            for fam_id in families_by_parent.get(pid, ()):
                if fam_id in blocked_families:
                    continue
                # Include spouses in this family without walking up into their parents.
                included_ids.update(parents_by_family.get(fam_id, ()))
                for child_id in children_by_family.get(fam_id, ()):
                    if child_id == root_id:
                        continue
                    included_ids.add(child_id)
                    if child_id not in visited_down:
                        visited_down.add(child_id)
                        down_queue.append(child_id)

        # Guarantee strict descendants of root_person can never leak in even under pedigree collapse.
        strict_descendants = _collect_strict_descendants(root_id, graph)
        included_ids -= strict_descendants

        included_ids &= all_ids
        excluded_ids = all_ids - included_ids
        return included_ids, excluded_ids

    if scope == RootScope.DOWNSTREAM:
        included_ids = {root_id}
        visited_down = {root_id}
        down_queue = deque([root_id])
        while down_queue:
            pid = down_queue.popleft()
            for fam_id in families_by_parent.get(pid, ()):
                # Include root_person's spouse(s) and descendants' spouses,
                # without walking upward into their parents.
                included_ids.update(parents_by_family.get(fam_id, ()))
                for child_id in children_by_family.get(fam_id, ()):
                    included_ids.add(child_id)
                    if child_id not in visited_down:
                        visited_down.add(child_id)
                        down_queue.append(child_id)

        included_ids &= all_ids
        excluded_ids = all_ids - included_ids
        return included_ids, excluded_ids

    return set(all_ids), set()


def compute_generation_offset(tree, ancestor_person, descendant_person):
    """Return shortest biological generation distance from ``descendant_person`` up to ``ancestor_person``.

    Returns ``0`` if they are the same person, a positive integer ``k`` if
    ``descendant_person`` is a direct biological descendant of ``ancestor_person``,
    or ``None`` if no biological ancestor path exists.
    """
    if not ancestor_person or not descendant_person:
        return None
    if ancestor_person.id == descendant_person.id:
        return 0

    graph = _build_tree_graph(tree)
    bio_parents = graph['bio_parents_by_child']

    visited = {descendant_person.id}
    queue = deque([(descendant_person.id, 0)])
    while queue:
        pid, depth = queue.popleft()
        for parent_id in bio_parents.get(pid, ()):
            if parent_id == ancestor_person.id:
                return depth + 1
            if parent_id not in visited:
                visited.add(parent_id)
                queue.append((parent_id, depth + 1))
    return None


def prune_tree_to_root(tree, root_person, scope, *, me_person=None):
    """Physically delete excluded people and orphaned families/citations/sources from ``tree``.

    If ``scope == RootScope.UPSTREAM`` and ``me_person`` is being pruned away while being
    a direct biological descendant of ``root_person``, automatically records
    ``tree.me_generation_offset`` and ``tree.me_gender`` before removing ``me_person`` so
    relationship descriptions to "me" remain exact with zero living/downstream data stored.
    """
    from .models import Citation, Family, Person, RootScope, Source, Visibility

    included_ids, excluded_ids = classify_tree_scope(tree, root_person, scope)

    me_generation_offset = tree.me_generation_offset
    me_gender = tree.me_gender

    if me_person is None and tree.me_person_id:
        me_person = tree.me_person

    if me_person is not None and me_person.id in excluded_ids:
        if scope == RootScope.UPSTREAM:
            offset = compute_generation_offset(tree, root_person, me_person)
            if offset is not None and offset > 0:
                me_generation_offset = offset
                me_gender = me_person.gender
        me_person_after = None
    else:
        me_person_after = me_person
        if me_person_after is not None:
            me_generation_offset = None
            me_gender = None

    with transaction.atomic():
        tree.root_person = root_person
        tree.root_scope = scope
        tree.me_person = me_person_after
        tree.me_generation_offset = me_generation_offset
        tree.me_gender = me_gender
        tree.save(
            update_fields=[
                'root_person',
                'root_scope',
                'me_person',
                'me_generation_offset',
                'me_gender',
                'date_modified',
            ]
        )

        deleted_people = 0
        if excluded_ids:
            deleted_people = Person.objects.filter(
                tree=tree,
                id__in=excluded_ids,
            ).count()
            Person.objects.filter(tree=tree, id__in=excluded_ids).delete()

        # Remove families left with zero members (cascades their family events & links).
        orphan_families = Family.objects.filter(tree=tree).annotate(
            member_count=Count('family_membership_set'),
        ).filter(member_count=0)
        deleted_families = orphan_families.count()
        if deleted_families:
            orphan_families.delete()

        # Remove citations no longer linked to any person or event.
        orphan_citations = Citation.objects.filter(tree=tree).annotate(
            ec_count=Count('event_citation_set', distinct=True),
            pc_count=Count('person_citation_set', distinct=True),
        ).filter(ec_count=0, pc_count=0)
        deleted_citations = orphan_citations.count()
        if deleted_citations:
            orphan_citations.delete()

        # Remove sources left with zero citations.
        orphan_sources = Source.objects.filter(tree=tree).annotate(
            cite_count=Count('citation_set'),
        ).filter(cite_count=0)
        deleted_sources = orphan_sources.count()
        if deleted_sources:
            orphan_sources.delete()

        # Remove places left with zero events.
        from .models import Place
        orphan_places = Place.objects.filter(tree=tree).annotate(
            evt_count=Count('event_set'),
        ).filter(evt_count=0)
        if orphan_places.exists():
            orphan_places.delete()

        # Ensure remaining included people are visible and direct ancestors are updated.
        Person.objects.filter(tree=tree, id__in=included_ids).update(visibility=Visibility.PUBLIC)

    tree.update_direct_ancestors()

    return {
        'kept_people': len(included_ids),
        'deleted_people': deleted_people,
        'deleted_families': deleted_families,
        'deleted_citations': deleted_citations,
        'deleted_sources': deleted_sources,
        'me_generation_offset': tree.me_generation_offset,
    }
