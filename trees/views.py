import datetime
import itertools
import mimetypes
import operator
import os
import unicodedata
from functools import reduce
from collections import defaultdict

from urllib.parse import quote, urlencode

from django.conf import settings
from django.core.exceptions import SuspiciousFileOperation
from django.core.paginator import Paginator
from django.db.models import Q, Prefetch, Count
from django.shortcuts import render, redirect
from django.http import Http404, HttpResponse, JsonResponse
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.utils._os import safe_join
from django.utils.translation import get_language, gettext_lazy as _
from django.views.static import serve as static_serve

from trees.content import render_page_html
from trees.forms import *
from trees.middleware import is_site_login_required
from trees.models import *
from trees.seo import (
    build_absolute_asset_url,
    build_robots_txt,
    build_sitemap_xml,
    summarize_citation,
    summarize_page,
    summarize_person,
    summarize_source,
    summarize_tree,
)
from trees.permissions import (
    can_manage_site,
    can_view_page,
    can_view_private_people,
    can_view_tree,
    find_user,
    get_tree_access_context,
    person_access_q,
    person_visibility_q,
    tree_access_q,
)
from treehoster.utils import FUTURE, trees_format_date


def login_disabled_view(request):
    return render(request, 'registration/disabled.html', {}, status=403)


def robots_txt_view(request):
    return HttpResponse(build_robots_txt(request), content_type='text/plain; charset=utf-8')


def sitemap_xml_view(request):
    xml_body = build_sitemap_xml(request)
    if xml_body is None:
        raise Http404
    return HttpResponse(xml_body, content_type='application/xml; charset=utf-8')


def protected_media_view(request, path):
    """Serve MEDIA_ROOT files with optional login gating and Nginx X-Accel-Redirect in production."""
    require_login = is_site_login_required()
    if require_login and not (request.user and request.user.is_authenticated):
        return redirect_to_login(request.get_full_path(), login_url=settings.LOGIN_URL)

    rel_path = (path or '').lstrip('/')
    if not rel_path:
        raise Http404

    try:
        full_path = safe_join(str(settings.MEDIA_ROOT), rel_path)
    except (SuspiciousFileOperation, ValueError):
        raise Http404

    if not os.path.isfile(full_path):
        raise Http404

    if getattr(settings, 'ON_SERVER', False):
        accel_prefix = getattr(settings, 'MEDIA_ACCEL_PREFIX', '/_protected_media').rstrip('/')
        content_type, encoding = mimetypes.guess_type(full_path)
        response = HttpResponse(b'')
        response['Content-Type'] = content_type or 'application/octet-stream'
        if encoding:
            response['Content-Encoding'] = encoding
        response['X-Accel-Redirect'] = f'{accel_prefix}/{quote(rel_path, safe="/")}'
        response['Cache-Control'] = 'private, max-age=86400' if require_login else 'public, max-age=2592000'
        response['X-Content-Type-Options'] = 'nosniff'
        return response

    response = static_serve(request, rel_path, document_root=str(settings.MEDIA_ROOT))
    response['X-Content-Type-Options'] = 'nosniff'
    if require_login:
        response['Cache-Control'] = 'private, no-store'
    return response


def _resolve_access(access, owner_only):
    return 'owner' if owner_only else access


def _tree_access_context(request, tree):
    return get_tree_access_context(request.user, tree)


def _family_event_visibility_q(user, tree):
    """Filter out family events whose family has any private parent or zero public parents."""
    if can_view_private_people(user, tree):
        return Q()
    has_private_parent = Exists(
        FamilyMembership.objects.filter(
            family_id=OuterRef('family_id'),
            role_code__in=('father', 'mother'),
            person__visibility=Visibility.PRIVATE,
        )
    )
    has_public_parent = Exists(
        FamilyMembership.objects.filter(
            family_id=OuterRef('family_id'),
            role_code__in=('father', 'mother'),
        ).exclude(
            person__visibility=Visibility.PRIVATE,
        )
    )
    return Q(family__isnull=True) | (~has_private_parent & has_public_parent)


def _family_is_hidden_for_user(family_id, user, tree):
    """Return True if a non-private viewer should not see this family or its family events."""
    if not family_id or can_view_private_people(user, tree):
        return False
    if FamilyMembership.objects.filter(
        family_id=family_id,
        role_code__in=('father', 'mother'),
        person__visibility=Visibility.PRIVATE,
    ).exists():
        return True
    return not FamilyMembership.objects.filter(
        family_id=family_id,
    ).exclude(
        person__visibility=Visibility.PRIVATE,
    ).exists()


def get_tree(request, tree_slug, access='view', owner_only=False):
    access = _resolve_access(access, owner_only)
    tree_info = Q(slug=tree_slug)
    access_q = tree_access_q(request.user, access=access)

    try:
        tree = Tree.objects.select_related(
            'owner',
            'root_person',
            'me_person',
            'me_gender',
        ).get(
            tree_info & access_q
        )
    except Tree.DoesNotExist:
        raise Http404
    return tree


def get_person(request, person_id, fetch_events=False, fetch_tags=False, access='view', owner_only=False, tree_slug=None):
    access = _resolve_access(access, owner_only)
    info = Q(id=person_id)
    if tree_slug is not None:
        info &= Q(tree__slug=tree_slug)
    access_q = person_access_q(
        request.user,
        access=access,
        person_prefix='',
        tree_prefix='tree__',
        nullable_person=False,
    )

    prefetch = []
    if fetch_events:
        prefetch.append(Prefetch(
            'event_set',
            to_attr='events',
            queryset=Event.objects.order_by(
                OB('date'),
            ),
        ))
    if fetch_tags:
        prefetch.append(Prefetch(
            'tag_set',
            to_attr='tags',
            queryset=Tag.objects.order_by(
                OB('name'),
            ),
        ))

    try:
        person = Person.objects.select_related(
            'tree__owner',
            'tree__root_person',
            'tree__me_person',
            'tree__me_gender',
            'gender',
        ).prefetch_related(
            *prefetch,
        ).get(
            info & access_q
        )
    except Person.DoesNotExist:
        raise Http404
    return person


def get_family(request, relationship_id, access='view', owner_only=False, tree_slug=None):
    access = _resolve_access(access, owner_only)
    info = Q(id=relationship_id)
    if tree_slug is not None:
        info &= Q(tree__slug=tree_slug)
    access_q = tree_access_q(request.user, access=access, prefix='tree__')
    member_access_q = person_access_q(
        request.user,
        access=access,
        person_prefix='person__',
        tree_prefix='person__tree__',
        nullable_person=False,
    )

    try:
        family = Family.objects.select_related(
            'tree__owner',
        ).prefetch_related(
            Prefetch(
                'family_membership_set',
                to_attr='memberships',
                queryset=FamilyMembership.objects.filter(
                    member_access_q,
                ).select_related(
                    'family',
                    'role',
                    'relationship_type',
                    'person',
                ).order_by(
                    OB('role__sort_order'),
                    OB('person__birth_date'),
                ),
            ),
        ).get(
            info & access_q
        )
    except Family.DoesNotExist:
        raise Http404

    if access == 'view' and _family_is_hidden_for_user(family.id, request.user, family.tree):
        raise Http404
    return family


def get_families(person, role_code, excluded_family_id=None, include_private=True):
    if not person:
        return []
    mem_qs = FamilyMembership.objects.select_related(
        'person__gender',
        'role',
        'relationship_type',
    )
    if not include_private:
        mem_qs = mem_qs.exclude(person__visibility=Visibility.PRIVATE)
    mem_qs = mem_qs.order_by(
        OB('role__sort_order'),
        OB('person__birth_date'),
    )
    families = list(Family.objects.prefetch_related(
        Prefetch(
            'family_membership_set',
            to_attr='family_memberships',
            queryset=mem_qs,
        ),
    ).annotate(
        is_member=Exists(
            FamilyMembership.objects.filter(
                family=OuterRef('pk'),
                person=person,
                role_code=role_code,
            ),
        ),
    ).filter(
        is_member=True,
    ).exclude(
        id=excluded_family_id,
    ))
    visible_families = []
    for family in families:
        children = []
        setattr(family, 'children', children)
        setattr(family, 'father', None)
        setattr(family, 'mother', None)
        setattr(family, 'spouse', None)
        for mem in family.family_memberships:
            if 'child' == mem.role_code:
                children.append(mem.person)
            else:
                setattr(family, mem.role_code, mem.person)
                if 'child' != role_code and mem.person != person:
                    setattr(family, 'spouse', mem.person)
        if not include_private and role_code != 'child':
            if family.spouse is None and not family.children:
                continue
        visible_families.append(family)
    return visible_families


def _event_citation_prefetch():
    return Prefetch(
        'event_citation_set',
        to_attr='event_citations',
        queryset=EventCitation.objects.select_related(
            'citation__source',
            'evidence_type',
            'confidence',
        ).prefetch_related(
            Prefetch(
                'citation__transcription_set',
                to_attr='transcriptions',
                queryset=Transcription.objects.select_related(
                    'language',
                    'transcription_type',
                ),
            ),
            Prefetch(
                'citation__image_set',
                to_attr='images',
                queryset=CitationImage.objects.all(),
            ),
        ),
    )


def get_event(request, event_id, access='view', owner_only=False, tree_slug=None):
    access = _resolve_access(access, owner_only)
    info = Q(id=event_id)
    if tree_slug is not None:
        info &= Q(tree__slug=tree_slug)
    access_q = person_access_q(
        request.user,
        access=access,
        person_prefix='person__',
        tree_prefix='tree__',
        nullable_person=True,
    )
    member_access_q = person_access_q(
        request.user,
        access=access,
        person_prefix='person__',
        tree_prefix='person__tree__',
        nullable_person=False,
    )

    try:
        event = Event.objects.select_related(
            'event_type',
            'tree__owner',
            'person__tree__owner',
            'family__tree__owner',
        ).prefetch_related(
            Prefetch(
                'family__family_membership_set',
                to_attr='memberships',
                queryset=FamilyMembership.objects.filter(
                    member_access_q,
                ).select_related(
                    'family',
                    'role',
                    'relationship_type',
                    'person',
                ).order_by(
                    OB('role__sort_order'),
                ),
            ),
            _event_citation_prefetch(),
        ).get(
            info & access_q
        )
    except Event.DoesNotExist:
        raise Http404

    if access == 'view' and event.is_family_event:
        if _family_is_hidden_for_user(event.family_id, request.user, event.tree):
            raise Http404
    return event


def get_events(request, tree, event_info):
    query = (
        Q(tree=tree)
        & event_info
        & person_visibility_q(
            request.user,
            tree,
            prefix='person__',
            nullable_person=True,
        )
        & _family_event_visibility_q(request.user, tree)
    )
    parent_vis_q = person_visibility_q(request.user, tree, prefix='person__')

    events = list(Event.objects.select_related(
        'event_type',
        'tree__owner',
        'person__gender',
        'family',
    ).prefetch_related(
        Prefetch(
            'family__family_membership_set',
            to_attr='parents',
            queryset=FamilyMembership.objects.select_related(
                'person__gender',
            ).filter(
                role_code__in=('father', 'mother'),
            ).filter(
                parent_vis_q,
            ).order_by(
                OB('role__sort_order'),
            ),
        ),
    ).filter(
        query
    ).order_by(
        OB('date'),
    ))
    return events


def _attach_tree_counts(trees):
    """Attach people_count, places_count, and citations_count to `trees` using 3 fast GROUP BY queries."""
    if not trees:
        return
    tree_ids = list({t.id for t in trees})
    people_counts = dict(
        Person.objects.filter(tree_id__in=tree_ids)
        .values_list('tree_id')
        .annotate(c=Count('id'))
    )
    citations_counts = dict(
        Citation.objects.filter(tree_id__in=tree_ids)
        .values_list('tree_id')
        .annotate(c=Count('id'))
    )
    places_counts = dict(
        Place.objects.filter(tree_id__in=tree_ids)
        .values_list('tree_id')
        .annotate(c=Count('id'))
    )
    for t in trees:
        t.people_count = people_counts.get(t.id, 0)
        t.citations_count = citations_counts.get(t.id, 0)
        t.places_count = places_counts.get(t.id, 0)


def home_view(request):
    website = Website.get_active()
    primary_tree = None
    if website and website.primary_tree_id and can_view_tree(request.user, website.primary_tree):
        primary_tree = Tree.objects.select_related(
            'owner',
            'root_person',
            'me_person',
        ).filter(id=website.primary_tree_id).first()

    home_page = None
    rendered_body_html = ''
    if website and website.home_page_id and can_view_page(request.user, website.home_page, website=website):
        home_page = website.home_page
        page_tree = home_page.tree or primary_tree
        rendered_body_html = render_page_html(
            home_page.body_html,
            website=website,
            tree=page_tree,
            user=request.user,
            page=home_page,
        )

    home_trees = []
    if not home_page:
        home_trees = list(
            Tree.objects.select_related('root_person', 'owner').filter(
                tree_access_q(request.user, access='view')
            ).order_by('name')[:20]
        )
        if primary_tree:
            home_trees.sort(
                key=lambda t: (0 if t.id == primary_tree.id else 1, (t.name or '').lower())
            )
        if len(home_trees) > 1 or not primary_tree:
            _attach_tree_counts(home_trees)

    recent_pages = []
    if website:
        qs = Page.objects.filter(
            website=website,
            visibility=Visibility.PUBLIC,
        ).select_related('website', 'tree').order_by('sort_order', 'title')
        if home_page:
            qs = qs.exclude(id=home_page.id)
        recent_pages = [p for p in qs if can_view_page(request.user, p, website=website)][:6]

    og_title = website.title if (website and website.title) else 'Tree Hoster'
    if home_page and home_page.title:
        og_title = f'{home_page.title} | {og_title}' if (website and website.title) else home_page.title
    meta_description = (
        summarize_page(home_page, rendered_body_html=rendered_body_html, website=website)
        if home_page
        else (website.subtitle if (website and website.subtitle) else og_title)
    )

    ctx = {
        'page': home_page,
        'rendered_body_html': rendered_body_html,
        'has_stripes_embed': 'data-th-stripes-url' in rendered_body_html,
        'primary_tree': primary_tree,
        'home_trees': home_trees,
        'public_trees': home_trees,
        'recent_pages': recent_pages,
        'og_title': og_title,
        'meta_description': meta_description,
    }
    return render(request, 'trees/home.html', ctx)


def search_view(request):
    website = Website.get_active()
    if website and website.primary_tree_id and can_view_tree(request.user, website.primary_tree):
        target = reverse('trees:tree.search', args=[website.primary_tree.slug])
        qs = request.GET.urlencode()
        return redirect(f'{target}?{qs}' if qs else target)

    viewable_trees = list(
        Tree.objects.filter(tree_access_q(request.user, access='view')).order_by('name')
    )
    if len(viewable_trees) == 1:
        target = reverse('trees:tree.search', args=[viewable_trees[0].slug])
        qs = request.GET.urlencode()
        return redirect(f'{target}?{qs}' if qs else target)

    ctx = {
        'trees': viewable_trees,
        'query': (request.GET.get('q') or '').strip(),
    }
    return render(request, 'trees/search.html', ctx)


##############
###  TREE  ###
##############

@login_required
def tree_index_view(request):
    trees = list(
        Tree.objects.filter(owner=request.user)
        .select_related('root_person__gender')
    )
    shared_accesses = list(
        TreeAccess.objects.select_related(
            'tree__owner',
            'tree__root_person__gender',
            'role',
        )
        .filter(
            user=request.user,
        )
        .order_by(
            'tree__name',
        )
    )
    _attach_tree_counts(trees + [a.tree for a in shared_accesses])

    ctx = {
        'trees': trees,
        'shared_accesses': shared_accesses,
    }
    return render(request, 'trees/tree/index.html', ctx)


def _parse_optional_year(raw):
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    try:
        y = int(s)
    except ValueError:
        return None
    return y if 1000 <= y <= 2100 else None


def _build_search_qs(base_params: dict, **overrides) -> str:
    params = {k: v for k, v in base_params.items() if v not in (None, '')}
    for k, v in overrides.items():
        if v in (None, ''):
            params.pop(k, None)
        else:
            params[k] = v
    return urlencode(params)


def tree_search_view(request, tree_slug):
    from trees.search import execute_tree_search

    tree = get_tree(request, tree_slug)
    website = Website.get_active()

    q = (request.GET.get('q') or '').strip()
    active_type = (request.GET.get('type') or 'all').strip().lower()
    sort = (request.GET.get('sort') or 'relevance').strip().lower()
    language = (request.GET.get('lang') or '').strip().lower()
    year_from = _parse_optional_year(request.GET.get('year_from'))
    year_to = _parse_optional_year(request.GET.get('year_to'))
    try:
        page_num = max(1, int(request.GET.get('page') or 1))
    except ValueError:
        page_num = 1

    search_data = execute_tree_search(
        tree,
        request.user,
        q,
        website=website,
        entity_type=active_type,
        year_from=year_from,
        year_to=year_to,
        language=language,
        sort=sort,
        page=page_num,
        per_page=25,
    )

    base_params = {
        'q': search_data['query'],
        'type': '' if search_data['active_type'] == 'all' else search_data['active_type'],
        'sort': '' if search_data['active_sort'] == 'relevance' else search_data['active_sort'],
        'lang': search_data['language'],
        'year_from': search_data['year_from'],
        'year_to': search_data['year_to'],
    }

    tabs = []
    for tab in search_data['tabs']:
        t_qs = _build_search_qs(
            base_params,
            type='' if tab['key'] == 'all' else tab['key'],
            page='',
        )
        tabs.append({
            **tab,
            'qs': f'?{t_qs}' if t_qs else '',
        })

    page_obj = search_data['page_obj']
    pagination_links = []
    prev_qs = ''
    next_qs = ''
    if page_obj is not None and page_obj.paginator.num_pages > 1:
        if page_obj.has_previous():
            prev_qs = '?' + _build_search_qs(base_params, page=page_obj.previous_page_number())
        if page_obj.has_next():
            next_qs = '?' + _build_search_qs(base_params, page=page_obj.next_page_number())
        for el in page_obj.paginator.get_elided_page_range(page_obj.number, on_each_side=2, on_ends=1):
            if el == page_obj.paginator.ELLIPSIS:
                pagination_links.append({'ellipsis': True})
            else:
                pagination_links.append({
                    'ellipsis': False,
                    'number': el,
                    'active': el == page_obj.number,
                    'qs': '?' + _build_search_qs(base_params, page=el),
                })

    has_active_filters = bool(
        year_from is not None
        or year_to is not None
        or search_data['language']
        or search_data['active_sort'] != 'relevance'
    )
    clear_filters_qs = '?' + _build_search_qs(
        {'q': search_data['query'], 'type': base_params['type']}
    ) if search_data['query'] else ''

    ctx = {
        'tree': tree,
        **_tree_access_context(request, tree),
        'query': search_data['query'],
        'query_too_short': search_data['query_too_short'],
        'active_type': search_data['active_type'],
        'active_sort': search_data['active_sort'],
        'year_from': search_data['year_from'] or '',
        'year_to': search_data['year_to'] or '',
        'language': search_data['language'],
        'available_languages': search_data['available_languages'],
        'has_active_filters': has_active_filters,
        'clear_filters_qs': clear_filters_qs,
        'tabs': tabs,
        'total_count': search_data['total_count'],
        'filtered_count': search_data['filtered_count'],
        'index_totals': search_data['index_totals'],
        'index_total_all': search_data['index_total_all'],
        'results': search_data['results'],
        'page_obj': page_obj,
        'pagination_links': pagination_links,
        'prev_qs': prev_qs,
        'next_qs': next_qs,
    }
    return render(request, 'trees/tree/search_results.html', ctx)


def tree_search_suggest_view(request, tree_slug):
    from trees.search import execute_quick_suggest

    tree = get_tree(request, tree_slug)
    website = Website.get_active()
    q = (request.GET.get('q') or '').strip()
    payload = execute_quick_suggest(tree, request.user, q, website=website, limit=8)
    return JsonResponse(payload)


def tree_detail_view(request, tree_slug):
    tree = get_tree(request, tree_slug)
    access_ctx = _tree_access_context(request, tree)
    can_see_private = access_ctx['can_view_private']
    root_person = (
        tree.root_person
        if (tree.root_person_id and (can_see_private or tree.root_person.visibility != Visibility.PRIVATE))
        else None
    )
    me_person = (
        tree.me_person
        if (tree.me_person_id and (can_see_private or tree.me_person.visibility != Visibility.PRIVATE))
        else None
    )

    person_vis_q = person_visibility_q(request.user, tree)
    event_vis_q = (
        person_visibility_q(request.user, tree, prefix='person__', nullable_person=True)
        & _family_event_visibility_q(request.user, tree)
    )
    people_count = Person.objects.filter(tree=tree).filter(person_vis_q).count()
    events_count = Event.objects.filter(tree=tree).filter(event_vis_q).count()
    sources_count = Source.objects.filter(tree=tree).count()
    citations_count = Citation.objects.filter(tree=tree).count()

    if can_see_private:
        places_qs = Place.objects.filter(tree=tree)
        tags_count = Tag.objects.filter(tree=tree).count()
    else:
        visible_place_ids = (
            Event.objects.filter(tree=tree, place_id__isnull=False)
            .filter(event_vis_q)
            .values_list('place_id', flat=True)
            .distinct()
        )
        places_qs = Place.objects.filter(tree=tree, id__in=visible_place_ids)
        tags_count = (
            Tag.objects.filter(tree=tree, tag_membership_set__person__visibility__in=(Visibility.PUBLIC, Visibility.UNLISTED))
            .distinct()
            .count()
        )
    places_count = places_qs.count()
    mapped_places_count = places_qs.filter(latitude__isnull=False, longitude__isnull=False).count()

    direct_ancestor_count = 0
    if root_person:
        direct_ancestor_count = (
            Person.objects.filter(tree=tree, direct_ancestor_index__isnull=False)
            .filter(person_vis_q)
            .count()
        )
    all_people = []
    all_people_truncated = False
    if people_count and (root_person is None or (direct_ancestor_count <= 3 and people_count > direct_ancestor_count)):
        all_people = list(
            Person.objects.filter(tree=tree)
            .filter(person_vis_q)
            .select_related('gender')
            .order_by(OB('family_name'), OB('given_name'), OB('birth_date'))[:100]
        )
        all_people_truncated = people_count > len(all_people)

    website = Website.get_active()
    ctx = {
        'tree': tree,
        **access_ctx,
        'root_person': root_person,
        'me_person': me_person,
        'people_count': people_count,
        'events_count': events_count,
        'places_count': places_count,
        'mapped_places_count': mapped_places_count,
        'sources_count': sources_count,
        'citations_count': citations_count,
        'tags_count': tags_count,
        'all_people': all_people,
        'all_people_truncated': all_people_truncated,
        'og_title': tree.name,
        'meta_description': summarize_tree(
            tree,
            people_count=people_count,
            citations_count=citations_count,
            website=website,
        ),
        'meta_noindex': tree.visibility != Visibility.PUBLIC,
    }
    return render(request, 'trees/tree/detail.html', ctx)


def _format_fan_years(year_range):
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


def _serialize_fan_node(person, index, level, can_view_private, tag_ids=None, evidence=None):
    is_private = (not can_view_private) and (person.visibility == Visibility.PRIVATE)
    if is_private:
        return {
            'index': int(index),
            'level': int(level),
            'id': None,
            'given': '',
            'family': '',
            'name': str(_('Private')),
            'years': '',
            'gender': 'unknown',
            'tag_ids': [],
            'evidence_tier': 0,
            'citation_count': 0,
            'url': None,
            'fan_url': None,
            'private': True,
        }
    parts = [p.strip() for p in (person.given_name, person.family_name, person.suffix) if p and p.strip()]
    full_name = ' '.join(parts) or str(_('Unknown'))
    ev = evidence or {}
    return {
        'index': int(index),
        'level': int(level),
        'id': person.id,
        'given': (person.given_name or '').strip(),
        'family': (person.family_name or '').strip(),
        'name': full_name,
        'years': _format_fan_years(person.year_range),
        'gender': person.gender_code,
        'tag_ids': list(tag_ids) if tag_ids else [],
        'evidence_tier': int(ev.get('tier', 0)),
        'citation_count': int(ev.get('citation_count', 0)),
        'url': person.get_absolute_url(),
        'fan_url': person.get_fan_url(),
        'private': False,
    }


def _render_fan_view(request, tree, root_person):
    access_ctx = _tree_access_context(request, tree)
    can_see_private = access_ctx['can_view_private']
    fan_data = None
    if root_person:
        memberships = list(root_person.get_ancestor_memberships(include_root=True, fetch_tags=False))
        deduped = []
        seen_indices = set()
        person_ids = set()
        max_level = 0
        for mem in memberships:
            if mem.index in seen_indices:
                continue
            seen_indices.add(mem.index)
            if mem.level > max_level:
                max_level = mem.level
            deduped.append((mem.person, mem.index, mem.level))
            person_ids.add(mem.person_id)
        if 1 not in seen_indices:
            deduped.insert(0, (root_person, 1, 0))
            person_ids.add(root_person.id)

        # Single batch query for tag groups, tags, and tag memberships across ancestors
        tree_tag_groups = list(TagGroup.objects.filter(tree=tree).order_by('sort_order', 'name'))
        tree_tags = list(Tag.objects.select_related('group').filter(tree=tree).order_by('name'))
        tag_ids_by_person = defaultdict(list)
        if person_ids and tree_tags:
            for pid, tid in TagMembership.objects.filter(
                person_id__in=person_ids,
                tag__tree=tree,
            ).values_list('person_id', 'tag_id'):
                tag_ids_by_person[pid].append(tid)

        from .visualizations import compute_person_evidence_map
        evidence_by_person = compute_person_evidence_map(tree, person_ids)

        nodes = []
        for person, idx, lvl in deduped:
            nodes.append(_serialize_fan_node(
                person,
                idx,
                lvl,
                can_see_private,
                tag_ids=tag_ids_by_person.get(person.id),
                evidence=evidence_by_person.get(person.id),
            ))

        root_node = next((n for n in nodes if n['index'] == 1), nodes[0])
        fan_data = {
            'tree': {
                'id': tree.id,
                'name': tree.name,
                'url': tree.get_absolute_url(),
            },
            'root': {
                'id': root_node['id'],
                'name': root_node['name'],
                'years': root_node['years'],
                'url': root_node['url'],
            },
            'root_fan_url': tree.get_fan_url() if (tree.root_person_id or (can_see_private and tree.me_person_id)) else None,
            'is_root_person': bool(tree.root_person_id and root_person.id == tree.root_person_id),
            'max_level': max_level,
            'tag_groups': [
                {
                    'id': g.id,
                    'name': g.name,
                    'slug': g.slug,
                    'prefix': g.prefix or '',
                    'is_exclusive': bool(g.is_exclusive),
                    'url': g.get_fan_url(),
                }
                for g in tree_tag_groups
            ],
            'tags': [
                {
                    'id': t.id,
                    'name': t.name,
                    'label': t.display_label,
                    'slug': t.slug,
                    'group_id': t.group_id,
                    'url': t.get_absolute_url(),
                }
                for t in tree_tags
            ],
            'nodes': nodes,
        }
    ctx = {
        'tree': tree,
        'root_person': root_person,
        **access_ctx,
        'fan_data': fan_data,
    }
    return render(request, 'trees/tree/fan.html', ctx)


def _resolve_tree_default_person(tree, can_see_private):
    if tree.root_person_id and (can_see_private or tree.root_person.visibility != Visibility.PRIVATE):
        return tree.root_person
    if tree.me_person_id and (can_see_private or tree.me_person.visibility != Visibility.PRIVATE):
        return tree.me_person
    return None


def tree_fan_view(request, tree_slug):
    tree = get_tree(request, tree_slug)
    can_see_private = _tree_access_context(request, tree)['can_view_private']
    root_person = _resolve_tree_default_person(tree, can_see_private)
    return _render_fan_view(request, tree, root_person)


def person_fan_view(request, tree_slug, person_id):
    person = get_person(request, person_id, tree_slug=tree_slug)
    return _render_fan_view(request, person.tree, person)


def _render_hourglass_view(request, tree, focus_person):
    from .visualizations import build_hourglass_data

    access_ctx = _tree_access_context(request, tree)
    can_see_private = access_ctx['can_view_private']
    viz_data = build_hourglass_data(tree, focus_person, can_see_private) if focus_person else None
    ctx = {
        'tree': tree,
        'root_person': focus_person,
        **access_ctx,
        'hourglass_data': viz_data,
    }
    return render(request, 'trees/tree/hourglass.html', ctx)


def tree_hourglass_view(request, tree_slug):
    tree = get_tree(request, tree_slug)
    can_see_private = _tree_access_context(request, tree)['can_view_private']
    focus_person = _resolve_tree_default_person(tree, can_see_private)
    return _render_hourglass_view(request, tree, focus_person)


def person_hourglass_view(request, tree_slug, person_id):
    person = get_person(request, person_id, tree_slug=tree_slug)
    return _render_hourglass_view(request, person.tree, person)


def _render_descendants_view(request, tree, progenitor, graph=None):
    from .visualizations import build_descendants_data

    access_ctx = _tree_access_context(request, tree)
    can_see_private = access_ctx['can_view_private']
    viz_data = build_descendants_data(tree, progenitor, can_see_private, graph=graph) if progenitor else None
    ctx = {
        'tree': tree,
        'root_person': progenitor,
        **access_ctx,
        'descendants_data': viz_data,
    }
    return render(request, 'trees/tree/descendants.html', ctx)


def tree_descendants_view(request, tree_slug):
    from .visualizations import _load_tree_graph_with_people, pick_default_descendant_root

    tree = get_tree(request, tree_slug)
    can_see_private = _tree_access_context(request, tree)['can_view_private']
    graph = _load_tree_graph_with_people(tree)
    progenitor = pick_default_descendant_root(tree, can_see_private, graph=graph)
    return _render_descendants_view(request, tree, progenitor, graph=graph)


def person_descendants_view(request, tree_slug, person_id):
    person = get_person(request, person_id, tree_slug=tree_slug)
    return _render_descendants_view(request, person.tree, person)


def _render_timeline_view(request, tree, focus_person):
    from .visualizations import build_timeline_data

    access_ctx = _tree_access_context(request, tree)
    can_see_private = access_ctx['can_view_private']
    viz_data = build_timeline_data(tree, focus_person, can_see_private)
    ctx = {
        'tree': tree,
        'root_person': focus_person,
        **access_ctx,
        'timeline_data': viz_data,
    }
    return render(request, 'trees/tree/timeline.html', ctx)


def tree_timeline_view(request, tree_slug):
    tree = get_tree(request, tree_slug)
    can_see_private = _tree_access_context(request, tree)['can_view_private']
    focus_person = _resolve_tree_default_person(tree, can_see_private)
    return _render_timeline_view(request, tree, focus_person)


def person_timeline_view(request, tree_slug, person_id):
    person = get_person(request, person_id, tree_slug=tree_slug)
    return _render_timeline_view(request, person.tree, person)


def _render_completeness_view(request, tree, focus_person):
    from .visualizations import build_completeness_data

    access_ctx = _tree_access_context(request, tree)
    can_see_private = access_ctx['can_view_private']
    viz_data = build_completeness_data(tree, focus_person, can_see_private) if focus_person else None
    ctx = {
        'tree': tree,
        'root_person': focus_person,
        **access_ctx,
        'completeness_data': viz_data,
    }
    return render(request, 'trees/tree/completeness.html', ctx)


def tree_completeness_view(request, tree_slug):
    tree = get_tree(request, tree_slug)
    can_see_private = _tree_access_context(request, tree)['can_view_private']
    focus_person = _resolve_tree_default_person(tree, can_see_private)
    return _render_completeness_view(request, tree, focus_person)


def person_completeness_view(request, tree_slug, person_id):
    person = get_person(request, person_id, tree_slug=tree_slug)
    return _render_completeness_view(request, person.tree, person)


def _render_origin_flow_view(request, tree, focus_person):
    from .visualizations import build_origin_flow_data

    access_ctx = _tree_access_context(request, tree)
    can_see_private = access_ctx['can_view_private']
    viz_data = build_origin_flow_data(tree, focus_person, can_see_private) if focus_person else None
    ctx = {
        'tree': tree,
        'root_person': focus_person,
        **access_ctx,
        'origin_flow_data': viz_data,
    }
    return render(request, 'trees/tree/origin_flow.html', ctx)


def tree_origin_flow_view(request, tree_slug):
    tree = get_tree(request, tree_slug)
    can_see_private = _tree_access_context(request, tree)['can_view_private']
    focus_person = _resolve_tree_default_person(tree, can_see_private)
    return _render_origin_flow_view(request, tree, focus_person)


def person_origin_flow_view(request, tree_slug, person_id):
    person = get_person(request, person_id, tree_slug=tree_slug)
    return _render_origin_flow_view(request, person.tree, person)


def _render_evidence_view(request, tree, focus_person):
    from .visualizations import build_evidence_data

    access_ctx = _tree_access_context(request, tree)
    can_see_private = access_ctx['can_view_private']
    viz_data = build_evidence_data(tree, focus_person, can_see_private)
    ctx = {
        'tree': tree,
        'root_person': focus_person,
        **access_ctx,
        'evidence_data': viz_data,
    }
    return render(request, 'trees/tree/evidence.html', ctx)


def tree_evidence_view(request, tree_slug):
    tree = get_tree(request, tree_slug)
    can_see_private = _tree_access_context(request, tree)['can_view_private']
    focus_person = _resolve_tree_default_person(tree, can_see_private)
    return _render_evidence_view(request, tree, focus_person)


def person_evidence_view(request, tree_slug, person_id):
    person = get_person(request, person_id, tree_slug=tree_slug)
    return _render_evidence_view(request, person.tree, person)


def _render_migrations_view(request, tree, focus_person):
    from .visualizations import build_migrations_data

    access_ctx = _tree_access_context(request, tree)
    can_see_private = access_ctx['can_view_private']
    viz_data = build_migrations_data(tree, focus_person, can_see_private)
    ctx = {
        'tree': tree,
        'root_person': focus_person,
        **access_ctx,
        'migrations_data': viz_data,
    }
    return render(request, 'trees/tree/migrations.html', ctx)


def tree_migrations_view(request, tree_slug):
    tree = get_tree(request, tree_slug)
    can_see_private = _tree_access_context(request, tree)['can_view_private']
    focus_person = _resolve_tree_default_person(tree, can_see_private)
    return _render_migrations_view(request, tree, focus_person)


def person_migrations_view(request, tree_slug, person_id):
    person = get_person(request, person_id, tree_slug=tree_slug)
    return _render_migrations_view(request, person.tree, person)


def _render_map_view(request, tree, focus_person):
    from .visualizations import build_map_data

    access_ctx = _tree_access_context(request, tree)
    can_see_private = access_ctx['can_view_private']
    viz_data = build_map_data(tree, focus_person, can_see_private)
    viz_data['can_edit'] = bool(access_ctx['can_edit'])
    ctx = {
        'tree': tree,
        'root_person': focus_person,
        **access_ctx,
        'map_data': viz_data,
    }
    return render(request, 'trees/tree/map.html', ctx)


def tree_map_view(request, tree_slug):
    tree = get_tree(request, tree_slug)
    can_see_private = _tree_access_context(request, tree)['can_view_private']
    focus_person = _resolve_tree_default_person(tree, can_see_private)
    return _render_map_view(request, tree, focus_person)


def person_map_view(request, tree_slug, person_id):
    person = get_person(request, person_id, tree_slug=tree_slug)
    return _render_map_view(request, person.tree, person)


def _render_time_machine_view(request, tree, focus_person):
    from .visualizations import build_time_machine_data

    access_ctx = _tree_access_context(request, tree)
    can_see_private = access_ctx['can_view_private']
    viz_data = build_time_machine_data(tree, focus_person, can_see_private)
    ctx = {
        'tree': tree,
        'root_person': focus_person,
        **access_ctx,
        'time_machine_data': viz_data,
    }
    return render(request, 'trees/tree/time_machine.html', ctx)


def tree_time_machine_view(request, tree_slug):
    tree = get_tree(request, tree_slug)
    can_see_private = _tree_access_context(request, tree)['can_view_private']
    focus_person = _resolve_tree_default_person(tree, can_see_private)
    return _render_time_machine_view(request, tree, focus_person)


def person_time_machine_view(request, tree_slug, person_id):
    person = get_person(request, person_id, tree_slug=tree_slug)
    return _render_time_machine_view(request, person.tree, person)


def _render_stripes_view(request, tree, focus_person):
    from .visualizations import build_stripes_data

    access_ctx = _tree_access_context(request, tree)
    can_see_private = access_ctx['can_view_private']
    viz_data = build_stripes_data(tree, focus_person, can_see_private)
    ctx = {
        'tree': tree,
        'root_person': focus_person,
        **access_ctx,
        'stripes_data': viz_data,
    }
    return render(request, 'trees/tree/stripes.html', ctx)


def tree_stripes_view(request, tree_slug):
    tree = get_tree(request, tree_slug)
    can_see_private = _tree_access_context(request, tree)['can_view_private']
    focus_person = _resolve_tree_default_person(tree, can_see_private)
    return _render_stripes_view(request, tree, focus_person)


def person_stripes_view(request, tree_slug, person_id):
    person = get_person(request, person_id, tree_slug=tree_slug)
    return _render_stripes_view(request, person.tree, person)


def tree_stripes_data_view(request, tree_slug):
    from .visualizations import build_stripes_data

    tree = get_tree(request, tree_slug)
    can_see_private = _tree_access_context(request, tree)['can_view_private']
    focus_person = _resolve_tree_default_person(tree, can_see_private)
    payload = build_stripes_data(tree, focus_person, can_see_private)
    payload.pop('people_picker', None)
    return JsonResponse(payload)


def person_stripes_data_view(request, tree_slug, person_id):
    from .visualizations import build_stripes_data

    person = get_person(request, person_id, tree_slug=tree_slug)
    can_see_private = _tree_access_context(request, person.tree)['can_view_private']
    payload = build_stripes_data(person.tree, person, can_see_private)
    payload.pop('people_picker', None)
    return JsonResponse(payload)


def _render_constellation_view(request, tree, focus_person):
    from .visualizations import build_constellation_data

    access_ctx = _tree_access_context(request, tree)
    can_see_private = access_ctx['can_view_private']
    viz_data = build_constellation_data(tree, focus_person, can_see_private)
    ctx = {
        'tree': tree,
        'root_person': focus_person,
        **access_ctx,
        'constellation_data': viz_data,
    }
    return render(request, 'trees/tree/constellation.html', ctx)


def tree_constellation_view(request, tree_slug):
    tree = get_tree(request, tree_slug)
    can_see_private = _tree_access_context(request, tree)['can_view_private']
    focus_person = _resolve_tree_default_person(tree, can_see_private)
    return _render_constellation_view(request, tree, focus_person)


def person_constellation_view(request, tree_slug, person_id):
    person = get_person(request, person_id, tree_slug=tree_slug)
    return _render_constellation_view(request, person.tree, person)


def get_place(request, place_id, access='view', owner_only=False, tree_slug=None):
    access = _resolve_access(access, owner_only)
    info = Q(id=place_id)
    if tree_slug is not None:
        info &= Q(tree__slug=tree_slug)
    access_q = tree_access_q(request.user, access=access, prefix='tree__')
    try:
        return Place.objects.select_related('tree__owner').get(info & access_q)
    except Place.DoesNotExist:
        raise Http404


def place_index_view(request, tree_slug):
    tree = get_tree(request, tree_slug)
    access_ctx = _tree_access_context(request, tree)
    can_see_private = access_ctx['can_view_private']

    evt_vis_q = Q(event_set__tree=tree)
    if not can_see_private:
        evt_vis_q &= (Q(event_set__person__isnull=True) | ~Q(event_set__person__visibility=Visibility.PRIVATE))

    places_qs = (
        Place.objects.filter(tree=tree)
        .annotate(event_count=Count('event_set', filter=evt_vis_q, distinct=True))
        .order_by('country', 'region', 'name')
    )
    places = [p for p in places_qs if p.event_count > 0 or access_ctx['can_edit']]

    status_filter = (request.GET.get('status') or 'all').strip().lower()
    search_q = (request.GET.get('q') or '').strip()

    total_count = len(places)
    mapped_count = sum(1 for p in places if p.has_coords)
    unmapped_count = total_count - mapped_count

    filtered = places
    if status_filter == 'mapped':
        filtered = [p for p in filtered if p.has_coords]
    elif status_filter == 'unmapped':
        filtered = [p for p in filtered if not p.has_coords]
    if search_q:
        sq = search_q.lower()
        filtered = [
            p for p in filtered
            if sq in (p.name or '').lower()
            or sq in (p.locality or '').lower()
            or sq in (p.region or '').lower()
            or sq in (p.country or '').lower()
        ]

    # Group hierarchically: Country -> Region -> [places]
    grouped = []
    by_country = defaultdict(lambda: defaultdict(list))
    for pl in filtered:
        c_label = pl.country or str(_('Unspecified Country'))
        r_label = pl.region or str(_('General / Unspecified Region'))
        by_country[c_label][r_label].append(pl)

    for c_label in sorted(by_country.keys(), key=lambda s: (s == str(_('Unspecified Country')), s.lower())):
        regions_list = []
        c_events = 0
        c_mapped = 0
        c_total = 0
        for r_label in sorted(by_country[c_label].keys(), key=lambda s: (s == str(_('General / Unspecified Region')), s.lower())):
            r_places = sorted(by_country[c_label][r_label], key=lambda p: (-p.event_count, p.name.lower()))
            r_events = sum(p.event_count for p in r_places)
            r_mapped = sum(1 for p in r_places if p.has_coords)
            c_events += r_events
            c_mapped += r_mapped
            c_total += len(r_places)
            regions_list.append({
                'name': r_label,
                'places': r_places,
                'event_count': r_events,
                'mapped_count': r_mapped,
                'total_count': len(r_places),
            })
        grouped.append({
            'name': c_label,
            'regions': regions_list,
            'event_count': c_events,
            'mapped_count': c_mapped,
            'total_count': c_total,
        })

    ctx = {
        'tree': tree,
        **access_ctx,
        'grouped_places': grouped,
        'total_count': total_count,
        'mapped_count': mapped_count,
        'unmapped_count': unmapped_count,
        'filtered_count': len(filtered),
        'status_filter': status_filter,
        'search_q': search_q,
    }
    return render(request, 'trees/place/index.html', ctx)


@login_required
def place_change_view(request, tree_slug, place_id):
    from .geocoding import canonical_place_key
    from .visualizations import get_map_tile_config

    place = get_place(request, place_id, access='edit', tree_slug=tree_slug)
    data = request.POST or None
    old_coords = (place.latitude, place.longitude)
    form = PlaceForm(data=data, instance=place)

    if 'POST' == request.method and form.is_valid():
        updated = form.save(commit=False)
        new_ckey = canonical_place_key(updated.name)
        if new_ckey and not Place.objects.filter(tree=place.tree, canonical_key=new_ckey).exclude(pk=place.pk).exists():
            updated.canonical_key = new_ckey
        if (updated.latitude, updated.longitude) != old_coords:
            updated.geocode_source = 'manual' if updated.has_coords else ''
            if updated.has_coords and updated.precision == PlacePrecision.UNKNOWN:
                updated.precision = PlacePrecision.VILLAGE
            elif not updated.has_coords:
                updated.precision = PlacePrecision.UNKNOWN
        updated.save()
        messages.success(request, _('Updated place "%s".') % updated.name)
        if 'done' == request.POST.get('submit'):
            return redirect(updated.get_absolute_url())
        return redirect('trees:place.change', tree_slug=place.tree.slug, place_id=updated.id)

    picker_data = {
        'mode': 'picker',
        'lat': float(place.latitude) if place.latitude is not None else None,
        'lng': float(place.longitude) if place.longitude is not None else None,
        'name': place.name,
        'tile_config': get_map_tile_config(),
    }
    ctx = {
        'tree': place.tree,
        'place': place,
        'form': form,
        'picker_data': picker_data,
        **_tree_access_context(request, place.tree),
    }
    return render(request, 'trees/place/change.html', ctx)


@login_required
def tree_add_view(request):
    data = request.POST or None
    tree_initial = {}
    tree_form = make_tree_form_class(tree=None)(data=data, initial=tree_initial)
    tree = tree_form.instance
    
    if 'POST' == request.method:
        tree_valid = tree_form.is_valid()
        if tree_valid:
            tree = tree_form.instance
            tree.owner = request.user
            tree_form.save()
            messages.success(request, _('The Tree "%s" has been successfully added.' % tree.name))
            if 'done' == request.POST.get('submit'):
                return redirect('trees:tree.detail', tree_slug=tree.slug)
            else:
                return redirect('trees:tree.change', tree_slug=tree.slug)
    
    ctx = {
        'tree_form': tree_form,
    }
    return render(request, 'trees/tree/add.html', ctx)


@login_required
def tree_change_view(request, tree_slug):
    tree = get_tree(request, tree_slug, owner_only=True)
    data = request.POST or None
    tree_form = make_tree_form_class(tree=tree)(data=data, instance=tree)
    
    old_root_person_id = tree.root_person_id
    old_root_scope = tree.root_scope
    
    if 'POST' == request.method:
        tree_valid = tree_form.is_valid()
        if tree_valid:
            tree = tree_form.instance
            tree_form.save()
            
            if (old_root_person_id != tree.root_person_id) or (old_root_scope != tree.root_scope):
                tree.update_person_visibility()
                tree.update_direct_ancestors()
            messages.success(request, _('The Tree "%s" has been successfully updated.' % tree.name))
            if 'done' == request.POST.get('submit'):
                return redirect('trees:tree.detail', tree_slug=tree.slug)
            else:
                return redirect('trees:tree.change', tree_slug=tree.slug)
    
    ctx = {
        'tree': tree,
        'tree_form': tree_form,
    }
    return render(request, 'trees/tree/change.html', ctx)


@login_required
def tree_delete_view(request, tree_slug):
    tree = get_tree(request, tree_slug, owner_only=True)
    data = request.POST or None
    form = TreeDeleteForm(data=data, instance=tree)
    
    if 'POST' == request.method:
        if form.is_valid():
            tree = form.instance
            tree.delete()
            messages.success(request, _('The Tree "%s" has been successfully deleted.' % tree.name))
            return redirect('trees:tree.index')
    
    ctx = {
        'tree': tree,
        'form': form,
    }
    return render(request, 'trees/tree/delete.html', ctx)


@login_required
def tree_access_view(request, tree_slug):
    tree = get_tree(request, tree_slug, access='owner')
    access_form = TreeAccessForm(tree=tree)

    if 'POST' == request.method:
        action = request.POST.get('action', 'add')

        if action == 'revoke':
            access_id = request.POST.get('access_id')
            grant = TreeAccess.objects.select_related('user').filter(
                id=access_id,
                tree=tree,
            ).first()
            if not grant:
                raise Http404
            username = grant.user.username
            grant.delete()
            messages.success(request, _('Removed %s from "%s".') % (username, tree.name))
            return redirect('trees:tree.access', tree_slug=tree.slug)

        if action == 'update':
            access_id = request.POST.get('access_id')
            role_code = request.POST.get('role')
            can_view_priv = bool(request.POST.get('can_view_private'))
            grant = TreeAccess.objects.select_related('user', 'role').filter(
                id=access_id,
                tree=tree,
            ).first()
            role = TreeAccessRole.objects.filter(code=role_code).first()
            if not grant or not role:
                raise Http404
            grant.role = role
            grant.can_view_private = True if role.code == 'editor' else can_view_priv
            grant.save()
            messages.success(
                request,
                _('Updated access for %s (%s).') % (grant.user.username, role.name),
            )
            return redirect('trees:tree.access', tree_slug=tree.slug)

        # Default: add or update user access
        access_form = TreeAccessForm(data=request.POST, tree=tree)
        if access_form.is_valid():
            target_user = access_form.cleaned_user
            role = access_form.cleaned_data['role']
            can_view_priv = True if role.code == 'editor' else bool(access_form.cleaned_data['can_view_private'])
            grant, created = TreeAccess.objects.update_or_create(
                tree=tree,
                user=target_user,
                defaults={
                    'role': role,
                    'can_view_private': can_view_priv,
                },
            )
            verb = _('Granted') if created else _('Updated')
            messages.success(
                request,
                _('%s %s access for %s.') % (verb, role.name, target_user.username),
            )
            return redirect('trees:tree.access', tree_slug=tree.slug)

    access_list = TreeAccess.objects.select_related(
        'user',
        'role',
    ).filter(
        tree=tree,
    ).order_by(
        'role__sort_order',
        'user__username',
    )

    ctx = {
        'tree': tree,
        **_tree_access_context(request, tree),
        'access_list': access_list,
        'roles': TreeAccessRole.objects.order_by('sort_order'),
        'access_form': access_form,
    }
    return render(request, 'trees/tree/access.html', ctx)


def _build_index_pagination(request, queryset, *, per_page=50):
    paginator = Paginator(queryset, per_page)
    page_obj = paginator.get_page(request.GET.get('page'))

    def _qs_for_page(num):
        params = request.GET.copy()
        if num <= 1:
            params.pop('page', None)
        else:
            params['page'] = str(num)
        encoded = params.urlencode()
        return f'?{encoded}' if encoded else '?'

    pagination_links = []
    if paginator.num_pages > 1:
        for num in paginator.get_elided_page_range(page_obj.number, on_each_side=2, on_ends=1):
            if num == paginator.ELLIPSIS:
                pagination_links.append({'ellipsis': True})
            else:
                pagination_links.append({
                    'ellipsis': False,
                    'number': num,
                    'active': num == page_obj.number,
                    'qs': _qs_for_page(num),
                })

    return {
        'page_obj': page_obj,
        'paginator': paginator,
        'pagination_links': pagination_links,
        'prev_qs': _qs_for_page(page_obj.previous_page_number()) if page_obj.has_previous() else None,
        'next_qs': _qs_for_page(page_obj.next_page_number()) if page_obj.has_next() else None,
    }


def _build_relation_picker_data(tree, user, lhs_person=None, rhs_person=None):
    picker_qs = (
        Person.objects.filter(tree=tree)
        .filter(person_visibility_q(user, tree))
        .only('id', 'given_name', 'family_name', 'year_range', 'gender_code')
        .order_by(OB('family_name'), OB('given_name'), OB('birth_date'))
    )
    people_list = [
        {
            'id': p.id,
            'name': ' '.join(p.name.split()),
            'years': '' if (not p.year_range or p.year_range == '?-?') else p.year_range,
            'gender': p.gender_code or 'unknown',
        }
        for p in picker_qs
    ]
    return {
        'people': people_list,
        'url_template': reverse('trees:person.relation', args=[tree.slug, 111111, 222222]),
        'lhs_id': lhs_person.id if lhs_person else None,
        'rhs_id': rhs_person.id if rhs_person else None,
    }


def tree_relation_finder_view(request, tree_slug):
    tree = get_tree(request, tree_slug)
    a_raw = (request.GET.get('a') or '').strip()
    b_raw = (request.GET.get('b') or '').strip()
    if a_raw.isdigit() and b_raw.isdigit():
        return redirect('trees:person.relation', tree_slug=tree.slug, me_id=int(a_raw), them_id=int(b_raw))

    access_ctx = _tree_access_context(request, tree)
    can_see_private = access_ctx['can_view_private']
    default_lhs = None
    for candidate in (tree.me_person, tree.root_person):
        if candidate and (can_see_private or candidate.visibility != Visibility.PRIVATE):
            default_lhs = candidate
            break

    ctx = {
        'tree': tree,
        **access_ctx,
        'lhs_person': None,
        'rhs_person': None,
        'tree_span': None,
        'lhs_is_me': False,
        'generation_pairs': [],
        'relation_finder_data': _build_relation_picker_data(tree, request.user, lhs_person=default_lhs),
        'og_title': f'Relationship Finder — {tree.name}',
    }
    return render(request, 'trees/person/relation.html', ctx)


def tree_audit_view(request, tree_slug):
    from trees.audit import build_tree_audit

    tree = get_tree(request, tree_slug)
    access_ctx = _tree_access_context(request, tree)
    section = (request.GET.get('section') or 'all').strip().lower()
    if section not in ('all', 'chronology', 'duplicates', 'citations', 'brick_walls', 'places'):
        section = 'all'

    audit = build_tree_audit(tree, can_view_private=access_ctx['can_view_private'])
    ctx = {
        'tree': tree,
        **access_ctx,
        'audit': audit,
        'section': section,
        'og_title': f'Research Audit — {tree.name}',
        'meta_noindex': tree.visibility != Visibility.PUBLIC,
    }
    return render(request, 'trees/tree/audit.html', ctx)


def person_relation_view(request, tree_slug, me_id, them_id):
    tree = get_tree(request, tree_slug)
    people = Person.objects.select_related(
        'tree',
        'gender',
    ).filter(
        tree=tree,
        id__in=(me_id, them_id),
    ).filter(
        person_visibility_q(request.user, tree),
    )
    people_tab = {p.id: p for p in people}
    if int(me_id) not in people_tab or int(them_id) not in people_tab:
        raise Http404
    
    lhs_person = people_tab[int(me_id)]
    rhs_person = people_tab[int(them_id)]
    
    tree_span = lhs_person.get_tree_span_to(rhs_person)
    generation_pairs = list(itertools.zip_longest(tree_span.path_from_mrca_to_lhs, tree_span.path_from_mrca_to_rhs))
    lhs_is_me = bool(tree.me_person_id and lhs_person.id == tree.me_person_id)
    
    ctx = {
        'tree': tree,
        'tree_span': tree_span,
        'lhs_person': lhs_person,
        'rhs_person': rhs_person,
        'lhs_is_me': lhs_is_me,
        'generation_pairs': generation_pairs,
        'relation_finder_data': _build_relation_picker_data(tree, request.user, lhs_person=lhs_person, rhs_person=rhs_person),
        'og_title': f'{lhs_person.name} & {rhs_person.name} — Relationship',
    }
    return render(request, 'trees/person/relation.html', ctx)


##############
### PERSON ###
##############

def person_tafel_view(request, tree_slug, person_id):
    person = get_person(request, person_id, tree_slug=tree_slug)
    
    events = list(Event.objects.select_related(
        'event_type',
        'person__gender',
    ).filter(
        person=person,
        event_type__in=('birth', 'death')
    ).order_by(
        OB('date'),
    ))
    
    evt_tab = {evt.event_type_code: evt for evt in events}
    birth, death = evt_tab.get('birth'), evt_tab.get('death')
    
    ctx = {
        'tree': person.tree,
        'person': person,
        'birth': birth,
        'death': death,
        **_tree_access_context(request, person.tree),
    }
    return render(request, 'trees/person/tafel.html', ctx)


def person_mini_tree_view(request, tree_slug, person_id):
    data = request.GET or None
    gen_initial = {'generations': GENERATIONS_INITIAL}
    gen_form = GenerationLimitForm(data=data, initial=gen_initial)
    
    if gen_form.is_valid():
        generation_limit = gen_form.cleaned_data['generations']
    else:
        generation_limit = GENERATIONS_INITIAL
    
    person = get_person(request, person_id, tree_slug=tree_slug)
    
    events = list(Event.objects.select_related(
        'event_type',
        'person__gender',
    ).filter(
        person=person,
        event_type__in=('birth', 'death')
    ).order_by(
        OB('date'),
    ))
    
    evt_tab = {evt.event_type_code: evt for evt in events}
    birth, death = evt_tab.get('birth'), evt_tab.get('death')
    
    ctx = {
        'tree': person.tree,
        'person': person,
        **_tree_access_context(request, person.tree),
        'birth': birth,
        'death': death,
        'generation_limit': generation_limit,
        'gen_form': gen_form,
    }
    return render(request, 'trees/person/mini_tree.html', ctx)


def _surname_initial(family_name):
    raw = (family_name or '').strip()
    if not raw:
        return '#'
    decomposed = unicodedata.normalize('NFKD', raw)
    for ch in decomposed:
        if unicodedata.combining(ch):
            continue
        upper = ch.upper()
        if 'A' <= upper <= 'Z':
            return upper
        if ch.isalpha():
            return '#'
    return '#'


def person_index_view(request, tree_slug):
    tree = get_tree(request, tree_slug)
    access_ctx = _tree_access_context(request, tree)
    person_vis_q = person_visibility_q(request.user, tree)

    base_qs = (
        Person.objects.filter(tree=tree)
        .filter(person_vis_q)
        .select_related('gender')
    )

    letter_ids = defaultdict(list)
    total_count = 0
    for pid, fam in base_qs.values_list('id', 'family_name'):
        total_count += 1
        letter_ids[_surname_initial(fam)].append(pid)

    raw_letter = (request.GET.get('letter') or 'all').strip().upper()
    if raw_letter == 'ALL' or not raw_letter:
        letter_filter = 'all'
    elif raw_letter == '#' or (len(raw_letter) == 1 and 'A' <= raw_letter <= 'Z'):
        letter_filter = raw_letter
    else:
        letter_filter = 'all'

    sort_by = (request.GET.get('sort') or 'surname').strip().lower()
    if sort_by not in ('surname', 'given', 'birth_asc', 'birth_desc'):
        sort_by = 'surname'

    search_q = (request.GET.get('q') or '').strip()

    qs = base_qs
    if letter_filter != 'all':
        matching_ids = letter_ids.get(letter_filter, [])
        qs = qs.filter(id__in=matching_ids)

    if search_q:
        for tok in search_q.split():
            qs = qs.filter(
                Q(family_name__icontains=tok)
                | Q(given_name__icontains=tok)
                | Q(suffix__icontains=tok)
                | Q(year_range__icontains=tok)
            )

    if sort_by == 'given':
        qs = qs.order_by(OB('given_name'), OB('family_name'), OB('birth_date'), 'id')
    elif sort_by == 'birth_asc':
        qs = qs.order_by(OB('birth_date'), OB('family_name'), OB('given_name'), 'id')
    elif sort_by == 'birth_desc':
        qs = qs.order_by(OB('-birth_date'), OB('family_name'), OB('given_name'), 'id')
    else:
        qs = qs.order_by(OB('family_name'), OB('given_name'), OB('birth_date'), 'id')

    pag = _build_index_pagination(request, qs, per_page=100)
    page_people = list(pag['page_obj'])

    # Batch-fetch birth/baptism and death/burial places for the current page in 1 query
    page_ids = [p.id for p in page_people]
    vital_places = {}
    if page_ids:
        vital_events = (
            Event.objects.filter(
                tree=tree,
                person_id__in=page_ids,
                event_type_code__in=('birth', 'baptism', 'death', 'burial'),
            )
            .select_related('place')
            .order_by('priority', 'date', 'id')
        )
        for ev in vital_events:
            loc_str = ev.place.display_short if ev.place_id else (ev.location or '').strip()
            if not loc_str:
                continue
            slot = vital_places.setdefault(ev.person_id, {'birth': '', 'death': '', 'birth_exact': False, 'death_exact': False})
            if ev.event_type_code == 'birth':
                if not slot['birth_exact']:
                    slot['birth'] = loc_str
                    slot['birth_exact'] = True
            elif ev.event_type_code == 'baptism':
                if not slot['birth']:
                    slot['birth'] = loc_str
            elif ev.event_type_code == 'death':
                if not slot['death_exact']:
                    slot['death'] = loc_str
                    slot['death_exact'] = True
            elif ev.event_type_code == 'burial':
                if not slot['death']:
                    slot['death'] = loc_str

    people_rows = []
    for p in page_people:
        vp = vital_places.get(p.id, {})
        people_rows.append({
            'person': p,
            'birth_place': vp.get('birth', ''),
            'death_place': vp.get('death', ''),
        })

    alpha_letters = []
    for ch in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ':
        alpha_letters.append({
            'key': ch,
            'count': len(letter_ids.get(ch, ())),
            'active': letter_filter == ch,
        })
    other_count = len(letter_ids.get('#', ()))
    if other_count or letter_filter == '#':
        alpha_letters.append({
            'key': '#',
            'count': other_count,
            'active': letter_filter == '#',
        })

    website = Website.get_active()
    ctx = {
        'tree': tree,
        'people_rows': people_rows,
        'page_obj': pag['page_obj'],
        'paginator': pag['paginator'],
        'pagination_links': pag['pagination_links'],
        'prev_qs': pag['prev_qs'],
        'next_qs': pag['next_qs'],
        'total_count': total_count,
        'filtered_count': pag['paginator'].count,
        'alpha_letters': alpha_letters,
        'letter_filter': letter_filter,
        'sort_by': sort_by,
        'search_q': search_q,
        'has_active_filters': bool(letter_filter != 'all' or search_q),
        'og_title': f'{_("People")}: {tree.name}',
        'meta_description': summarize_tree(tree, people_count=total_count, website=website),
        'meta_noindex': tree.visibility != Visibility.PUBLIC,
        **access_ctx,
    }
    return render(request, 'trees/person/index.html', ctx)


def person_detail_view(request, tree_slug, person_id):
    person = get_person(request, person_id, fetch_tags=True, tree_slug=tree_slug)
    tree = person.tree
    access_ctx = _tree_access_context(request, tree)
    can_see_private = access_ctx['can_view_private']
    parent_family = None
    parent_families = get_families(person, 'child', include_private=can_see_private)
    if len(parent_families):
        parent_family = parent_families[0]
    child_families = get_families(person, person.gender.parent_role_code, include_private=can_see_private)
    children = []
    for child_family in child_families:
        children.extend(child_family.children)
    
    full_siblings, half_siblings = [], []
    dad_step_families, mom_step_families = [], []
    immediate_family = []
    # children
    immediate_family.extend(children)
    if parent_family:
        full_siblings = [p for p in parent_family.children if p != person]
        half_siblings = []
        dad_step_families = list(get_families(parent_family.father, 'father', excluded_family_id=parent_family.id, include_private=can_see_private))
        mom_step_families = list(get_families(parent_family.mother, 'mother', excluded_family_id=parent_family.id, include_private=can_see_private))
        for family in (dad_step_families + mom_step_families):
            assert person not in family.children, 'wha?'
            half_siblings.extend(family.children)
        
        # dad
        if parent_family.father:
            immediate_family.append(parent_family.father)
        # mom
        if parent_family.mother:
            immediate_family.append(parent_family.mother)
        # siblings
        immediate_family.extend(full_siblings)
        immediate_family.extend(half_siblings)
    
    self_event = Q(person=person)
    rel_event = Q(person__in=immediate_family, event_type_code__in=('birth', 'death'))
    if person.birth_date:
        rel_event &= Q(date__gte=person.birth_date)
    if person.death_date:
        rel_event &= Q(date__lte=person.death_date)
    fam_event = Q(family__in=child_families)
    events = list(Event.objects.select_related(
        'event_type',
        'person__gender',
        'family',
    ).prefetch_related(
        _event_citation_prefetch(),
    ).filter(
        (self_event | rel_event | fam_event),
    ).order_by(
        OB('date'),
    ))
    
    birth, death = None, None
    marr_tab = {fam.id: fam for fam in child_families}
    for event in events:
        if event.is_family_event:
            setattr(event, 'is_relative_event', False)
            fam = marr_tab[event.family_id]
            spouse = fam.mother if person.gender_code == 'male' else fam.father
            setattr(event, 'spouse', spouse)
            setattr(event, 'is_marriage', event.event_type_code == 'marriage')
            setattr(fam, 'sort_date', event.date if event.date else FUTURE)
        else:
            is_relative_event = event.person_id != person.id
            setattr(event, 'is_relative_event', is_relative_event)
            if is_relative_event:
                if parent_family and parent_family.father and event.person_id == parent_family.father.id:
                    relation = Role.cached('father').name
                elif parent_family and parent_family.mother and event.person_id == parent_family.mother.id:
                    relation = Role.cached('mother').name
                elif event.person in children:
                    relation = event.person.gender.child_gender_name
                elif event.person in full_siblings:
                    relation = event.person.gender.sibling_gender_name
                else:
                    relation = f'half-{event.person.gender.sibling_gender_name}'
                explain = '{type} of {rel}'.format(
                    type=event.event_type.name,
                    rel=relation,
                )
                setattr(event, 'explain', explain)
            else:
                if 0 == event.priority and event.event_type_code == 'birth':
                    birth = event
                elif 0 == event.priority and event.event_type_code == 'death':
                    death = event
    
    events.sort(key=lambda evt: evt.date if evt.date else FUTURE)
    
    # sort child families (e.g. when a person has multiple marriages or undated marriages)
    for fam in child_families:
        if hasattr(fam, 'sort_date'):
            # already found sort date for this fam from the marr in marr loop above
            continue
        if len(fam.family_memberships):
            # mems already sorted from sql query
            for mem in fam.family_memberships:
                if mem.role_code == 'child':
                    setattr(fam, 'sort_date', mem.person.birth_date or FUTURE)
                    break
    child_families.sort(key=lambda fam: getattr(fam, 'sort_date', FUTURE))
    
    # SIB VIZ
    sibs = request.GET.get('sibs', '')
    siblings_visibility = 1 if (sibs and '0' == sibs) else 0
    
    # 3-mode relation anchor (never expose a hidden me_person)
    me_visible = bool(
        tree.me_person_id
        and (can_see_private or tree.me_person.visibility != Visibility.PRIVATE)
    )
    root_visible = bool(
        tree.root_person_id
        and (can_see_private or tree.root_person.visibility != Visibility.PRIVATE)
    )
    tree_span = None
    relation_mode = None
    relation_anchor = None
    relation_url = None
    if me_visible:
        tree_span = tree.me_person.get_tree_span_to(person)
        relation_mode = 'me'
        relation_anchor = tree.me_person
        relation_url = reverse('trees:person.relation', args=[tree.slug, tree.me_person.id, person.id])
    elif root_visible and tree.me_generation_offset:
        tree_span = tree.root_person.get_tree_span_to(
            person,
            lhs_level_offset=tree.me_generation_offset,
            lhs_gender_override=tree.me_gender,
        )
        relation_mode = 'me_offset'
        relation_anchor = tree.root_person
        if person.id != tree.root_person_id:
            relation_url = reverse('trees:person.relation', args=[tree.slug, tree.root_person.id, person.id])
    elif root_visible:
        tree_span = tree.root_person.get_tree_span_to(person)
        relation_mode = 'root'
        relation_anchor = tree.root_person
        relation_url = reverse('trees:person.relation', args=[tree.slug, tree.root_person.id, person.id])

    person_citations = list(PersonCitation.objects.select_related(
        'citation__source',
        'citation_role',
        'evidence_type',
        'confidence',
    ).filter(
        person=person,
    ))
    related_pages = [
        p
        for p in person.page_set.select_related('website', 'tree').order_by('sort_order', 'title')
        if can_view_page(request.user, p, website=p.website)
    ]

    from .visualizations import build_person_lifepath_data
    lifepath_data = build_person_lifepath_data(person, can_see_private)
    website = Website.get_active()
    
    ctx = {
        'tree': tree,
        'person': person,
        **access_ctx,
        'events': events,
        'person_citations': person_citations,
        'related_pages': related_pages,
        'lifepath_data': lifepath_data,
        'birth': birth,
        'death': death,
        'parent_family': parent_family,
        'child_families': child_families,
        'siblings_visibility': siblings_visibility,
        'full_siblings': full_siblings,
        'half_siblings': half_siblings,
        'tree_span': tree_span,
        'relation_mode': relation_mode,
        'relation_anchor': relation_anchor,
        'relation_url': relation_url,
        'og_type': 'profile',
        'og_title': f'{person.name} ({person.year_range})' if (person.year_range and person.year_range != '?-?') else person.name,
        'meta_description': summarize_person(person, birth=birth, death=death, website=website),
        'meta_noindex': (tree.visibility != Visibility.PUBLIC) or (person.visibility != Visibility.PUBLIC),
    }
    return render(request, 'trees/person/detail.html', ctx)


@login_required
def person_add_view(request, tree_slug):
    tree = get_tree(request, tree_slug, access='edit')
    data = request.POST or None
    person_initial = {}
    person_form = PersonForm(data=data, initial=person_initial)
    person = person_form.instance
    
    if 'POST' == request.method:
        person_valid = person_form.is_valid()
        if person_valid:
            person = person_form.instance
            person.tree = tree
            person.update_year_range()
            person_form.save()
            
            FamilyMembership.objects.create(
                family=None,
                role_code='child',
                relationship_type_code='biological', # TODO
                person=person,
            )
            
            messages.success(request, _('The Person "%s" has been successfully added.' % person.name))
            if 'done' == request.POST.get('submit'):
                return redirect('trees:person.detail', tree_slug=tree.slug, person_id=person.id)
            else:
                return redirect('trees:person.change', tree_slug=tree.slug, person_id=person.id)
    
    ctx = {
        'tree': tree,
        'person_form': person_form,
    }
    return render(request, 'trees/person/add.html', ctx)


@login_required
def person_change_view(request, tree_slug, person_id):
    person = get_person(request, person_id, access='edit', tree_slug=tree_slug)
    data = request.POST or None
    person_form = PersonForm(data=data, instance=person)
    
    if 'POST' == request.method:
        person_valid = person_form.is_valid()
        if person_valid:
            person = person_form.instance
            person.update_year_range()
            
            events = list(person.event_set.filter(event_type_code__in=('birth', 'death'), priority=0))
            if len(events):
                evt_tab = {evt.event_type_code: evt for evt in events}
                birth_event = evt_tab.get('birth')
                death_event = evt_tab.get('death')
                if birth_event:
                    birth_event.date = person.birth_date
                    birth_event.date_text = trees_format_date(person.birth_date)
                if death_event:
                    death_event.date = person.death_date
                    death_event.date_text = trees_format_date(person.death_date)
                Event.objects.bulk_update(events, ['date', 'date_text'])
            
            person_form.save()
            messages.success(request, _('The Person "%s" has been successfully updated.' % person.name))
            if 'done' == request.POST.get('submit'):
                return redirect('trees:person.detail', tree_slug=person.tree.slug, person_id=person.id)
            else:
                return redirect('trees:person.change', tree_slug=person.tree.slug, person_id=person.id)
    
    ctx = {
        'tree': person.tree,
        'person': person,
        'person_form': person_form,
    }
    return render(request, 'trees/person/change.html', ctx)


@login_required
def person_delete_view(request, tree_slug, person_id):
    person = get_person(request, person_id, access='edit', tree_slug=tree_slug)
    data = request.POST or None
    form = PersonDeleteForm(data=data, instance=person)
    
    if 'POST' == request.method:
        if form.is_valid():
            person = form.instance
            person.delete()
            messages.success(request, _('The Person "%s" has been successfully deleted.' % person.name))
            return redirect('trees:tree.detail', tree_slug=person.tree.slug)
    
    ctx = {
        'tree': person.tree,
        'person': person,
        'form': form,
    }
    return render(request, 'trees/person/delete.html', ctx)


####################
### FAMILY ###
####################

def family_detail_view(request, tree_slug, family_id):
    family = get_family(request, family_id, tree_slug=tree_slug)
    ctx = {
        'tree': family.tree,
        'family': family,
        'memberships': family.memberships,
        **_tree_access_context(request, family.tree),
    }
    return render(request, 'trees/family/detail.html', ctx)


@login_required
def family_change_view(request, tree_slug, family_id, child_id):
    family = get_family(request, family_id, access='edit', tree_slug=tree_slug)
    
    mem_tab = {mem.role_code: mem for mem in family.memberships}
    father_membership, mother_membership = mem_tab.get('father'), mem_tab.get('mother')
    
    mem_tab = {mem.person.id: mem for mem in family.memberships}
    try:
        child_membership = mem_tab[child_id]
    except Exception as ex:
        raise Http404
    
    data = request.POST or None
    family_initial = dict(
        relationship_type=child_membership.relationship_type,
        alternate=False, # TODO
        father=father_membership.person if father_membership else None,
        mother=mother_membership.person if mother_membership else None,
    )
    klass = make_family_form_class(family)
    family_form = klass(data=data, initial=family_initial)
    
    if 'POST' == request.method:
        if family_form.is_valid():
            # CHILD
            child_membership.relationship_type = family_form.cleaned_data['relationship_type']
            priority = int(family_form.cleaned_data['alternate']) # TODO
            child_membership.priority = priority
            child_membership.save()
            
            # PARENTS
            for role_code, membership in (('father', father_membership), ('mother', mother_membership)):
                selected_parent = family_form.cleaned_data[role_code]
                if selected_parent:
                    if membership:
                        membership.person = selected_parent
                        membership.save()
                    else:
                        FamilyMembership.objects.create(
                            family=family,
                            person=selected_parent,
                            role_code=role_code,
                            relationship_type_code='biological',
                        )
                elif membership:
                    membership.delete()
            messages.success(request, _('The Family of `%s` has been successfully updated.' % child_membership.person.title))
            return redirect('trees:person.detail', tree_slug=family.tree.slug, person_id=child_membership.person.id)
    
    ctx = {
        'tree': family.tree,
        'family': family,
        'family_form': family_form,
        'child': child_membership.person,
        **_tree_access_context(request, family.tree),
    }
    return render(request, 'trees/family/change.html', ctx)


@login_required
def family_delete_view(request, tree_slug, family_id):
    family = get_family(request, family_id, access='edit', tree_slug=tree_slug)
    
    data = request.POST or None
    form = FamilyDeleteForm(data=data, instance=family)
    
    if 'POST' == request.method:
        if form.is_valid():
            family = form.instance
            tree = family.tree
            family.delete()
            messages.success(request, _('The Family "%s" has been successfully deleted.' % family))
            return redirect('trees:tree.detail', tree_slug=tree.slug)
    
    ctx = {
        'tree': family.tree,
        'family': family,
        'form': form,
        **_tree_access_context(request, family.tree),
    }
    return render(request, 'trees/family/delete.html', ctx)


@login_required
def family_add_via_add_spouse_view(request, tree_slug, parent_id):
    parent = get_person(request, parent_id, access='edit', tree_slug=tree_slug)
    spouse_gender = parent.gender.counterpart
    
    # new family. don't save yet
    family = Family(tree=parent.tree)
    
    data = request.POST or None
    membership_initial = {
        # 'family': family,
        # 'role': Role.cached(spouse_gender.parent_role_code),
        # 'relationship_type': RelationshipType.cached('biological'), # TODO
    }
    klass = make_family_membership_via_add_spouse_form_class(tree=parent.tree, spouse_gender=spouse_gender, spouse_label=_('Spouse'))
    membership_form = klass(data=data, initial=membership_initial)
    membership = membership_form.instance
    
    if 'POST' == request.method:
        membership_valid = membership_form.is_valid()
        if membership_valid:
            # create family
            family.save()
            # create spouse membership
            membership.family = family
            membership.role_code = spouse_gender.parent_role_code
            membership.relationship_type_code = 'biological' # TODO
            membership_form.save()
            # create primary membership
            parent_membership = FamilyMembership.objects.create(
                family=family,
                role_code=parent.gender.parent_role_code,
                relationship_type_code='biological', # TODO
                person=parent,
            )
            return redirect('trees:family.detail', tree_slug=parent.tree.slug, family_id=family.id)
    
    ctx = {
        'tree': parent.tree,
        'parent': parent,
        'membership_form': membership_form,
        **_tree_access_context(request, parent.tree),
    }
    return render(request, 'trees/family/add_via_add_spouse.html', ctx)


def family_add_via_add_son_view(request, tree_slug, parent_id):
    return family_add_via_add_child_view(request, tree_slug, parent_id, 'male')


def family_add_via_add_daughter_view(request, tree_slug, parent_id):
    return family_add_via_add_child_view(request, tree_slug, parent_id, 'female')


@login_required
def family_add_via_add_child_view(request, tree_slug, parent_id, gender_code):
    parent = get_person(request, parent_id, access='edit', tree_slug=tree_slug)
    child_gender = Gender.cached(gender_code)
    child_label = child_gender.child_gender_name.title()
    spouse_memberships = get_memberships_of_spouses(parent)
    
    data = request.POST or None
    membership_initial = {}
    klass = make_family_membership_via_add_child_form_class(tree=parent.tree, parent=parent, spouse_memberships=spouse_memberships, child_gender=child_gender, child_label=child_label)
    membership_form = klass(data=data, initial=membership_initial)
    
    if 'POST' == request.method:
        membership_valid = membership_form.is_valid()
        if membership_valid:
            relationship_type_code = 'biological' # TODO
            # get selected family
            spouse = membership_form.cleaned_data['spouse']
            if None is spouse:
                family = Family.objects.create(
                    tree=parent.tree,
                )
                parent_membership = FamilyMembership.objects.create(
                    family=family,
                    role_code=parent.gender.parent_role_code,
                    relationship_type_code=relationship_type_code,
                    person=parent,
                )
            else:
                family = [mem.family for mem in spouse_memberships if mem.person == spouse][0]
            assert family, f"Can't find family for spouse: {membership_form.spouse}"
            
            # find existing child membership (everyone has one, even brick walls)
            child_membership = FamilyMembership.objects.select_related(
                'role',
                'relationship_type',
                'person',
            ).filter(
                role_code='child',
                relationship_type_code=relationship_type_code,
                person=membership_form.cleaned_data['child'],
                priority=0, # TODO support alts
            ).update(
                family=family,
            )
            return redirect('trees:family.detail', tree_slug=parent.tree.slug, family_id=family.id)
    
    ctx = {
        'tree': parent.tree,
        'parent': parent,
        'membership_form': membership_form,
        'child_label': child_label,
        **_tree_access_context(request, parent.tree),
    }
    return render(request, 'trees/family/add_via_add_child.html', ctx)


#############
### Event ###
#############

@login_required
def person_event_add_select_view(request, tree_slug, person_id):
    person = get_person(request, person_id, access='edit', tree_slug=tree_slug)
    data = request.POST or None
    select_initial = {}
    select_form = EventTypeSelectForm(data=data, initial=select_initial)
    
    if 'POST' == request.method:
        if select_form.is_valid():
            event_type = select_form.cleaned_data['event_type']
            return redirect('trees:event.add_for_person', tree_slug=person.tree.slug, person_id=person_id, event_type_code=event_type.code)
    
    ctx = {
        'tree': person.tree,
        'person': person,
        'select_form': select_form,
    }
    return render(request, 'trees/event/add_select.html', ctx)


@login_required
def person_event_add_view(request, tree_slug, person_id, event_type_code):
    person = get_person(request, person_id, access='edit', tree_slug=tree_slug)
    try:
        event_type = EventType.objects.get(code=event_type_code)
    except EventType.DoesNotExist as ex:
        raise Http404
    
    data = request.POST or None
    event_initial = {}
    if EventType.Category.FAMILY == event_type.category:
        spouse_memberships = get_memberships_of_spouses(person)
        klass = make_family_event_add_form_class(tree=person.tree, spouse_memberships=spouse_memberships)
        event_instance = Event(tree=person.tree, event_type=event_type)
        event_form = klass(data=data, initial=event_initial, instance=event_instance)
    else:
        event_instance = Event(tree=person.tree, person=person, event_type=event_type)
        event_form = EventForm(data=data, initial=event_initial, instance=event_instance)
    
    if 'POST' == request.method:
        if event_form.is_valid():
            event = event_form.instance
            event.tree = person.tree
            event.event_type = event_type
            event.date = event_form.cleaned_data.get('date')
            event_form.save()
            
            messages.success(request, _('The Event "%s" has been successfully added.' % event.name))
            if 'done' == request.POST.get('submit'):
                return redirect('trees:event.detail', tree_slug=person.tree.slug, event_id=event.id)
            else:
                return redirect('trees:event.change', tree_slug=person.tree.slug, event_id=event.id)
    
    ctx = {
        'tree': person.tree,
        'person': person,
        'event_type': event_type,
        'event_form': event_form,
    }
    return render(request, 'trees/event/add.html', ctx)


@login_required
def family_event_add_select_view(request, tree_slug, family_id):
    family = get_family(request, family_id, access='edit', tree_slug=tree_slug)
    data = request.POST or None
    select_initial = {}
    select_form = FamilyEventTypeSelectForm(data=data, initial=select_initial)
    
    if 'POST' == request.method:
        if select_form.is_valid():
            event_type = select_form.cleaned_data['event_type']
            return redirect('trees:event.add_for_family', tree_slug=family.tree.slug, family_id=family_id, event_type_code=event_type.code)
    
    ctx = {
        'tree': family.tree,
        'family': family,
        'select_form': select_form,
    }
    return render(request, 'trees/event/add_select.html', ctx)


@login_required
def family_event_add_view(request, tree_slug, family_id, event_type_code):
    family = get_family(request, family_id, access='edit', tree_slug=tree_slug)
    try:
        event_type = EventType.objects.get(code=event_type_code, category=EventType.Category.FAMILY)
    except EventType.DoesNotExist as ex:
        raise Http404
    
    data = request.POST or None
    event_initial = {}
    event_instance = Event(tree=family.tree, family=family, event_type=event_type)
    event_form = EventForm(data=data, initial=event_initial, instance=event_instance)
    
    if 'POST' == request.method:
        if event_form.is_valid():
            event = event_form.instance
            event.tree = family.tree
            event.family = family
            event.event_type = event_type
            event.date = event_form.cleaned_data.get('date')
            event_form.save()
            
            messages.success(request, _('The Event "%s" has been successfully added.' % event.name))
            if 'done' == request.POST.get('submit'):
                return redirect('trees:event.detail', tree_slug=family.tree.slug, event_id=event.id)
            else:
                return redirect('trees:event.change', tree_slug=family.tree.slug, event_id=event.id)
    
    ctx = {
        'tree': family.tree,
        'family': family,
        'event_type': event_type,
        'event_form': event_form,
    }
    return render(request, 'trees/event/add.html', ctx)


@login_required
def event_change_view(request, tree_slug, event_id):
    event = get_event(request, event_id, access='edit', tree_slug=tree_slug)
    event_type = event.event_type
    
    data = request.POST or None
    event_form = EventForm(data=data, instance=event)
    
    if 'POST' == request.method:
        if event_form.is_valid():
            event = event_form.instance
            event.event_type = event_type
            event.date = event_form.cleaned_data.get('date')
            event_form.save()
            messages.success(request, _('The Event "%s" has been successfully updated.' % event.name))
            if 'done' == request.POST.get('submit'):
                return redirect('trees:event.detail', tree_slug=event.tree.slug, event_id=event.id)
            else:
                return redirect('trees:event.change', tree_slug=event.tree.slug, event_id=event.id)
    
    ctx = {
        'tree': event.tree,
        'person': event.person,
        'family': event.family,
        'event_type': event.event_type,
        'event': event,
        'event_form': event_form,
    }
    return render(request, 'trees/event/change.html', ctx)


@login_required
def event_delete_view(request, tree_slug, event_id):
    event = get_event(request, event_id, access='edit', tree_slug=tree_slug)
    data = request.POST or None
    form = EventDeleteForm(data=data, instance=event)
    
    if 'POST' == request.method:
        if form.is_valid():
            event = form.instance
            redirect_url = event.subject_url
            event_name = event.name
            event.delete()
            messages.success(request, _('The Event "%s" has been successfully deleted.' % event_name))
            return redirect(redirect_url)
    
    ctx = {
        'tree': event.tree,
        'person': event.person,
        'family': event.family,
        'event_type': event.event_type,
        'event': event,
        'form': form,
    }
    return render(request, 'trees/event/delete.html', ctx)


def event_detail_view(request, tree_slug, event_id):
    event = get_event(request, event_id, tree_slug=tree_slug)
    
    ctx = {
        'tree': event.tree,
        'person': event.person,
        'family': event.family,
        'event_type': event.event_type,
        'event': event,
        **_tree_access_context(request, event.tree),
    }
    return render(request, 'trees/event/detail.html', ctx)


@login_required
def person_auto_script(request, tree_slug, gender_code):
    tree = get_tree(request, tree_slug)
    people = Person.objects.filter(
        tree=tree,
        gender_code__in=(gender_code, 'unknown'),
    ).filter(
        person_visibility_q(request.user, tree),
    )
    
    ctx = {
        'people': people,
    }
    response = render(request, 'trees/script/person-auto.js', ctx)
    response['Content-Type'] = 'text/javascript'
    return response


def location_detail_view(request, tree_slug, location_name):
    from .visualizations import build_location_map_data

    tree = get_tree(request, tree_slug)
    access_ctx = _tree_access_context(request, tree)
    
    event_info = Q(
        location=location_name,
    )
    events = get_events(request, tree, event_info)
    place, location_map_data, nearby_places = build_location_map_data(
        tree,
        location_name,
        access_ctx['can_view_private'],
    )
    
    ctx = {
        'tree': tree,
        'location_name': location_name,
        'events': events,
        'place': place,
        'location_map_data': location_map_data,
        'nearby_places': nearby_places,
        **access_ctx,
    }
    return render(request, 'trees/location/detail.html', ctx)


def year_detail_view(request, tree_slug, year):
    tree = get_tree(request, tree_slug)
    
    event_info = Q(
        date__year=year,
    )
    events = get_events(request, tree, event_info)
    
    ctx = {
        'tree': tree,
        'year': year,
        'events': events,
        **_tree_access_context(request, tree),
    }
    return render(request, 'trees/year/detail.html', ctx)


def tag_index_view(request, tree_slug):
    tree = get_tree(request, tree_slug)
    member_vis_q = person_visibility_q(request.user, tree, prefix='tag_membership_set__person__')
    
    tags = list(
        Tag.objects.select_related('group').filter(
            tree=tree,
        ).annotate(
            member_count=Count('tag_membership_set', filter=member_vis_q),
        ).order_by(
            OB('name'),
        )
    )
    tag_groups = list(
        TagGroup.objects.filter(tree=tree).order_by('sort_order', 'name')
    )
    tags_by_group = defaultdict(list)
    ungrouped_tags = []
    for tag in tags:
        if tag.group_id:
            tags_by_group[tag.group_id].append(tag)
        else:
            ungrouped_tags.append(tag)
    for group in tag_groups:
        group.tags = tags_by_group.get(group.id, [])
    
    ctx = {
        'tree': tree,
        'tags': tags,
        'tag_groups': tag_groups,
        'ungrouped_tags': ungrouped_tags,
        **_tree_access_context(request, tree),
    }
    return render(request, 'trees/tag/index.html', ctx)


def tag_detail_view(request, tree_slug, tag_slug):
    tree = get_tree(request, tree_slug)
    
    try:
        tag = Tag.objects.select_related('group').get(tree=tree, slug=tag_slug)
    except Tag.DoesNotExist:
        raise Http404

    memberships = TagMembership.objects.select_related(
        'person__tree',
        'tag__tree',
    ).filter(
        tag=tag,
    ).filter(
        person_visibility_q(request.user, tree, prefix='person__'),
    )
    
    ctx = {
        'tree': tree,
        'tag': tag,
        'memberships': memberships,
        **_tree_access_context(request, tree),
    }
    return render(request, 'trees/tag/detail.html', ctx)


########################################
### Sources, Citations & Evidence    ###
########################################

def get_source(request, source_id, access='view', owner_only=False, tree_slug=None):
    access = _resolve_access(access, owner_only)
    info = Q(id=source_id)
    if tree_slug is not None:
        info &= Q(tree__slug=tree_slug)
    access_q = tree_access_q(request.user, access=access, prefix='tree__')
    try:
        source = Source.objects.select_related(
            'tree__owner',
            'source_type',
        ).get(info & access_q)
    except Source.DoesNotExist:
        raise Http404
    return source


def get_citation(request, citation_id, access='view', owner_only=False, tree_slug=None):
    access = _resolve_access(access, owner_only)
    info = Q(id=citation_id)
    if tree_slug is not None:
        info &= Q(tree__slug=tree_slug)
    access_q = tree_access_q(request.user, access=access, prefix='tree__')
    pc_access_q = person_access_q(
        request.user,
        access=access,
        person_prefix='person__',
        tree_prefix='person__tree__',
        nullable_person=False,
    )
    ec_access_q = person_access_q(
        request.user,
        access=access,
        person_prefix='event__person__',
        tree_prefix='event__tree__',
        nullable_person=True,
    )
    try:
        citation = Citation.objects.select_related(
            'tree__owner',
            'source__source_type',
        ).prefetch_related(
            Prefetch(
                'transcription_set',
                to_attr='transcriptions',
                queryset=Transcription.objects.select_related('language', 'transcription_type'),
            ),
            Prefetch(
                'image_set',
                to_attr='images',
                queryset=CitationImage.objects.all(),
            ),
            Prefetch(
                'event_citation_set',
                to_attr='event_citations',
                queryset=EventCitation.objects.filter(
                    ec_access_q,
                ).select_related(
                    'event__event_type',
                    'event__person__gender',
                    'event__family',
                    'evidence_type',
                    'confidence',
                ).prefetch_related(
                    Prefetch(
                        'event__family__family_membership_set',
                        to_attr='parents',
                        queryset=FamilyMembership.objects.filter(
                            pc_access_q,
                            role_code__in=('father', 'mother'),
                        ).select_related(
                            'person__gender',
                        ).order_by(
                            OB('role__sort_order'),
                        ),
                    ),
                ),
            ),
            Prefetch(
                'person_citation_set',
                to_attr='person_citations',
                queryset=PersonCitation.objects.filter(
                    pc_access_q,
                ).select_related(
                    'person__gender',
                    'citation_role',
                    'evidence_type',
                    'confidence',
                ),
            ),
        ).get(info & access_q)
    except Citation.DoesNotExist:
        raise Http404

    if access == 'view' and not can_view_private_people(request.user, citation.tree):
        citation.event_citations = [
            ec
            for ec in citation.event_citations
            if not (
                ec.event.is_family_event
                and _family_is_hidden_for_user(ec.event.family_id, request.user, citation.tree)
            )
        ]
    return citation


def get_transcription(request, transcription_id, access='view', owner_only=False, tree_slug=None):
    access = _resolve_access(access, owner_only)
    info = Q(id=transcription_id)
    if tree_slug is not None:
        info &= Q(citation__tree__slug=tree_slug)
    access_q = tree_access_q(request.user, access=access, prefix='citation__tree__')
    try:
        return Transcription.objects.select_related(
            'citation__tree__owner',
            'citation__source',
            'language',
            'transcription_type',
        ).get(info & access_q)
    except Transcription.DoesNotExist:
        raise Http404


def get_citation_image(request, image_id, access='view', owner_only=False, tree_slug=None):
    access = _resolve_access(access, owner_only)
    info = Q(id=image_id)
    if tree_slug is not None:
        info &= Q(citation__tree__slug=tree_slug)
    access_q = tree_access_q(request.user, access=access, prefix='citation__tree__')
    try:
        return CitationImage.objects.select_related(
            'citation__tree__owner',
            'citation__source',
        ).get(info & access_q)
    except CitationImage.DoesNotExist:
        raise Http404


def get_event_citation(request, link_id, access='view', owner_only=False, tree_slug=None):
    access = _resolve_access(access, owner_only)
    info = Q(id=link_id)
    if tree_slug is not None:
        info &= Q(event__tree__slug=tree_slug)
    access_q = tree_access_q(request.user, access=access, prefix='event__tree__')
    try:
        return EventCitation.objects.select_related(
            'event__tree__owner',
            'event__event_type',
            'event__person',
            'event__family',
            'citation__source',
            'evidence_type',
            'confidence',
        ).get(info & access_q)
    except EventCitation.DoesNotExist:
        raise Http404


def get_person_citation(request, link_id, access='view', owner_only=False, tree_slug=None):
    access = _resolve_access(access, owner_only)
    info = Q(id=link_id)
    if tree_slug is not None:
        info &= Q(person__tree__slug=tree_slug)
    access_q = tree_access_q(request.user, access=access, prefix='person__tree__')
    try:
        return PersonCitation.objects.select_related(
            'person__tree__owner',
            'citation__source',
            'citation_role',
            'evidence_type',
            'confidence',
        ).get(info & access_q)
    except PersonCitation.DoesNotExist:
        raise Http404


# --- Source CRUD ---

def source_index_view(request, tree_slug):
    tree = get_tree(request, tree_slug)
    base_qs = Source.objects.select_related(
        'source_type',
    ).filter(
        tree=tree,
    ).annotate(
        citation_count=Count('citation_set', distinct=True),
    )

    counts_rows = list(base_qs.values_list('citation_count', flat=True))
    total_count = len(counts_rows)
    cited_count = sum(1 for c in counts_rows if c > 0)
    empty_count = total_count - cited_count

    status_filter = (request.GET.get('status') or 'all').strip().lower()
    if status_filter not in ('all', 'cited', 'empty'):
        status_filter = 'all'
    source_type_filter = (request.GET.get('source_type') or '').strip()
    sort_by = (request.GET.get('sort') or 'name').strip().lower()
    if sort_by not in ('name', 'citations', 'recent'):
        sort_by = 'name'
    search_q = (request.GET.get('q') or '').strip()

    qs = base_qs
    if status_filter == 'cited':
        qs = qs.filter(citation_count__gt=0)
    elif status_filter == 'empty':
        qs = qs.filter(citation_count=0)
    if source_type_filter:
        qs = qs.filter(source_type_code=source_type_filter)
    if search_q:
        qs = qs.filter(
            Q(name__icontains=search_q)
            | Q(location__icontains=search_q)
            | Q(repository__icontains=search_q)
            | Q(author__icontains=search_q)
            | Q(description__icontains=search_q)
        )

    if sort_by == 'citations':
        qs = qs.order_by('-citation_count', OB('name'))
    elif sort_by == 'recent':
        qs = qs.order_by('-date_modified', '-id')
    else:
        qs = qs.order_by(OB('name'))

    source_types = list(
        SourceType.objects.filter(source__tree=tree).distinct().order_by('sort_order', 'name')
    )
    pag = _build_index_pagination(request, qs, per_page=50)

    ctx = {
        'tree': tree,
        'sources': pag['page_obj'],
        'page_obj': pag['page_obj'],
        'paginator': pag['paginator'],
        'pagination_links': pag['pagination_links'],
        'prev_qs': pag['prev_qs'],
        'next_qs': pag['next_qs'],
        'total_count': total_count,
        'cited_count': cited_count,
        'empty_count': empty_count,
        'filtered_count': pag['paginator'].count,
        'status_filter': status_filter,
        'source_type_filter': source_type_filter,
        'source_types': source_types,
        'sort_by': sort_by,
        'search_q': search_q,
        'has_active_filters': bool(status_filter != 'all' or source_type_filter or search_q),
        **_tree_access_context(request, tree),
    }
    return render(request, 'trees/source/index.html', ctx)


def source_detail_view(request, tree_slug, source_id):
    source = get_source(request, source_id, tree_slug=tree_slug)
    citations = source.citation_set.annotate(
        transcription_count=Count('transcription_set', distinct=True),
        image_count=Count('image_set', distinct=True),
    ).order_by(OB('date'), OB('label'))
    website = Website.get_active()
    ctx = {
        'tree': source.tree,
        'source': source,
        'citations': citations,
        **_tree_access_context(request, source.tree),
        'og_title': source.name,
        'meta_description': summarize_source(source, website=website),
        'meta_noindex': source.tree.visibility != Visibility.PUBLIC,
    }
    return render(request, 'trees/source/detail.html', ctx)


@login_required
def source_add_view(request, tree_slug):
    tree = get_tree(request, tree_slug, access='edit')
    data = request.POST or None
    source_form = SourceForm(data=data, instance=Source(tree=tree))
    
    if 'POST' == request.method:
        if source_form.is_valid():
            source = source_form.instance
            source.tree = tree
            source.date = source_form.cleaned_data.get('date')
            source_form.save()
            messages.success(request, _('The Source "%s" has been successfully added.' % source.name))
            submit = request.POST.get('submit')
            if 'add_citation' == submit:
                return redirect('trees:citation.add_for_source', tree_slug=tree.slug, source_id=source.id)
            elif 'done' == submit:
                return redirect('trees:source.detail', tree_slug=tree.slug, source_id=source.id)
            else:
                return redirect('trees:source.change', tree_slug=tree.slug, source_id=source.id)
    
    ctx = {
        'tree': tree,
        'source_form': source_form,
    }
    return render(request, 'trees/source/add.html', ctx)


@login_required
def source_change_view(request, tree_slug, source_id):
    source = get_source(request, source_id, access='edit', tree_slug=tree_slug)
    data = request.POST or None
    source_form = SourceForm(data=data, instance=source)
    
    if 'POST' == request.method:
        if source_form.is_valid():
            source = source_form.instance
            source.date = source_form.cleaned_data.get('date')
            source_form.save()
            messages.success(request, _('The Source "%s" has been successfully updated.' % source.name))
            submit = request.POST.get('submit')
            if 'add_citation' == submit:
                return redirect('trees:citation.add_for_source', tree_slug=source.tree.slug, source_id=source.id)
            elif 'done' == submit:
                return redirect('trees:source.detail', tree_slug=source.tree.slug, source_id=source.id)
            else:
                return redirect('trees:source.change', tree_slug=source.tree.slug, source_id=source.id)
    
    ctx = {
        'tree': source.tree,
        'source': source,
        'source_form': source_form,
    }
    return render(request, 'trees/source/change.html', ctx)


@login_required
def source_delete_view(request, tree_slug, source_id):
    source = get_source(request, source_id, access='edit', tree_slug=tree_slug)
    data = request.POST or None
    form = SourceDeleteForm(data=data, instance=source)
    
    if 'POST' == request.method:
        if form.is_valid():
            resolved_slug = source.tree.slug
            source_name = source.name
            source.delete()
            messages.success(request, _('The Source "%s" has been successfully deleted.' % source_name))
            return redirect('trees:source.index', tree_slug=resolved_slug)
    
    ctx = {
        'tree': source.tree,
        'source': source,
        'form': form,
    }
    return render(request, 'trees/source/delete.html', ctx)


# --- Citation CRUD ---

def citation_index_view(request, tree_slug):
    tree = get_tree(request, tree_slug)
    pc_vis_q = person_visibility_q(request.user, tree, prefix='person_citation_set__person__')
    ec_vis_q = person_visibility_q(
        request.user,
        tree,
        prefix='event_citation_set__event__person__',
        nullable_person=True,
    )
    base_qs = Citation.objects.select_related(
        'source__source_type',
    ).filter(
        tree=tree,
    ).annotate(
        transcription_count=Count('transcription_set', distinct=True),
        image_count=Count('image_set', distinct=True),
        event_count=Count('event_citation_set', filter=ec_vis_q, distinct=True),
        person_count=Count('person_citation_set', filter=pc_vis_q, distinct=True),
    )

    stat_rows = list(base_qs.values_list('transcription_count', 'image_count', 'event_count', 'person_count'))
    total_count = len(stat_rows)
    scans_count = sum(1 for _t, img, _e, _p in stat_rows if img > 0)
    transcriptions_count = sum(1 for tr, _img, _e, _p in stat_rows if tr > 0)
    scan_only_count = sum(1 for tr, img, _e, _p in stat_rows if img > 0 and tr == 0)
    unlinked_count = sum(1 for _t, _img, ev, pe in stat_rows if ev == 0 and pe == 0)

    status_filter = (request.GET.get('status') or 'all').strip().lower()
    if status_filter not in ('all', 'scans', 'transcriptions', 'scan_only', 'unlinked'):
        status_filter = 'all'
    source_type_filter = (request.GET.get('source_type') or '').strip()
    sort_by = (request.GET.get('sort') or 'source').strip().lower()
    if sort_by not in ('source', 'date_asc', 'date_desc', 'recent'):
        sort_by = 'source'
    search_q = (request.GET.get('q') or '').strip()

    qs = base_qs
    if status_filter == 'scans':
        qs = qs.filter(image_count__gt=0)
    elif status_filter == 'transcriptions':
        qs = qs.filter(transcription_count__gt=0)
    elif status_filter == 'scan_only':
        qs = qs.filter(image_count__gt=0, transcription_count=0)
    elif status_filter == 'unlinked':
        qs = qs.filter(event_count=0, person_count=0)

    if source_type_filter:
        qs = qs.filter(source__source_type_code=source_type_filter)

    if search_q:
        qs = qs.filter(
            Q(label__icontains=search_q)
            | Q(locator__icontains=search_q)
            | Q(date_text__icontains=search_q)
            | Q(external_key__icontains=search_q)
            | Q(notes__icontains=search_q)
            | Q(source__name__icontains=search_q)
        )

    if sort_by == 'date_asc':
        qs = qs.order_by(OB('date'), OB('source__name'), 'id')
    elif sort_by == 'date_desc':
        qs = qs.order_by(OB('-date'), OB('source__name'), '-id')
    elif sort_by == 'recent':
        qs = qs.order_by('-date_modified', '-id')
    else:
        qs = qs.order_by(OB('source__name'), OB('date'), OB('label'))

    source_types = list(
        SourceType.objects.filter(source__citation_set__tree=tree).distinct().order_by('sort_order', 'name')
    )
    pag = _build_index_pagination(request, qs, per_page=50)

    ctx = {
        'tree': tree,
        'citations': pag['page_obj'],
        'page_obj': pag['page_obj'],
        'paginator': pag['paginator'],
        'pagination_links': pag['pagination_links'],
        'prev_qs': pag['prev_qs'],
        'next_qs': pag['next_qs'],
        'total_count': total_count,
        'scans_count': scans_count,
        'transcriptions_count': transcriptions_count,
        'scan_only_count': scan_only_count,
        'unlinked_count': unlinked_count,
        'filtered_count': pag['paginator'].count,
        'status_filter': status_filter,
        'source_type_filter': source_type_filter,
        'source_types': source_types,
        'sort_by': sort_by,
        'search_q': search_q,
        'has_active_filters': bool(status_filter != 'all' or source_type_filter or search_q),
        **_tree_access_context(request, tree),
    }
    return render(request, 'trees/citation/index.html', ctx)


def citation_detail_view(request, tree_slug, citation_id):
    citation = get_citation(request, citation_id, tree_slug=tree_slug)
    website = Website.get_active()
    og_image = ''
    if not is_site_login_required() and citation.tree.visibility == Visibility.PUBLIC and citation.images:
        og_image = build_absolute_asset_url(request, citation.images[0].image.url)
    ctx = {
        'tree': citation.tree,
        'citation': citation,
        'source': citation.source,
        **_tree_access_context(request, citation.tree),
        'og_title': citation.display_title,
        'meta_description': summarize_citation(citation, citation.source, website=website),
        'og_image': og_image,
        'meta_noindex': citation.tree.visibility != Visibility.PUBLIC,
    }
    return render(request, 'trees/citation/detail.html', ctx)


def _handle_citation_add(request, tree, initial_source=None):
    data = request.POST or None
    initial = {'source': initial_source} if initial_source else {}
    klass = make_citation_form_class(tree=tree)
    citation_instance = Citation(tree=tree, source=initial_source) if initial_source else Citation(tree=tree)
    citation_form = klass(data=data, initial=initial, instance=citation_instance)
    
    event_id = request.GET.get('event_id') or request.POST.get('event_id')
    person_id = request.GET.get('person_id') or request.POST.get('person_id')
    
    if 'POST' == request.method:
        if citation_form.is_valid():
            citation = citation_form.instance
            citation.tree = tree
            citation.date = citation_form.cleaned_data.get('date')
            citation_form.save()
            
            if event_id:
                evt = get_event(request, int(event_id), access='edit', tree_slug=tree.slug)
                if evt.tree_id == tree.id:
                    EventCitation.objects.get_or_create(event=evt, citation=citation)
            if person_id:
                per = get_person(request, int(person_id), access='edit', tree_slug=tree.slug)
                if per.tree_id == tree.id:
                    PersonCitation.objects.get_or_create(person=per, citation=citation, citation_role_code='subject')
            
            messages.success(request, _('The Citation "%s" has been successfully added.' % citation))
            if 'done' == request.POST.get('submit'):
                return redirect('trees:citation.detail', tree_slug=tree.slug, citation_id=citation.id)
            else:
                return redirect('trees:citation.change', tree_slug=tree.slug, citation_id=citation.id)
    
    ctx = {
        'tree': tree,
        'source': initial_source,
        'citation_form': citation_form,
        'event_id': event_id or '',
        'person_id': person_id or '',
    }
    return render(request, 'trees/citation/add.html', ctx)


@login_required
def citation_add_view(request, tree_slug):
    tree = get_tree(request, tree_slug, access='edit')
    return _handle_citation_add(request, tree=tree, initial_source=None)


@login_required
def citation_add_for_source_view(request, tree_slug, source_id):
    source = get_source(request, source_id, access='edit', tree_slug=tree_slug)
    return _handle_citation_add(request, tree=source.tree, initial_source=source)


@login_required
def citation_change_view(request, tree_slug, citation_id):
    citation = get_citation(request, citation_id, access='edit', tree_slug=tree_slug)
    data = request.POST or None
    klass = make_citation_form_class(tree=citation.tree)
    citation_form = klass(data=data, instance=citation)
    
    if 'POST' == request.method:
        if citation_form.is_valid():
            citation = citation_form.instance
            citation.date = citation_form.cleaned_data.get('date')
            citation_form.save()
            messages.success(request, _('The Citation "%s" has been successfully updated.' % citation))
            if 'done' == request.POST.get('submit'):
                return redirect('trees:citation.detail', tree_slug=citation.tree.slug, citation_id=citation.id)
            else:
                return redirect('trees:citation.change', tree_slug=citation.tree.slug, citation_id=citation.id)
    
    ctx = {
        'tree': citation.tree,
        'citation': citation,
        'source': citation.source,
        'citation_form': citation_form,
    }
    return render(request, 'trees/citation/change.html', ctx)


@login_required
def citation_delete_view(request, tree_slug, citation_id):
    citation = get_citation(request, citation_id, access='edit', tree_slug=tree_slug)
    data = request.POST or None
    form = CitationDeleteForm(data=data, instance=citation)
    
    if 'POST' == request.method:
        if form.is_valid():
            resolved_slug = citation.tree.slug
            source_id = citation.source_id
            citation_label = str(citation)
            citation.delete()
            messages.success(request, _('The Citation "%s" has been successfully deleted.' % citation_label))
            return redirect('trees:source.detail', tree_slug=resolved_slug, source_id=source_id)
    
    ctx = {
        'tree': citation.tree,
        'citation': citation,
        'form': form,
    }
    return render(request, 'trees/citation/delete.html', ctx)


# --- Transcription CRUD ---

@login_required
def transcription_add_view(request, tree_slug, citation_id):
    citation = get_citation(request, citation_id, access='edit', tree_slug=tree_slug)
    data = request.POST or None
    form = TranscriptionForm(data=data, instance=Transcription(citation=citation))
    
    if 'POST' == request.method:
        if form.is_valid():
            transcription = form.instance
            transcription.citation = citation
            form.save()
            messages.success(request, _('The Transcription has been successfully added.'))
            return redirect('trees:citation.detail', tree_slug=citation.tree.slug, citation_id=citation.id)
    
    ctx = {
        'tree': citation.tree,
        'citation': citation,
        'form': form,
        'is_add': True,
    }
    return render(request, 'trees/citation/transcription_form.html', ctx)


@login_required
def transcription_change_view(request, tree_slug, transcription_id):
    transcription = get_transcription(request, transcription_id, access='edit', tree_slug=tree_slug)
    citation = transcription.citation
    data = request.POST or None
    form = TranscriptionForm(data=data, instance=transcription)
    
    if 'POST' == request.method:
        if form.is_valid():
            form.save()
            messages.success(request, _('The Transcription has been successfully updated.'))
            return redirect('trees:citation.detail', tree_slug=citation.tree.slug, citation_id=citation.id)
    
    ctx = {
        'tree': citation.tree,
        'citation': citation,
        'transcription': transcription,
        'form': form,
        'is_add': False,
    }
    return render(request, 'trees/citation/transcription_form.html', ctx)


@login_required
def transcription_delete_view(request, tree_slug, transcription_id):
    transcription = get_transcription(request, transcription_id, access='edit', tree_slug=tree_slug)
    citation = transcription.citation
    data = request.POST or None
    form = TranscriptionDeleteForm(data=data, instance=transcription)
    
    if 'POST' == request.method:
        if form.is_valid():
            transcription.delete()
            messages.success(request, _('The Transcription has been successfully deleted.'))
            return redirect('trees:citation.detail', tree_slug=citation.tree.slug, citation_id=citation.id)
    
    ctx = {
        'tree': citation.tree,
        'citation': citation,
        'transcription': transcription,
        'form': form,
    }
    return render(request, 'trees/citation/transcription_delete.html', ctx)


# --- Citation Image CRUD ---

@login_required
def citation_image_add_view(request, tree_slug, citation_id):
    citation = get_citation(request, citation_id, access='edit', tree_slug=tree_slug)
    data = request.POST or None
    files = request.FILES or None
    form = CitationImageForm(data=data, files=files, instance=CitationImage(citation=citation))
    
    if 'POST' == request.method:
        if form.is_valid():
            img_obj = form.instance
            img_obj.citation = citation
            uploaded = request.FILES.get('image')
            if uploaded and not img_obj.original_filename:
                img_obj.original_filename = uploaded.name
            form.save()
            messages.success(request, _('The Image has been successfully added.'))
            return redirect('trees:citation.detail', tree_slug=citation.tree.slug, citation_id=citation.id)
    
    ctx = {
        'tree': citation.tree,
        'citation': citation,
        'form': form,
        'is_add': True,
    }
    return render(request, 'trees/citation/image_form.html', ctx)


@login_required
def citation_image_change_view(request, tree_slug, image_id):
    image_obj = get_citation_image(request, image_id, access='edit', tree_slug=tree_slug)
    citation = image_obj.citation
    data = request.POST or None
    files = request.FILES or None
    form = CitationImageForm(data=data, files=files, instance=image_obj)
    
    if 'POST' == request.method:
        if form.is_valid():
            uploaded = request.FILES.get('image')
            if uploaded:
                form.instance.original_filename = uploaded.name
            form.save()
            messages.success(request, _('The Image has been successfully updated.'))
            return redirect('trees:citation.detail', tree_slug=citation.tree.slug, citation_id=citation.id)
    
    ctx = {
        'tree': citation.tree,
        'citation': citation,
        'image_obj': image_obj,
        'form': form,
        'is_add': False,
    }
    return render(request, 'trees/citation/image_form.html', ctx)


@login_required
def citation_image_delete_view(request, tree_slug, image_id):
    image_obj = get_citation_image(request, image_id, access='edit', tree_slug=tree_slug)
    citation = image_obj.citation
    data = request.POST or None
    form = CitationImageDeleteForm(data=data, instance=image_obj)
    
    if 'POST' == request.method:
        if form.is_valid():
            image_obj.delete()
            messages.success(request, _('The Image has been successfully deleted.'))
            return redirect('trees:citation.detail', tree_slug=citation.tree.slug, citation_id=citation.id)
    
    ctx = {
        'tree': citation.tree,
        'citation': citation,
        'image_obj': image_obj,
        'form': form,
    }
    return render(request, 'trees/citation/image_delete.html', ctx)


# --- EventCitation & PersonCitation Linking ---

@login_required
def event_citation_add_view(request, tree_slug, event_id):
    event = get_event(request, event_id, access='edit', tree_slug=tree_slug)
    data = request.POST or None
    klass = make_event_citation_form_class(tree=event.tree, allow_citation_change=True)
    form = klass(data=data, instance=EventCitation(event=event))
    
    if 'POST' == request.method:
        if form.is_valid():
            form.instance.event = event
            form.save()
            messages.success(request, _('Citation linked to Event.'))
            return redirect('trees:event.detail', tree_slug=event.tree.slug, event_id=event.id)
    
    ctx = {
        'tree': event.tree,
        'event': event,
        'form': form,
        'title': _('Link Citation to Event'),
        'cancel_url': event.get_absolute_url(),
        'create_citation_url': f"{reverse('trees:citation.add', args=[event.tree.slug])}?event_id={event.id}",
    }
    return render(request, 'trees/citation/link_form.html', ctx)


@login_required
def event_citation_change_view(request, tree_slug, link_id):
    link = get_event_citation(request, link_id, access='edit', tree_slug=tree_slug)
    event = link.event
    data = request.POST or None
    klass = make_event_citation_form_class(tree=event.tree, allow_citation_change=False)
    form = klass(data=data, instance=link)
    
    if 'POST' == request.method:
        if form.is_valid():
            form.save()
            messages.success(request, _('Event Citation link updated.'))
            return redirect('trees:event.detail', tree_slug=event.tree.slug, event_id=event.id)
    
    ctx = {
        'tree': event.tree,
        'event': event,
        'citation': link.citation,
        'link': link,
        'form': form,
        'title': _('Edit Event Citation Link'),
        'cancel_url': event.get_absolute_url(),
    }
    return render(request, 'trees/citation/link_form.html', ctx)


@login_required
def event_citation_delete_view(request, tree_slug, link_id):
    link = get_event_citation(request, link_id, access='edit', tree_slug=tree_slug)
    event = link.event
    data = request.POST or None
    form = EventCitationDeleteForm(data=data, instance=link)
    
    if 'POST' == request.method:
        if form.is_valid():
            link.delete()
            messages.success(request, _('Citation unlinked from Event.'))
            return redirect('trees:event.detail', tree_slug=event.tree.slug, event_id=event.id)
    
    ctx = {
        'tree': event.tree,
        'link': link,
        'target_label': str(event),
        'citation': link.citation,
        'form': form,
        'cancel_url': event.get_absolute_url(),
    }
    return render(request, 'trees/citation/link_delete.html', ctx)


@login_required
def person_citation_add_view(request, tree_slug, person_id):
    person = get_person(request, person_id, access='edit', tree_slug=tree_slug)
    data = request.POST or None
    klass = make_person_citation_form_class(tree=person.tree, allow_citation_change=True)
    form = klass(data=data, instance=PersonCitation(person=person))
    
    if 'POST' == request.method:
        if form.is_valid():
            form.instance.person = person
            form.save()
            messages.success(request, _('Citation linked to Person.'))
            return redirect('trees:person.detail', tree_slug=person.tree.slug, person_id=person.id)
    
    ctx = {
        'tree': person.tree,
        'person': person,
        'form': form,
        'title': _('Link Citation to Person'),
        'cancel_url': person.get_absolute_url(),
        'create_citation_url': f"{reverse('trees:citation.add', args=[person.tree.slug])}?person_id={person.id}",
    }
    return render(request, 'trees/citation/link_form.html', ctx)


@login_required
def person_citation_change_view(request, tree_slug, link_id):
    link = get_person_citation(request, link_id, access='edit', tree_slug=tree_slug)
    person = link.person
    data = request.POST or None
    klass = make_person_citation_form_class(tree=person.tree, allow_citation_change=False)
    form = klass(data=data, instance=link)
    
    if 'POST' == request.method:
        if form.is_valid():
            form.save()
            messages.success(request, _('Person Citation link updated.'))
            return redirect('trees:person.detail', tree_slug=person.tree.slug, person_id=person.id)
    
    ctx = {
        'tree': person.tree,
        'person': person,
        'citation': link.citation,
        'link': link,
        'form': form,
        'title': _('Edit Person Citation Link'),
        'cancel_url': person.get_absolute_url(),
    }
    return render(request, 'trees/citation/link_form.html', ctx)


@login_required
def person_citation_delete_view(request, tree_slug, link_id):
    link = get_person_citation(request, link_id, access='edit', tree_slug=tree_slug)
    person = link.person
    data = request.POST or None
    form = PersonCitationDeleteForm(data=data, instance=link)
    
    if 'POST' == request.method:
        if form.is_valid():
            link.delete()
            messages.success(request, _('Citation unlinked from Person.'))
            return redirect('trees:person.detail', tree_slug=person.tree.slug, person_id=person.id)
    
    ctx = {
        'tree': person.tree,
        'link': link,
        'target_label': person.name,
        'citation': link.citation,
        'form': form,
        'cancel_url': person.get_absolute_url(),
    }
    return render(request, 'trees/citation/link_delete.html', ctx)


@login_required
def citation_add_person_view(request, tree_slug, citation_id):
    citation = get_citation(request, citation_id, access='edit', tree_slug=tree_slug)
    data = request.POST or None
    klass = make_citation_link_person_form_class(tree=citation.tree)
    form = klass(data=data, instance=PersonCitation(citation=citation))
    
    if 'POST' == request.method:
        if form.is_valid():
            form.instance.citation = citation
            form.save()
            messages.success(request, _('Person linked to Citation.'))
            return redirect('trees:citation.detail', tree_slug=citation.tree.slug, citation_id=citation.id)
    
    ctx = {
        'tree': citation.tree,
        'citation': citation,
        'form': form,
        'title': _('Link Person to Citation'),
        'cancel_url': citation.get_absolute_url(),
    }
    return render(request, 'trees/citation/link_form.html', ctx)


@login_required
def citation_add_event_view(request, tree_slug, citation_id):
    citation = get_citation(request, citation_id, access='edit', tree_slug=tree_slug)
    data = request.POST or None
    klass = make_citation_link_event_form_class(tree=citation.tree)
    form = klass(data=data, instance=EventCitation(citation=citation))
    
    if 'POST' == request.method:
        if form.is_valid():
            form.instance.citation = citation
            form.save()
            messages.success(request, _('Event linked to Citation.'))
            return redirect('trees:citation.detail', tree_slug=citation.tree.slug, citation_id=citation.id)
    
    ctx = {
        'tree': citation.tree,
        'citation': citation,
        'form': form,
        'title': _('Link Event to Citation'),
        'cancel_url': citation.get_absolute_url(),
    }
    return render(request, 'trees/citation/link_form.html', ctx)


########################################
### Showcase Pages, Images & Menu    ###
########################################

def _require_site_manager(request):
    website = Website.get_active()
    if not website and request.user.is_authenticated and (request.user.is_staff or request.user.is_superuser):
        website, _ = Website.objects.get_or_create(
            code='treehoster',
            defaults=dict(title='Tree Hoster', copyright='', head_html=''),
        )
    if not website or not can_manage_site(request.user, website):
        raise Http404
    return website


def contact_view(request):
    website = Website.get_active()
    ctx = {
        'contact_name': website.contact_name if website else '',
        'contact_bio': website.contact_bio if website else '',
        'contact_email': website.contact_email if website else '',
    }
    return render(request, 'trees/site/contact.html', ctx)


def page_index_view(request):
    website = Website.get_active()
    pages = []
    if website:
        is_manager = can_manage_site(request.user, website)
        qs = Page.objects.filter(website=website).select_related('website', 'tree').order_by('sort_order', 'title')
        if website.home_page_id:
            non_home = qs.exclude(id=website.home_page_id)
            if non_home.exists():
                qs = non_home
        for p in qs:
            if not is_manager and p.visibility != Visibility.PUBLIC:
                continue
            if not can_view_page(request.user, p, website=website):
                continue
            if p.preview_html:
                p.rendered_preview_html = render_page_html(
                    p.preview_html,
                    website=website,
                    tree=p.tree or (website.primary_tree if website.primary_tree_id else None),
                    user=request.user,
                    page=p,
                )
            else:
                p.rendered_preview_html = ''
            pages.append(p)
    ctx = {
        'pages': pages,
    }
    return render(request, 'trees/page/index.html', ctx)


def page_detail_view(request, page_slug):
    website = Website.get_active()
    if not website:
        raise Http404
    page = Page.objects.select_related('website', 'tree').prefetch_related(
        'image_set',
        'related_people__gender',
        'related_people__tree',
    ).filter(website=website, slug=page_slug).first()
    if not page or not can_view_page(request.user, page, website=website):
        raise Http404

    page_tree = page.tree or (website.primary_tree if website.primary_tree_id else None)
    rendered_body_html = render_page_html(
        page.body_html,
        website=website,
        tree=page_tree,
        user=request.user,
        page=page,
    )

    related_people = []
    for person in page.related_people.all():
        if can_view_tree(request.user, person.tree):
            if person.visibility != Visibility.PRIVATE or can_view_private_people(request.user, person.tree):
                related_people.append(person)

    gallery_images = (
        [img for img in page.image_set.all() if img.is_image]
        if page.show_gallery
        else []
    )

    og_image = ''
    if not is_site_login_required() and page.visibility == Visibility.PUBLIC:
        first_img = next((img for img in page.image_set.all() if img.is_image), None)
        if first_img:
            og_image = build_absolute_asset_url(request, first_img.image.url)

    ctx = {
        'page': page,
        'rendered_body_html': rendered_body_html,
        'has_stripes_embed': 'data-th-stripes-url' in rendered_body_html,
        'related_people': related_people,
        'page_images': gallery_images,
        'is_home_page': website.home_page_id == page.id,
        'og_type': 'article',
        'og_title': page.title,
        'meta_description': summarize_page(page, rendered_body_html=rendered_body_html, website=website),
        'og_image': og_image,
        'meta_noindex': page.visibility != Visibility.PUBLIC,
    }
    return render(request, 'trees/page/detail.html', ctx)


@login_required
def page_add_view(request):
    website = _require_site_manager(request)
    data = request.POST or None
    initial = {'tree': website.primary_tree} if website.primary_tree_id else {}
    form = PageForm(data=data, initial=initial, website=website)
    if 'POST' == request.method:
        if form.is_valid():
            page = form.save(commit=False)
            page.website = website
            page.save()
            form.save_m2m()
            messages.success(request, _('The Page "%s" has been successfully created.') % page.title)
            if 'done' == request.POST.get('submit'):
                return redirect(page.get_absolute_url())
            return redirect('trees:page.change', page_slug=page.slug)
    ctx = {
        'page_form': form,
    }
    return render(request, 'trees/page/add.html', ctx)


@login_required
def page_change_view(request, page_slug):
    website = _require_site_manager(request)
    page = Page.objects.filter(website=website, slug=page_slug).first()
    if not page:
        raise Http404
    data = request.POST or None
    form = PageForm(data=data, instance=page, website=website)
    if 'POST' == request.method:
        if form.is_valid():
            page = form.save()
            messages.success(request, _('The Page "%s" has been successfully updated.') % page.title)
            if 'done' == request.POST.get('submit'):
                return redirect(page.get_absolute_url())
            return redirect('trees:page.change', page_slug=page.slug)
    ctx = {
        'page': page,
        'page_form': form,
    }
    return render(request, 'trees/page/change.html', ctx)


@login_required
def page_delete_view(request, page_slug):
    website = _require_site_manager(request)
    page = Page.objects.filter(website=website, slug=page_slug).first()
    if not page:
        raise Http404
    data = request.POST or None
    form = PageDeleteForm(data=data, instance=page)
    if 'POST' == request.method:
        if form.is_valid():
            title = page.title
            page.delete()
            messages.success(request, _('The Page "%s" has been successfully deleted.') % title)
            return redirect('trees:page.index')
    ctx = {
        'page': page,
        'form': form,
    }
    return render(request, 'trees/page/delete.html', ctx)


@login_required
def site_settings_view(request):
    website = _require_site_manager(request)
    data = request.POST or None
    form = WebsiteForm(data=data, instance=website)
    if 'POST' == request.method:
        if form.is_valid():
            form.save()
            messages.success(request, _('Site settings have been saved.'))
            return redirect('trees:site.settings')
    ctx = {
        'site_form': form,
    }
    return render(request, 'trees/site/settings.html', ctx)


@login_required
def menu_manage_view(request):
    website = _require_site_manager(request)
    edit_id = request.GET.get('edit') or request.POST.get('edit_id')
    edit_item = None
    if edit_id and str(edit_id).isdigit():
        edit_item = MenuItem.objects.filter(website=website, id=int(edit_id)).first()

    menu_form = MenuItemForm(instance=edit_item, website=website)

    if 'POST' == request.method:
        action = request.POST.get('action', 'save')
        if action == 'delete':
            item_id = request.POST.get('item_id')
            item = MenuItem.objects.filter(website=website, id=item_id).first()
            if not item:
                raise Http404
            label = item.label
            item.delete()
            messages.success(request, _('Removed menu item "%s".') % label)
            return redirect('trees:site.menu')

        menu_form = MenuItemForm(data=request.POST, instance=edit_item, website=website)
        if menu_form.is_valid():
            item = menu_form.save(commit=False)
            item.website = website
            item.full_clean()
            item.save()
            verb = _('Updated') if edit_item else _('Added')
            messages.success(request, _('%s menu item "%s".') % (verb, item.label))
            return redirect('trees:site.menu')

    top_items = list(
        MenuItem.objects.filter(
            website=website,
            parent__isnull=True,
        ).select_related('page', 'tree').prefetch_related(
            Prefetch(
                'children',
                queryset=MenuItem.objects.select_related('page', 'tree').order_by('sort_order', 'id'),
            )
        ).order_by('sort_order', 'id')
    )
    ctx = {
        'menu_form': menu_form,
        'edit_item': edit_item,
        'top_items': top_items,
    }
    return render(request, 'trees/site/menu.html', ctx)


@login_required
def page_image_index_view(request):
    website = _require_site_manager(request)
    images = PageImage.objects.filter(website=website).select_related('page').order_by('sort_order', 'id')
    ctx = {
        'images': images,
    }
    return render(request, 'trees/site/images.html', ctx)


@login_required
def page_image_add_view(request):
    website = _require_site_manager(request)
    data = request.POST or None
    files = request.FILES or None
    form = PageImageForm(data=data, files=files, website=website)
    if 'POST' == request.method:
        if form.is_valid():
            img_obj = form.save(commit=False)
            img_obj.website = website
            uploaded = request.FILES.get('image')
            if uploaded and not img_obj.original_filename:
                img_obj.original_filename = uploaded.name
            img_obj.save()
            messages.success(request, _('Uploaded image "%s".') % img_obj.slug)
            return redirect('trees:page_image.index')
    ctx = {
        'form': form,
    }
    return render(request, 'trees/site/image_add.html', ctx)


@login_required
def page_image_delete_view(request, image_id):
    website = _require_site_manager(request)
    image_obj = PageImage.objects.filter(website=website, id=image_id).first()
    if not image_obj:
        raise Http404
    data = request.POST or None
    form = PageImageDeleteForm(data=data, instance=image_obj)
    if 'POST' == request.method:
        if form.is_valid():
            slug = image_obj.slug
            image_obj.delete()
            messages.success(request, _('Deleted image "%s".') % slug)
            return redirect('trees:page_image.index')
    ctx = {
        'image_obj': image_obj,
        'form': form,
    }
    return render(request, 'trees/site/image_delete.html', ctx)
