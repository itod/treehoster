"""SEO, crawler (`robots.txt`, `sitemap.xml`), and social-metadata helpers for TreeHoster."""

import html
import re
from xml.sax.saxutils import escape as xml_escape

from django.conf import settings
from django.db.models import Q
from django.urls import NoReverseMatch, reverse

from trees.middleware import is_site_login_required
from trees.models import Citation, Page, Person, Place, Source, Tree, Visibility


MAX_SITEMAP_URLS = 50000

_TAG_RE = re.compile(r'<[^>]+>')
_WS_RE = re.compile(r'\s+')


def request_origin(request) -> str:
    scheme = 'https' if (getattr(settings, 'PRODUCTION', False) or request.is_secure()) else 'http'
    return f'{scheme}://{request.get_host()}'


def build_canonical_url(request) -> str:
    return f'{request_origin(request)}{request.path}'


def build_absolute_asset_url(request, url_path: str | None) -> str:
    if not url_path:
        return ''
    if url_path.startswith(('http://', 'https://')):
        return url_path
    if not url_path.startswith('/'):
        url_path = '/' + url_path
    return f'{request_origin(request)}{url_path}'


def summarize_text(text: str | None, max_len: int = 160) -> str:
    """Strip HTML tags, collapse whitespace, and truncate cleanly at a word boundary."""
    if not text:
        return ''
    cleaned = _TAG_RE.sub(' ', str(text))
    cleaned = html.unescape(cleaned)
    cleaned = _WS_RE.sub(' ', cleaned).strip()
    if len(cleaned) <= max_len:
        return cleaned
    cut = cleaned[: max_len - 1].rsplit(' ', 1)[0].rstrip(' ,;:-')
    return (cut or cleaned[: max_len - 1]) + '…'


def summarize_person(person, birth=None, death=None, website=None) -> str:
    parts = [person.name]
    yr = (person.year_range or '').strip()
    if yr and yr != '?-?':
        parts[0] = f'{person.name} ({yr})'
    life_bits = []
    if birth and (birth.date_text or birth.location):
        b_bits = [b for b in (birth.date_text, birth.location) if b]
        life_bits.append('born ' + ' in '.join(b_bits) if len(b_bits) == 2 else 'born ' + b_bits[0])
    if death and (death.date_text or death.location):
        d_bits = [d for d in (death.date_text, death.location) if d]
        life_bits.append('died ' + ' in '.join(d_bits) if len(d_bits) == 2 else 'died ' + d_bits[0])
    if life_bits:
        parts.append(', '.join(life_bits))
    site_title = website.title if (website and website.title) else 'Tree Hoster'
    parts.append(f'Genealogy and historical records on {site_title}.')
    return summarize_text(' — '.join(parts[:2]) + ('. ' + parts[2] if len(parts) > 2 else ''), max_len=165)


def summarize_page(page, rendered_body_html: str = '', website=None) -> str:
    if page and page.summary:
        return summarize_text(page.summary, max_len=165)
    if rendered_body_html:
        return summarize_text(rendered_body_html, max_len=165)
    site_title = website.title if (website and website.title) else 'Tree Hoster'
    return summarize_text(f'{page.title} — {site_title}' if page else site_title, max_len=165)


def summarize_citation(citation, source, website=None) -> str:
    bits = [citation.display_title]
    if citation.locator:
        bits.append(citation.locator)
    if citation.date_text:
        bits.append(citation.date_text)
    if source and source.source_type:
        bits.append(source.source_type.name)
    site_title = website.title if (website and website.title) else 'Tree Hoster'
    return summarize_text(' · '.join(bits) + f' — archival record on {site_title}.', max_len=165)


def summarize_source(source, website=None) -> str:
    bits = [source.name]
    if source.source_type:
        bits.append(source.source_type.name)
    if source.location:
        bits.append(source.location)
    if source.description:
        bits.append(source.description)
    site_title = website.title if (website and website.title) else 'Tree Hoster'
    return summarize_text(' · '.join(bits) + f' — {site_title}.', max_len=165)


def summarize_tree(tree, people_count: int = 0, citations_count: int = 0, website=None) -> str:
    stats = []
    if people_count:
        stats.append(f'{people_count} people')
    if citations_count:
        stats.append(f'{citations_count} citations')
    stat_str = f' ({", ".join(stats)})' if stats else ''
    site_title = website.title if (website and website.title) else 'Tree Hoster'
    return summarize_text(f'{tree.name}{stat_str} — family tree, interactive charts, and archival records on {site_title}.', max_len=165)


def build_robots_txt(request) -> str:
    if is_site_login_required():
        return 'User-agent: *\nDisallow: /\n'

    sitemap_url = f'{request_origin(request)}{reverse("trees:sitemap_xml")}'
    lines = [
        'User-agent: *',
        'Allow: /',
        'Disallow: /admin/',
        'Disallow: /login/',
        'Disallow: /logout/',
        'Disallow: /site/',
        'Disallow: /tree/*/search/',
        'Disallow: /tree/*/script/',
        '',
        f'Sitemap: {sitemap_url}',
        '',
    ]
    return '\n'.join(lines)


def _format_lastmod(dt) -> str:
    if not dt:
        return ''
    return dt.strftime('%Y-%m-%d')


def build_sitemap_xml(request) -> str | None:
    """Build a visibility-safe XML sitemap, or return None on login-required deployments."""
    if is_site_login_required():
        return None

    from trees.models import Website

    origin = request_origin(request)
    website = Website.get_active()

    entries: list[tuple[str, str, str, str]] = []
    seen_paths: set[str] = set()

    def add_path(path: str, lastmod: str = '', changefreq: str = '', priority: str = ''):
        if len(entries) >= MAX_SITEMAP_URLS or not path or path in seen_paths:
            return
        seen_paths.add(path)
        entries.append((f'{origin}{path}', lastmod, changefreq, priority))

    add_path(reverse('trees:home'), changefreq='weekly', priority='1.0')
    add_path(reverse('trees:contact'), changefreq='yearly', priority='0.4')

    if website:
        public_pages = list(
            Page.objects.filter(
                website=website,
                visibility=Visibility.PUBLIC,
            ).order_by('sort_order', 'id')
        )
        non_home_pages = [p for p in public_pages if p.id != website.home_page_id]
        if non_home_pages:
            add_path(reverse('trees:page.index'), changefreq='weekly', priority='0.7')
            for p in non_home_pages:
                add_path(
                    p.get_absolute_url(),
                    lastmod=_format_lastmod(p.date_modified),
                    changefreq='monthly',
                    priority='0.8',
                )

    public_trees = list(
        Tree.objects.filter(visibility=Visibility.PUBLIC).order_by('id')
    )
    for tree in public_trees:
        tree_mod = _format_lastmod(tree.date_modified)
        add_path(tree.get_absolute_url(), lastmod=tree_mod, changefreq='weekly', priority='0.9')
        add_path(reverse('trees:person.index', args=[tree.slug]), lastmod=tree_mod, changefreq='weekly', priority='0.7')
        add_path(tree.get_fan_url(), lastmod=tree_mod, changefreq='monthly', priority='0.7')
        add_path(tree.get_map_url(), lastmod=tree_mod, changefreq='monthly', priority='0.7')
        add_path(reverse('trees:tag.index', args=[tree.slug]), changefreq='monthly', priority='0.6')
        add_path(reverse('trees:place.index', args=[tree.slug]), changefreq='monthly', priority='0.6')
        add_path(reverse('trees:citation.index', args=[tree.slug]), changefreq='monthly', priority='0.6')
        add_path(reverse('trees:source.index', args=[tree.slug]), changefreq='monthly', priority='0.6')

        for person_id in (
            Person.objects.filter(tree=tree, visibility=Visibility.PUBLIC)
            .order_by('id')
            .values_list('id', flat=True)
        ):
            add_path(
                reverse('trees:person.detail', args=[tree.slug, person_id]),
                lastmod=tree_mod,
                changefreq='monthly',
                priority='0.7',
            )

        for source in (
            Source.objects.filter(tree=tree)
            .order_by('id')
            .only('id', 'date_modified')
        ):
            add_path(
                reverse('trees:source.detail', args=[tree.slug, source.id]),
                lastmod=_format_lastmod(source.date_modified),
                changefreq='monthly',
                priority='0.5',
            )

        for citation in (
            Citation.objects.filter(tree=tree)
            .order_by('id')
            .only('id', 'date_modified')
        ):
            add_path(
                reverse('trees:citation.detail', args=[tree.slug, citation.id]),
                lastmod=_format_lastmod(citation.date_modified),
                changefreq='monthly',
                priority='0.6',
            )

        public_place_names = (
            Place.objects.filter(tree=tree, event_set__tree=tree)
            .filter(
                Q(event_set__person__isnull=True)
                | ~Q(event_set__person__visibility=Visibility.PRIVATE)
            )
            .distinct()
            .order_by('name')
            .values_list('name', flat=True)
        )
        for loc_name in public_place_names:
            if not loc_name or '\n' in loc_name or '\r' in loc_name:
                continue
            try:
                loc_path = reverse('trees:location.detail', args=[tree.slug, loc_name])
            except NoReverseMatch:
                continue
            add_path(loc_path, changefreq='monthly', priority='0.5')

    xml_lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for loc, lastmod, changefreq, priority in entries:
        xml_lines.append('  <url>')
        xml_lines.append(f'    <loc>{xml_escape(loc)}</loc>')
        if lastmod:
            xml_lines.append(f'    <lastmod>{xml_escape(lastmod)}</lastmod>')
        if changefreq:
            xml_lines.append(f'    <changefreq>{xml_escape(changefreq)}</changefreq>')
        if priority:
            xml_lines.append(f'    <priority>{xml_escape(priority)}</priority>')
        xml_lines.append('  </url>')
    xml_lines.append('</urlset>')
    return '\n'.join(xml_lines) + '\n'
