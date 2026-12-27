"""Full-text search indexing, querying, and highlighted snippet generation for TreeHoster.

Supports SQLite FTS5 (external-content virtual table synced via SQLite triggers, with
`unicode61 remove_diacritics 2` + German umlaut/eszett folding and BM25 ranking) and
PostgreSQL (`SearchVector` / `SearchQuery` / `SearchRank`) with zero external services.
"""

from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
import datetime
from html.parser import HTMLParser
import re
import threading
import time
import unicodedata
from typing import Any

from django.conf import settings
from django.core.paginator import Paginator
from django.db import connections, transaction
from django.db.models import Count, Exists, OuterRef, Prefetch, Q
from django.urls import reverse
from django.utils.html import escape
from django.utils.safestring import mark_safe
from django.utils.translation import gettext as _

from trees.models import (
    Citation,
    CitationImage,
    Event,
    EventCitation,
    Family,
    FamilyMembership,
    Language,
    OB,
    Page,
    Person,
    PersonCitation,
    Place,
    SearchDocument,
    SearchEntityType,
    Source,
    Tag,
    TagMembership,
    Transcription,
    Tree,
    Visibility,
    Website,
)
from trees.permissions import (
    can_manage_site,
    can_view_page,
    can_view_private_people,
    person_visibility_q,
)


# ---------------------------------------------------------------------------
# Indexing Suspension (paused during bulk GEDCOM / citation / site imports)
# ---------------------------------------------------------------------------

_INDEX_STATE = threading.local()


def is_search_indexing_suspended() -> bool:
    return getattr(_INDEX_STATE, 'suspend_depth', 0) > 0


@contextmanager
def suspend_search_indexing():
    depth = getattr(_INDEX_STATE, 'suspend_depth', 0)
    _INDEX_STATE.suspend_depth = depth + 1
    try:
        yield
    finally:
        _INDEX_STATE.suspend_depth = max(0, getattr(_INDEX_STATE, 'suspend_depth', 1) - 1)


# ---------------------------------------------------------------------------
# Text Extraction, Shortcode Cleaning & Unicode/German Normalization
# ---------------------------------------------------------------------------

_BLOCK_TAGS = frozenset({
    'p', 'br', 'div', 'tr', 'td', 'th', 'li', 'dt', 'dd',
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'blockquote', 'hr',
    'section', 'article', 'aside', 'header', 'footer', 'nav',
    'figure', 'figcaption', 'caption', 'pre', 'table', 'thead',
    'tbody', 'tfoot', 'ul', 'ol', 'dl',
})

_SKIP_CONTENT_TAGS = frozenset({'script', 'style'})

_WHITESPACE_RE = re.compile(r'\s+')
_SHORTCODE_RE = re.compile(r'\[\[([^\[\]\n]+)\]\]')
_WORD_RE = re.compile(r'[0-9A-Za-z\u00C0-\u024F\u1E00-\u1EFF]+')
_YEAR_RE = re.compile(r'\b(1[0-9]{3}|20[0-9]{2})\b')

_CHAR_FOLD_MAP = {
    'ß': 'ss',
    'ẞ': 'ss',
    'æ': 'ae',
    'Æ': 'ae',
    'œ': 'oe',
    'Œ': 'oe',
    'ø': 'o',
    'Ø': 'o',
    'ł': 'l',
    'Ł': 'l',
    'đ': 'd',
    'Đ': 'd',
    'ð': 'd',
    'Ð': 'd',
    'þ': 'th',
    'Þ': 'th',
}

_GERMAN_EXPAND_MAP = {
    'ä': 'ae',
    'Ä': 'ae',
    'ö': 'oe',
    'Ö': 'oe',
    'ü': 'ue',
    'Ü': 'ue',
    'ß': 'ss',
    'ẞ': 'ss',
}


class _HTMLTextExtractor(HTMLParser):
    """Strip HTML tags cleanly while inserting spaces at block and table cell boundaries."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in _SKIP_CONTENT_TAGS:
            self._skip_depth += 1
        elif t in _BLOCK_TAGS:
            self._parts.append(' ')

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in _SKIP_CONTENT_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif t in _BLOCK_TAGS:
            self._parts.append(' ')

    def handle_data(self, data):
        if self._skip_depth == 0 and data:
            self._parts.append(data)

    def get_text(self) -> str:
        return _WHITESPACE_RE.sub(' ', ''.join(self._parts)).strip()


def html_to_plain_text(html: str | None) -> str:
    """Convert HTML markup to clean, whitespace-normalized plain text."""
    if not html:
        return ''
    parser = _HTMLTextExtractor()
    parser.feed(str(html))
    parser.close()
    return parser.get_text()


def strip_page_shortcodes(raw_html: str | None) -> str:
    """Remove TreeHoster [[...]] shortcodes while preserving explicit human-readable |Labels."""
    if not raw_html:
        return ''

    def _replace(match):
        inner = match.group(1)
        if '|' in inner:
            _, label = inner.split('|', 1)
            label = label.strip()
            return f' {label} ' if label else ' '
        return ' '

    return _SHORTCODE_RE.sub(_replace, str(raw_html))


def page_html_to_plain_text(raw_html: str | None) -> str:
    return html_to_plain_text(strip_page_shortcodes(raw_html))


def _fold_char(ch: str) -> str:
    mapped = _CHAR_FOLD_MAP.get(ch)
    if mapped is not None:
        return mapped
    decomposed = unicodedata.normalize('NFKD', ch)
    out = ''.join(c for c in decomposed if unicodedata.category(c) != 'Mn')
    return out.lower()


def fold_text(text: str | None) -> str:
    """Lowercase, strip diacritics, and normalize special European letters (ß->ss, ø->o, ł->l, etc.)."""
    if not text:
        return ''
    return ''.join(_fold_char(ch) for ch in str(text))


def _expand_german_digraphs(word: str) -> str:
    pieces = []
    for ch in word:
        mapped = _GERMAN_EXPAND_MAP.get(ch)
        if mapped is not None:
            pieces.append(mapped)
        else:
            pieces.append(_fold_char(ch))
    return ''.join(pieces)


def _contract_german_digraphs(folded_word: str) -> str:
    out = folded_word
    out = out.replace('ae', 'a').replace('oe', 'o').replace('ue', 'u')
    return out


def build_folded_variants(*parts: str | None, max_len: int = 8000) -> str:
    """Generate compact German/European spelling variants for diacritic & digraph symmetry.

    Examples:
      - "Müller"     -> emits "mueller" (FTS5 unicode61 already folds "Müller" -> "muller")
      - "Mueller"    -> emits "muller"
      - "Preußisch"  -> emits "preussisch" (and preserves adjacent phrase when short)
      - "Straßburg"  -> emits "strassburg"
    """
    variants: list[str] = []
    seen: set[str] = set()

    for idx, part in enumerate(parts):
        if not part:
            continue
        text = str(part)
        # For short fields (title/subtitle) containing ß, include the full ß->ss phrase
        # so exact quoted phrases like "Preussisch Eylau" match "Preußisch Eylau".
        if idx < 2 and ('ß' in text or 'ẞ' in text):
            ss_phrase = fold_text(text)
            if ss_phrase and ss_phrase not in seen:
                seen.add(ss_phrase)
                variants.append(ss_phrase)
        elif 'ß' in text or 'ẞ' in text:
            # For longer body text, capture small 3-word windows around ß tokens for phrase search
            words = _WORD_RE.findall(text)
            for wi, w in enumerate(words):
                if 'ß' in w or 'ẞ' in w:
                    lo = max(0, wi - 1)
                    hi = min(len(words), wi + 2)
                    phrase = ' '.join(fold_text(x) for x in words[lo:hi])
                    if phrase and phrase not in seen:
                        seen.add(phrase)
                        variants.append(phrase)

        for match in _WORD_RE.finditer(text):
            raw_word = match.group(0)
            base_folded = fold_text(raw_word)
            if not base_folded:
                continue
            # Also track what SQLite unicode61 remove_diacritics 2 produces (keeps ß as ß)
            if 'ß' in raw_word or 'ẞ' in raw_word or any(c in _CHAR_FOLD_MAP for c in raw_word):
                if base_folded not in seen:
                    seen.add(base_folded)
                    variants.append(base_folded)

            expanded = _expand_german_digraphs(raw_word)
            if expanded and expanded != base_folded and expanded not in seen:
                seen.add(expanded)
                variants.append(expanded)

            if any(dg in base_folded for dg in ('ae', 'oe', 'ue')):
                contracted = _contract_german_digraphs(base_folded)
                if contracted and contracted != base_folded and contracted not in seen:
                    seen.add(contracted)
                    variants.append(contracted)

    joined = ' '.join(variants)
    if len(joined) > max_len:
        joined = joined[:max_len].rsplit(' ', 1)[0]
    return joined


def _extract_years(*values: Any) -> tuple[int | None, int | None]:
    years: list[int] = []
    for val in values:
        if val is None:
            continue
        if isinstance(val, (datetime.date, datetime.datetime)):
            if 1000 <= val.year <= 2100:
                years.append(val.year)
        elif isinstance(val, int):
            if 1000 <= val <= 2100:
                years.append(val)
        else:
            for m in _YEAR_RE.finditer(str(val)):
                y = int(m.group(1))
                if 1000 <= y <= 2100:
                    years.append(y)
    if not years:
        return None, None
    return min(years), max(years)


def _join_nonempty(parts: list[str | None], sep: str = ' · ') -> str:
    cleaned = [str(p).strip() for p in parts if p and str(p).strip()]
    return sep.join(cleaned)


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit].rstrip()


# ---------------------------------------------------------------------------
# SQLite FTS5 External-Content Lifecycle
# ---------------------------------------------------------------------------

_FTS_DDL = (
    """
    CREATE VIRTUAL TABLE IF NOT EXISTS trees_search_fts USING fts5(
        title,
        subtitle,
        body,
        folded_variants,
        content='trees_search_document',
        content_rowid='id',
        tokenize='unicode61 remove_diacritics 2'
    );
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trees_search_doc_ai
    AFTER INSERT ON trees_search_document BEGIN
        INSERT INTO trees_search_fts(rowid, title, subtitle, body, folded_variants)
        VALUES (new.id, new.title, new.subtitle, new.body, new.folded_variants);
    END;
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trees_search_doc_ad
    AFTER DELETE ON trees_search_document BEGIN
        INSERT INTO trees_search_fts(trees_search_fts, rowid, title, subtitle, body, folded_variants)
        VALUES ('delete', old.id, old.title, old.subtitle, old.body, old.folded_variants);
    END;
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trees_search_doc_au
    AFTER UPDATE ON trees_search_document BEGIN
        INSERT INTO trees_search_fts(trees_search_fts, rowid, title, subtitle, body, folded_variants)
        VALUES ('delete', old.id, old.title, old.subtitle, old.body, old.folded_variants);
        INSERT INTO trees_search_fts(rowid, title, subtitle, body, folded_variants)
        VALUES (new.id, new.title, new.subtitle, new.body, new.folded_variants);
    END;
    """,
)


def is_sqlite_connection(using: str | None = None) -> bool:
    alias = using or settings.TREES_DB_LABEL
    return connections[alias].vendor == 'sqlite'


def ensure_sqlite_fts(using: str | None = None, *, force_rebuild_if_created: bool = True) -> bool:
    """Idempotently ensure the SQLite FTS5 virtual table and sync triggers exist."""
    alias = using or settings.TREES_DB_LABEL
    conn = connections[alias]
    if conn.vendor != 'sqlite':
        return False

    with conn.cursor() as cursor:
        doc_table_exists = cursor.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='trees_search_document'"
        ).fetchone()
        if not doc_table_exists:
            return False

        fts_exists = cursor.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='trees_search_fts'"
        ).fetchone()

        if not fts_exists:
            for ddl in _FTS_DDL:
                cursor.execute(ddl)
            if force_rebuild_if_created:
                cursor.execute("INSERT INTO trees_search_fts(trees_search_fts) VALUES('rebuild')")
            return True

        # Ensure triggers also exist (defensive check)
        trigger_count = cursor.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='trigger' AND name IN "
            "('trees_search_doc_ai', 'trees_search_doc_ad', 'trees_search_doc_au')"
        ).fetchone()[0]
        if trigger_count < 3:
            for ddl in _FTS_DDL[1:]:
                cursor.execute(ddl)
    return True


def rebuild_sqlite_fts_index(using: str | None = None) -> None:
    alias = using or settings.TREES_DB_LABEL
    conn = connections[alias]
    if conn.vendor != 'sqlite':
        return
    ensure_sqlite_fts(using=alias, force_rebuild_if_created=False)
    with conn.cursor() as cursor:
        cursor.execute("INSERT INTO trees_search_fts(trees_search_fts) VALUES('rebuild')")


# ---------------------------------------------------------------------------
# Document Builders (All 7 Entity Types)
# ---------------------------------------------------------------------------

def _family_hidden_map(tree_id: int, using: str) -> dict[int, bool]:
    """Return {family_id: is_hidden_from_public} for every family in a tree."""
    parent_rows = FamilyMembership.objects.using(using).filter(
        family__tree_id=tree_id,
        role_code__in=('father', 'mother'),
    ).values_list('family_id', 'person__visibility')

    has_private_parent: set[int] = set()
    has_public_parent: set[int] = set()
    all_family_ids: set[int] = set()

    for fam_id, vis in parent_rows:
        all_family_ids.add(fam_id)
        if vis == Visibility.PRIVATE:
            has_private_parent.add(fam_id)
        else:
            has_public_parent.add(fam_id)

    hidden: dict[int, bool] = {}
    for fam_id in all_family_ids:
        hidden[fam_id] = (fam_id in has_private_parent) or (fam_id not in has_public_parent)
    return hidden


def _single_family_is_hidden(family_id: int | None, using: str) -> bool:
    if not family_id:
        return False
    parent_vis = list(
        FamilyMembership.objects.using(using).filter(
            family_id=family_id,
            role_code__in=('father', 'mother'),
        ).values_list('person__visibility', flat=True)
    )
    if not parent_vis:
        return True
    if any(v == Visibility.PRIVATE for v in parent_vis):
        return True
    return not any(v != Visibility.PRIVATE for v in parent_vis)


def _person_full_name(person: Person) -> str:
    parts = [p.strip() for p in (person.given_name, person.family_name, person.suffix) if p and p.strip()]
    return ' '.join(parts) or str(_('Unknown'))


def _build_person_doc_fields(
    person: Person,
    *,
    tag_texts: list[str] | None = None,
    place_texts: list[str] | None = None,
) -> dict[str, Any]:
    full_name = _person_full_name(person)
    yrs = (person.year_range or '').strip()
    subtitle_parts = []
    if yrs and yrs != '?-?':
        subtitle_parts.append(yrs)
    if place_texts:
        # Deduplicate while preserving order (birth/death places first)
        seen_pl: set[str] = set()
        for pl in place_texts:
            p = (pl or '').strip()
            if p and p.lower() not in seen_pl:
                seen_pl.add(p.lower())
                subtitle_parts.append(p)
                if len(subtitle_parts) >= 4:
                    break
    title = _truncate(full_name, 500)
    subtitle = _truncate(_join_nonempty(subtitle_parts), 500)

    body_parts: list[str] = []
    if person.atid:
        body_parts.append(person.atid)
    if tag_texts:
        body_parts.extend(tag_texts)
    if place_texts:
        body_parts.extend(place_texts)
    body = _WHITESPACE_RE.sub(' ', ' '.join(p for p in body_parts if p)).strip()

    y_min, y_max = _extract_years(person.birth_date, person.death_date, person.year_range)
    return {
        'tree_id': person.tree_id,
        'website_id': None,
        'visibility': person.visibility,
        'title': title,
        'subtitle': subtitle,
        'body': body,
        'folded_variants': build_folded_variants(title, subtitle, body),
        'year_min': y_min,
        'year_max': y_max,
        'language_codes': '',
        'sort_date': person.birth_date or person.death_date,
    }


def _build_event_doc_fields(
    event: Event,
    *,
    parents: list[Person] | None = None,
    is_hidden: bool = False,
) -> dict[str, Any]:
    evt_type_name = event.event_type.name if event.event_type_code else ''
    if event.person_id and event.person:
        subject = _person_full_name(event.person)
    elif parents:
        subject = ' & '.join(_person_full_name(p) for p in parents)
    else:
        subject = ''
    title = _truncate(_join_nonempty([evt_type_name, subject], sep=' — '), 500)
    subtitle = _truncate(_join_nonempty([event.date_text, event.location]), 500)
    body = (event.description or '').strip()
    y_min, y_max = _extract_years(event.date, event.date_text)
    visibility = Visibility.PRIVATE if is_hidden else Visibility.PUBLIC
    return {
        'tree_id': event.tree_id,
        'website_id': None,
        'visibility': visibility,
        'title': title,
        'subtitle': subtitle,
        'body': body,
        'folded_variants': build_folded_variants(title, subtitle, body),
        'year_min': y_min,
        'year_max': y_max,
        'language_codes': '',
        'sort_date': event.date,
    }


def _build_citation_doc_fields(
    citation: Citation,
    *,
    transcriptions: list[Transcription],
    images: list[CitationImage],
    person_links: list[PersonCitation],
    event_links: list[EventCitation],
    hidden_families: dict[int, bool] | None = None,
    using: str = 'default',
) -> dict[str, Any]:
    # Determine public vs private links
    public_people: list[PersonCitation] = []
    private_people: list[PersonCitation] = []
    for pc in person_links:
        if pc.person and pc.person.visibility == Visibility.PRIVATE:
            private_people.append(pc)
        else:
            public_people.append(pc)

    public_events: list[EventCitation] = []
    private_events: list[EventCitation] = []
    for ec in event_links:
        ev = ec.event
        if not ev:
            continue
        ev_private = False
        if ev.person_id and ev.person and ev.person.visibility == Visibility.PRIVATE:
            ev_private = True
        elif ev.family_id:
            if hidden_families is not None:
                ev_private = hidden_families.get(ev.family_id, True)
            else:
                ev_private = _single_family_is_hidden(ev.family_id, using)
        if ev_private:
            private_events.append(ec)
        else:
            public_events.append(ec)

    has_any_links = bool(person_links or event_links)
    has_public_links = bool(public_people or public_events)
    is_private_only = has_any_links and not has_public_links
    visibility = Visibility.PRIVATE if is_private_only else Visibility.PUBLIC

    # Only include private link metadata when the whole citation doc is PRIVATE
    # so a PUBLIC citation never leaks a private person's name.
    visible_p_links = person_links if is_private_only else public_people
    visible_e_links = event_links if is_private_only else public_events

    title_parts = [citation.display_title]
    if citation.locator:
        title_parts.append(citation.locator)
    title = _truncate(' — '.join(p.strip() for p in title_parts if p and p.strip()), 500)

    source_name = citation.source.name if citation.source_id else ''
    source_type_name = citation.source.source_type.name if (citation.source_id and citation.source.source_type_code) else ''
    linked_names: list[str] = []
    seen_names: set[str] = set()
    for pc in visible_p_links:
        if pc.person:
            n = _person_full_name(pc.person)
            if n not in seen_names:
                seen_names.add(n)
                linked_names.append(n)
    for ec in visible_e_links:
        if ec.event and ec.event.person:
            n = _person_full_name(ec.event.person)
            if n not in seen_names:
                seen_names.add(n)
                linked_names.append(n)

    subtitle = _truncate(_join_nonempty([
        source_name if source_name != citation.display_title else '',
        source_type_name,
        citation.date_text,
        ', '.join(linked_names[:6]),
    ]), 500)

    body_parts: list[str] = []
    lang_codes: list[str] = []
    seen_langs: set[str] = set()
    for t in transcriptions:
        code = (t.language_code or '').strip().lower()
        if code and code not in seen_langs:
            seen_langs.add(code)
            lang_codes.append(code)
        plain = html_to_plain_text(t.body_html)
        if plain:
            body_parts.append(plain)

    if citation.notes:
        body_parts.append(citation.notes.strip())
    if citation.external_key:
        body_parts.append(citation.external_key.strip())
    for img in images:
        if img.caption:
            body_parts.append(img.caption.strip())
        if img.original_filename:
            body_parts.append(img.original_filename.strip())
    for ec in visible_e_links:
        if ec.excerpt:
            body_parts.append(ec.excerpt.strip())
        if ec.notes:
            body_parts.append(ec.notes.strip())
        if ec.event and ec.event.location:
            body_parts.append(ec.event.location.strip())
    for pc in visible_p_links:
        if pc.page_locator:
            body_parts.append(pc.page_locator.strip())
        if pc.notes:
            body_parts.append(pc.notes.strip())

    body = _WHITESPACE_RE.sub(' ', ' '.join(p for p in body_parts if p)).strip()
    event_dates = [ec.event.date for ec in visible_e_links if ec.event and ec.event.date]
    event_date_texts = [ec.event.date_text for ec in visible_e_links if ec.event and ec.event.date_text]
    y_min, y_max = _extract_years(citation.date, citation.date_text, *event_dates, *event_date_texts)
    sort_date = citation.date or (min(event_dates) if event_dates else None)

    return {
        'tree_id': citation.tree_id,
        'website_id': None,
        'visibility': visibility,
        'title': title,
        'subtitle': subtitle,
        'body': body,
        'folded_variants': build_folded_variants(title, subtitle, body),
        'year_min': y_min,
        'year_max': y_max,
        'language_codes': f',{",".join(sorted(lang_codes))},' if lang_codes else '',
        'sort_date': sort_date,
    }


def _build_source_doc_fields(source: Source) -> dict[str, Any]:
    title = _truncate(source.name or '', 500)
    stype = source.source_type.name if source.source_type_code else ''
    subtitle = _truncate(_join_nonempty([
        stype,
        source.author,
        source.repository,
        source.location,
        source.call_number,
        source.date_text,
    ]), 500)
    body = _WHITESPACE_RE.sub(' ', ' '.join(
        p.strip() for p in (source.description, source.notes) if p and p.strip()
    )).strip()
    y_min, y_max = _extract_years(source.date, source.date_text)
    return {
        'tree_id': source.tree_id,
        'website_id': None,
        'visibility': Visibility.PUBLIC,
        'title': title,
        'subtitle': subtitle,
        'body': body,
        'folded_variants': build_folded_variants(title, subtitle, body),
        'year_min': y_min,
        'year_max': y_max,
        'language_codes': '',
        'sort_date': source.date,
    }


def _build_place_doc_fields(place: Place, *, is_private_only: bool = False) -> dict[str, Any]:
    title = _truncate(place.name or '', 500)
    subtitle = _truncate(_join_nonempty([
        place.locality,
        place.county,
        place.region,
        place.country,
        place.gov_id,
    ]), 500)
    body = (place.notes or '').strip()
    return {
        'tree_id': place.tree_id,
        'website_id': None,
        'visibility': Visibility.PRIVATE if is_private_only else Visibility.PUBLIC,
        'title': title,
        'subtitle': subtitle,
        'body': body,
        'folded_variants': build_folded_variants(title, subtitle, body),
        'year_min': None,
        'year_max': None,
        'language_codes': '',
        'sort_date': None,
    }


def _build_page_doc_fields(page: Page) -> dict[str, Any]:
    title_parts = [page.title]
    if page.short_title and page.short_title.strip().lower() != (page.title or '').strip().lower():
        title_parts.append(page.short_title)
    title = _truncate(_join_nonempty(title_parts, sep=' — '), 500)
    subtitle = _truncate((page.summary or '').strip(), 500)
    body_parts = [
        page_html_to_plain_text(page.preview_html),
        page_html_to_plain_text(page.body_html),
    ]
    body = _WHITESPACE_RE.sub(' ', ' '.join(p for p in body_parts if p)).strip()
    tree_id = page.tree_id or (page.website.primary_tree_id if page.website_id else None)
    y_min, y_max = _extract_years(page.pub_date)
    return {
        'tree_id': tree_id,
        'website_id': page.website_id,
        'visibility': page.visibility,
        'title': title,
        'subtitle': subtitle,
        'body': body,
        'folded_variants': build_folded_variants(title, subtitle, body),
        'year_min': y_min,
        'year_max': y_max,
        'language_codes': '',
        'sort_date': page.pub_date,
    }


def _build_tag_doc_fields(tag: Tag, *, is_private_only: bool = False) -> dict[str, Any]:
    title_parts = [tag.display_label]
    if tag.name and tag.name != tag.display_label:
        title_parts.append(tag.name)
    title = _truncate(_join_nonempty(title_parts, sep=' — '), 500)
    subtitle = _truncate(tag.group.name if tag.group_id else '', 500)
    body = (tag.slug or '').replace('-', ' ')
    return {
        'tree_id': tag.tree_id,
        'website_id': None,
        'visibility': Visibility.PRIVATE if is_private_only else Visibility.PUBLIC,
        'title': title,
        'subtitle': subtitle,
        'body': body,
        'folded_variants': build_folded_variants(title, subtitle, body),
        'year_min': None,
        'year_max': None,
        'language_codes': '',
        'sort_date': None,
    }


# ---------------------------------------------------------------------------
# Incremental Single-Object Upsert / Delete Helpers (used by Django signals)
# ---------------------------------------------------------------------------

def _upsert_search_doc(entity_type: str, object_id: int, fields: dict[str, Any], using: str | None = None) -> None:
    alias = using or settings.TREES_DB_LABEL
    ensure_sqlite_fts(using=alias, force_rebuild_if_created=False)
    SearchDocument.objects.using(alias).update_or_create(
        entity_type=entity_type,
        object_id=object_id,
        defaults=fields,
    )


def delete_search_doc(entity_type: str, object_id: int, using: str | None = None) -> None:
    alias = using or settings.TREES_DB_LABEL
    ensure_sqlite_fts(using=alias, force_rebuild_if_created=False)
    SearchDocument.objects.using(alias).filter(
        entity_type=entity_type,
        object_id=object_id,
    ).delete()


def index_person(person_id: int, using: str | None = None) -> None:
    alias = using or settings.TREES_DB_LABEL
    person = Person.objects.using(alias).filter(id=person_id).first()
    if not person:
        delete_search_doc(SearchEntityType.PERSON, person_id, using=alias)
        return
    tag_texts = []
    for tm in TagMembership.objects.using(alias).select_related('tag').filter(person_id=person_id):
        if tm.tag.display_label:
            tag_texts.append(tm.tag.display_label)
        if tm.tag.name and tm.tag.name != tm.tag.display_label:
            tag_texts.append(tm.tag.name)
    place_texts = list(
        Event.objects.using(alias)
        .filter(person_id=person_id)
        .exclude(location__isnull=True)
        .exclude(location='')
        .order_by(OB('date'))
        .values_list('location', flat=True)[:6]
    )
    fields = _build_person_doc_fields(person, tag_texts=tag_texts, place_texts=place_texts)
    _upsert_search_doc(SearchEntityType.PERSON, person.id, fields, using=alias)


def index_event(event_id: int, using: str | None = None) -> None:
    alias = using or settings.TREES_DB_LABEL
    event = (
        Event.objects.using(alias)
        .select_related('event_type', 'person')
        .filter(id=event_id)
        .first()
    )
    if not event:
        delete_search_doc(SearchEntityType.EVENT, event_id, using=alias)
        return
    parents: list[Person] = []
    if event.person_id:
        is_hidden = bool(event.person and event.person.visibility == Visibility.PRIVATE)
    else:
        parent_mems = list(
            FamilyMembership.objects.using(alias)
            .select_related('person')
            .filter(family_id=event.family_id, role_code__in=('father', 'mother'))
            .order_by(OB('role__sort_order'))
        )
        parents = [m.person for m in parent_mems if m.person]
        is_hidden = (
            (not parents)
            or any(p.visibility == Visibility.PRIVATE for p in parents)
        )
    fields = _build_event_doc_fields(event, parents=parents, is_hidden=is_hidden)
    _upsert_search_doc(SearchEntityType.EVENT, event.id, fields, using=alias)


def index_citation(citation_id: int, using: str | None = None) -> None:
    alias = using or settings.TREES_DB_LABEL
    citation = (
        Citation.objects.using(alias)
        .select_related('source__source_type')
        .filter(id=citation_id)
        .first()
    )
    if not citation:
        delete_search_doc(SearchEntityType.CITATION, citation_id, using=alias)
        return
    transcriptions = list(
        Transcription.objects.using(alias).filter(citation_id=citation.id).order_by('sort_order', 'id')
    )
    images = list(
        CitationImage.objects.using(alias).filter(citation_id=citation.id).order_by('sort_order', 'id')
    )
    person_links = list(
        PersonCitation.objects.using(alias)
        .select_related('person')
        .filter(citation_id=citation.id)
    )
    event_links = list(
        EventCitation.objects.using(alias)
        .select_related('event__person')
        .filter(citation_id=citation.id)
    )
    fields = _build_citation_doc_fields(
        citation,
        transcriptions=transcriptions,
        images=images,
        person_links=person_links,
        event_links=event_links,
        using=alias,
    )
    _upsert_search_doc(SearchEntityType.CITATION, citation.id, fields, using=alias)


def index_source(source_id: int, using: str | None = None) -> None:
    alias = using or settings.TREES_DB_LABEL
    source = Source.objects.using(alias).select_related('source_type').filter(id=source_id).first()
    if not source:
        delete_search_doc(SearchEntityType.SOURCE, source_id, using=alias)
        return
    _upsert_search_doc(SearchEntityType.SOURCE, source.id, _build_source_doc_fields(source), using=alias)


def index_place(place_id: int, using: str | None = None) -> None:
    alias = using or settings.TREES_DB_LABEL
    place = Place.objects.using(alias).filter(id=place_id).first()
    if not place:
        delete_search_doc(SearchEntityType.PLACE, place_id, using=alias)
        return
    events = list(
        Event.objects.using(alias)
        .select_related('person')
        .filter(place_id=place.id)
        .only('id', 'person_id', 'person__visibility', 'family_id')
    )
    is_private_only = False
    if events:
        has_public = False
        for ev in events:
            if ev.person_id:
                if ev.person and ev.person.visibility != Visibility.PRIVATE:
                    has_public = True
                    break
            elif ev.family_id and not _single_family_is_hidden(ev.family_id, alias):
                has_public = True
                break
        is_private_only = not has_public
    _upsert_search_doc(
        SearchEntityType.PLACE,
        place.id,
        _build_place_doc_fields(place, is_private_only=is_private_only),
        using=alias,
    )


def index_page(page_id: int, using: str | None = None) -> None:
    alias = using or settings.TREES_DB_LABEL
    page = Page.objects.using(alias).select_related('website').filter(id=page_id).first()
    if not page:
        delete_search_doc(SearchEntityType.PAGE, page_id, using=alias)
        return
    _upsert_search_doc(SearchEntityType.PAGE, page.id, _build_page_doc_fields(page), using=alias)


def index_tag(tag_id: int, using: str | None = None) -> None:
    alias = using or settings.TREES_DB_LABEL
    tag = Tag.objects.using(alias).select_related('group').filter(id=tag_id).first()
    if not tag:
        delete_search_doc(SearchEntityType.TAG, tag_id, using=alias)
        return
    total_members = TagMembership.objects.using(alias).filter(tag_id=tag.id).count()
    is_private_only = False
    if total_members > 0:
        has_public = TagMembership.objects.using(alias).filter(
            tag_id=tag.id,
        ).exclude(person__visibility=Visibility.PRIVATE).exists()
        is_private_only = not has_public
    _upsert_search_doc(
        SearchEntityType.TAG,
        tag.id,
        _build_tag_doc_fields(tag, is_private_only=is_private_only),
        using=alias,
    )


# ---------------------------------------------------------------------------
# Fast Bulk Index Rebuild
# ---------------------------------------------------------------------------

def rebuild_search_index(
    *,
    tree: Tree | None = None,
    website: Website | None = None,
    using: str | None = None,
    stdout: Any = None,
) -> dict[str, int]:
    """Rebuild SearchDocument rows (and SQLite FTS5) in bulk for one tree or the whole database."""
    alias = using or settings.TREES_DB_LABEL
    started = time.monotonic()
    ensure_sqlite_fts(using=alias, force_rebuild_if_created=False)

    counts: dict[str, int] = {t: 0 for t in SearchEntityType.values}
    docs_to_create: list[SearchDocument] = []

    trees = [tree] if tree is not None else list(Tree.objects.using(alias).all().order_by('id'))

    for t in trees:
        hidden_families = _family_hidden_map(t.id, alias)

        # Prefetch tag memberships per person & per tag
        tags_by_person: dict[int, list[str]] = defaultdict(list)
        tag_has_members: set[int] = set()
        tag_has_public: set[int] = set()
        for pid, tid, tlabel, tname, pvis in TagMembership.objects.using(alias).filter(
            tag__tree_id=t.id
        ).values_list('person_id', 'tag_id', 'tag__label', 'tag__name', 'person__visibility'):
            tag_has_members.add(tid)
            if pvis != Visibility.PRIVATE:
                tag_has_public.add(tid)
            lbl = tlabel or tname or ''
            if lbl:
                tags_by_person[pid].append(lbl)
            if tname and tname != lbl:
                tags_by_person[pid].append(tname)

        # Prefetch places per person (from person events)
        places_by_person: dict[int, list[str]] = defaultdict(list)
        place_has_events: set[int] = set()
        place_has_public_events: set[int] = set()

        # Prefetch parents per family
        parents_by_family: dict[int, list[Person]] = defaultdict(list)
        for fm in FamilyMembership.objects.using(alias).select_related('person').filter(
            family__tree_id=t.id,
            role_code__in=('father', 'mother'),
        ).order_by(OB('role__sort_order')):
            if fm.person:
                parents_by_family[fm.family_id].append(fm.person)

        # Events
        events = list(
            Event.objects.using(alias)
            .select_related('event_type', 'person')
            .filter(tree_id=t.id)
            .order_by(OB('date'), 'id')
        )
        for ev in events:
            if ev.person_id:
                is_hidden = bool(ev.person and ev.person.visibility == Visibility.PRIVATE)
                if ev.location:
                    places_by_person[ev.person_id].append(ev.location)
                parents = None
            else:
                parents = parents_by_family.get(ev.family_id, [])
                is_hidden = hidden_families.get(ev.family_id, True)
            if ev.place_id:
                place_has_events.add(ev.place_id)
                if not is_hidden:
                    place_has_public_events.add(ev.place_id)
            fields = _build_event_doc_fields(ev, parents=parents, is_hidden=is_hidden)
            docs_to_create.append(SearchDocument(
                entity_type=SearchEntityType.EVENT,
                object_id=ev.id,
                **fields,
            ))
            counts[SearchEntityType.EVENT] += 1

        # People
        for person in Person.objects.using(alias).filter(tree_id=t.id).order_by('id'):
            fields = _build_person_doc_fields(
                person,
                tag_texts=tags_by_person.get(person.id),
                place_texts=places_by_person.get(person.id),
            )
            docs_to_create.append(SearchDocument(
                entity_type=SearchEntityType.PERSON,
                object_id=person.id,
                **fields,
            ))
            counts[SearchEntityType.PERSON] += 1

        # Sources
        for source in Source.objects.using(alias).select_related('source_type').filter(tree_id=t.id).order_by('id'):
            docs_to_create.append(SearchDocument(
                entity_type=SearchEntityType.SOURCE,
                object_id=source.id,
                **_build_source_doc_fields(source),
            ))
            counts[SearchEntityType.SOURCE] += 1

        # Citations (+ transcriptions, images, links)
        trans_by_cite: dict[int, list[Transcription]] = defaultdict(list)
        for tr in Transcription.objects.using(alias).filter(citation__tree_id=t.id).order_by('sort_order', 'id'):
            trans_by_cite[tr.citation_id].append(tr)

        imgs_by_cite: dict[int, list[CitationImage]] = defaultdict(list)
        for img in CitationImage.objects.using(alias).filter(citation__tree_id=t.id).order_by('sort_order', 'id'):
            imgs_by_cite[img.citation_id].append(img)

        plinks_by_cite: dict[int, list[PersonCitation]] = defaultdict(list)
        for pc in PersonCitation.objects.using(alias).select_related('person').filter(citation__tree_id=t.id):
            plinks_by_cite[pc.citation_id].append(pc)

        elinks_by_cite: dict[int, list[EventCitation]] = defaultdict(list)
        for ec in EventCitation.objects.using(alias).select_related('event__person').filter(citation__tree_id=t.id):
            elinks_by_cite[ec.citation_id].append(ec)

        for citation in Citation.objects.using(alias).select_related('source__source_type').filter(tree_id=t.id).order_by('id'):
            fields = _build_citation_doc_fields(
                citation,
                transcriptions=trans_by_cite.get(citation.id, []),
                images=imgs_by_cite.get(citation.id, []),
                person_links=plinks_by_cite.get(citation.id, []),
                event_links=elinks_by_cite.get(citation.id, []),
                hidden_families=hidden_families,
                using=alias,
            )
            docs_to_create.append(SearchDocument(
                entity_type=SearchEntityType.CITATION,
                object_id=citation.id,
                **fields,
            ))
            counts[SearchEntityType.CITATION] += 1

        # Places
        for place in Place.objects.using(alias).filter(tree_id=t.id).order_by('id'):
            is_priv = (place.id in place_has_events) and (place.id not in place_has_public_events)
            docs_to_create.append(SearchDocument(
                entity_type=SearchEntityType.PLACE,
                object_id=place.id,
                **_build_place_doc_fields(place, is_private_only=is_priv),
            ))
            counts[SearchEntityType.PLACE] += 1

        # Tags
        for tag in Tag.objects.using(alias).select_related('group').filter(tree_id=t.id).order_by('id'):
            is_priv = (tag.id in tag_has_members) and (tag.id not in tag_has_public)
            docs_to_create.append(SearchDocument(
                entity_type=SearchEntityType.TAG,
                object_id=tag.id,
                **_build_tag_doc_fields(tag, is_private_only=is_priv),
            ))
            counts[SearchEntityType.TAG] += 1

    # Pages (scoped to website or all websites)
    if tree is None:
        pages_qs = Page.objects.using(alias).select_related('website').order_by('id')
        if website is not None:
            pages_qs = pages_qs.filter(website_id=website.id)
        for page in pages_qs:
            docs_to_create.append(SearchDocument(
                entity_type=SearchEntityType.PAGE,
                object_id=page.id,
                **_build_page_doc_fields(page),
            ))
            counts[SearchEntityType.PAGE] += 1

    with transaction.atomic(using=alias):
        if tree is not None:
            SearchDocument.objects.using(alias).filter(tree_id=tree.id).exclude(
                entity_type=SearchEntityType.PAGE
            ).delete()
        elif website is not None:
            SearchDocument.objects.using(alias).filter(website_id=website.id).delete()
        else:
            SearchDocument.objects.using(alias).all().delete()

        if docs_to_create:
            SearchDocument.objects.using(alias).bulk_create(docs_to_create, batch_size=500)

    if is_sqlite_connection(alias):
        rebuild_sqlite_fts_index(using=alias)

    elapsed = time.monotonic() - started
    total = sum(counts.values())
    if stdout is not None:
        parts = ', '.join(f'{k}={v}' for k, v in counts.items() if v)
        stdout.write(f'Search index rebuilt: {total} document(s) ({parts or "empty"}) in {elapsed:.2f}s')
    return counts


# ---------------------------------------------------------------------------
# Forgiving Query Parser (Phrases, Exclusions, OR, Prefix, Diacritic/German)
# ---------------------------------------------------------------------------

@dataclass
class ParsedQuery:
    raw: str
    clauses: list[list[tuple[str, bool]]] = field(default_factory=list)
    # Each element in `clauses` is an OR-group of (folded_text, is_phrase).
    # Top-level `clauses` are combined with AND.
    excludes: list[tuple[str, bool]] = field(default_factory=list)
    positive_terms: list[str] = field(default_factory=list)
    too_short: bool = False

    @property
    def has_query(self) -> bool:
        return bool(self.clauses)


_TOKEN_SCAN_RE = re.compile(r'(-?)"([^"]*)"|(\S+)')


def _clean_phrase_words(text: str) -> list[str]:
    return [fold_text(m.group(0)) for m in _WORD_RE.finditer(text) if fold_text(m.group(0))]


def parse_search_query(raw_query: str | None) -> ParsedQuery:
    """Parse user query into safe AND/OR/phrase/NOT structures without ever raising."""
    raw = (raw_query or '').strip()
    parsed = ParsedQuery(raw=raw)
    if not raw:
        return parsed

    # Collect raw tokens: ('term'|'phrase'|'exclude_term'|'exclude_phrase'|'or', text)
    raw_items: list[tuple[str, str]] = []
    for match in _TOKEN_SCAN_RE.finditer(raw):
        neg_prefix, quoted, bare = match.group(1), match.group(2), match.group(3)
        if quoted is not None:
            words = _clean_phrase_words(quoted)
            if not words:
                continue
            phrase_str = ' '.join(words)
            if neg_prefix == '-':
                raw_items.append(('exclude_phrase', phrase_str))
            else:
                raw_items.append(('phrase', phrase_str))
        elif bare is not None:
            if bare.upper() == 'OR':
                raw_items.append(('or', 'OR'))
                continue
            if bare.upper() == 'AND':
                continue
            is_neg = bare.startswith('-') and len(bare) > 1
            target = bare[1:] if is_neg else bare
            words = _clean_phrase_words(target)
            for w in words:
                raw_items.append(('exclude_term' if is_neg else 'term', w))

    pending_or = False
    for kind, val in raw_items:
        if kind == 'or':
            if parsed.clauses:
                pending_or = True
            continue
        if kind == 'exclude_phrase':
            parsed.excludes.append((val, True))
            pending_or = False
            continue
        if kind == 'exclude_term':
            parsed.excludes.append((val, False))
            pending_or = False
            continue
        is_phrase = (kind == 'phrase')
        item = (val, is_phrase)
        if pending_or and parsed.clauses:
            parsed.clauses[-1].append(item)
        else:
            parsed.clauses.append([item])
        pending_or = False
        parsed.positive_terms.append(val)

    # Check if the only positive tokens are single 1-char characters
    if parsed.positive_terms and all(len(t) < 2 for t in parsed.positive_terms):
        parsed.too_short = True
        parsed.clauses.clear()
        parsed.positive_terms.clear()

    return parsed


def _compile_fts5_match(parsed: ParsedQuery) -> str:
    """Compile ParsedQuery into a guaranteed-safe SQLite FTS5 MATCH string."""
    if not parsed.clauses:
        return ''

    def _fmt_atom(val: str, is_phrase: bool) -> str:
        safe = val.replace('"', '')
        if not safe:
            return ''
        if is_phrase:
            return f'"{safe}"'
        # Prefix search on tokens of length >= 2 (safe even for FTS5 keywords because quoted)
        if len(safe) >= 2:
            return f'"{safe}"*'
        return f'"{safe}"'

    and_parts: list[str] = []
    for or_group in parsed.clauses:
        atoms = [_fmt_atom(v, is_p) for v, is_p in or_group]
        atoms = [a for a in atoms if a]
        if not atoms:
            continue
        if len(atoms) == 1:
            and_parts.append(atoms[0])
        else:
            and_parts.append('(' + ' OR '.join(atoms) + ')')

    if not and_parts:
        return ''

    expr = ' AND '.join(and_parts)
    for exc_val, is_phrase in parsed.excludes:
        atom = _fmt_atom(exc_val, is_phrase)
        if atom:
            expr = f'{expr} NOT {atom}'
    return expr


# ---------------------------------------------------------------------------
# Diacritic & German-Digraph-Aware XSS-Safe Highlighting & Snippets
# ---------------------------------------------------------------------------

def _build_folded_index(text: str) -> tuple[str, list[int]]:
    """Return (folded_text, orig_char_index_per_folded_char)."""
    folded_chars: list[str] = []
    orig_indices: list[int] = []
    for idx, ch in enumerate(text):
        f = _fold_char(ch)
        if not f:
            continue
        for fc in f:
            folded_chars.append(fc)
            orig_indices.append(idx)
    return ''.join(folded_chars), orig_indices


def _query_highlight_variants(terms: list[str]) -> list[str]:
    """Expand folded query terms with German digraph variants so highlighting matches `Müller` for `mueller`."""
    out: list[str] = []
    seen: set[str] = set()
    for term in terms:
        t = fold_text(term).strip()
        if not t or len(t) < 2:
            continue
        candidates = [t]
        if any(dg in t for dg in ('ae', 'oe', 'ue')):
            c = _contract_german_digraphs(t)
            if c and len(c) >= 2:
                candidates.append(c)
        # Also if single word contains a/o/u, try ae/oe/ue only via simple single replacements?
        # Not needed for `muller` -> `Müller` because `_fold_char('ü') == 'u'` already matches!
        # Wait: what if user searches `müller` (folded `muller`) and text has `Mueller`?
        # Handle single vowel expansions for short words if needed:
        if ' ' not in t and len(t) >= 3:
            for src, dst in (('a', 'ae'), ('o', 'oe'), ('u', 'ue')):
                if src in t:
                    candidates.append(t.replace(src, dst, 1))
        for cand in candidates:
            if cand not in seen:
                seen.add(cand)
                out.append(cand)
    # Match longer phrases/terms first
    out.sort(key=len, reverse=True)
    return out


def _find_match_spans(text: str, terms: list[str]) -> list[tuple[int, int]]:
    """Find non-overlapping (start, end) character spans in `text` matching `terms`."""
    if not text or not terms:
        return []
    folded, orig_idx = _build_folded_index(text)
    if not folded:
        return []

    variants = _query_highlight_variants(terms)
    if not variants:
        return []

    raw_spans: list[tuple[int, int]] = []
    folded_len = len(folded)
    text_len = len(text)

    for needle in variants:
        nlen = len(needle)
        start = 0
        while start < folded_len:
            pos = folded.find(needle, start)
            if pos == -1:
                break
            # Prefer word-start matches (prefix matching like FTS5), unless phrase
            if pos == 0 or not folded[pos - 1].isalnum():
                end_f = pos + nlen - 1
                orig_s = orig_idx[pos]
                orig_e = orig_idx[end_f] + 1
                # Include any trailing combining marks on the final character
                while orig_e < text_len and unicodedata.category(text[orig_e]) == 'Mn':
                    orig_e += 1
                raw_spans.append((orig_s, orig_e))
            start = pos + 1

    if not raw_spans:
        return []

    raw_spans.sort(key=lambda sp: (sp[0], -(sp[1] - sp[0])))
    merged: list[tuple[int, int]] = []
    for s, e in raw_spans:
        if not merged or s > merged[-1][1]:
            merged.append((s, e))
        elif e > merged[-1][1]:
            merged[-1] = (merged[-1][0], e)
    return merged


def highlight_text(text: str | None, terms: list[str]) -> str:
    """Return an XSS-safe HTML string with matching terms wrapped in <mark class="th-search-mark">."""
    if not text:
        return ''
    raw = str(text)
    spans = _find_match_spans(raw, terms)
    if not spans:
        return escape(raw)

    parts: list[str] = []
    cursor = 0
    for s, e in spans:
        if s > cursor:
            parts.append(escape(raw[cursor:s]))
        parts.append(f'<mark class="th-search-mark">{escape(raw[s:e])}</mark>')
        cursor = e
    if cursor < len(raw):
        parts.append(escape(raw[cursor:]))
    return mark_safe(''.join(parts))


def extract_snippet(text: str | None, terms: list[str], *, max_len: int = 240) -> str:
    """Extract the highest-relevance window from `text` and return XSS-safe highlighted HTML."""
    if not text:
        return ''
    raw = _WHITESPACE_RE.sub(' ', str(text)).strip()
    if not raw:
        return ''

    spans = _find_match_spans(raw, terms)
    if not spans:
        if len(raw) <= max_len:
            return escape(raw)
        clipped = raw[:max_len].rsplit(' ', 1)[0].rstrip(' ,;:')
        return escape(clipped + '…')

    # Pick window starting slightly before the densest cluster of matches
    best_center = spans[0][0]
    best_count = 0
    for i, (s, _) in enumerate(spans):
        count = 0
        for s2, e2 in spans[i:]:
            if e2 - s <= max_len:
                count += 1
            else:
                break
        if count > best_count:
            best_count = count
            best_center = s

    win_start = max(0, best_center - int(max_len * 0.28))
    win_end = min(len(raw), win_start + max_len)
    if win_end - win_start < max_len and win_start > 0:
        win_start = max(0, win_end - max_len)

    # Snap to clean word boundaries
    if win_start > 0:
        space_pos = raw.find(' ', win_start)
        if space_pos != -1 and space_pos < best_center:
            win_start = space_pos + 1
    if win_end < len(raw):
        space_pos = raw.rfind(' ', win_start, win_end)
        if space_pos != -1 and space_pos > win_start + 40:
            win_end = space_pos

    window_text = raw[win_start:win_end].strip()
    highlighted = highlight_text(window_text, terms)
    prefix = '…' if win_start > 0 else ''
    suffix = '…' if win_end < len(raw) else ''
    return mark_safe(f'{prefix}{highlighted}{suffix}')


# ---------------------------------------------------------------------------
# Search Execution (SQLite FTS5 BM25 + PostgreSQL SearchVector)
# ---------------------------------------------------------------------------

ENTITY_TAB_ORDER = (
    SearchEntityType.PERSON,
    SearchEntityType.CITATION,
    SearchEntityType.EVENT,
    SearchEntityType.PLACE,
    SearchEntityType.SOURCE,
    SearchEntityType.PAGE,
    SearchEntityType.TAG,
)

ENTITY_LABELS = {
    'all': _('All'),
    SearchEntityType.PERSON: _('People'),
    SearchEntityType.CITATION: _('Citations'),
    SearchEntityType.EVENT: _('Events'),
    SearchEntityType.PLACE: _('Places'),
    SearchEntityType.SOURCE: _('Sources'),
    SearchEntityType.PAGE: _('Stories'),
    SearchEntityType.TAG: _('Tags'),
}

ENTITY_SINGULAR_LABELS = {
    SearchEntityType.PERSON: _('Person'),
    SearchEntityType.CITATION: _('Citation'),
    SearchEntityType.EVENT: _('Event'),
    SearchEntityType.PLACE: _('Place'),
    SearchEntityType.SOURCE: _('Source'),
    SearchEntityType.PAGE: _('Story'),
    SearchEntityType.TAG: _('Tag'),
}


def _build_base_doc_scope_q(
    tree: Tree,
    user: Any,
    website: Website | None,
    *,
    can_see_private: bool,
    is_manager: bool,
) -> Q:
    """Build SQL Q-filter scoping SearchDocuments to this tree + website with strict visibility."""
    tree_types = (
        SearchEntityType.PERSON,
        SearchEntityType.CITATION,
        SearchEntityType.EVENT,
        SearchEntityType.PLACE,
        SearchEntityType.SOURCE,
        SearchEntityType.TAG,
    )
    tree_q = Q(tree_id=tree.id, entity_type__in=tree_types)
    if not can_see_private:
        tree_q &= Q(visibility=Visibility.PUBLIC)

    if website is not None:
        page_q = Q(website_id=website.id, entity_type=SearchEntityType.PAGE)
        if not is_manager:
            page_q &= Q(visibility=Visibility.PUBLIC)
        return tree_q | page_q
    return tree_q


def _apply_optional_filters(qs, *, year_from: int | None, year_to: int | None, language: str):
    if year_from is not None:
        qs = qs.filter(Q(year_max__gte=year_from) | Q(year_min__gte=year_from))
    if year_to is not None:
        qs = qs.filter(Q(year_min__lte=year_to) | Q(year_max__lte=year_to))
    if language:
        clean_lang = re.sub(r'[^a-z0-9_-]', '', language.strip().lower())
        if clean_lang:
            qs = qs.filter(language_codes__contains=f',{clean_lang},')
    return qs


def _query_matching_ids_and_ranks(
    parsed: ParsedQuery,
    base_qs,
    *,
    using: str,
) -> tuple[list[int], dict[int, float]]:
    """Return (ordered_doc_ids, {doc_id: bm25_score_lower_is_better}) for matching SearchDocuments."""
    conn = connections[using]

    if conn.vendor == 'sqlite':
        ensure_sqlite_fts(using=using, force_rebuild_if_created=True)
        fts_expr = _compile_fts5_match(parsed)
        if not fts_expr:
            return [], {}

        # Fetch FTS5 matches with weighted BM25 (title=10, subtitle=5, body=1.5, folded=1.0)
        # Note: in SQLite FTS5, bm25() returns negative values where more negative = better match.
        allowed_ids = set(base_qs.values_list('id', flat=True))
        if not allowed_ids:
            return [], {}

        with conn.cursor() as cursor:
            try:
                rows = cursor.execute(
                    """
                    SELECT rowid, bm25(trees_search_fts, 10.0, 5.0, 1.5, 1.0) AS score
                    FROM trees_search_fts
                    WHERE trees_search_fts MATCH ?
                    ORDER BY score ASC
                    LIMIT 2000
                    """,
                    [fts_expr],
                ).fetchall()
            except Exception:
                # Ultra-safe fallback if FTS5 ever rejects an edge-case token
                return _fallback_orm_search(parsed, base_qs)

        ordered_ids: list[int] = []
        ranks: dict[int, float] = {}
        for rowid, score in rows:
            if rowid in allowed_ids:
                ordered_ids.append(rowid)
                ranks[rowid] = float(score)
        return ordered_ids, ranks

    if conn.vendor == 'postgresql':
        try:
            from django.contrib.postgres.search import SearchQuery, SearchRank, SearchVector

            vector = (
                SearchVector('title', weight='A', config='simple')
                + SearchVector('subtitle', weight='B', config='simple')
                + SearchVector('body', weight='C', config='simple')
                + SearchVector('folded_variants', weight='D', config='simple')
            )
            pg_query = SearchQuery(parsed.raw, search_type='websearch', config='simple')
            pg_qs = (
                base_qs.annotate(rank=SearchRank(vector, pg_query))
                .filter(rank__gt=0.0)
                .order_by('-rank', 'id')
                .values_list('id', 'rank')[:2000]
            )
            rows = list(pg_qs)
            if rows:
                ordered_ids = [r[0] for r in rows]
                ranks = {r[0]: -float(r[1]) for r in rows}
                return ordered_ids, ranks
        except Exception:
            pass

    return _fallback_orm_search(parsed, base_qs)


def _fallback_orm_search(parsed: ParsedQuery, base_qs) -> tuple[list[int], dict[int, float]]:
    """Database-agnostic fallback if FTS is unavailable."""
    qs = base_qs
    for or_group in parsed.clauses:
        group_q = Q()
        for val, _ in or_group:
            group_q |= (
                Q(title__icontains=val)
                | Q(subtitle__icontains=val)
                | Q(body__icontains=val)
                | Q(folded_variants__icontains=val)
            )
        qs = qs.filter(group_q)
    for exc_val, _ in parsed.excludes:
        qs = qs.exclude(
            Q(title__icontains=exc_val)
            | Q(subtitle__icontains=exc_val)
            | Q(body__icontains=exc_val)
            | Q(folded_variants__icontains=exc_val)
        )
    ids = list(qs.values_list('id', flat=True)[:1000])
    ranks = {doc_id: float(i) for i, doc_id in enumerate(ids)}
    return ids, ranks


def _hydrate_results(
    docs: list[SearchDocument],
    *,
    tree: Tree,
    user: Any,
    website: Website | None,
    can_see_private: bool,
    is_manager: bool,
    positive_terms: list[str],
) -> list[dict[str, Any]]:
    """Batch-hydrate real model objects for a single page of SearchDocuments (zero N+1)."""
    ids_by_type: dict[str, list[int]] = defaultdict(list)
    for d in docs:
        ids_by_type[d.entity_type].append(d.object_id)

    people_map: dict[int, Person] = {}
    if ids_by_type[SearchEntityType.PERSON]:
        p_qs = Person.objects.select_related('gender').filter(
            tree=tree,
            id__in=ids_by_type[SearchEntityType.PERSON],
        )
        if not can_see_private:
            p_qs = p_qs.exclude(visibility=Visibility.PRIVATE)
        people_map = {p.id: p for p in p_qs}

    events_map: dict[int, Event] = {}
    if ids_by_type[SearchEntityType.EVENT]:
        parent_vis_q = person_visibility_q(user, tree, prefix='person__')
        e_qs = (
            Event.objects.select_related('event_type', 'person__gender', 'family')
            .prefetch_related(
                Prefetch(
                    'family__family_membership_set',
                    to_attr='parents',
                    queryset=FamilyMembership.objects.select_related('person__gender')
                    .filter(role_code__in=('father', 'mother'))
                    .filter(parent_vis_q)
                    .order_by(OB('role__sort_order')),
                ),
            )
            .filter(tree=tree, id__in=ids_by_type[SearchEntityType.EVENT])
        )
        if not can_see_private:
            e_qs = e_qs.filter(
                person_visibility_q(user, tree, prefix='person__', nullable_person=True)
            )
        for ev in e_qs:
            if not can_see_private and ev.is_family_event:
                if _single_family_is_hidden(ev.family_id, settings.TREES_DB_LABEL):
                    continue
            events_map[ev.id] = ev

    citations_map: dict[int, Citation] = {}
    if ids_by_type[SearchEntityType.CITATION]:
        pc_vis_q = person_visibility_q(user, tree, prefix='person__')
        ec_vis_q = person_visibility_q(user, tree, prefix='event__person__', nullable_person=True)
        c_qs = (
            Citation.objects.select_related('source__source_type')
            .prefetch_related(
                Prefetch(
                    'transcription_set',
                    to_attr='transcriptions',
                    queryset=Transcription.objects.select_related('language', 'transcription_type').order_by(
                        'sort_order', 'language__sort_order', 'id'
                    ),
                ),
                Prefetch(
                    'image_set',
                    to_attr='images',
                    queryset=CitationImage.objects.order_by('sort_order', 'id'),
                ),
                Prefetch(
                    'person_citation_set',
                    to_attr='visible_person_links',
                    queryset=PersonCitation.objects.select_related('person__gender', 'citation_role')
                    .filter(pc_vis_q)
                    .order_by('sort_order', 'id'),
                ),
                Prefetch(
                    'event_citation_set',
                    to_attr='visible_event_links',
                    queryset=EventCitation.objects.select_related('event__event_type', 'event__person__gender')
                    .filter(ec_vis_q)
                    .order_by('sort_order', 'id'),
                ),
            )
            .filter(tree=tree, id__in=ids_by_type[SearchEntityType.CITATION])
        )
        for cite in c_qs:
            if not can_see_private:
                cite.visible_event_links = [
                    ec for ec in cite.visible_event_links
                    if not (ec.event.is_family_event and _single_family_is_hidden(ec.event.family_id, settings.TREES_DB_LABEL))
                ]
            citations_map[cite.id] = cite

    places_map: dict[int, Place] = {}
    if ids_by_type[SearchEntityType.PLACE]:
        pl_event_vis = person_visibility_q(user, tree, prefix='event_set__person__', nullable_person=True)
        pl_qs = (
            Place.objects.filter(tree=tree, id__in=ids_by_type[SearchEntityType.PLACE])
            .annotate(event_count=Count('event_set', filter=pl_event_vis, distinct=True))
        )
        places_map = {pl.id: pl for pl in pl_qs}

    sources_map: dict[int, Source] = {}
    if ids_by_type[SearchEntityType.SOURCE]:
        s_qs = (
            Source.objects.select_related('source_type')
            .filter(tree=tree, id__in=ids_by_type[SearchEntityType.SOURCE])
            .annotate(citation_count=Count('citation_set', distinct=True))
        )
        sources_map = {s.id: s for s in s_qs}

    pages_map: dict[int, Page] = {}
    if ids_by_type[SearchEntityType.PAGE] and website is not None:
        pg_qs = Page.objects.select_related('website', 'tree').filter(
            website=website,
            id__in=ids_by_type[SearchEntityType.PAGE],
        )
        for pg in pg_qs:
            if not is_manager and pg.visibility != Visibility.PUBLIC:
                continue
            if can_view_page(user, pg, website=website):
                pages_map[pg.id] = pg

    tags_map: dict[int, Tag] = {}
    if ids_by_type[SearchEntityType.TAG]:
        tm_vis_q = person_visibility_q(user, tree, prefix='tag_membership_set__person__')
        t_qs = (
            Tag.objects.select_related('group')
            .filter(tree=tree, id__in=ids_by_type[SearchEntityType.TAG])
            .annotate(member_count=Count('tag_membership_set', filter=tm_vis_q, distinct=True))
        )
        tags_map = {tg.id: tg for tg in t_qs}

    hydrated: list[dict[str, Any]] = []
    for doc in docs:
        etype = doc.entity_type
        if etype == SearchEntityType.PERSON:
            person = people_map.get(doc.object_id)
            if not person:
                continue
            hydrated.append({
                'entity_type': etype,
                'type_label': ENTITY_SINGULAR_LABELS[etype],
                'object': person,
                'url': person.get_absolute_url(),
                'title_html': highlight_text(_person_full_name(person), positive_terms),
                'subtitle_html': highlight_text(doc.subtitle, positive_terms) if doc.subtitle else '',
                'snippet_html': '',
                'is_private': person.visibility == Visibility.PRIVATE,
            })

        elif etype == SearchEntityType.CITATION:
            cite = citations_map.get(doc.object_id)
            if not cite:
                continue
            # Pick best-matching transcription so the user sees which language matched
            best_snippet = ''
            matched_langs: list[str] = []
            best_score = -1
            for tr in cite.transcriptions:
                plain = html_to_plain_text(tr.body_html)
                if not plain:
                    continue
                spans = _find_match_spans(plain, positive_terms)
                if spans:
                    lang_lbl = f'{tr.language.name} ({tr.transcription_type.name})'
                    if lang_lbl not in matched_langs:
                        matched_langs.append(lang_lbl)
                    if len(spans) > best_score:
                        best_score = len(spans)
                        best_snippet = extract_snippet(plain, positive_terms, max_len=250)
            if not best_snippet and doc.body:
                best_snippet = extract_snippet(doc.body, positive_terms, max_len=250)

            linked_people: list[Person] = []
            seen_pids: set[int] = set()
            for pc in cite.visible_person_links:
                if pc.person_id not in seen_pids:
                    seen_pids.add(pc.person_id)
                    linked_people.append(pc.person)
            for ec in cite.visible_event_links:
                if ec.event and ec.event.person_id and ec.event.person_id not in seen_pids:
                    seen_pids.add(ec.event.person_id)
                    linked_people.append(ec.event.person)

            hydrated.append({
                'entity_type': etype,
                'type_label': ENTITY_SINGULAR_LABELS[etype],
                'object': cite,
                'url': cite.get_absolute_url(),
                'title_html': highlight_text(cite.display_title, positive_terms),
                'locator_html': highlight_text(cite.locator, positive_terms) if cite.locator else '',
                'source_name_html': highlight_text(cite.source.name, positive_terms),
                'snippet_html': best_snippet,
                'matched_langs': matched_langs,
                'languages': [tr.language.short_name for tr in cite.transcriptions],
                'image_count': len(cite.images),
                'linked_people': linked_people[:5],
                'extra_people_count': max(0, len(linked_people) - 5),
                'is_private': doc.visibility == Visibility.PRIVATE,
            })

        elif etype == SearchEntityType.EVENT:
            ev = events_map.get(doc.object_id)
            if not ev:
                continue
            snippet = extract_snippet(ev.description, positive_terms, max_len=220) if ev.description else ''
            hydrated.append({
                'entity_type': etype,
                'type_label': ENTITY_SINGULAR_LABELS[etype],
                'object': ev,
                'url': ev.get_absolute_url(),
                'title_html': highlight_text(ev.event_type.name, positive_terms),
                'location_html': highlight_text(ev.location, positive_terms) if ev.location else '',
                'date_html': highlight_text(ev.date_text, positive_terms) if ev.date_text else '',
                'snippet_html': snippet,
                'is_private': doc.visibility == Visibility.PRIVATE,
            })

        elif etype == SearchEntityType.PLACE:
            pl = places_map.get(doc.object_id)
            if not pl:
                continue
            hierarchy = _join_nonempty([pl.county, pl.region, pl.country])
            snippet = extract_snippet(pl.notes, positive_terms, max_len=200) if pl.notes else ''
            hydrated.append({
                'entity_type': etype,
                'type_label': ENTITY_SINGULAR_LABELS[etype],
                'object': pl,
                'url': pl.get_absolute_url(),
                'title_html': highlight_text(pl.name, positive_terms),
                'subtitle_html': highlight_text(hierarchy, positive_terms) if hierarchy else '',
                'snippet_html': snippet,
                'is_private': doc.visibility == Visibility.PRIVATE,
            })

        elif etype == SearchEntityType.SOURCE:
            src = sources_map.get(doc.object_id)
            if not src:
                continue
            meta = _join_nonempty([src.source_type.name, src.author, src.repository, src.location, src.date_text])
            raw_desc = ' '.join(p for p in (src.description, src.notes) if p)
            snippet = extract_snippet(raw_desc, positive_terms, max_len=220) if raw_desc else ''
            hydrated.append({
                'entity_type': etype,
                'type_label': ENTITY_SINGULAR_LABELS[etype],
                'object': src,
                'url': src.get_absolute_url(),
                'title_html': highlight_text(src.name, positive_terms),
                'subtitle_html': highlight_text(meta, positive_terms) if meta else '',
                'snippet_html': snippet,
                'is_private': False,
            })

        elif etype == SearchEntityType.PAGE:
            pg = pages_map.get(doc.object_id)
            if not pg:
                continue
            snippet = extract_snippet(doc.body or pg.summary, positive_terms, max_len=240)
            hydrated.append({
                'entity_type': etype,
                'type_label': ENTITY_SINGULAR_LABELS[etype],
                'object': pg,
                'url': pg.get_absolute_url(),
                'title_html': highlight_text(pg.title, positive_terms),
                'subtitle_html': highlight_text(pg.summary, positive_terms) if pg.summary else '',
                'snippet_html': snippet,
                'is_private': pg.visibility != Visibility.PUBLIC,
                'visibility_label': pg.visibility_label,
            })

        elif etype == SearchEntityType.TAG:
            tg = tags_map.get(doc.object_id)
            if not tg:
                continue
            hydrated.append({
                'entity_type': etype,
                'type_label': ENTITY_SINGULAR_LABELS[etype],
                'object': tg,
                'url': tg.get_absolute_url(),
                'title_html': highlight_text(tg.display_label, positive_terms),
                'subtitle_html': highlight_text(tg.group.name, positive_terms) if tg.group_id else '',
                'snippet_html': '',
                'is_private': doc.visibility == Visibility.PRIVATE,
            })

    return hydrated


def execute_tree_search(
    tree: Tree,
    user: Any,
    raw_query: str,
    *,
    website: Website | None = None,
    entity_type: str = 'all',
    year_from: int | None = None,
    year_to: int | None = None,
    language: str = '',
    sort: str = 'relevance',
    page: int = 1,
    per_page: int = 25,
    using: str | None = None,
) -> dict[str, Any]:
    """Run a full-text search across all indexed content in `tree` (and `website` pages)."""
    alias = using or settings.TREES_DB_LABEL
    can_see_private = can_view_private_people(user, tree)
    is_manager = can_manage_site(user, website)

    valid_types = {'all', *SearchEntityType.values}
    active_type = entity_type if entity_type in valid_types else 'all'
    valid_sorts = {'relevance', 'date_asc', 'date_desc', 'title'}
    active_sort = sort if sort in valid_sorts else 'relevance'

    parsed = parse_search_query(raw_query)

    # Check which categories exist in this tree/site (e.g., hide Stories tab if 0 visible pages)
    base_scope_q = _build_base_doc_scope_q(
        tree, user, website, can_see_private=can_see_private, is_manager=is_manager
    )
    all_scope_qs = SearchDocument.objects.using(alias).filter(base_scope_q)

    # If the tree has real records but 0 SearchDocuments (e.g., upgraded DB before first reindex),
    # trigger a one-time automatic build so search works immediately.
    if not all_scope_qs.exists():
        if Person.objects.using(alias).filter(tree_id=tree.id).exists() or Citation.objects.using(alias).filter(tree_id=tree.id).exists():
            rebuild_search_index(tree=tree, using=alias)
            if website is not None and Page.objects.using(alias).filter(website_id=website.id).exists():
                for pg in Page.objects.using(alias).filter(website_id=website.id):
                    index_page(pg.id, using=alias)

    index_totals = dict(
        all_scope_qs.values_list('entity_type').annotate(c=Count('id'))
    )

    # Available transcription languages in this tree for the filter dropdown
    lang_rows = (
        Transcription.objects.using(alias)
        .filter(citation__tree_id=tree.id)
        .values_list('language__code', 'language__name')
        .distinct()
        .order_by('language__sort_order', 'language__name')
    )
    available_languages = [{'code': c, 'name': n} for c, n in lang_rows if c]

    type_counts: dict[str, int] = {t: 0 for t in ENTITY_TAB_ORDER}
    total_count = 0
    results: list[dict[str, Any]] = []
    page_obj = None

    if parsed.has_query:
        filtered_base = _apply_optional_filters(
            all_scope_qs,
            year_from=year_from,
            year_to=year_to,
            language=language,
        )
        matched_ids, rank_map = _query_matching_ids_and_ranks(parsed, filtered_base, using=alias)

        if matched_ids:
            # Compute counts per category across all matching docs
            for et, cnt in (
                SearchDocument.objects.using(alias)
                .filter(id__in=matched_ids)
                .values_list('entity_type')
                .annotate(c=Count('id'))
            ):
                type_counts[et] = cnt
            total_count = sum(type_counts.values())

            docs_qs = SearchDocument.objects.using(alias).filter(id__in=matched_ids)
            if active_type != 'all':
                docs_qs = docs_qs.filter(entity_type=active_type)

            if active_sort == 'date_asc':
                docs_list = list(docs_qs.order_by(OB('sort_date'), OB('year_min'), 'title'))
            elif active_sort == 'date_desc':
                docs_list = list(docs_qs.order_by(OB('-sort_date'), OB('-year_max'), 'title'))
            elif active_sort == 'title':
                docs_list = list(docs_qs.order_by('title', 'id'))
            else:
                docs_list = list(docs_qs)
                docs_list.sort(key=lambda d: (rank_map.get(d.id, 0.0), d.title.lower()))

            paginator = Paginator(docs_list, per_page)
            page_obj = paginator.get_page(page)
            results = _hydrate_results(
                list(page_obj.object_list),
                tree=tree,
                user=user,
                website=website,
                can_see_private=can_see_private,
                is_manager=is_manager,
                positive_terms=parsed.positive_terms,
            )

    tabs = [
        {
            'key': 'all',
            'label': ENTITY_LABELS['all'],
            'count': total_count,
            'active': active_type == 'all',
        }
    ]
    for et in ENTITY_TAB_ORDER:
        # Omit Stories tab on sites that have zero visible pages; keep all other tabs if indexed or active
        if et == SearchEntityType.PAGE and index_totals.get(et, 0) == 0 and active_type != et:
            continue
        if index_totals.get(et, 0) == 0 and type_counts.get(et, 0) == 0 and active_type != et:
            continue
        tabs.append({
            'key': et,
            'label': ENTITY_LABELS[et],
            'count': type_counts.get(et, 0),
            'active': active_type == et,
        })

    return {
        'query': parsed.raw,
        'parsed': parsed,
        'query_too_short': parsed.too_short,
        'active_type': active_type,
        'active_sort': active_sort,
        'year_from': year_from,
        'year_to': year_to,
        'language': language,
        'available_languages': available_languages,
        'tabs': tabs,
        'type_counts': type_counts,
        'total_count': total_count,
        'filtered_count': page_obj.paginator.count if page_obj is not None else 0,
        'index_totals': index_totals,
        'index_total_all': sum(index_totals.values()),
        'results': results,
        'page_obj': page_obj,
    }


def execute_quick_suggest(
    tree: Tree,
    user: Any,
    raw_query: str,
    *,
    website: Website | None = None,
    limit: int = 8,
    using: str | None = None,
) -> dict[str, Any]:
    """Fast, lightweight JSON suggestions for the navbar quick-search dropdown."""
    alias = using or settings.TREES_DB_LABEL
    parsed = parse_search_query(raw_query)
    if not parsed.has_query:
        return {'query': parsed.raw, 'total': 0, 'items': []}

    data = execute_tree_search(
        tree,
        user,
        raw_query,
        website=website,
        entity_type='all',
        sort='relevance',
        page=1,
        per_page=max(limit * 4, 32),
        using=alias,
    )

    # Diversify quick-jump suggestions: cap any single category to at most 3 slots in pass 1,
    # then fill any remaining slots by BM25 relevance order.
    selected: list[dict[str, Any]] = []
    overflow: list[dict[str, Any]] = []
    per_type_seen: dict[str, int] = defaultdict(int)
    for res in data['results']:
        et = res['entity_type']
        if per_type_seen[et] < 3 and len(selected) < limit:
            selected.append(res)
            per_type_seen[et] += 1
        else:
            overflow.append(res)
    if len(selected) < limit and overflow:
        selected.extend(overflow[: limit - len(selected)])

    items = []
    for res in selected:
        etype = res['entity_type']
        obj = res['object']
        if etype == SearchEntityType.PERSON:
            title = _person_full_name(obj)
            meta = obj.year_range if obj.year_range and obj.year_range != '?-?' else ''
        elif etype == SearchEntityType.CITATION:
            title = obj.display_title
            meta = _join_nonempty([obj.locator, obj.date_text, obj.source.name if obj.source.name != obj.display_title else ''])
        elif etype == SearchEntityType.EVENT:
            subj = _person_full_name(obj.person) if obj.person_id else ''
            title = _join_nonempty([obj.event_type.name, subj], sep=' — ')
            meta = _join_nonempty([obj.date_text, obj.location])
        elif etype == SearchEntityType.PLACE:
            title = obj.name
            meta = _join_nonempty([obj.region, obj.country])
        elif etype == SearchEntityType.SOURCE:
            title = obj.name
            meta = obj.source_type.name
        elif etype == SearchEntityType.PAGE:
            title = obj.title
            meta = obj.summary[:90] if obj.summary else ''
        elif etype == SearchEntityType.TAG:
            title = obj.display_label
            meta = obj.group.name if obj.group_id else ''
        else:
            title = str(obj)
            meta = ''

        items.append({
            'type': etype,
            'type_label': str(res['type_label']),
            'title': title,
            'meta': meta,
            'url': res['url'],
        })

    return {
        'query': parsed.raw,
        'total': data['total_count'],
        'search_url': f'{reverse("trees:tree.search", args=[tree.slug])}',
        'items': items,
    }
