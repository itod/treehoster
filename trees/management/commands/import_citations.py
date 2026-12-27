"""Standard Django management command to import XML citations and companion scan images."""

from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from trees.importers.base import resolve_data_dir
from trees.importers.citation_archive import import_citation_archive
from trees.models import Tree


def _default_citations_dir(
    setting_name: str,
    subpath: tuple[str, ...],
    *,
    tree_slug: str | None = None,
) -> str | None:
    explicit = getattr(settings, setting_name, '') or ''
    if explicit:
        return explicit
    data_dir = resolve_data_dir()
    if data_dir is not None:
        if tree_slug:
            slug_candidate = data_dir.joinpath('citations', tree_slug, *subpath[1:])
            if slug_candidate.is_dir():
                return str(slug_candidate)
        candidate = data_dir.joinpath(*subpath)
        if candidate.is_dir():
            return str(candidate)
    return None


class Command(BaseCommand):
    help = 'Import XML citation transcriptions and companion scan images into a Tree.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--xml-dir',
            dest='xml_dir',
            default=None,
            help='Directory containing citation XML files (defaults to CITATIONS_XML_DIR or <TREEHOSTER_DATA_DIR>/citations/xml).',
        )
        parser.add_argument(
            '--img-dir',
            dest='img_dir',
            default=None,
            help='Directory containing companion scan images (defaults to CITATIONS_IMG_DIR, <TREEHOSTER_DATA_DIR>/citations/jpg, or --xml-dir).',
        )
        parser.add_argument(
            '--tree',
            dest='tree_name',
            default=None,
            help='Tree name to import into (defaults to the first tree in the database).',
        )
        parser.add_argument(
            '--tree-slug',
            dest='tree_slug',
            default=None,
            help='Optional per-tree folder slug under <TREEHOSTER_DATA_DIR>/citations/<tree_slug>/{xml,jpg}.',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            default=False,
            help='Run matching and parsing inside a rolled-back transaction without saving DB rows or copying images.',
        )

    def handle(self, *args, **options):
        explicit_xml_dir = options['xml_dir']
        tree_slug = (options.get('tree_slug') or '').strip() or None
        xml_dir = explicit_xml_dir or _default_citations_dir(
            'CITATIONS_XML_DIR',
            ('citations', 'xml'),
            tree_slug=tree_slug,
        )
        if not xml_dir:
            raise CommandError(
                'Specify --xml-dir, --tree-slug, set CITATIONS_XML_DIR in .env, or set TREEHOSTER_DATA_DIR.'
            )

        if options['img_dir']:
            img_dir = options['img_dir']
        elif explicit_xml_dir:
            img_dir = explicit_xml_dir
        else:
            img_dir = (
                _default_citations_dir(
                    'CITATIONS_IMG_DIR',
                    ('citations', 'jpg'),
                    tree_slug=tree_slug,
                )
                or xml_dir
            )
        tree_name = options['tree_name']
        dry_run = options['dry_run']

        if tree_name:
            try:
                tree = Tree.objects.get(name=tree_name)
            except Tree.DoesNotExist:
                raise CommandError(f'Tree not found: "{tree_name}"')
        else:
            tree = Tree.objects.first()
            if tree is None:
                raise CommandError('No Tree records exist in the database.')

        mode_label = 'DRY RUN' if dry_run else 'IMPORT'
        self.stdout.write(f'[{mode_label}] Tree: {tree.name} | XML dir: {xml_dir} | Image dir: {img_dir}')

        try:
            from trees.search import rebuild_search_index, suspend_search_indexing

            with suspend_search_indexing():
                report = import_citation_archive(
                    tree=tree,
                    xml_dir=Path(xml_dir),
                    img_dir=Path(img_dir),
                    dry_run=dry_run,
                    stdout=self.stdout,
                )
            if not dry_run:
                rebuild_search_index(tree=tree, stdout=self.stdout)
        except FileNotFoundError as ex:
            raise CommandError(str(ex))

        self.stdout.write(self.style.SUCCESS(
            f'Processed {report.files_imported}/{report.files_seen} XML files '
            f'({"rolled back" if dry_run else "committed"}):'
        ))
        self.stdout.write(
            f'  Sources created:        {report.sources_created}\n'
            f'  Citations created/upd:  {report.citations_created} / {report.citations_updated}\n'
            f'  Transcriptions new/upd: {report.transcriptions_created} / {report.transcriptions_updated}\n'
            f'  Images added/skipped:   {report.images_added} / {report.images_skipped}\n'
            f'  EventCitation links:    {report.event_links_created}\n'
            f'  PersonCitation links:   {report.person_links_created}'
        )

        if report.unmatched_files:
            self.stdout.write(self.style.WARNING(
                f'Unmatched files ({len(report.unmatched_files)}):'
            ))
            for name in report.unmatched_files:
                self.stdout.write(f'  - {name}')

        if report.ambiguous_files:
            self.stdout.write(self.style.WARNING(
                f'Ambiguous matches ({len(report.ambiguous_files)}):'
            ))
            for name in report.ambiguous_files:
                self.stdout.write(f'  - {name}')

        if report.warnings:
            self.stdout.write(self.style.WARNING(
                f'Warnings ({len(report.warnings)}):'
            ))
            for w in report.warnings:
                self.stdout.write(f'  - {w}')

        if report.errors:
            self.stdout.write(self.style.ERROR(
                f'Errors ({len(report.errors)}):'
            ))
            for err in report.errors:
                self.stdout.write(f'  - {err}')
