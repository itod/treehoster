"""Shared Ahnentafel card context builder.

Used by both the ``{% tafel %}`` template tag (Tree Detail, Person Ahnentafel page) and the
``[[tafel]]`` page shortcode so every Ahnentafel on the site renders identical markup via
``trees/tree_extras/tafel.html``.
"""

from django.template.loader import render_to_string
from django.utils.translation import gettext as _


def tafel_generation_label(level: int) -> str:
    """Return e.g. ``Gen 4 · 2nd Great-Grandparents`` for a 0-based ancestor level.

    Generations are 0-based (root = Gen 0, parents = Gen 1) to match the
    relationship displays and the gender-badge generation numbers.
    """
    gen = level
    if level == 0:
        rel = _('Root')
    elif level == 1:
        rel = _('Parents')
    elif level == 2:
        rel = _('Grandparents')
    elif level == 3:
        rel = _('Great-Grandparents')
    else:
        n = level - 2
        if 11 <= (n % 100) <= 13:
            suffix = 'th'
        else:
            suffix = {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')
        rel = _('%(n)s%(suffix)s Great-Grandparents') % {'n': n, 'suffix': suffix}
    return _('Gen %(gen)s') % {'gen': gen} + ' \u00b7 ' + rel


def build_tafel_context(root, *, is_visible=None, show_full_link=True, show_fan_link=True, wide=False):
    """Build template context for ``trees/tree_extras/tafel.html``.

    ``is_visible(person) -> bool`` filters out people the viewer may not see.
    Returns ``None`` when nothing is visible.
    """
    if root is None:
        return None
    memberships = root.ahnentafel_list(include_root=True, fetch_tags=False)
    if is_visible is not None:
        memberships = [m for m in memberships if is_visible(m.person)]
    if not memberships:
        return None

    groups = []
    for mem in memberships:
        side = getattr(mem, 'side', 'none')
        mem.side_class = f'{side}-side' if side in ('father', 'mother') else 'root-side'
        gcode = getattr(mem.person, 'gender_code', None) or 'unknown'
        mem.gender_class = gcode if gcode in ('male', 'female') else 'unknown'
        yr = (mem.person.year_range or '').strip()
        mem.years_display = yr.replace('-', '\u2013') if yr and yr != '?-?' else ''
        if not groups or groups[-1]['level'] != mem.level:
            groups.append({
                'level': mem.level,
                'label': tafel_generation_label(mem.level),
                'max_slots': 1 << mem.level,
                'members': [mem],
            })
        else:
            groups[-1]['members'].append(mem)
    for g in groups:
        g['count'] = len(g['members'])

    ancestor_count = sum(1 for m in memberships if m.level > 0)
    return {
        'root': root,
        'groups': groups,
        'ancestor_count': ancestor_count,
        # Ancestral generations only (root = Gen 0 is not counted), e.g. deepest Gen 6 -> "6 generations"
        'generation_count': max(m.level for m in memberships),
        'show_full_link': show_full_link,
        'show_fan_link': show_fan_link,
        'wide': wide,
    }


def render_tafel_card(root, **kwargs) -> str:
    ctx = build_tafel_context(root, **kwargs)
    if ctx is None:
        return ''
    return render_to_string('trees/tree_extras/tafel.html', ctx)
