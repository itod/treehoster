"""Standard Django management command to idempotently seed Website & DomainEnum tables."""

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from trees.models import (
    CitationRole,
    ConfidenceLevel,
    EventType,
    EvidenceType,
    Gender,
    Language,
    RelationshipType,
    Role,
    SourceType,
    Status,
    TranscriptionType,
    TreeAccessRole,
    Website,
)


ENUM_SEEDS = (
    (
        Gender,
        (
            dict(code='unknown', short_name='U', name='Unknown', tafel_index_addend=0, sort_order=100),
            dict(code='male', short_name='M', name='Male', tafel_index_addend=0, sort_order=200),
            dict(code='female', short_name='F', name='Female', tafel_index_addend=1, sort_order=300),
        ),
    ),
    (
        Status,
        (
            dict(code='deceased', short_name='D', name='Deceased', sort_order=200),
            dict(code='living', short_name='L', name='Living', sort_order=300),
        ),
    ),
    (
        Role,
        (
            dict(code='self', short_name='S', name='Self', sort_order=100),
            dict(code='father', short_name='F', name='Father', sort_order=200),
            dict(code='mother', short_name='M', name='Mother', sort_order=300),
            dict(code='child', short_name='C', name='Child', sort_order=400),
        ),
    ),
    (
        RelationshipType,
        (
            dict(code='biological', short_name='bio', name='Biological', sort_order=100),
            dict(code='adopted', short_name='adp', name='Adopted', sort_order=200),
            dict(code='step', short_name='stp', name='Step', sort_order=300),
            dict(code='foster', short_name='fos', name='Foster', sort_order=400),
            dict(code='related', short_name='rel', name='Related', sort_order=500),
            dict(code='guardian', short_name='gua', name='Guardian', sort_order=600),
            dict(code='private', short_name='pri', name='Private', sort_order=700),
            dict(code='unknown', short_name='unk', name='Unknown', sort_order=800),
        ),
    ),
    (
        EventType,
        (
            dict(code='arrival', short_name='arr', name='Arrival', category=EventType.Category.PERSON, sort_order=100),
            dict(code='departure', short_name='dep', name='Departure', category=EventType.Category.PERSON, sort_order=200),
            dict(code='birth', short_name='bir', name='Birth', category=EventType.Category.PERSON, sort_order=300),
            dict(code='baptism', short_name='bap', name='Baptism', category=EventType.Category.PERSON, sort_order=400),
            dict(code='confirmation', short_name='con', name='Confirmation', category=EventType.Category.PERSON, sort_order=500),
            dict(code='marriage', short_name='mar', name='Marriage', category=EventType.Category.FAMILY, sort_order=600),
            dict(code='divorce', short_name='div', name='Divorce', category=EventType.Category.FAMILY, sort_order=700),
            dict(code='residence', short_name='res', name='Residence', category=EventType.Category.PERSON, sort_order=800),
            dict(code='occupation', short_name='occ', name='Occupation', category=EventType.Category.PERSON, sort_order=900),
            dict(code='death', short_name='dea', name='Death', category=EventType.Category.PERSON, sort_order=1000),
            dict(code='burial', short_name='bur', name='Burial', category=EventType.Category.PERSON, sort_order=1100),
        ),
    ),
    (
        SourceType,
        (
            dict(code='church_register', short_name='church', name='Church Register', sort_order=100),
            dict(code='vital_record', short_name='vital', name='Vital Record', sort_order=200),
            dict(code='census', short_name='census', name='Census', sort_order=300),
            dict(code='military', short_name='mil', name='Military', sort_order=400),
            dict(code='immigration', short_name='immig', name='Immigration', sort_order=500),
            dict(code='newspaper', short_name='news', name='Newspaper', sort_order=600),
            dict(code='land', short_name='land', name='Land / Property', sort_order=700),
            dict(code='other', short_name='other', name='Other', sort_order=800),
        ),
    ),
    (
        CitationRole,
        (
            dict(code='subject', short_name='subj', name='Primary Subject', sort_order=100),
            dict(code='parent', short_name='par', name='Parent Named', sort_order=200),
            dict(code='spouse', short_name='sp', name='Spouse Named', sort_order=300),
            dict(code='witness', short_name='wit', name='Witness', sort_order=400),
            dict(code='godparent', short_name='godp', name='Godparent / Sponsor', sort_order=500),
            dict(code='informant', short_name='inf', name='Informant', sort_order=600),
            dict(code='officiant', short_name='off', name='Officiant', sort_order=700),
            dict(code='mentioned', short_name='ment', name='Mentioned', sort_order=800),
        ),
    ),
    (
        EvidenceType,
        (
            dict(code='primary', short_name='pri', name='Primary', sort_order=100),
            dict(code='supporting', short_name='sup', name='Supporting', sort_order=200),
            dict(code='secondary', short_name='sec', name='Secondary', sort_order=300),
            dict(code='conflicting', short_name='cnf', name='Conflicting', sort_order=400),
        ),
    ),
    (
        ConfidenceLevel,
        (
            dict(code='high', short_name='H', name='High', sort_order=100),
            dict(code='medium', short_name='M', name='Medium', sort_order=200),
            dict(code='low', short_name='L', name='Low', sort_order=300),
        ),
    ),
    (
        Language,
        (
            dict(code='de', short_name='DE', name='German', sort_order=100),
            dict(code='en', short_name='EN', name='English', sort_order=200),
            dict(code='fr', short_name='FR', name='French', sort_order=300),
            dict(code='la', short_name='LA', name='Latin', sort_order=400),
            dict(code='nl', short_name='NL', name='Dutch', sort_order=500),
            dict(code='da', short_name='DA', name='Danish', sort_order=600),
            dict(code='sv', short_name='SV', name='Swedish', sort_order=700),
            dict(code='pl', short_name='PL', name='Polish', sort_order=800),
        ),
    ),
    (
        TranscriptionType,
        (
            dict(code='original', short_name='orig', name='Original', sort_order=100),
            dict(code='translation', short_name='trans', name='Translation', sort_order=200),
            dict(code='abstract', short_name='abst', name='Abstract', sort_order=300),
        ),
    ),
    (
        TreeAccessRole,
        (
            dict(code='viewer', short_name='V', name='Viewer', sort_order=100),
            dict(code='editor', short_name='E', name='Editor', sort_order=200),
        ),
    ),
)


def seed_domain_enums(using=None):
    """Idempotently seed the Website record and all DomainEnum lookup tables."""
    db_alias = using or settings.TREES_DB_LABEL
    created_total = 0

    with transaction.atomic(using=db_alias):
        _, site_created = Website.objects.using(db_alias).get_or_create(
            code='treehoster',
            defaults=dict(
                title='Tree Hoster',
                copyright='',
                head_html='',
                status=Website.Status.READY,
            ),
        )
        if site_created:
            created_total += 1

        for model_cls, rows in ENUM_SEEDS:
            for row in rows:
                defaults = {k: v for k, v in row.items() if k != 'code'}
                _, created = model_cls.objects.using(db_alias).update_or_create(
                    code=row['code'],
                    defaults=defaults,
                )
                if created:
                    created_total += 1
            model_cls._cache_tab = None

    return created_total


class Command(BaseCommand):
    help = 'Idempotently seed Website and all DomainEnum lookup tables.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--database',
            default=settings.TREES_DB_LABEL,
            help='Target database alias (defaults to settings.TREES_DB_LABEL).',
        )

    def handle(self, *args, **options):
        db_alias = options['database']
        created = seed_domain_enums(using=db_alias)
        self.stdout.write(
            self.style.SUCCESS(f'Seeded Website and DomainEnum tables on "{db_alias}" ({created} new rows).')
        )
