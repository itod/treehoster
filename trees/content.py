"""Safe, privacy-aware shortcode renderer for custom Home & Story Page HTML.

Supported shortcodes (all privacy-checked against ``user`` and sanitized via ``nh3``):
  - ``[[person:<atid_id_or_name>]]`` or ``[[person:<atid_id_or_name>|Custom Label]]``
  - ``[[person_url:<atid_id_or_name>]]`` (also aliased as ``[[person_by_name_url:...]]``)
  - ``[[person_by_name:Given Family 1850]]`` or ``[[person_by_name:Given Family 1850|Label]]``
  - ``[[fan]]`` / ``[[fan:<atid_or_id>]]`` (optional ``|Label`` renders an ``<a>`` tag)
  - ``[[tree]]``, ``[[people]]``, ``[[tags]]``, ``[[places]]``, ``[[citations]]``, ``[[sources]]``, ``[[search]]``, ``[[pages]]``, ``[[time_machine]]``, ``[[constellation]]``
    (bare URL by default, or ``<a>`` tag when ``|Label`` is supplied)
  - ``[[stripes]]`` or ``[[stripes:color=lob,gens=6,compact=0,person=@I1@|Optional Caption]]``
    (embeds an interactive Lineage Stripes tapestry banner powered by ``stripes.js``)
  - ``[[page:<slug>]]`` or ``[[page:<slug>|Label]]``
  - ``[[page_url:<slug>]]`` (bare URL to a visible page, useful with ``#anchors``)
  - ``[[page_preview:<slug>]]`` (renders a linked preview block from ``preview_html`` or ``summary``)
  - ``[[citation:<external_key_or_id>]]`` or ``[[citation:<external_key_or_id>|Label]]``
  - ``[[tag:<slug>]]`` or ``[[tag:<slug>|Label]]``
  - ``[[image:<filename_or_slug>]]`` / ``[[file:<filename_or_slug>]]``
    (resolves current page bundle filename -> ``<page_slug>/<filename>`` -> global ``PageImage.slug``)
  - ``[[figure:<filename_or_slug>]]`` or ``[[figure:<filename_or_slug>|Custom Caption]]``
"""

import re

from django.db.models import Q
from django.urls import reverse
from django.utils.html import escape

from .models import Citation, CitationImage, Page, PageImage, Person, Tag, Visibility
from .permissions import can_view_page, can_view_private_people, can_view_tree
from .sanitizer import sanitize_page_html


SHORTCODE_RE = re.compile(r'\[\[([^\[\]\n]+)\]\]')
TRAILING_YEAR_RE = re.compile(r'\s+(\d{4})$')


def normalize_atid(value):
    """Normalize a GEDCOM individual identifier to its canonical ``@I...@`` or stripped form."""
    if not value:
        return ''
    return str(value).strip()


def _atid_variants(raw_key):
    key = normalize_atid(raw_key)
    if not key:
        return ()
    stripped = key.strip('@')
    if not stripped:
        return (key,)
    return (key, stripped, f'@{stripped}@')


def _parse_shortcode(raw_inner):
    """Parse ``cmd:arg|label`` or ``cmd|label`` into ``(cmd, arg, label)``."""
    if '|' in raw_inner:
        head, label = raw_inner.split('|', 1)
        label = label.strip()
    else:
        head, label = raw_inner, None

    head = head.strip()
    if ':' in head:
        cmd, arg = head.split(':', 1)
        cmd = cmd.strip().lower()
        arg = arg.strip()
    else:
        cmd = head.strip().lower()
        arg = ''
    return cmd, arg, label


def _strip_asset_prefix(ref):
    cleaned = (ref or '').strip().lstrip('/')
    for prefix in ('images/', 'files/'):
        if cleaned.lower().startswith(prefix):
            return cleaned[len(prefix):]
    return cleaned


def _build_lookup_cache(tokens, *, website, tree, page=None):
    """Batch-load referenced objects in O(1) queries per object type."""
    person_atids = set()
    person_ids = set()
    page_slugs = set()
    image_refs = set()
    cross_page_slugs = set()
    tag_keys = set()
    citation_keys = set()
    citation_ids = set()
    citation_image_names = set()

    for cmd, arg, _ in tokens:
        if not arg:
            continue
        if cmd in ('person', 'person_url', 'fan', 'tafel'):
            for variant in _atid_variants(arg):
                person_atids.add(variant)
            if arg.isdigit():
                person_ids.add(int(arg))
        elif cmd in ('page', 'page_url', 'page_preview'):
            page_slugs.add(arg)
        elif cmd in ('image', 'file', 'figure'):
            image_refs.add(arg)
            stripped = _strip_asset_prefix(arg)
            if '/' in stripped:
                ref_page_slug, _ = stripped.split('/', 1)
                if ref_page_slug:
                    cross_page_slugs.add(ref_page_slug)
        elif cmd == 'citation_image':
            citation_image_names.add(arg.strip().rsplit('/', 1)[-1].lower())
        elif cmd == 'tag':
            tag_keys.add(arg)
        elif cmd == 'citation':
            citation_keys.add(arg)
            if arg.isdigit():
                citation_ids.add(int(arg))
        elif cmd == 'stripes':
            for part in arg.split(','):
                if '=' in part:
                    k, v = part.split('=', 1)
                    if k.strip().lower() == 'person' and v.strip():
                        pv = v.strip()
                        for variant in _atid_variants(pv):
                            person_atids.add(variant)
                        if pv.isdigit():
                            person_ids.add(int(pv))

    people_by_atid = {}
    people_by_id = {}
    if tree and (person_atids or person_ids):
        q = Q()
        if person_atids:
            q |= Q(atid__in=person_atids)
        if person_ids:
            q |= Q(id__in=person_ids)
        for person in Person.objects.filter(tree=tree).filter(q):
            people_by_id[person.id] = person
            if person.atid:
                for variant in _atid_variants(person.atid):
                    people_by_atid[variant] = person

    pages_by_slug = {}
    if website and page_slugs:
        for p in Page.objects.select_related('website', 'tree').filter(
            website=website,
            slug__in=page_slugs,
        ):
            pages_by_slug[p.slug] = p

    images_by_slug = {}
    page_images_by_name = {}
    cross_page_images_by_key = {}
    if website and image_refs:
        img_q = Q(slug__in=image_refs)
        if page is not None and getattr(page, 'id', None):
            img_q |= Q(page_id=page.id)
        if cross_page_slugs:
            img_q |= Q(page__slug__in=cross_page_slugs)
        for img in PageImage.objects.select_related('page').filter(website=website).filter(img_q):
            images_by_slug[img.slug] = img
            fname = (img.original_filename or '').strip()
            if not fname and img.image:
                fname = img.image.name.rsplit('/', 1)[-1]
            fname_key = fname.lower()
            if fname_key and img.page_id:
                if page is not None and img.page_id == getattr(page, 'id', None):
                    page_images_by_name[fname_key] = img
                if img.page and img.page.slug:
                    cross_page_images_by_key[(img.page.slug, fname_key)] = img

    tags_by_key = {}
    if tree and tag_keys:
        for tag in Tag.objects.filter(tree=tree).filter(Q(slug__in=tag_keys) | Q(name__in=tag_keys)):
            if tag.slug:
                tags_by_key[tag.slug] = tag
            if tag.name:
                tags_by_key[tag.name] = tag

    citations_by_key = {}
    citations_by_id = {}
    if tree and (citation_keys or citation_ids):
        q = Q()
        if citation_keys:
            q |= Q(external_key__in=citation_keys)
        if citation_ids:
            q |= Q(id__in=citation_ids)
        for citation in Citation.objects.select_related('source').filter(tree=tree).filter(q):
            citations_by_id[citation.id] = citation
            if citation.external_key:
                citations_by_key[citation.external_key] = citation

    citation_images_by_name = {}
    if tree and citation_image_names:
        for cimg in CitationImage.objects.filter(citation__tree=tree):
            if not cimg.image:
                continue
            orig = (cimg.original_filename or '').strip().lower()
            base = cimg.image.name.rsplit('/', 1)[-1].lower()
            if orig in citation_image_names:
                citation_images_by_name[orig] = cimg
            if base in citation_image_names:
                citation_images_by_name[base] = cimg

    return {
        'people_by_atid': people_by_atid,
        'people_by_id': people_by_id,
        'pages_by_slug': pages_by_slug,
        'images_by_slug': images_by_slug,
        'page_images_by_name': page_images_by_name,
        'cross_page_images_by_key': cross_page_images_by_key,
        'tags_by_key': tags_by_key,
        'citations_by_key': citations_by_key,
        'citations_by_id': citations_by_id,
        'citation_images_by_name': citation_images_by_name,
        'people_by_name': {},
    }


def _resolve_page_image(arg, cache):
    if not arg:
        return None
    cleaned = _strip_asset_prefix(arg)
    # 1. Page-local original filename (e.g. `henry_doc_large.jpg` or `images/henry_doc_large.jpg`)
    img = cache['page_images_by_name'].get(cleaned.lower())
    if img is not None:
        return img
    # 2. Cross-page `<page_slug>/<filename>`
    if '/' in cleaned:
        ref_page_slug, ref_filename = cleaned.split('/', 1)
        ref_filename = _strip_asset_prefix(ref_filename)
        img = cache['cross_page_images_by_key'].get((ref_page_slug, ref_filename.lower()))
        if img is not None:
            return img
    # 3. Global PageImage.slug (backwards-compatible)
    return cache['images_by_slug'].get(arg) or cache['images_by_slug'].get(cleaned)


def _resolve_person(arg, cache, tree=None):
    if not arg:
        return None
    for variant in _atid_variants(arg):
        person = cache['people_by_atid'].get(variant)
        if person is not None:
            return person
    if arg.isdigit():
        person = cache['people_by_id'].get(int(arg))
        if person is not None:
            return person
    if tree is not None:
        return _resolve_person_by_name(arg, tree, cache)
    return None


def _resolve_person_by_name(spec, tree, cache):
    if not tree or not spec:
        return None
    if spec in cache['people_by_name']:
        return cache['people_by_name'][spec]

    text = spec.strip()
    birth_year = ''
    year_match = TRAILING_YEAR_RE.search(text)
    if year_match:
        birth_year = year_match.group(1)
        text = text[:year_match.start()].strip()

    qs = Person.objects.filter(tree=tree)
    parts = text.split()
    if len(parts) >= 2:
        family_name = parts[-1]
        given_name = ' '.join(parts[:-1])
        qs = qs.filter(given_name__icontains=given_name, family_name__icontains=family_name)
    elif len(parts) == 1:
        qs = qs.filter(Q(family_name__icontains=parts[0]) | Q(given_name__icontains=parts[0]))
    else:
        cache['people_by_name'][spec] = None
        return None

    if birth_year:
        qs = qs.filter(
            Q(year_range__startswith=birth_year)
            | Q(birth_date__year=int(birth_year))
        )

    person = qs.order_by('id').first()
    cache['people_by_name'][spec] = person
    return person


def _format_url_or_link(url, label):
    if not url:
        return escape(label) if label else '#'
    if label:
        return f'<a href="{escape(url)}">{escape(label)}</a>'
    return escape(url)


def render_page_html(raw_html, *, website=None, tree=None, user=None, page=None, sanitize=True, _depth=0):
    """Expand safe ``[[...]]`` shortcodes in ``raw_html`` with privacy enforcement and HTML sanitization."""
    if not raw_html:
        return ''

    target_tree = tree or (website.primary_tree if website and website.primary_tree_id else None)
    tree_viewable = bool(target_tree and can_view_tree(user, target_tree))
    can_see_private = bool(target_tree and can_view_private_people(user, target_tree))

    raw_matches = list(SHORTCODE_RE.finditer(raw_html))
    if not raw_matches:
        return sanitize_page_html(raw_html) if sanitize else raw_html

    tokens = [_parse_shortcode(m.group(1)) for m in raw_matches]
    cache = _build_lookup_cache(
        tokens,
        website=website,
        tree=target_tree if tree_viewable else None,
        page=page,
    )

    def _is_person_visible(person):
        if person is None or not tree_viewable:
            return False
        if person.visibility == Visibility.PRIVATE and not can_see_private:
            return False
        return True

    def _render_person_link(person, label):
        if person is None:
            return escape(label) if label else ''
        if not _is_person_visible(person):
            return '<span class="text-muted">Private</span>'
        display = label or person.name.strip()
        return f'<a href="{escape(person.get_absolute_url())}">{escape(display)}</a>'

    def _replace(match):
        cmd, arg, label = _parse_shortcode(match.group(1))

        if cmd == 'person':
            person = _resolve_person(arg, cache, tree=target_tree) if tree_viewable else None
            return _render_person_link(person, label)

        if cmd in ('person_url', 'person_by_name_url'):
            person = _resolve_person(arg, cache, tree=target_tree) if tree_viewable else None
            if not _is_person_visible(person):
                return '#'
            return escape(person.get_absolute_url())

        if cmd == 'person_by_name':
            person = _resolve_person_by_name(arg, target_tree, cache) if tree_viewable else None
            return _render_person_link(person, label)

        if cmd == 'fan':
            if arg:
                person = _resolve_person(arg, cache, tree=target_tree) if tree_viewable else None
                url = person.get_fan_url() if _is_person_visible(person) else None
            else:
                url = target_tree.get_fan_url() if tree_viewable else None
            return _format_url_or_link(url, label)

        if cmd == 'tree':
            url = target_tree.get_absolute_url() if tree_viewable else None
            return _format_url_or_link(url, label)

        if cmd == 'people':
            url = target_tree.get_people_url() if tree_viewable else None
            return _format_url_or_link(url, label)

        if cmd == 'places':
            url = target_tree.get_places_url() if tree_viewable else None
            return _format_url_or_link(url, label)

        if cmd == 'search':
            url = reverse('trees:tree.search', args=[target_tree.slug]) if tree_viewable else None
            return _format_url_or_link(url, label)

        if cmd == 'tags':
            url = reverse('trees:tag.index', args=[target_tree.slug]) if tree_viewable else None
            return _format_url_or_link(url, label)

        if cmd == 'sources':
            url = reverse('trees:source.index', args=[target_tree.slug]) if tree_viewable else None
            return _format_url_or_link(url, label)

        if cmd == 'citations':
            url = reverse('trees:citation.index', args=[target_tree.slug]) if tree_viewable else None
            return _format_url_or_link(url, label)

        if cmd == 'time_machine':
            url = target_tree.get_time_machine_url() if tree_viewable else None
            return _format_url_or_link(url, label)

        if cmd == 'constellation':
            url = target_tree.get_constellation_url() if tree_viewable else None
            return _format_url_or_link(url, label)

        if cmd == 'stripes':
            if not tree_viewable:
                return ''
            opts = {}
            if arg:
                for part in arg.split(','):
                    if '=' in part:
                        k, v = part.split('=', 1)
                        opts[k.strip().lower()] = v.strip()
                    elif part.strip():
                        opts['color'] = part.strip()
            color_opt = opts.get('color') or opts.get('mode') or ''
            gens_raw = opts.get('gens') or opts.get('generations') or ''
            gens_opt = gens_raw if gens_raw.isdigit() and 3 <= int(gens_raw) <= 10 else ''
            compact_raw = (opts.get('compact') or '').lower()
            compact_opt = '1' if compact_raw in ('1', 'true', 'yes', 'on') else ('0' if compact_raw in ('0', 'false', 'no', 'off') else '')
            person_ref = opts.get('person') or ''
            target_person = None
            if person_ref:
                target_person = _resolve_person(person_ref, cache, tree=target_tree)
                if not _is_person_visible(target_person):
                    target_person = None
            if target_person is not None:
                data_url = reverse('trees:person.stripes_data', args=[target_tree.slug, target_person.id])
                full_url = target_person.get_stripes_url()
            else:
                data_url = reverse('trees:tree.stripes_data', args=[target_tree.slug])
                full_url = target_tree.get_stripes_url()
            attrs = [
                'class="th-stripes-embed-host"',
                f'data-th-stripes-url="{escape(data_url)}"',
                f'data-th-stripes-full-url="{escape(full_url)}"',
            ]
            if color_opt:
                attrs.append(f'data-th-stripes-color="{escape(color_opt)}"')
            if gens_opt:
                attrs.append(f'data-th-stripes-gens="{escape(gens_opt)}"')
            if compact_opt:
                attrs.append(f'data-th-stripes-compact="{escape(compact_opt)}"')
            caption_html = f'<span class="th-stripes-embed-caption">{escape(label)}</span>' if label else ''
            return (
                '<figure class="th-stripes-embed">'
                f'<div {" ".join(attrs)}>'
                f'<a class="th-stripes-embed-fallback" href="{escape(full_url)}">Explore Lineage Stripes &rarr;</a>'
                '</div>'
                '<figcaption class="th-stripes-embed-foot">'
                f'{caption_html}'
                f'<a class="th-stripes-embed-more" href="{escape(full_url)}">Open full Lineage Stripes &rarr;</a>'
                '</figcaption>'
                '</figure>'
            )

        if cmd == 'pages':
            url = reverse('trees:page.index')
            return _format_url_or_link(url, label)

        if cmd == 'page':
            target_page = cache['pages_by_slug'].get(arg)
            if not target_page or not can_view_page(user, target_page, website=website):
                return escape(label) if label else ''
            display = label or target_page.title
            return f'<a href="{escape(target_page.get_absolute_url())}">{escape(display)}</a>'

        if cmd == 'page_url':
            target_page = cache['pages_by_slug'].get(arg)
            if not target_page or not can_view_page(user, target_page, website=website):
                return '#'
            return escape(target_page.get_absolute_url())

        if cmd == 'page_preview':
            if _depth >= 2:
                return ''
            target_page = cache['pages_by_slug'].get(arg)
            if not target_page or not can_view_page(user, target_page, website=website):
                return ''
            display = label or target_page.title
            url = escape(target_page.get_absolute_url())
            inner_preview = ''
            if target_page.preview_html:
                inner_preview = render_page_html(
                    target_page.preview_html,
                    website=website,
                    tree=target_page.tree or target_tree,
                    user=user,
                    page=target_page,
                    sanitize=False,
                    _depth=_depth + 1,
                )
            elif target_page.summary:
                inner_preview = f'<p>{escape(target_page.summary)}</p>'
            return (
                f'<div class="page-preview-card mb-3">'
                f'<h4 class="mb-1"><a href="{url}">{escape(display)}</a></h4>'
                f'<div class="page-preview-body">{inner_preview}</div>'
                f'</div>'
            )

        if cmd == 'citation':
            if not tree_viewable:
                return escape(label) if label else ''
            citation = cache['citations_by_key'].get(arg)
            if citation is None and arg.isdigit():
                citation = cache['citations_by_id'].get(int(arg))
            if not citation:
                return escape(label) if label else ''
            display = label or citation.display_title
            return f'<a href="{escape(citation.get_absolute_url())}">{escape(display)}</a>'

        if cmd == 'citation_image':
            if not tree_viewable:
                return ''
            key = arg.strip().rsplit('/', 1)[-1].lower()
            cimg = cache['citation_images_by_name'].get(key)
            if not cimg or not cimg.image:
                return ''
            return escape(cimg.image.url)

        if cmd == 'tafel':
            if not tree_viewable:
                return ''
            root = None
            if arg and arg != '1':
                root = _resolve_person(arg, cache, tree=target_tree)
            if root is None:
                root = target_tree.root_person or target_tree.me_person
            if not _is_person_visible(root):
                return ''
            from .ahnentafel import render_tafel_card
            return render_tafel_card(root, is_visible=_is_person_visible)

        if cmd == 'tag':
            if not tree_viewable:
                return escape(label) if label else ''
            tag = cache['tags_by_key'].get(arg)
            if not tag:
                return escape(label) if label else ''
            display = label or tag.display_label
            return f'<a href="{escape(tag.get_absolute_url())}">{escape(display)}</a>'

        if cmd in ('image', 'file'):
            img = _resolve_page_image(arg, cache)
            if not img or not img.image:
                return ''
            return escape(img.image.url)

        if cmd == 'figure':
            img = _resolve_page_image(arg, cache)
            if not img or not img.image:
                return ''
            alt = img.alt_text or img.caption or img.slug
            caption = label if label is not None else img.caption
            caption_html = (
                f'<figcaption class="figure-caption">{escape(caption)}</figcaption>'
                if caption else ''
            )
            return (
                f'<figure class="figure">'
                f'<img src="{escape(img.image.url)}" alt="{escape(alt)}" '
                f'class="figure-img img-fluid rounded" loading="lazy">'
                f'{caption_html}'
                f'</figure>'
            )

        # Unknown shortcode: leave untouched (HTML sanitizer still strips any unsafe tags).
        return match.group(0)

    expanded = SHORTCODE_RE.sub(_replace, raw_html)
    if sanitize:
        return sanitize_page_html(expanded)
    return expanded
