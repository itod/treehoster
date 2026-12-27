"""Reusable GEDCOM parser-to-database builder and extensible import pipeline."""

import datetime
from pathlib import Path
from xml.etree import ElementTree as ET

from django.utils.text import slugify

from trees.permissions import find_user
from treehoster.utils import normalize_date_text, trees_parse_date
from trees.gedcom import Parser
from trees.geo import sync_land_of_birth_tags
from trees.importers.base import (
    GedcomImportJob,
    ImportContext,
    ImportPlugin,
    load_plugins,
    resolve_data_dir,
)
from trees.models import (
    Event,
    EventType,
    Family,
    FamilyMembership,
    Person,
    RootScope,
    Tag,
    Tree,
    Visibility,
)
from trees.subtree import prune_tree_to_root
from trees.surname_origin import sync_surname_origin_tags


def _resolve_person_spec(tree, people_by_atid, spec):
    """Resolve a person spec by GEDCOM atid string, name string, or dict."""
    if spec is None or spec == '':
        return None
    if isinstance(spec, dict):
        if spec.get('atid'):
            return _resolve_person_spec(tree, people_by_atid, spec['atid'])
        qs = Person.objects.filter(tree=tree)
        if spec.get('given_name'):
            qs = qs.filter(given_name__icontains=spec['given_name'])
        if spec.get('family_name'):
            qs = qs.filter(family_name__icontains=spec['family_name'])
        if spec.get('birth_year'):
            qs = qs.filter(year_range__startswith=str(spec['birth_year']))
        return qs.order_by('id').first()

    raw = str(spec).strip()
    if not raw:
        return None
    stripped = raw.strip('@')
    for candidate in (raw, stripped, f'@{stripped}@'):
        if candidate in people_by_atid:
            return people_by_atid[candidate]
    by_atid = Person.objects.filter(
        tree=tree,
        atid__in=(raw, stripped, f'@{stripped}@'),
    ).first()
    if by_atid is not None:
        return by_atid

    # Fallback: "Given Family [YYYY]"
    parts = raw.split()
    birth_year = ''
    if parts and len(parts[-1]) == 4 and parts[-1].isdigit():
        birth_year = parts.pop()
    qs = Person.objects.filter(tree=tree)
    if len(parts) >= 2:
        qs = qs.filter(given_name__icontains=' '.join(parts[:-1]), family_name__icontains=parts[-1])
    elif len(parts) == 1:
        qs = qs.filter(family_name__icontains=parts[0])
    else:
        return None
    if birth_year:
        qs = qs.filter(year_range__startswith=birth_year)
    return qs.order_by('id').first()


class TreeBuilder:
    """Build a `Tree` and all associated records from a GEDCOM file."""

    TYPED_EVENT_MAP = {
        'arrival': 'arrival',
        'immigration': 'arrival',
        'departure': 'departure',
        'emigration': 'departure',
        'confirmation': 'confirmation',
    }

    def xml_root_from(self, in_file_path, preprocess_hooks=None):
        parser = Parser()
        with open(in_file_path, 'r', encoding='utf-8') as fp:
            string = fp.read()

        if preprocess_hooks:
            for hook in preprocess_hooks:
                string = hook(string)

        root = parser.parse(string)
        ET.indent(root, space='  ', level=0)
        return root

    def exists(self, element):
        return isinstance(element, ET.Element)

    def get_value(self, parent, path):
        value = None
        tag = parent.find(path)
        if self.exists(tag) and tag.attrib:
            value = tag.attrib.get('value')
        return value

    def get_tag_refs(self, parent, path):
        refs = []
        tags = parent.findall(path)
        for tag in tags:
            if self.exists(tag) and tag.attrib:
                ref = tag.attrib.get('ref')
                refs.append(ref)
        return refs

    def get_date(self, string):
        return trees_parse_date(string)

    def _emit(self, stdout, message):
        if stdout is not None:
            stdout.write(message)
        else:
            print(message)

    def build(
        self,
        owner,
        in_file_path,
        *,
        tree_name=None,
        tree_slug=None,
        visibility=None,
        root_person_spec=None,
        me_person_spec=None,
        root_scope=RootScope.ALL,
        prune_to_root=False,
        preprocess_hooks=None,
        extra_geo_region_rules=None,
        surname_origin_overrides=None,
        sync_lob=True,
        sync_surname_origin=True,
        post_build_hooks=None,
        stdout=None,
        verbose=False,
    ):
        root = self.xml_root_from(in_file_path, preprocess_hooks=preprocess_hooks)
        self.current_year = datetime.date.today().year

        # TREE
        resolved_tree_name = (
            tree_name
            or self.get_value(root, './HEAD/SOUR/_TREE')
            or Path(in_file_path).stem
        )
        create_kwargs = dict(owner=owner, name=resolved_tree_name)
        if tree_slug:
            create_kwargs['slug'] = tree_slug
        if visibility is not None:
            create_kwargs['visibility'] = visibility
        tree = Tree.objects.create(**create_kwargs)

        # Ensure Entity.new() queries fresh DB max IDs for this build
        Family.next_id = 0
        FamilyMembership.next_id = 0
        Event.next_id = 0

        # REPO
        default_root_person = None
        people = {}
        self.events = []
        self.families = []
        self.family_memberships = []
        self.gedcom_place_coords = {}

        # TAGS
        all_tags = []
        tag_tags = root.findall('_MTTAG')
        for tag_tag in tag_tags:
            tag_atid = tag_tag.attrib['atid']
            tag_name = self.get_value(tag_tag, './NAME').strip()
            tag_slug = slugify(tag_name)
            all_tags.append(Tag(
                tree=tree,
                atid=tag_atid,
                name=tag_name,
                slug=tag_slug,
            ))
        if all_tags:
            Tag.objects.bulk_create(all_tags)

        # PEOPLE
        indi_tags = root.findall('.//INDI')
        for indi_tag in indi_tags:
            atid = indi_tag.attrib['atid']

            sex_code = self.get_value(indi_tag, './SEX')
            gender_code = {
                'M': 'male',
                'F': 'female',
            }.get(sex_code, 'unknown')

            given_name = self.get_value(indi_tag, './NAME/GIVN')
            family_name = self.get_value(indi_tag, './NAME/SURN')
            if not given_name or not family_name:
                raw_name = (self.get_value(indi_tag, './NAME') or '').strip()
                if raw_name:
                    if '/' in raw_name:
                        parts = raw_name.split('/')
                        parsed_given = parts[0].strip()
                        parsed_family = parts[1].strip() if len(parts) > 1 else ''
                    else:
                        tokens = raw_name.split()
                        parsed_given = ' '.join(tokens[:-1]) if len(tokens) > 1 else raw_name
                        parsed_family = tokens[-1] if len(tokens) > 1 else ''
                    if not given_name and parsed_given:
                        given_name = parsed_given
                    if not family_name and parsed_family:
                        family_name = parsed_family

            # Skip unknown placeholders
            if (
                given_name
                and given_name.strip().lower() == 'unknown'
                and family_name
                and family_name.strip().lower() == 'unknown'
            ):
                continue

            person = Person.objects.create(
                tree=tree,
                atid=atid,
                gender_code=gender_code,
                given_name=given_name,
                family_name=family_name,
            )
            people[atid] = person
            if not default_root_person:
                default_root_person = person
                tree.root_person = person
                tree.me_person = person

            child_membership = FamilyMembership.new(
                person=person,
                role_code='child',
                relationship_type_code='biological',
            )
            self.family_memberships.append(child_membership)
            setattr(person, 'child_membership', child_membership)

            births = self.make_person_events(person, EventType.cached('birth'), indi_tag, './BIRT', alts=True)
            deaths = self.make_person_events(person, EventType.cached('death'), indi_tag, './DEAT', alts=True)
            self.make_person_events(person, EventType.cached('baptism'), indi_tag, './BAPM')
            self.make_person_events(person, EventType.cached('baptism'), indi_tag, './CHR')
            self.make_person_events(person, EventType.cached('confirmation'), indi_tag, './CONF')
            self.make_person_events(person, EventType.cached('residence'), indi_tag, './RESI')
            self.make_person_events(person, EventType.cached('occupation'), indi_tag, './OCCU')
            self.make_person_events(person, EventType.cached('departure'), indi_tag, './EMIG')
            self.make_person_events(person, EventType.cached('departure'), indi_tag, './DPRT')
            self.make_person_events(person, EventType.cached('arrival'), indi_tag, './IMMI')
            self.make_person_events(person, EventType.cached('arrival'), indi_tag, './ARVL')
            self.make_typed_person_events(person, indi_tag, './EVEN')
            self.make_person_events(person, EventType.cached('burial'), indi_tag, './BURI', alts=True)

            status_code = 'living'
            visibility = Visibility.PUBLIC
            birth_date, death_date = None, None
            if births and births[0].date:
                birth_date = births[0].date
                if self.current_year - birth_date.year > 120:
                    status_code = 'deceased'
            if deaths and deaths[0].date:
                death_date = deaths[0].date
                status_code = 'deceased'
            person.birth_date = birth_date
            person.death_date = death_date
            person.update_year_range()
            person.status_code = status_code
            person.visibility = visibility
            person.save()

            # TAGS
            tag_atids = self.get_tag_refs(indi_tag, './_MTTAG')
            for tag_atid in tag_atids:
                tag = Tag.objects.filter(tree=tree, atid=tag_atid).first()
                if tag is not None:
                    person.tag_set.add(tag)

            if verbose:
                self._emit(stdout, str(person))

        def find_parent(fam_tag, path):
            parent = None
            tag = fam_tag.find(path)
            if self.exists(tag):
                atid = tag.attrib.get('ref')
                parent = people.get(atid)
            return parent

        fam_tags = root.findall('.//FAM')
        for fam_tag in fam_tags:
            family = Family.new(tree=tree)
            self.families.append(family)

            man = find_parent(fam_tag, './HUSB')
            if man:
                self.family_memberships.append(FamilyMembership.new(
                    family=family,
                    person=man,
                    role_code='father',
                    relationship_type_code='biological',
                    priority=0,
                ))

            woman = find_parent(fam_tag, './WIFE')
            if woman:
                self.family_memberships.append(FamilyMembership.new(
                    family=family,
                    person=woman,
                    role_code='mother',
                    relationship_type_code='biological',
                ))

            child_tags = fam_tag.findall('./CHIL')
            for child_tag in child_tags:
                atid = child_tag.attrib.get('ref')
                child = people.get(atid)
                if child:
                    family_membership = child.child_membership
                    assert family_membership, f'{child} missing child_membership'
                    family_membership.family = family

            marr_tags = fam_tag.findall('./MARR')
            for marr_tag in marr_tags:
                date_text = normalize_date_text(self.get_value(marr_tag, './DATE'))
                date = self.get_date(date_text) if date_text else None
                location = self.get_value(marr_tag, './PLAC')
                self._capture_gedcom_map_coords(marr_tag, location)
                description = self.get_value(marr_tag, './NOTE')
                if date_text or date or location:
                    self.events.append(Event.new(
                        tree=tree,
                        event_type_code='marriage',
                        family=family,
                        date_text=date_text,
                        date=date,
                        location=location,
                        description=description,
                    ))

        # SAVE TO DB
        Family.objects.bulk_create(self.families)
        FamilyMembership.objects.bulk_create(self.family_memberships)
        Event.objects.bulk_create(self.events)

        # Resolve root_person / me_person specs and apply scope or build-time pruning
        if root_person_spec is not None:
            resolved_root = _resolve_person_spec(tree, people, root_person_spec)
            if resolved_root is None:
                raise ValueError(f'Could not resolve root_person_spec={root_person_spec!r} in tree "{tree.name}".')
            tree.root_person = resolved_root

        if me_person_spec == '':
            tree.me_person = None
        elif me_person_spec is not None:
            resolved_me = _resolve_person_spec(tree, people, me_person_spec)
            if resolved_me is None:
                raise ValueError(f'Could not resolve me_person_spec={me_person_spec!r} in tree "{tree.name}".')
            tree.me_person = resolved_me

        tree.root_scope = root_scope or RootScope.ALL
        tree.save()

        if prune_to_root and tree.root_person_id and tree.root_scope != RootScope.ALL:
            prune_summary = prune_tree_to_root(
                tree,
                tree.root_person,
                tree.root_scope,
                me_person=tree.me_person,
            )
            remaining_ids = set(Person.objects.filter(tree=tree).values_list('id', flat=True))
            people = {k: p for k, p in people.items() if p.id in remaining_ids}
            self._emit(
                stdout,
                f'Pruned tree "{tree.name}" ({tree.root_scope}): '
                f'kept {prune_summary["kept_people"]} people, '
                f'deleted {prune_summary["deleted_people"]} people, '
                f'{prune_summary["deleted_families"]} families'
                + (
                    f', me_generation_offset={prune_summary["me_generation_offset"]}'
                    if prune_summary['me_generation_offset']
                    else ''
                ),
            )
        else:
            tree.update_person_visibility()
            tree.update_direct_ancestors()

        self._emit(
            stdout,
            f'Imported tree "{tree.name}" ({len(people)} people, {len(self.families)} families, {len(self.events)} events)',
        )

        if sync_lob:
            lob_summary = sync_land_of_birth_tags(tree, extra_region_rules=extra_geo_region_rules)
            self._emit(stdout, f'Land of Birth tags: {lob_summary["counts_by_tag"]}')

        if sync_surname_origin:
            sur_summary = sync_surname_origin_tags(
                tree,
                overrides=surname_origin_overrides,
                extra_geo_region_rules=extra_geo_region_rules,
            )
            self._emit(stdout, f'Origin of Surname tags: {sur_summary["counts_by_tag"]}')
            unclassified = sur_summary.get('unclassified_surnames') or []
            if unclassified:
                preview = ', '.join(f'{name} ({cnt})' for name, cnt in unclassified[:30])
                extra = f' ... (+{len(unclassified) - 30} more)' if len(unclassified) > 30 else ''
                self._emit(
                    stdout,
                    f'Unclassified surnames ({len(unclassified)} unique, {sur_summary["unclassified_people"]} people): {preview}{extra}',
                )

        if post_build_hooks:
            for hook in post_build_hooks:
                hook(tree=tree, people=people, families=self.families, events=self.events)

        return tree

    def _capture_gedcom_map_coords(self, event_tag, location):
        if not location or not isinstance(event_tag, ET.Element):
            return
        plac_tag = event_tag.find('./PLAC')
        if not self.exists(plac_tag):
            return
        lat_raw = self.get_value(plac_tag, './MAP/LATI')
        lon_raw = self.get_value(plac_tag, './MAP/LONG')
        if not lat_raw or not lon_raw:
            return
        from trees.geocoding import parse_gedcom_coord
        lat = parse_gedcom_coord(lat_raw)
        lon = parse_gedcom_coord(lon_raw)
        if lat is not None and lon is not None:
            if not hasattr(self, 'gedcom_place_coords'):
                self.gedcom_place_coords = {}
            self.gedcom_place_coords.setdefault(location, (lat, lon))

    def make_person_events(self, person, event_type, tag, path, alts=False):
        events = []
        event_tags = tag.findall(path)
        for priority, event_tag in enumerate(event_tags, start=0):
            if isinstance(event_tag, ET.Element):
                date_text = normalize_date_text(self.get_value(event_tag, './DATE'))
                date = self.get_date(date_text) if date_text else None
                location = self.get_value(event_tag, './PLAC')
                self._capture_gedcom_map_coords(event_tag, location)
                description = self.get_value(event_tag, './NOTE')
                if date_text or date or location:
                    event = Event.new(
                        tree=person.tree,
                        person=person,
                        event_type=event_type,
                        date_text=date_text,
                        date=date,
                        location=location,
                        description=description,
                        priority=priority if alts else 0,
                    )
                    events.append(event)
                    self.events.append(event)
        return events

    def make_typed_person_events(self, person, tag, path='./EVEN'):
        events = []
        event_tags = tag.findall(path)
        for event_tag in event_tags:
            if not isinstance(event_tag, ET.Element):
                continue
            type_text = (self.get_value(event_tag, './TYPE') or '').strip().lower()
            event_type_code = self.TYPED_EVENT_MAP.get(type_text)
            if not event_type_code:
                continue
            date_text = normalize_date_text(self.get_value(event_tag, './DATE'))
            date = self.get_date(date_text) if date_text else None
            location = self.get_value(event_tag, './PLAC')
            self._capture_gedcom_map_coords(event_tag, location)
            description = self.get_value(event_tag, './NOTE') or event_tag.attrib.get('value')
            if date_text or date or location:
                event = Event.new(
                    tree=person.tree,
                    person=person,
                    event_type=EventType.cached(event_type_code),
                    date_text=date_text,
                    date=date,
                    location=location,
                    description=description,
                    priority=0,
                )
                events.append(event)
                self.events.append(event)
        return events


def _merge_geo_region_rules(plugins: list[ImportPlugin], job: GedcomImportJob, context: ImportContext):
    merged: dict[str, list[str]] = {}
    for plugin in plugins:
        rules = plugin.get_geo_region_rules(job, context) or {}
        for country, markers in rules.items():
            bucket = merged.setdefault(country, [])
            for marker in markers:
                if marker not in bucket:
                    bucket.append(marker)
    return {country: tuple(markers) for country, markers in merged.items()}


def _merge_surname_overrides(plugins: list[ImportPlugin], job: GedcomImportJob, context: ImportContext):
    merged: dict[str, str] = {}
    for plugin in plugins:
        overrides = plugin.get_surname_origin_overrides(job, context) or {}
        merged.update(overrides)
    return merged


def run_import_pipeline(
    *,
    plugins: list[ImportPlugin] | None = None,
    jobs: list[GedcomImportJob] | None = None,
    data_dir=None,
    plugin_specs=None,
    deployment=None,
    options: dict | None = None,
    stdout=None,
) -> list[Tree]:
    """Execute the full extensible GEDCOM import pipeline across all plugins and jobs."""
    from trees.deployments import get_active_deployment, sync_django_sites_for_deployment

    resolved_data_dir = resolve_data_dir(data_dir)
    active_plugins = (
        list(plugins)
        if plugins is not None
        else load_plugins(data_dir=resolved_data_dir, plugin_specs=plugin_specs)
    )
    active_deployment = (
        deployment
        if deployment is not None
        else get_active_deployment(
            data_dir=resolved_data_dir,
            plugin_specs=plugin_specs,
            plugins=active_plugins,
            stdout=stdout,
        )
    )
    opts = dict(options or {})
    if active_deployment is not None and not active_deployment.include_citations:
        opts.setdefault('skip_citations', True)
    context = ImportContext(
        data_dir=resolved_data_dir,
        options=opts,
        stdout=stdout,
        deployment=active_deployment,
    )

    resolved_jobs: list[GedcomImportJob] = list(jobs or [])
    if not resolved_jobs and active_deployment is not None and active_deployment.import_jobs:
        resolved_jobs.extend(active_deployment.import_jobs)
    if not resolved_jobs:
        for plugin in active_plugins:
            resolved_jobs.extend(plugin.get_import_jobs(context) or [])

    if not resolved_jobs:
        raise ValueError(
            'No GEDCOM import jobs configured. Pass --gedcom and --owner, or set '
            'TREEHOSTER_DATA_DIR / TREEHOSTER_IMPORTER to a plugin defining get_import_jobs().'
        )

    from trees.search import rebuild_search_index, suspend_search_indexing

    builder = TreeBuilder()
    imported_trees: list[Tree] = []

    with suspend_search_indexing():
        for job in resolved_jobs:
            if not job.gedcom_path.is_file():
                raise FileNotFoundError(f'GEDCOM file not found: {job.gedcom_path}')

            owner = find_user(job.owner_username)
            if owner is None:
                raise ValueError(f'Owner user not found: "{job.owner_username}"')

            preprocess_hooks = [
                (lambda text, _p=plugin, _j=job: _p.preprocess_gedcom_text(text, _j, context))
                for plugin in active_plugins
            ]
            extra_geo_rules = _merge_geo_region_rules(active_plugins, job, context)
            surname_overrides = _merge_surname_overrides(active_plugins, job, context)
            captured_people: dict = {}

            def _capture_people(*, tree, people, families, events):
                captured_people.update(people)

            tree = builder.build(
                owner=owner,
                in_file_path=str(job.gedcom_path),
                tree_name=job.tree_name,
                tree_slug=job.tree_slug,
                visibility=job.visibility,
                root_person_spec=job.root_person_spec,
                me_person_spec=job.me_person_spec,
                root_scope=job.root_scope,
                prune_to_root=job.prune_to_root,
                preprocess_hooks=preprocess_hooks,
                extra_geo_region_rules=extra_geo_rules or None,
                surname_origin_overrides=surname_overrides or None,
                sync_lob=not opts.get('no_lob', False),
                sync_surname_origin=not opts.get('no_surname_origin', False),
                post_build_hooks=[_capture_people],
                stdout=stdout,
                verbose=opts.get('verbose', False),
            )

            # Offline Place normalization & coordinate cache sync (zero network calls during build)
            from trees.geocoding import sync_tree_places

            place_cache_paths = []
            place_overrides = {}
            for plugin in active_plugins:
                cp = plugin.get_place_cache_path(context)
                if cp is not None:
                    place_cache_paths.append(Path(cp))
                place_overrides.update(plugin.get_place_overrides(context) or {})
            if resolved_data_dir is not None:
                default_cache = resolved_data_dir / 'place_coords.json'
                if default_cache.is_file() and default_cache not in place_cache_paths:
                    place_cache_paths.append(default_cache)
            place_summary = sync_tree_places(
                tree,
                gedcom_coords=getattr(builder, 'gedcom_place_coords', None),
                cache_paths=place_cache_paths,
                overrides=place_overrides,
                extra_geo_rules=extra_geo_rules or None,
            )
            builder._emit(
                stdout,
                f'Places synced: {place_summary["places_total"]} places '
                f'({place_summary["places_geocoded"]} geocoded, {place_summary["events_linked"]} events linked)',
            )

            for plugin in active_plugins:
                plugin.post_import_tree(tree, captured_people, job, context)

            imported_trees.append(tree)

        for plugin in active_plugins:
            plugin.post_import_all(imported_trees, context)

        if active_deployment is not None:
            sync_django_sites_for_deployment(active_deployment)

        if not opts.get('skip_site', False) and (active_plugins or active_deployment is not None):
            from trees.importers.site_content import run_site_import

            run_site_import(
                plugins=active_plugins,
                data_dir=resolved_data_dir,
                deployment=active_deployment,
                options=opts,
                stdout=stdout,
            )

    rebuild_search_index(stdout=stdout)

    return imported_trees
