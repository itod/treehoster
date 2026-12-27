import math, datetime

from argparse import Namespace
from dateutil.relativedelta import relativedelta

from django import template
from django.http import Http404
# from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.template import loader
from django.utils.dateformat import format, time_format
from django.utils.translation import gettext_lazy as _

from treehoster.utils import count_bits, is_power_of_two, trees_format_datetime, trees_format_date, trees_format_time

register = template.Library()


@register.filter(name='times')
def times(number):
    return range(number)


@register.filter(name='fmtNull')
def fmt_null(val):
    res = val
    if val is None:
        assert val != 0, f'{val}'
        res = ''
    return res


@register.filter(name='fmtQ')
def fmt_q(val):
    res = val
    if val is None:
        res = '?'
    return res


@register.filter(expects_localtime=True, is_safe=False)
def isodate(value):
    try:
        return datetime.date.fromisoformat(value)
    except Exception:
        return None


@register.filter(expects_localtime=True, is_safe=False)
def trees_datetime(value, arg=None):
    return trees_format_datetime(value)


@register.filter(expects_localtime=True, is_safe=False)
def trees_date(value, arg=None):
    return trees_format_date(value)


@register.filter(expects_localtime=True, is_safe=False)
def trees_time(value, arg=None):
    return trees_format_time(value)


@register.simple_tag
def age_on_date(birth_date, date):
    age = ''
    if birth_date:
        diff_in_years = relativedelta(date, birth_date).years
        if diff_in_years > 0:
            age = str(diff_in_years)
    return age


@register.inclusion_tag('trees/tree_extras/gender_large.html')
def gender_large(person):
    ctx = {
        'person': person,
    }
    return ctx


@register.inclusion_tag('trees/tree_extras/gender_small.html')
def gender_small(person):
    ctx = {
        'person': person,
    }
    return ctx


@register.inclusion_tag('trees/tree_extras/gender_mini.html')
def gender_mini(person):
    ctx = {
        'person': person,
    }
    return ctx


@register.inclusion_tag('trees/tree_extras/gender_small.html')
def male_small():
    ctx = {
        'male': True,
    }
    return ctx


@register.inclusion_tag('trees/tree_extras/gender_small.html')
def female_small():
    ctx = {
        'female': True,
    }
    return ctx


@register.inclusion_tag('trees/tree_extras/tafel.html')
def tafel(person, include_private=False, show_full_link=True, show_fan_link=True, wide=True):
    from trees.ahnentafel import build_tafel_context
    from trees.models import Visibility

    def _visible(p):
        return include_private or p.visibility != Visibility.PRIVATE

    ctx = build_tafel_context(
        person,
        is_visible=_visible,
        show_full_link=show_full_link,
        show_fan_link=show_fan_link,
        wide=wide,
    )
    return ctx or {}


@register.inclusion_tag('trees/tree_extras/tree_table.html')
def tree_table_for_person(person, vertical=False, generation_limit=0, include_private=False):
    from trees.models import Visibility
    tafel_tab, _ = person.ahnentafel_dict()
    tafel_tab = {
        mem.index: mem
        for mem in tafel_tab.values()
        if include_private or mem.person.visibility != Visibility.PRIVATE
    }
    
    return tree_table(
        tafel_tab=tafel_tab,
        vertical=vertical,
        generation_limit=generation_limit,
    )


@register.inclusion_tag('trees/tree_extras/tree_table.html')
def tree_table_for_tree_span(tree_span, side_key, vertical=False, generation_limit=0, title=None):
    mrca = tree_span.mrca[side_key]
    path_to_root = tree_span.path_from_mrca_to[side_key]
    tafel_tab = tree_span.tafel_tab[side_key]
    
    if title is None:
        title = {
            'lhs': _('My Tree'),
            'rhs': _('Their Tree'),
        }[side_key]
    
    return tree_table(
        tafel_tab=tafel_tab,
        mrca=mrca,
        path_to_root=path_to_root,
        title=title,
        vertical=vertical,
        generation_limit=generation_limit,
    )


MAX_DENSE_TREE_TABLE_GENS = 10


def _tafel_side(tafel_idx):
    if tafel_idx <= 1:
        return 'none'
    num_bits = count_bits(tafel_idx)
    gen_begin = 1 << (num_bits - 1)
    gen_mid = gen_begin + (gen_begin >> 1)
    return 'father' if tafel_idx < gen_mid else 'mother'


def _build_pruned_path_rows(root_path_tab, max_level):
    """Build O(max_level) horizontal pedigree rows along `root_path_tab`.

    Each ancestor on the path expands its father (2*i) and mother (2*i+1) children,
    while off-path sibling subtrees collapse into a single 1-row stub spanning the
    remaining columns. This guarantees `max_level + 1` rows and `2*max_level + 1`
    cells instead of O(2**max_level) empty cells for deep ancestral paths.
    """
    total_cols = max_level + 1

    def _cell(tafel_idx, lvl, rowspan=1, colspan=1):
        mem = root_path_tab.get(tafel_idx)
        return Namespace(
            index=tafel_idx,
            level=lvl,
            side=getattr(mem, 'side', None) or _tafel_side(tafel_idx),
            person=getattr(mem, 'person', None),
            rowspan=rowspan,
            colspan=colspan,
        )

    def _expand(tafel_idx, lvl):
        if lvl >= max_level or tafel_idx not in root_path_tab:
            return [[_cell(tafel_idx, lvl, rowspan=1, colspan=total_cols - lvl)]]
        child_rows = _expand(tafel_idx * 2, lvl + 1) + _expand(tafel_idx * 2 + 1, lvl + 1)
        node_cell = _cell(tafel_idx, lvl, rowspan=len(child_rows), colspan=1)
        child_rows[0] = [node_cell] + child_rows[0]
        return child_rows

    return [{'memberships': row_cells} for row_cells in _expand(1, 0)]


@register.inclusion_tag('trees/tree_extras/tree_table.html')
def tree_table(tafel_tab, mrca=None, path_to_root=[], vertical=False, generation_limit=0, title=None):
    root_path_tab = {mem.index: mem for mem in path_to_root}
    num_gens = generation_limit if generation_limit > 0 else mrca.level

    # Fast O(num_gens) pruned layout for single ancestral paths (e.g. Relationship Finder)
    if root_path_tab and not vertical:
        colspan = int(num_gens) + (1 if mrca else 0)
        max_level = max(0, colspan - 1)
        rows = _build_pruned_path_rows(root_path_tab, max_level)
        tree_table_ctx = {
            'title': title,
            'colspan': colspan,
            'rows': rows,
            'type': 'horz',
            'headers': [{'num_generations': i, 'num_people': 2**i} for i in range(0, colspan)],
        }
        return {'tree_table': tree_table_ctx}

    # Dense binary tree layout (used by Personal Tree with bounded generation_limit)
    effective_gens = min(int(num_gens), MAX_DENSE_TREE_TABLE_GENS)
    level = 0
    num_ppl = 2 << effective_gens
    if generation_limit > 0:
        num_ppl = min(1 << min(int(generation_limit), MAX_DENSE_TREE_TABLE_GENS), num_ppl)
        effective_gens = int(math.log2(num_ppl))
    
    members = []
    for tafel_idx in range(1, num_ppl):
        if is_power_of_two(tafel_idx):
            level += 1
        
        num_bits = count_bits(tafel_idx)
        gen_begin = 1 << (num_bits - 1)
        gen_mid = gen_begin + (gen_begin >> 1)
        gen_end = 1 << (num_bits)
        hrow_idx = (tafel_idx - gen_begin) * int(num_ppl/gen_end)
        
        side = 'father' if tafel_idx < gen_mid else 'mother'
        fallback = Namespace(index=tafel_idx, side=side, level=level-1)
        if len(root_path_tab):
            mem = root_path_tab.get(tafel_idx, fallback) # show only path ppl
        else:
            mem = tafel_tab.get(tafel_idx, fallback) # show all ppl
        setattr(mem, 'hrow_idx', hrow_idx)
        members.append(mem)
    
    if vertical:
        colspan = num_ppl >> 1
        rows = []
        row = None
        for tafel_idx, mem in enumerate(members, start=1):
            if is_power_of_two(tafel_idx):
                row = {
                    'colspan': ((2 << effective_gens) >> (mem.level+1)),
                    'width': round((1 / 2**(mem.level)) * 100),
                    'memberships': [],
                }
                rows.append(row)
            assert row
            row['memberships'].append(mem)
        rows.reverse()
    else:
        colspan = effective_gens + (1 if mrca else 0)
        rows = {}
        for tafel_idx, mem in enumerate(members, start=1):
            row_idx = mem.hrow_idx
            if row_idx not in rows:
                rows[row_idx] = {
                    'height': {
                        1: 100,
                        2: 100,
                        3:  50,
                        4:  30,
                        5:  16,
                        6:  12,
                        7:   8,
                        8:   6,
                    }.get(effective_gens, 4) * 2,
                    'memberships': [],
                }
            rowspan = int(num_ppl / 2**(mem.level+1))
            setattr(mem, 'rowspan', rowspan)
            setattr(mem, 'colspan', 1)
            rows[row_idx]['memberships'].append(mem)
        rows = [rows[i] for i in sorted(rows.keys())]
    
    tree_table_ctx = {
        'title': title,
        'colspan': colspan,
        'rows': rows,
        'type': 'vert' if vertical else 'horz',
        'headers': [{'num_generations': i, 'num_people': 2**i} for i in range(0, int(colspan))],
    }
    
    ctx = {
        'tree_table': tree_table_ctx,
    }
    return ctx


@register.inclusion_tag('trees/tree_extras/visibility_badge.html')
def visibility_badge(person):
    ctx = {
        'person': person,
    }
    return ctx


@register.simple_tag(takes_context=True)
def person_url(context, given_name, family_name='', birth_year='', tree=None):
    """Privacy-aware template tag returning a person's URL (or '#' if hidden/not found)."""
    from django.db.models import Q
    from trees.models import Person, Visibility, Website
    from trees.permissions import can_view_private_people, can_view_tree

    request = context.get('request')
    user = getattr(request, 'user', None)
    target_tree = tree or context.get('tree')
    if target_tree is None:
        website = context.get('website') or Website.get_active()
        if website and website.primary_tree_id:
            target_tree = website.primary_tree
    if not target_tree or not can_view_tree(user, target_tree):
        return '#'

    qs = Person.objects.filter(tree=target_tree)
    given = str(given_name or '').strip()
    family = str(family_name or '').strip()
    year = str(birth_year or '').strip()
    if given:
        qs = qs.filter(given_name__icontains=given)
    if family:
        qs = qs.filter(family_name__icontains=family)
    if year:
        if year.isdigit():
            qs = qs.filter(Q(year_range__startswith=year) | Q(birth_date__year=int(year)))
        else:
            qs = qs.filter(year_range__startswith=year)
    person = qs.order_by('id').first()
    if not person:
        return '#'
    if person.visibility == Visibility.PRIVATE and not can_view_private_people(user, target_tree):
        return '#'
    return person.get_absolute_url()


@register.inclusion_tag('trees/tree_extras/breadcrumbs.html', takes_context=True)
def tree_breadcrumbs(context):
    from trees.breadcrumbs import build_tree_breadcrumbs
    return {
        'breadcrumbs': build_tree_breadcrumbs(context),
    }
