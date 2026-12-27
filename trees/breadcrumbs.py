"""Centralized breadcrumb trail builder for tree-scoped pages.

Every HTML route nested under ``/tree/<slug:tree_slug>/...`` (including the
tree detail page itself) automatically renders a standard breadcrumb trail
directly below the main navigation bar using context objects already loaded by
the view (zero extra database queries).

For authenticated users (who can access ``/tree/``), trails begin with
``Trees › <Tree Name>``. For anonymous visitors on public showcase sites
(where ``/tree/`` requires login), trails begin with ``Home › <Tree Name>``.
"""

from django.urls import reverse
from django.utils.translation import gettext as _


# Non-HTML tree-scoped URL names that do not render base.html.
EXCLUDED_TREE_URL_NAMES = frozenset({
    'tree.search_suggest',
    'tree.stripes_data',
    'person.stripes_data',
    'script.person_auto',
})


def _clean_label(value, fallback=''):
    """Normalize whitespace in model labels (e.g., Person.name trailing spaces)."""
    if value is None:
        return str(fallback)
    text = ' '.join(str(value).split())
    return text or str(fallback)


def _crumb(label, url=None):
    return {
        'label': _clean_label(label),
        'url': url,
    }


def _tree_viz_label(url_name):
    return {
        'tree.fan': _('Fan Chart'),
        'person.fan': _('Fan Chart'),
        'tree.hourglass': _('Hourglass Chart'),
        'person.hourglass': _('Hourglass Chart'),
        'tree.descendants': _('Descendant Tree'),
        'person.descendants': _('Descendant Tree'),
        'tree.timeline': _('Lifespan Timeline'),
        'person.timeline': _('Lifespan Timeline'),
        'tree.time_machine': _('Time Machine'),
        'person.time_machine': _('Time Machine'),
        'tree.stripes': _('Lineage Stripes'),
        'person.stripes': _('Lineage Stripes'),
        'tree.completeness': _('Pedigree Completeness'),
        'person.completeness': _('Pedigree Completeness'),
        'tree.origin_flow': _('Origin Flow'),
        'person.origin_flow': _('Origin Flow'),
        'tree.evidence': _('Evidence Heatmap'),
        'person.evidence': _('Evidence Heatmap'),
        'tree.migrations': _('Village Network'),
        'person.migrations': _('Village Network'),
        'tree.map': _('Ancestor Map'),
        'person.map': _('Ancestor Map'),
        'tree.constellation': _('Family Constellation'),
        'person.constellation': _('Family Constellation'),
    }.get(url_name)


# Complete set of tree-scoped HTML url_names handled by build_tree_breadcrumbs.
# Used by unit tests to ensure new tree-scoped routes never go unhandled.
HANDLED_TREE_URL_NAMES = frozenset({
    # Tree detail & management
    'tree.detail',
    'tree.change',
    'tree.delete',
    'tree.access',
    # Tree-level visualizations & tools
    'tree.fan',
    'tree.hourglass',
    'tree.descendants',
    'tree.timeline',
    'tree.time_machine',
    'tree.stripes',
    'tree.completeness',
    'tree.origin_flow',
    'tree.evidence',
    'tree.migrations',
    'tree.map',
    'tree.constellation',
    'tree.audit',
    'tree.relation',
    'tree.search',
    # Places, locations, years
    'place.index',
    'place.change',
    'location.detail',
    'year.detail',
    # People & person-centered views
    'person.index',
    'person.add',
    'person.detail',
    'person.change',
    'person.delete',
    'person.tafel',
    'person.mini_tree',
    'person.fan',
    'person.hourglass',
    'person.descendants',
    'person.timeline',
    'person.time_machine',
    'person.stripes',
    'person.completeness',
    'person.origin_flow',
    'person.evidence',
    'person.migrations',
    'person.map',
    'person.constellation',
    'person.relation',
    # Families
    'family.detail',
    'family.change',
    'family.delete',
    'family.add_via_add_spouse',
    'family.add_via_add_son',
    'family.add_via_add_daughter',
    # Events
    'event.detail',
    'event.change',
    'event.delete',
    'event.add_select_for_person',
    'event.add_for_person',
    'event.add_select_for_family',
    'event.add_for_family',
    # Tags
    'tag.index',
    'tag.detail',
    # Sources
    'source.index',
    'source.add',
    'source.detail',
    'source.change',
    'source.delete',
    # Citations, transcriptions, images & links
    'citation.index',
    'citation.add',
    'citation.add_for_source',
    'citation.detail',
    'citation.change',
    'citation.delete',
    'citation.add_person',
    'citation.add_event',
    'transcription.add',
    'transcription.change',
    'transcription.delete',
    'citation_image.add',
    'citation_image.change',
    'citation_image.delete',
    'event_citation.add',
    'event_citation.change',
    'event_citation.delete',
    'person_citation.add',
    'person_citation.change',
    'person_citation.delete',
})


def build_tree_breadcrumbs(context):
    """Build a list of ``{'label': str, 'url': str | None}`` crumbs for the page.

    Returns an empty list on non-tree pages. If a view explicitly provides
    ``breadcrumbs`` in template context, that list is returned as-is.
    """
    explicit = context.get('breadcrumbs')
    if explicit is not None:
        return list(explicit)

    request = context.get('request')
    match = getattr(request, 'resolver_match', None) if request is not None else None
    if not match:
        return []

    kwargs = match.kwargs or {}
    if 'tree_slug' not in kwargs:
        return []

    url_name = match.url_name or ''
    if url_name in EXCLUDED_TREE_URL_NAMES:
        return []

    tree = context.get('tree') or context.get('active_tree')
    if tree is None:
        return []

    user = getattr(request, 'user', None)
    if user and getattr(user, 'is_authenticated', False):
        root_crumb = _crumb(_('Trees'), reverse('trees:tree.index'))
    else:
        root_crumb = _crumb(_('Home'), reverse('trees:home'))

    if url_name == 'tree.detail':
        return [root_crumb, _crumb(tree.name)]

    tree_url = tree.get_absolute_url()
    crumbs = [root_crumb, _crumb(tree.name, tree_url)]

    # --- Tree management ---
    if url_name == 'tree.change':
        crumbs.append(_crumb(_('Edit Tree')))
        return crumbs
    if url_name == 'tree.delete':
        crumbs.append(_crumb(_('Delete Tree')))
        return crumbs
    if url_name == 'tree.access':
        crumbs.append(_crumb(_('Manage Access')))
        return crumbs

    # --- Tree-level search, tools & visualizations ---
    if url_name == 'tree.search':
        crumbs.append(_crumb(_('Search')))
        return crumbs
    if url_name == 'tree.audit':
        crumbs.append(_crumb(_('Research Audit')))
        return crumbs
    if url_name == 'tree.relation':
        crumbs.append(_crumb(_('Relationship Finder')))
        return crumbs

    if url_name.startswith('tree.'):
        viz_label = _tree_viz_label(url_name)
        if viz_label:
            crumbs.append(_crumb(viz_label))
            return crumbs

    # --- Places, locations & years ---
    if url_name == 'place.index':
        crumbs.append(_crumb(_('Places')))
        return crumbs

    if url_name == 'location.detail':
        crumbs.append(_crumb(_('Places'), reverse('trees:place.index', args=[tree.slug])))
        location_name = context.get('location_name') or kwargs.get('location_name') or _('Location')
        crumbs.append(_crumb(location_name))
        return crumbs

    if url_name == 'place.change':
        crumbs.append(_crumb(_('Places'), reverse('trees:place.index', args=[tree.slug])))
        place = context.get('place')
        if place is not None:
            crumbs.append(_crumb(place.name, reverse('trees:location.detail', args=[tree.slug, place.name])))
        crumbs.append(_crumb(_('Edit Coordinates')))
        return crumbs

    if url_name == 'year.detail':
        year = context.get('year') or kwargs.get('year')
        crumbs.append(_crumb(_('Year %(year)s') % {'year': year} if year else _('Year')))
        return crumbs

    # --- People & person-centered pages ---
    if url_name == 'person.index':
        crumbs.append(_crumb(_('People')))
        return crumbs

    if url_name == 'person.add':
        crumbs.append(_crumb(_('People'), reverse('trees:person.index', args=[tree.slug])))
        crumbs.append(_crumb(_('Add Person')))
        return crumbs

    if url_name == 'person.detail':
        person = context.get('person')
        crumbs.append(_crumb(person.name if person else _('Person')))
        return crumbs

    if url_name in ('person.change', 'person.delete', 'person.tafel', 'person.mini_tree'):
        person = context.get('person')
        if person is not None:
            crumbs.append(_crumb(person.name, person.get_absolute_url()))
        leaf_map = {
            'person.change': _('Edit'),
            'person.delete': _('Delete'),
            'person.tafel': _('Ahnentafel'),
            'person.mini_tree': _('Pedigree Tree'),
        }
        crumbs.append(_crumb(leaf_map[url_name]))
        return crumbs

    if url_name.startswith('person.') and _tree_viz_label(url_name):
        focus = context.get('root_person') or context.get('person')
        if focus is not None:
            crumbs.append(_crumb(focus.name, focus.get_absolute_url()))
        crumbs.append(_crumb(_tree_viz_label(url_name)))
        return crumbs

    if url_name == 'person.relation':
        rhs_person = context.get('rhs_person')
        if rhs_person is not None:
            crumbs.append(_crumb(rhs_person.name, rhs_person.get_absolute_url()))
        crumbs.append(_crumb(_('Relationship')))
        return crumbs

    # --- Families ---
    if url_name == 'family.detail':
        family = context.get('family')
        crumbs.append(_crumb(family.name if family else _('Family')))
        return crumbs

    if url_name in ('family.change', 'family.delete'):
        family = context.get('family')
        if family is not None:
            crumbs.append(_crumb(family.name, family.get_absolute_url()))
        crumbs.append(_crumb(_('Edit Family') if url_name == 'family.change' else _('Delete Family')))
        return crumbs

    if url_name in ('family.add_via_add_spouse', 'family.add_via_add_son', 'family.add_via_add_daughter'):
        parent = context.get('parent')
        if parent is not None:
            crumbs.append(_crumb(parent.name, parent.get_absolute_url()))
        leaf_map = {
            'family.add_via_add_spouse': _('Add Spouse'),
            'family.add_via_add_son': _('Add Son'),
            'family.add_via_add_daughter': _('Add Daughter'),
        }
        crumbs.append(_crumb(leaf_map[url_name]))
        return crumbs

    # --- Events ---
    if url_name in ('event.detail', 'event.change', 'event.delete'):
        person = context.get('person')
        family = context.get('family')
        event = context.get('event')
        if person is not None:
            crumbs.append(_crumb(person.name, person.get_absolute_url()))
        elif family is not None:
            crumbs.append(_crumb(family.name, family.get_absolute_url()))
        if url_name == 'event.detail':
            crumbs.append(_crumb(event.name if event else _('Event')))
        else:
            if event is not None:
                crumbs.append(_crumb(event.name, event.get_absolute_url()))
            crumbs.append(_crumb(_('Edit') if url_name == 'event.change' else _('Delete')))
        return crumbs

    if url_name in ('event.add_select_for_person', 'event.add_for_person'):
        person = context.get('person')
        if person is not None:
            crumbs.append(_crumb(person.name, person.get_absolute_url()))
        event_type = context.get('event_type')
        if url_name == 'event.add_for_person' and event_type is not None:
            crumbs.append(_crumb(_('Add %(event_type)s') % {'event_type': event_type.name}))
        else:
            crumbs.append(_crumb(_('Add Event')))
        return crumbs

    if url_name in ('event.add_select_for_family', 'event.add_for_family'):
        family = context.get('family')
        if family is not None:
            crumbs.append(_crumb(family.name, family.get_absolute_url()))
        event_type = context.get('event_type')
        if url_name == 'event.add_for_family' and event_type is not None:
            crumbs.append(_crumb(_('Add %(event_type)s') % {'event_type': event_type.name}))
        else:
            crumbs.append(_crumb(_('Add Event')))
        return crumbs

    # --- Tags ---
    if url_name == 'tag.index':
        crumbs.append(_crumb(_('Tags')))
        return crumbs

    if url_name == 'tag.detail':
        crumbs.append(_crumb(_('Tags'), reverse('trees:tag.index', args=[tree.slug])))
        tag = context.get('tag')
        crumbs.append(_crumb((tag.display_label or tag.name) if tag else _('Tag')))
        return crumbs

    # --- Sources ---
    sources_url = reverse('trees:source.index', args=[tree.slug])
    if url_name == 'source.index':
        crumbs.append(_crumb(_('Sources')))
        return crumbs

    if url_name == 'source.add':
        crumbs.append(_crumb(_('Sources'), sources_url))
        crumbs.append(_crumb(_('Add Source')))
        return crumbs

    if url_name == 'source.detail':
        crumbs.append(_crumb(_('Sources'), sources_url))
        source = context.get('source')
        crumbs.append(_crumb(source.name if source else _('Source')))
        return crumbs

    if url_name in ('source.change', 'source.delete'):
        crumbs.append(_crumb(_('Sources'), sources_url))
        source = context.get('source')
        if source is not None:
            crumbs.append(_crumb(source.name, source.get_absolute_url()))
        crumbs.append(_crumb(_('Edit') if url_name == 'source.change' else _('Delete')))
        return crumbs

    # --- Citations, transcriptions, images & links ---
    citations_url = reverse('trees:citation.index', args=[tree.slug])
    if url_name == 'citation.index':
        crumbs.append(_crumb(_('Citations')))
        return crumbs

    if url_name == 'citation.add':
        crumbs.append(_crumb(_('Citations'), citations_url))
        crumbs.append(_crumb(_('Add Citation')))
        return crumbs

    if url_name == 'citation.add_for_source':
        source = context.get('source')
        crumbs.append(_crumb(_('Sources'), sources_url))
        if source is not None:
            crumbs.append(_crumb(source.name, source.get_absolute_url()))
        crumbs.append(_crumb(_('Add Citation')))
        return crumbs

    if url_name == 'citation.detail':
        crumbs.append(_crumb(_('Citations'), citations_url))
        source = context.get('source')
        citation = context.get('citation')
        source_name_clean = _clean_label(source.name) if source is not None else ''
        if source is not None:
            crumbs.append(_crumb(source_name_clean, source.get_absolute_url()))
        if citation is not None:
            label_clean = _clean_label(citation.label)
            locator_clean = _clean_label(citation.locator)
            date_clean = _clean_label(citation.date_text)
            if label_clean and label_clean.lower() != source_name_clean.lower():
                leaf = label_clean
            elif locator_clean:
                leaf = locator_clean
            elif date_clean:
                leaf = date_clean
            elif source is None:
                leaf = citation.display_title
            else:
                leaf = _('Citation #%(id)s') % {'id': citation.id}
            crumbs.append(_crumb(leaf))
        else:
            crumbs.append(_crumb(_('Citation')))
        return crumbs

    if url_name in (
        'citation.change',
        'citation.delete',
        'citation.add_person',
        'citation.add_event',
        'transcription.add',
        'transcription.change',
        'transcription.delete',
        'citation_image.add',
        'citation_image.change',
        'citation_image.delete',
        'event_citation.change',
        'event_citation.delete',
        'person_citation.change',
        'person_citation.delete',
    ):
        crumbs.append(_crumb(_('Citations'), citations_url))
        citation = context.get('citation')
        if citation is not None:
            crumbs.append(_crumb(citation.display_title, citation.get_absolute_url()))
        leaf_map = {
            'citation.change': _('Edit'),
            'citation.delete': _('Delete'),
            'citation.add_person': _('Link Person'),
            'citation.add_event': _('Link Event'),
            'transcription.add': _('Add Transcription'),
            'transcription.change': _('Edit Transcription'),
            'transcription.delete': _('Delete Transcription'),
            'citation_image.add': _('Add Image'),
            'citation_image.change': _('Edit Image'),
            'citation_image.delete': _('Delete Image'),
            'event_citation.change': _('Edit Event Link'),
            'event_citation.delete': _('Unlink Event'),
            'person_citation.change': _('Edit Person Link'),
            'person_citation.delete': _('Unlink Person'),
        }
        crumbs.append(_crumb(leaf_map[url_name]))
        return crumbs

    if url_name == 'event_citation.add':
        event = context.get('event')
        if event is not None:
            crumbs.append(_crumb(event.name, event.get_absolute_url()))
        crumbs.append(_crumb(_('Link Citation')))
        return crumbs

    if url_name == 'person_citation.add':
        person = context.get('person')
        if person is not None:
            crumbs.append(_crumb(person.name, person.get_absolute_url()))
        crumbs.append(_crumb(_('Link Citation')))
        return crumbs

    # Safe fallback for any future tree-scoped route not yet explicitly listed
    fallback_label = url_name.replace('.', ' ').replace('_', ' ').title() if url_name else _('Page')
    crumbs.append(_crumb(fallback_label))
    return crumbs
