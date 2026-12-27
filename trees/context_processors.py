from django.conf import settings
from django.contrib.messages import get_messages
from django.db.models import Prefetch
from django.db.utils import OperationalError, ProgrammingError
from django.http import HttpRequest
from django.templatetags.static import static
from django.urls import reverse

from trees.middleware import is_site_login_required
from trees.seo import build_absolute_asset_url, build_canonical_url
from trees.models import (
    MenuItem,
    MenuItemTarget,
    Page,
    Tree,
    Visibility,
    Website,
)
from trees.permissions import (
    can_manage_site,
    can_view_page,
    can_view_tree,
    tree_access_q,
)


TREE_TARGET_TYPES = {
    MenuItemTarget.TREE,
    MenuItemTarget.PEOPLE,
    MenuItemTarget.FAN,
    MenuItemTarget.HOURGLASS,
    MenuItemTarget.DESCENDANTS,
    MenuItemTarget.TIMELINE,
    MenuItemTarget.TIME_MACHINE,
    MenuItemTarget.STRIPES,
    MenuItemTarget.COMPLETENESS,
    MenuItemTarget.ORIGIN_FLOW,
    MenuItemTarget.EVIDENCE,
    MenuItemTarget.MIGRATIONS,
    MenuItemTarget.MAP,
    MenuItemTarget.CONSTELLATION,
    MenuItemTarget.PLACES,
    MenuItemTarget.SEARCH,
    MenuItemTarget.TAGS,
    MenuItemTarget.SOURCES,
    MenuItemTarget.CITATIONS,
}

FOOTER_MENU_TARGET_TYPES = {
    MenuItemTarget.HOME,
    MenuItemTarget.TREE,
    MenuItemTarget.PEOPLE,
    MenuItemTarget.TAGS,
    MenuItemTarget.PLACES,
    MenuItemTarget.CITATIONS,
    MenuItemTarget.SOURCES,
    MenuItemTarget.FAN,
    MenuItemTarget.SEARCH,
    MenuItemTarget.CONTACT,
}

FOOTER_MENU_ORDER = {
    MenuItemTarget.HOME: 10,
    MenuItemTarget.TREE: 20,
    MenuItemTarget.PEOPLE: 30,
    MenuItemTarget.TAGS: 40,
    MenuItemTarget.PLACES: 50,
    MenuItemTarget.CITATIONS: 60,
    MenuItemTarget.SOURCES: 70,
    MenuItemTarget.FAN: 80,
    MenuItemTarget.SEARCH: 90,
    MenuItemTarget.CONTACT: 100,
}


def _menu_item_is_allowed(item, user, website, default_tree):
    if not item.is_visible:
        return False
    if item.target_type == MenuItemTarget.PAGE:
        return bool(item.page_id and can_view_page(user, item.page, website=website))
    if item.target_type in TREE_TARGET_TYPES:
        target_tree = item.tree or default_tree
        return bool(target_tree and can_view_tree(user, target_tree))
    return True


def _is_url_active(url, request_path):
    if not url:
        return False
    return request_path == url


def _resolve_active_tree(request, website, viewable_trees):
    """Return `(active_tree, is_tree_context)` for the current request with 0 extra DB queries.

    Every tree-scoped URL carries `tree_slug` in `request.resolver_match.kwargs`;
    non-tree pages fall back to `website.primary_tree` or the first viewable tree.
    """
    viewable_by_id = {t.id: t for t in viewable_trees}
    viewable_by_slug = {t.slug: t for t in viewable_trees}
    if not viewable_by_id:
        return None, False

    match = getattr(request, 'resolver_match', None)
    kwargs = (match.kwargs if match else None) or {}

    if 'tree_slug' in kwargs:
        tree_obj = viewable_by_slug.get(str(kwargs['tree_slug']))
        if tree_obj is not None:
            return tree_obj, True

    if website and website.primary_tree_id and website.primary_tree_id in viewable_by_id:
        return viewable_by_id[website.primary_tree_id], False
    return viewable_trees[0], False


def _build_default_menu(website, user, request_path, default_tree=None):
    items = []

    target_tree = default_tree or (website.primary_tree if website and website.primary_tree_id else None)
    if target_tree and can_view_tree(user, target_tree):
        tree_children = [
            ('Info', target_tree.get_absolute_url(), MenuItemTarget.TREE),
            ('People', target_tree.get_people_url(), MenuItemTarget.PEOPLE),
            ('Tags', reverse('trees:tag.index', args=[target_tree.slug]), MenuItemTarget.TAGS),
            ('Places', target_tree.get_places_url(), MenuItemTarget.PLACES),
            ('Citations', reverse('trees:citation.index', args=[target_tree.slug]), MenuItemTarget.CITATIONS),
            ('Sources', reverse('trees:source.index', args=[target_tree.slug]), MenuItemTarget.SOURCES),
        ]
        tree_child_entries = [
            {
                'label': lbl,
                'url': u,
                'target_type': tt,
                'is_dropdown': False,
                'active': _is_url_active(u, request_path),
                'open_in_new_tab': False,
                'children': [],
            }
            for lbl, u, tt in tree_children
        ]
        viz_children = [
            ('Fan Chart', target_tree.get_fan_url(), MenuItemTarget.FAN),
            ('Hourglass Chart', target_tree.get_hourglass_url(), MenuItemTarget.HOURGLASS),
            ('Descendant Tree', target_tree.get_descendants_url(), MenuItemTarget.DESCENDANTS),
            ('Ancestor Map', target_tree.get_map_url(), MenuItemTarget.MAP),
            ('Lifespan Timeline', target_tree.get_timeline_url(), MenuItemTarget.TIMELINE),
            ('Pedigree Completeness', target_tree.get_completeness_url(), MenuItemTarget.COMPLETENESS),
            ('Evidence Heatmap', target_tree.get_evidence_url(), MenuItemTarget.EVIDENCE),
            ('Origin Flow', target_tree.get_origin_flow_url(), MenuItemTarget.ORIGIN_FLOW),
            ('Village Network', target_tree.get_migrations_url(), MenuItemTarget.MIGRATIONS),
            ('Family Constellation', target_tree.get_constellation_url(), MenuItemTarget.CONSTELLATION),
            ('Time Machine', target_tree.get_time_machine_url(), MenuItemTarget.TIME_MACHINE),
            ('Lineage Stripes', target_tree.get_stripes_url(), MenuItemTarget.STRIPES),
        ]
        child_entries = [
            {
                'label': lbl,
                'url': u,
                'target_type': tt,
                'is_dropdown': False,
                'active': _is_url_active(u, request_path),
                'open_in_new_tab': False,
                'children': [],
            }
            for lbl, u, tt in viz_children
        ]
        search_url = reverse('trees:tree.search', args=[target_tree.slug])
        items.extend([
            {
                'label': 'Tree',
                'url': None,
                'target_type': MenuItemTarget.DROPDOWN,
                'is_dropdown': True,
                'active': any(c['active'] for c in tree_child_entries),
                'open_in_new_tab': False,
                'children': tree_child_entries,
            },
            {
                'label': 'Visualizations',
                'url': None,
                'target_type': MenuItemTarget.DROPDOWN,
                'is_dropdown': True,
                'active': any(c['active'] for c in child_entries),
                'open_in_new_tab': False,
                'children': child_entries,
            },
            {
                'label': 'Search',
                'url': search_url,
                'target_type': MenuItemTarget.SEARCH,
                'is_dropdown': False,
                'active': _is_url_active(search_url, request_path),
                'open_in_new_tab': False,
                'children': [],
            },
        ])

    if website:
        pages_qs = Page.objects.filter(website=website).select_related('website', 'tree')
        if website.home_page_id:
            pages_qs = pages_qs.exclude(id=website.home_page_id)
        has_visible_story = any(can_view_page(user, p, website=website) for p in pages_qs)
        if has_visible_story:
            pages_url = reverse('trees:page.index')
            items.append({
                'label': 'Stories',
                'url': pages_url,
                'target_type': MenuItemTarget.PAGE_INDEX,
                'is_dropdown': False,
                'active': request_path == pages_url or request_path.startswith('/p/'),
                'open_in_new_tab': False,
                'children': [],
            })

    contact_url = reverse('trees:contact')
    items.append({
        'label': 'Contact',
        'url': contact_url,
        'target_type': MenuItemTarget.CONTACT,
        'is_dropdown': False,
        'active': _is_url_active(contact_url, request_path),
        'open_in_new_tab': False,
        'children': [],
    })

    return items


def _build_nav_menu(website, user, request_path, default_tree=None):
    if not website:
        return _build_default_menu(None, user, request_path, default_tree=default_tree)

    resolved_default_tree = default_tree or (website.primary_tree if website.primary_tree_id else None)
    top_items = list(
        MenuItem.objects.filter(
            website=website,
            parent__isnull=True,
        ).select_related(
            'page__website',
            'page__tree',
            'tree',
        ).prefetch_related(
            Prefetch(
                'children',
                queryset=MenuItem.objects.select_related(
                    'page__website',
                    'page__tree',
                    'tree',
                ).order_by('sort_order', 'id'),
            )
        ).order_by('sort_order', 'id')
    )

    if not top_items:
        return _build_default_menu(website, user, request_path, default_tree=resolved_default_tree)

    nav = []
    for item in top_items:
        if not item.is_visible:
            continue
        if item.target_type == MenuItemTarget.DROPDOWN:
            child_entries = []
            for child in item.children.all():
                if not _menu_item_is_allowed(child, user, website, resolved_default_tree):
                    continue
                child_url = child.resolve_url(default_tree=resolved_default_tree)
                if not child_url:
                    continue
                child_entries.append({
                    'label': child.label,
                    'url': child_url,
                    'is_dropdown': False,
                    'active': _is_url_active(child_url, request_path),
                    'open_in_new_tab': child.open_in_new_tab,
                    'children': [],
                })
            if not child_entries:
                continue
            nav.append({
                'label': item.label,
                'url': None,
                'target_type': item.target_type,
                'is_dropdown': True,
                'active': any(c['active'] for c in child_entries),
                'open_in_new_tab': False,
                'children': child_entries,
            })
        else:
            if not _menu_item_is_allowed(item, user, website, resolved_default_tree):
                continue
            item_url = item.resolve_url(default_tree=resolved_default_tree)
            if not item_url:
                continue
            nav.append({
                'label': item.label,
                'url': item_url,
                'target_type': item.target_type,
                'is_dropdown': False,
                'active': _is_url_active(item_url, request_path),
                'open_in_new_tab': item.open_in_new_tab,
                'children': [],
            })

    return nav


def app_info(request):
    assert isinstance(request, HttpRequest)
    url = request.build_absolute_uri()
    assert isinstance(url, str)
    assert len(url)
    clear_url = url
    if '?' in clear_url:
        clear_url = clear_url[:clear_url.index('?')]
    host = request.get_host()
    assert isinstance(host, str)
    assert len(host)

    user = getattr(request, 'user', None)
    site_require_login = is_site_login_required()
    website = None
    active_tree = None
    is_tree_context = False
    viewable_trees = []
    nav_menu_items = []
    footer_menu_items = []
    footer_pages = []
    nav_search_url = None
    nav_search_suggest_url = None
    user_can_manage_site = False

    try:
        website = Website.get_active()
        user_can_manage_site = can_manage_site(user, website)
        if not (site_require_login and not (user and user.is_authenticated)):
            viewable_trees = list(
                Tree.objects.filter(tree_access_q(user, access='view'))
                .select_related('owner')
                .order_by('name')
            )
            if website and website.primary_tree_id:
                viewable_trees.sort(
                    key=lambda t: (0 if t.id == website.primary_tree_id else 1, (t.name or '').lower())
                )
            active_tree, is_tree_context = _resolve_active_tree(request, website, viewable_trees)

            all_menu_items = _build_nav_menu(website, user, request.path, default_tree=active_tree)
            footer_menu_items = []
            seen_footer_types = set()
            for item in all_menu_items:
                tt = item.get('target_type')
                if not item['is_dropdown'] and tt in FOOTER_MENU_TARGET_TYPES and tt not in seen_footer_types:
                    entry = dict(item)
                    if tt == MenuItemTarget.TREE and entry.get('label', '').strip().lower() == 'info':
                        entry['label'] = 'Tree'
                    footer_menu_items.append(entry)
                    seen_footer_types.add(tt)
            if MenuItemTarget.HOME not in seen_footer_types:
                home_url = reverse('trees:home')
                footer_menu_items.append({
                    'label': 'Home',
                    'url': home_url,
                    'target_type': MenuItemTarget.HOME,
                    'is_dropdown': False,
                    'active': request.path == home_url,
                    'open_in_new_tab': False,
                    'children': [],
                })
                seen_footer_types.add(MenuItemTarget.HOME)
            if active_tree and can_view_tree(user, active_tree):
                for target_type, label, url_val in (
                    (MenuItemTarget.TREE, 'Tree', active_tree.get_absolute_url()),
                    (MenuItemTarget.PEOPLE, 'People', active_tree.get_people_url()),
                    (MenuItemTarget.TAGS, 'Tags', reverse('trees:tag.index', args=[active_tree.slug])),
                    (MenuItemTarget.PLACES, 'Places', active_tree.get_places_url()),
                    (MenuItemTarget.CITATIONS, 'Citations', reverse('trees:citation.index', args=[active_tree.slug])),
                    (MenuItemTarget.SOURCES, 'Sources', reverse('trees:source.index', args=[active_tree.slug])),
                    (MenuItemTarget.FAN, 'Fan Chart', active_tree.get_fan_url()),
                    (MenuItemTarget.SEARCH, 'Search', reverse('trees:tree.search', args=[active_tree.slug])),
                ):
                    if target_type not in seen_footer_types:
                        footer_menu_items.append({
                            'label': label,
                            'url': url_val,
                            'target_type': target_type,
                            'is_dropdown': False,
                            'active': _is_url_active(url_val, request.path),
                            'open_in_new_tab': False,
                            'children': [],
                        })
                        seen_footer_types.add(target_type)
            if MenuItemTarget.CONTACT not in seen_footer_types:
                contact_url = reverse('trees:contact')
                footer_menu_items.append({
                    'label': 'Contact',
                    'url': contact_url,
                    'target_type': MenuItemTarget.CONTACT,
                    'is_dropdown': False,
                    'active': _is_url_active(contact_url, request.path),
                    'open_in_new_tab': False,
                    'children': [],
                })
                seen_footer_types.add(MenuItemTarget.CONTACT)
            # Enforce canonical footer link order: Home, Tree, People, Tags, Places, Citations, Sources, Fan Chart, Search, Contact
            footer_menu_items.sort(key=lambda item: FOOTER_MENU_ORDER.get(item.get('target_type'), 95))
            for item in all_menu_items:
                if not item['is_dropdown'] and item.get('target_type') == MenuItemTarget.SEARCH and item.get('url'):
                    nav_search_url = item['url']
                    break
            if not nav_search_url and active_tree and can_view_tree(user, active_tree):
                nav_search_url = reverse('trees:tree.search', args=[active_tree.slug])
            if active_tree and can_view_tree(user, active_tree):
                nav_search_suggest_url = reverse('trees:tree.search_suggest', args=[active_tree.slug])
            # Search is rendered as an inline input in the main navbar instead of a nav link
            nav_menu_items = [
                item for item in all_menu_items
                if not (not item['is_dropdown'] and item.get('target_type') in (MenuItemTarget.HOME, MenuItemTarget.SEARCH))
            ]
            if website:
                footer_qs = Page.objects.filter(
                    website=website,
                    show_in_footer=True,
                ).select_related('website', 'tree').order_by('sort_order', 'title')
                footer_pages = [p for p in footer_qs if can_view_page(user, p, website=website)]
    except (OperationalError, ProgrammingError):
        website = None

    return {
        'app_url': url,
        'clear_url': clear_url,
        'canonical_url': build_canonical_url(request),
        'default_og_image': build_absolute_asset_url(request, static('trees/i/icon_512.png')),
        'app_host': host,
        'request': request,
        'messages': get_messages(request),
        'enable_login': settings.ENABLE_LOGIN,
        'site_require_login': site_require_login,
        'debug': settings.DEBUG,
        'production': settings.PRODUCTION,
        'website': website,
        'active_tree': active_tree,
        'is_tree_context': is_tree_context,
        'viewable_trees': viewable_trees,
        'nav_menu_items': nav_menu_items,
        'footer_menu_items': footer_menu_items,
        'footer_pages': footer_pages,
        'nav_search_url': nav_search_url,
        'nav_search_suggest_url': nav_search_suggest_url,
        'can_manage_site': user_can_manage_site,
    }
