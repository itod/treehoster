"""Opt-in modular importer for XML citation transcriptions and companion scan images.

Kept decoupled from the core GEDCOM importer so TreeHoster's core GEDCOM pipeline
remains clean and reusable without any archive-specific assumptions.
"""

from dataclasses import dataclass, field
import datetime
import logging
import os
from pathlib import Path
import re
import unicodedata
from xml.etree import ElementTree as ET

from django.core.files import File
from django.db import transaction

from trees.models import (
    Citation,
    CitationImage,
    CitationRole,
    Event,
    EventCitation,
    EventType,
    FamilyMembership,
    Language,
    Person,
    PersonCitation,
    Source,
    SourceType,
    Transcription,
    TranscriptionType,
)
from trees.sanitizer import sanitize_transcription_html
from treehoster.utils import normalize_date_text, trees_format_date, trees_parse_date

log = logging.getLogger(__name__)

XML_LANG_ATTR = '{http://www.w3.org/XML/1998/namespace}lang'

IMAGE_EXTENSIONS = ('.jpg', '.jpeg', '.png', '.webp')

# Longest prefixes first so e.g. GreatGrandAunt matches before Aunt.
RELATIONSHIP_PREFIXES = (
    'GreatGrandAunt',
    'GreatGrandUncle',
    'GrandAunt',
    'GrandUncle',
    'GreatAunt',
    'GreatUncle',
    'HalfBrother',
    'HalfSister',
    'StepFather',
    'StepMother',
    'Aunt',
    'Uncle',
    'Cousin',
    'Brother',
    'Sister',
    'Nephew',
    'Niece',
)

EVENT_TYPE_ALIASES = {
    'birth': 'birth',
    'geburt': 'birth',
    'baptism': 'baptism',
    'christening': 'baptism',
    'taufe': 'baptism',
    'confirmation': 'confirmation',
    'konfirmation': 'confirmation',
    'marriage': 'marriage',
    'wedding': 'marriage',
    'trauung': 'marriage',
    'bann': 'marriage',
    'banns': 'marriage',
    'aufgebot': 'marriage',
    'verkundigung': 'marriage',
    'verkuendigung': 'marriage',
    'divorce': 'divorce',
    'death': 'death',
    'tod': 'death',
    'burial': 'burial',
    'begrabnis': 'burial',
    'begraebnis': 'burial',
    'residence': 'residence',
    'census': 'residence',
    'occupation': 'occupation',
    'arrival': 'arrival',
    'immigration': 'arrival',
    'departure': 'departure',
    'emigration': 'departure',
}


@dataclass
class ParsedCitationFilename:
    stem: str
    year: int | None
    surname: str
    given_name: str
    relationship_prefix: str
    event_type_code: str | None
    location: str


@dataclass
class ParsedTranscriptionBlock:
    language_code: str
    transcription_type_code: str
    body_html: str


@dataclass
class ParsedCitationXML:
    source_title: str
    page: str
    archion_bild: str
    reference_url: str
    notes: str
    slide: str = ''
    date_text: str = ''
    transcriptions: list[ParsedTranscriptionBlock] = field(default_factory=list)


@dataclass
class ImportReport:
    dry_run: bool = False
    files_seen: int = 0
    files_imported: int = 0
    sources_created: int = 0
    citations_created: int = 0
    citations_updated: int = 0
    transcriptions_created: int = 0
    transcriptions_updated: int = 0
    images_added: int = 0
    images_skipped: int = 0
    event_links_created: int = 0
    person_links_created: int = 0
    unmatched_files: list[str] = field(default_factory=list)
    ambiguous_files: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _normalize_text(value):
    if not value:
        return ''
    text = value.replace('ß', 'ss').replace('ẞ', 'ss')
    text = unicodedata.normalize('NFKD', text)
    text = ''.join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r'[^a-z0-9]', '', text.lower())


def _normalize_surname_variant(norm_value):
    val = re.sub(r'y$', 'i', norm_value)
    # Fold German ASCII umlaut digraphs (ae/oe/ue) so e.g. Suess matches Süß (suss)
    val = val.replace('ae', 'a').replace('oe', 'o').replace('ue', 'u')
    return val


def _is_edit_distance_one(a, b):
    if abs(len(a) - len(b)) > 1:
        return False
    if a == b:
        return True
    if len(a) == len(b):
        return sum(ch1 != ch2 for ch1, ch2 in zip(a, b)) == 1
    shorter, longer = (a, b) if len(a) < len(b) else (b, a)
    i = j = diffs = 0
    while i < len(shorter) and j < len(longer):
        if shorter[i] != longer[j]:
            diffs += 1
            if diffs > 1:
                return False
            j += 1
        else:
            i += 1
            j += 1
    return True


def _split_camel_case(value):
    if not value:
        return []
    return [tok for tok in re.findall(r'[A-ZÄÖÜ][a-zäöüß]*|[0-9]+|[a-zäöüß]+', value) if tok]


def _strip_relationship_prefix(given_token):
    for prefix in RELATIONSHIP_PREFIXES:
        if given_token.startswith(prefix) and len(given_token) > len(prefix):
            rest = given_token[len(prefix):]
            if rest[0].isupper():
                return prefix, rest
    return '', given_token


def _strip_generational_suffix(given_token):
    for suffix in ('Sr', 'Jr'):
        if given_token.endswith(suffix) and len(given_token) > len(suffix):
            head = given_token[:-len(suffix)]
            if head[-1].islower():
                return head
    return given_token


def _resolve_event_type_token(token):
    norm_tok = _normalize_text(token)
    if norm_tok in EVENT_TYPE_ALIASES:
        return EVENT_TYPE_ALIASES[norm_tok]
    stripped = re.sub(r'^\d+(?:st|nd|rd|th)', '', norm_tok)
    return EVENT_TYPE_ALIASES.get(stripped)


def parse_citation_filename(stem):
    """Parse underscore-delimited citation filenames like:
    - 1870_Miller_JohannFriedrich_Baptism_Berlin
    - 1868_Weber_AuntAnnaMaria_Marriage_Munich
    """
    parts = [p for p in stem.split('_') if p]
    year = None
    surname = ''
    given_raw = ''
    event_type_code = None
    location = ''

    idx = 0
    if parts and re.fullmatch(r'\d{4}', parts[0]):
        year = int(parts[0])
        idx = 1

    remaining = parts[idx:]
    event_idx = None
    for i, token in enumerate(remaining):
        resolved = _resolve_event_type_token(token)
        if resolved:
            event_idx = i
            event_type_code = resolved
            break

    if event_idx is not None:
        before = remaining[:event_idx]
        after = remaining[event_idx + 1:]
        if len(before) >= 1:
            surname = before[0]
        if len(before) >= 2:
            given_raw = ''.join(before[1:])
        if after:
            location = ' '.join(after)
    else:
        if len(remaining) >= 1:
            surname = remaining[0]
        if len(remaining) >= 2:
            given_raw = remaining[1]
        if len(remaining) >= 3:
            location = ' '.join(remaining[2:])

    rel_prefix, given_clean = _strip_relationship_prefix(given_raw)
    given_clean = _strip_generational_suffix(given_clean)
    return ParsedCitationFilename(
        stem=stem,
        year=year,
        surname=surname,
        given_name=given_clean,
        relationship_prefix=rel_prefix,
        event_type_code=event_type_code,
        location=location,
    )


def _extract_inner_html(element):
    chunks = []
    if element.text:
        chunks.append(element.text)
    for child in element:
        chunks.append(ET.tostring(child, encoding='unicode', method='html'))
    return ''.join(chunks).strip()


def _get_lang_attr(element):
    return (element.attrib.get('lang') or element.attrib.get(XML_LANG_ATTR) or '').strip().lower()


def _child_text(parent, tag_name):
    if parent is None:
        return ''
    el = parent.find(tag_name)
    if el is None or el.text is None:
        return ''
    return el.text.strip()


def _has_visible_content(html_str):
    """Return True if sanitized HTML has non-whitespace text or embedded images."""
    if not html_str:
        return False
    if re.search(r'<img\b', html_str, flags=re.IGNORECASE):
        return True
    text_only = re.sub(r'<[^>]+>', '', html_str)
    text_only = re.sub(r'&nbsp;|&#160;', ' ', text_only, flags=re.IGNORECASE)
    return bool(text_only.strip())


def _extract_note_and_url(root, source_el):
    """Extract notes text and optional fallback URL from <notes>/<note> elements."""
    note_el = None
    for parent in (source_el, root):
        if parent is None:
            continue
        for tag_name in ('notes', 'note'):
            candidate = parent.find(tag_name)
            if candidate is not None:
                inner_text = ''.join(candidate.itertext()).strip()
                has_link = candidate.find('.//a') is not None or candidate.find('.//url') is not None
                if inner_text or has_link:
                    note_el = candidate
                    break
        if note_el is not None:
            break

    if note_el is None:
        return '', ''

    # Check if <note> contains only a URL (bare text, <url>...</url>, or single <a href="...">)
    url_child = note_el.find('.//url')
    if url_child is not None and (url_child.text or '').strip():
        return '', url_child.text.strip()

    links = note_el.findall('.//a')
    full_text = ' '.join(''.join(note_el.itertext()).split()).strip()
    if len(links) == 1 and links[0].attrib.get('href', '').strip().startswith(('http://', 'https://')):
        href = links[0].attrib['href'].strip()
        link_text = ' '.join(''.join(links[0].itertext()).split()).strip()
        if not full_text or full_text == link_text:
            return '', href

    if re.fullmatch(r'https?://\S+', full_text):
        return '', full_text

    return full_text, ''


def parse_citation_xml(xml_path):
    """Parse a citation archive XML file and extract source metadata + HTML transcriptions."""
    tree = ET.parse(xml_path)
    root = tree.getroot()

    source_el = root.find('source')
    source_title = _child_text(source_el, 'title')
    page = _child_text(source_el, 'page')
    slide = _child_text(source_el, 'slide')
    archion_bild = _child_text(source_el, 'archion-bild')
    reference_url = (
        _child_text(source_el, 'url')
        or _child_text(source_el, 'permalink')
        or _child_text(root, 'url')
        or _child_text(root, 'permalink')
    )
    notes, note_url = _extract_note_and_url(root, source_el)
    if not reference_url and note_url:
        reference_url = note_url
    date_text = _child_text(source_el, 'date') or _child_text(root, 'date')

    bodies_el = root.find('bodies')
    body_elements = bodies_el.findall('body') if bodies_el is not None else root.findall('body')

    raw_blocks = []
    for body_el in body_elements:
        lang = _get_lang_attr(body_el)
        explicit_type = (body_el.attrib.get('type') or '').strip().lower()

        # Unwrap single outer <div lang="..."> container while preserving inner HTML & tail text
        children = list(body_el)
        if len(children) == 1 and children[0].tag.lower() == 'div' and not (body_el.text or '').strip():
            div_el = children[0]
            lang = _get_lang_attr(div_el) or lang
            inner_html = _extract_inner_html(div_el)
        else:
            inner_html = _extract_inner_html(body_el)

        cleaned_html = sanitize_transcription_html(inner_html).strip()
        if not _has_visible_content(cleaned_html):
            continue

        raw_blocks.append((lang or 'de', explicit_type, cleaned_html))

    # Fallback: if no <body> tags exist, look for direct <div lang="..."> containers
    if not raw_blocks:
        for div_el in root.findall('.//div'):
            lang = _get_lang_attr(div_el)
            if not lang:
                continue
            cleaned_html = sanitize_transcription_html(_extract_inner_html(div_el)).strip()
            if _has_visible_content(cleaned_html):
                raw_blocks.append((lang, '', cleaned_html))

    # Determine original vs translation
    has_de = any(lang == 'de' for lang, _, _ in raw_blocks)
    transcriptions = []
    for idx, (lang, explicit_type, cleaned_html) in enumerate(raw_blocks):
        if explicit_type in ('original', 'translation', 'abstract'):
            t_type = explicit_type
        elif has_de and lang == 'de':
            t_type = 'original'
        elif has_de and lang != 'de':
            t_type = 'translation'
        else:
            t_type = 'original' if idx == 0 else 'translation'
        transcriptions.append(
            ParsedTranscriptionBlock(
                language_code=lang,
                transcription_type_code=t_type,
                body_html=cleaned_html,
            )
        )

    return ParsedCitationXML(
        source_title=source_title,
        page=page,
        archion_bild=archion_bild,
        reference_url=reference_url,
        notes=notes,
        slide=slide,
        date_text=date_text,
        transcriptions=transcriptions,
    )


def resolve_citation_date(parsed_xml, parsed_name, matched_event):
    """Resolve (date, date_text, is_explicit) using a 3-tier priority cascade:
    1. Explicit XML <date>
    2. Matched Event date / date_text
    3. Filename YYYY fallback
    """
    if parsed_xml.date_text:
        clean_text = normalize_date_text(parsed_xml.date_text)
        parsed_dt = trees_parse_date(clean_text)
        if isinstance(parsed_dt, datetime.datetime):
            parsed_dt = parsed_dt.date()
        return parsed_dt, clean_text, True

    if matched_event is not None and (matched_event.date or matched_event.date_text):
        evt_date = matched_event.date
        evt_text = normalize_date_text(matched_event.date_text) if matched_event.date_text else (trees_format_date(evt_date) if evt_date else '')
        return evt_date, evt_text, False

    if parsed_name.year is not None:
        return datetime.date(parsed_name.year, 1, 1), str(parsed_name.year), False

    return None, '', False


def infer_source_type_code(parsed_xml):
    title_low = (parsed_xml.source_title or '').lower()
    if parsed_xml.archion_bild or any(
        kw in title_low
        for kw in (
            'taufen', 'taufregister', 'trauungen', 'trauungsregister',
            'begräbnis', 'begrabnis', 'bestattungen', 'konfirm', 'kirchenbuch',
            'church', 'parish', 'baptism', 'registres paroissiaux', 'paroisse',
            'protestantische gemeinde', 'baptêmes', 'baptemes', 'sépultures', 'sepultures',
        )
    ):
        return 'church_register'
    if 'census' in title_low:
        return 'census'
    if any(kw in title_low for kw in ('military', 'draft', 'regiment', 'muster')):
        return 'military'
    if any(kw in title_low for kw in ('passenger', 'ship', 'immigration', 'emigration', 'manifest', 'arrival')):
        return 'immigration'
    if any(kw in title_low for kw in ('newspaper', 'obituary', 'gazette', 'times', 'journal')):
        return 'newspaper'
    if any(
        kw in title_low
        for kw in (
            'birth', 'death', 'marriage', 'vital', 'certificate', 'standesamt',
            'geburtsregister', 'heiratsregister', 'sterberegister', 'aufgebotsregister',
            'familienstand', 'état civil', 'etat civil', 'naissances', 'mariages', 'décès', 'deces',
        )
    ):
        return 'vital_record'
    if any(kw in title_low for kw in ('deed', 'land', 'property', 'probate', 'will')):
        return 'land'
    return 'other'


def build_locator(parsed_xml):
    parts = []
    if parsed_xml.page:
        page_val = parsed_xml.page
        parts.append(page_val if page_val.lower().startswith(('p.', 'page', 'fol')) else f'p. {page_val}')
    if parsed_xml.slide:
        slide_val = parsed_xml.slide
        parts.append(slide_val if slide_val.lower().startswith('slide') else f'Slide {slide_val}')
    if parsed_xml.archion_bild:
        parts.append(f'Bild {parsed_xml.archion_bild}')
    return ', '.join(parts)


def _score_person(person, parsed):
    """Score how well a Person matches parsed surname + given_name (higher is better; 0 = no match)."""
    target_sur = _normalize_text(parsed.surname)
    target_giv = _normalize_text(parsed.given_name)
    pers_sur = _normalize_text(person.family_name)
    pers_giv = _normalize_text(person.given_name)

    if not target_sur or not pers_sur:
        return 0

    sur_score = 0
    pers_sur_var = _normalize_surname_variant(pers_sur)
    target_sur_var = _normalize_surname_variant(target_sur)
    if pers_sur == target_sur:
        sur_score = 30
    elif pers_sur_var == target_sur_var:
        sur_score = 28
    elif pers_sur.startswith(target_sur):
        sur_score = 22
    elif len(pers_sur_var) >= 6 and len(target_sur_var) >= 6 and _is_edit_distance_one(pers_sur_var, target_sur_var):
        sur_score = 18
    elif target_sur.startswith(pers_sur) and len(pers_sur) >= 4:
        sur_score = 15
    else:
        return 0

    if not target_giv:
        return sur_score

    if not pers_giv:
        return 0

    giv_score = 0
    if pers_giv == target_giv:
        giv_score = 40
    elif pers_giv.startswith(target_giv):
        giv_score = 30
    elif target_giv.startswith(pers_giv) and len(pers_giv) >= 3:
        giv_score = 22
    else:
        target_tokens = [_normalize_text(t) for t in _split_camel_case(parsed.given_name)]
        pers_tokens = [_normalize_text(t) for t in (person.given_name or '').split() if _normalize_text(t)]
        if target_tokens and all(
            any(pt == tt or pt.startswith(tt) for pt in pers_tokens)
            for tt in target_tokens
        ):
            giv_score = 20
        elif target_giv in pers_giv:
            giv_score = 15
        else:
            return 0

    return sur_score + giv_score


def match_event(tree, parsed, explicit_date=None):
    """Match a parsed citation filename to (Event | None, matched_people: list[Person], status: str).

    status is one of: 'matched', 'unmatched', 'ambiguous'.
    Optional `explicit_date` (from XML `<date>`) breaks ties among same-year events.
    """
    if not parsed.event_type_code:
        return None, [], 'unmatched'

    try:
        event_type = EventType.cached(parsed.event_type_code)
    except KeyError:
        return None, [], 'unmatched'

    scored_people = []
    for person in Person.objects.filter(tree=tree).only('id', 'tree_id', 'given_name', 'family_name'):
        score = _score_person(person, parsed)
        if score > 0:
            scored_people.append((score, person))

    if not scored_people:
        return None, [], 'unmatched'

    scored_people.sort(key=lambda item: item[0], reverse=True)
    person_scores = {p.id: score for score, p in scored_people}
    candidate_ids = list(person_scores.keys())

    if event_type.category == EventType.Category.FAMILY:
        events_qs = Event.objects.select_related('family').filter(
            tree=tree,
            event_type_code=parsed.event_type_code,
            family__family_membership_set__person_id__in=candidate_ids,
            family__family_membership_set__role_code__in=('father', 'mother'),
        ).distinct()
    else:
        events_qs = Event.objects.select_related('person').filter(
            tree=tree,
            event_type_code=parsed.event_type_code,
            person_id__in=candidate_ids,
        )

    events = list(events_qs)
    if parsed.year is not None:
        year_str = str(parsed.year)
        year_filtered = [
            evt for evt in events
            if (evt.date and evt.date.year == parsed.year)
            or (evt.date_text and year_str in evt.date_text)
        ]
        events = year_filtered

    if not events:
        return None, [], 'unmatched'

    loc_norm = _normalize_text(parsed.location)
    scored_events = []
    for evt in events:
        if evt.is_person_event:
            base_score = person_scores.get(evt.person_id, 0)
            evt_people = [evt.person]
        else:
            parent_mems = list(
                FamilyMembership.objects.select_related('person').filter(
                    family_id=evt.family_id,
                    role_code__in=('father', 'mother'),
                )
            )
            evt_people = [m.person for m in parent_mems]
            base_score = max((person_scores.get(m.person_id, 0) for m in parent_mems), default=0)

        loc_bonus = 0
        if loc_norm and evt.location and loc_norm in _normalize_text(evt.location):
            loc_bonus = 20

        date_bonus = 0
        if explicit_date is not None and evt.date is not None:
            if evt.date == explicit_date:
                date_bonus = 30
            elif evt.date.year == explicit_date.year and evt.date.month == explicit_date.month:
                date_bonus = 10

        scored_events.append((base_score + loc_bonus + date_bonus, evt, evt_people))

    scored_events.sort(key=lambda item: item[0], reverse=True)
    top_score = scored_events[0][0]
    top_matches = [item for item in scored_events if item[0] == top_score]

    if len(top_matches) > 1:
        return None, [], 'ambiguous'

    _, matched_event, matched_people = top_matches[0]
    return matched_event, matched_people, 'matched'


def find_companion_images(stem, img_dir):
    """Find companion scan image(s) matching `<stem>.<ext>` (or `<stem>_*.<ext>`)."""
    img_root = Path(img_dir)
    if not img_root.is_dir():
        return []

    exact = []
    prefixed = []
    stem_low = stem.lower()
    for entry in sorted(img_root.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_file():
            continue
        if entry.suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        entry_stem_low = entry.stem.lower()
        if entry_stem_low == stem_low:
            exact.append(entry)
        elif entry_stem_low.startswith(f'{stem_low}_') or entry_stem_low.startswith(f'{stem_low}-'):
            prefixed.append(entry)

    return exact + prefixed


def import_citation_archive(tree, xml_dir, img_dir=None, dry_run=False, only_matched=False, stdout=None):
    """Idempotently import XML citations and companion scan images into `tree`.

    Runs inside an atomic transaction; when `dry_run=True`, rolls back all DB
    changes and skips writing image files to MEDIA_ROOT. When `only_matched=True`,
    skips creating Source/Citation/Image records for XMLs whose subject does not
    match a person/event in `tree` (ideal for build-time pruned showcases).
    """
    xml_root = Path(xml_dir).expanduser()
    img_root = Path(img_dir).expanduser() if img_dir else xml_root

    if not xml_root.is_dir():
        raise FileNotFoundError(f'XML directory does not exist: {xml_root}')

    report = ImportReport(dry_run=dry_run)
    xml_files = sorted(
        (p for p in xml_root.iterdir() if p.is_file() and p.suffix.lower() == '.xml'),
        key=lambda p: p.name.lower(),
    )

    known_languages = {lang.code for lang in Language.all()}

    with transaction.atomic():
        for xml_path in xml_files:
            report.files_seen += 1
            stem = xml_path.stem

            try:
                parsed_xml = parse_citation_xml(xml_path)
            except Exception as ex:
                msg = f'{xml_path}: malformed XML ({ex})'
                report.errors.append(msg)
                log.warning(msg)
                continue

            explicit_dt = None
            if parsed_xml.date_text:
                parsed_dt = trees_parse_date(normalize_date_text(parsed_xml.date_text))
                if isinstance(parsed_dt, datetime.datetime):
                    parsed_dt = parsed_dt.date()
                explicit_dt = parsed_dt

            # Match Event first so `only_matched=True` skips unrelated branches cleanly
            # before creating any Source, Citation, or CitationImage files.
            parsed_name = parse_citation_filename(stem)
            matched_event, matched_people, status = match_event(tree, parsed_name, explicit_date=explicit_dt)
            if only_matched and status != 'matched':
                if status == 'ambiguous':
                    report.ambiguous_files.append(str(xml_path))
                else:
                    report.unmatched_files.append(str(xml_path))
                continue

            if not parsed_xml.source_title:
                msg = f'{xml_path}: missing <source><title>; using filename stem'
                report.warnings.append(msg)
                log.warning(msg)
                parsed_xml.source_title = stem

            # 1. Upsert Source
            source_type_code = infer_source_type_code(parsed_xml)
            inferred_repo = None
            if parsed_xml.archion_bild:
                inferred_repo = 'Archion'
            elif parsed_xml.reference_url and 'archives.bas-rhin.fr' in parsed_xml.reference_url.lower():
                inferred_repo = "Archives d'Alsace (Bas-Rhin)"
            source_defaults = {
                'source_type_code': source_type_code,
                'repository': inferred_repo,
            }
            source, source_created = Source.objects.get_or_create(
                tree=tree,
                name=parsed_xml.source_title,
                defaults=source_defaults,
            )
            if source_created:
                report.sources_created += 1
            elif inferred_repo and not source.repository:
                source.repository = inferred_repo
                source.save(update_fields=['repository', 'date_modified'])

            # 2. Resolve Citation date (inheriting from matched event if needed)
            cite_date, cite_date_text, is_explicit_date = resolve_citation_date(
                parsed_xml,
                parsed_name,
                matched_event if status == 'matched' else None,
            )

            # 3. Upsert Citation by (tree, external_key=stem)
            locator = build_locator(parsed_xml)
            citation_defaults = {
                'source': source,
                'label': parsed_xml.source_title,
                'locator': locator or None,
                'reference_url': parsed_xml.reference_url or None,
                'notes': parsed_xml.notes or None,
            }
            if is_explicit_date:
                citation_defaults['date'] = cite_date
                citation_defaults['date_text'] = cite_date_text or None

            citation, cite_created = Citation.objects.update_or_create(
                tree=tree,
                external_key=stem,
                defaults=citation_defaults,
            )
            if cite_created:
                report.citations_created += 1
                if not is_explicit_date and (cite_date or cite_date_text):
                    citation.date = cite_date
                    citation.date_text = cite_date_text or None
                    citation.save(update_fields=['date', 'date_text'])
            else:
                report.citations_updated += 1
                if not is_explicit_date:
                    update_fields = []
                    if citation.date is None and cite_date is not None:
                        citation.date = cite_date
                        update_fields.append('date')
                    if not citation.date_text and cite_date_text:
                        citation.date_text = cite_date_text
                        update_fields.append('date_text')
                    elif citation.date_text:
                        normalized = normalize_date_text(citation.date_text)
                        if normalized != citation.date_text:
                            citation.date_text = normalized
                            update_fields.append('date_text')
                    if update_fields:
                        citation.save(update_fields=update_fields)

            # 3. Upsert Transcriptions
            if not parsed_xml.transcriptions:
                msg = f'{xml_path}: no transcription bodies found'
                report.warnings.append(msg)
                log.warning(msg)

            for sort_idx, block in enumerate(parsed_xml.transcriptions):
                if block.language_code not in known_languages:
                    msg = f'{xml_path}: unrecognized language code "{block.language_code}"; skipping block'
                    report.warnings.append(msg)
                    log.warning(msg)
                    continue
                _, t_created = Transcription.objects.update_or_create(
                    citation=citation,
                    language_code=block.language_code,
                    transcription_type_code=block.transcription_type_code,
                    defaults={
                        'body_html': block.body_html,
                        'sort_order': sort_idx,
                    },
                )
                if t_created:
                    report.transcriptions_created += 1
                else:
                    report.transcriptions_updated += 1

            # 4. Attach companion scan image(s)
            image_paths = find_companion_images(stem, img_root)
            for img_idx, img_path in enumerate(image_paths):
                exists = CitationImage.objects.filter(
                    citation=citation,
                    original_filename=img_path.name,
                ).exists()
                if exists:
                    report.images_skipped += 1
                    continue
                if dry_run:
                    report.images_added += 1
                    continue
                img_obj = CitationImage(
                    citation=citation,
                    original_filename=img_path.name,
                    sort_order=img_idx,
                )
                storage = img_obj.image.storage
                target_rel = img_obj.image.field.generate_filename(img_obj, img_path.name)
                reuse_existing = False
                if storage.exists(target_rel):
                    src_bytes = img_path.read_bytes()
                    try:
                        with storage.open(target_rel, 'rb') as existing_fp:
                            if existing_fp.read() == src_bytes:
                                reuse_existing = True
                    except OSError:
                        reuse_existing = False
                    if not reuse_existing:
                        storage.delete(target_rel)
                if reuse_existing:
                    img_obj.image.name = target_rel
                    img_obj.save()
                else:
                    with open(img_path, 'rb') as fp:
                        img_obj.image.save(img_path.name, File(fp), save=True)
                report.images_added += 1

            # 6. Link EventCitation + PersonCitation
            if status == 'matched' and matched_event is not None:
                _, ec_created = EventCitation.objects.get_or_create(
                    event=matched_event,
                    citation=citation,
                )
                if ec_created:
                    report.event_links_created += 1

                for person in matched_people:
                    _, pc_created = PersonCitation.objects.get_or_create(
                        person=person,
                        citation=citation,
                        citation_role_code='subject',
                        defaults={'page_locator': locator or None},
                    )
                    if pc_created:
                        report.person_links_created += 1
            elif status == 'ambiguous':
                report.ambiguous_files.append(str(xml_path))
            else:
                report.unmatched_files.append(str(xml_path))

            report.files_imported += 1

        if dry_run:
            transaction.set_rollback(True)

    return report
