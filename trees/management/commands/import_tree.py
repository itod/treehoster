"""Standard Django management command to import one or more GEDCOM trees via the extensible plugin pipeline."""

from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.core.management.color import no_style
from django.db import connections

from trees.importers.base import GedcomImportJob
from trees.importers.gedcom import run_import_pipeline
from trees.models import RootScope, Visibility


VISIBILITY_CLI_MAP = {
    'public': Visibility.PUBLIC,
    'private': Visibility.PRIVATE,
    'unlisted': Visibility.UNLISTED,
}


class Command(BaseCommand):
    help = 'Import GEDCOM tree(s) using configured ImportPlugin extensions or explicit --gedcom/--owner flags.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--gedcom',
            dest='gedcom_path',
            default=None,
            help='Path to a standalone GEDCOM file to import (requires --owner).',
        )
        parser.add_argument(
            '--owner',
            dest='owner_username',
            default=None,
            help='Owner username for a standalone --gedcom import.',
        )
        parser.add_argument(
            '--tree-name',
            dest='tree_name',
            default=None,
            help='Optional override for the imported tree name.',
        )
        parser.add_argument(
            '--tree-slug',
            dest='tree_slug',
            default=None,
            help='Optional URL slug for the imported tree (defaults to slugified tree name).',
        )
        parser.add_argument(
            '--root-atid',
            dest='root_atid',
            default=None,
            help='GEDCOM individual ID (e.g. I123 or @I123@) for Tree.root_person.',
        )
        parser.add_argument(
            '--root-name',
            dest='root_name',
            default=None,
            help='Person name (e.g. "Jane Doe 1911") for Tree.root_person.',
        )
        parser.add_argument(
            '--root-scope',
            dest='root_scope',
            choices=[RootScope.ALL, RootScope.UPSTREAM, RootScope.DOWNSTREAM],
            default=RootScope.ALL,
            help='Subtree scope around root_person (all, upstream, downstream).',
        )
        parser.add_argument(
            '--prune-to-root',
            action='store_true',
            default=False,
            help='Physically delete people outside root_scope at import time.',
        )
        parser.add_argument(
            '--me-atid',
            dest='me_atid',
            default=None,
            help='GEDCOM individual ID for Tree.me_person (pass empty string "" to unset).',
        )
        parser.add_argument(
            '--visibility',
            dest='visibility',
            choices=['public', 'private', 'unlisted'],
            default=None,
            help='Tree visibility (public, private, unlisted).',
        )
        parser.add_argument(
            '--skip-site',
            action='store_true',
            default=False,
            help='Skip auto-running site/pages/menu import from plugins.',
        )
        parser.add_argument(
            '--data-dir',
            dest='data_dir',
            default=None,
            help='External data directory containing importer.py (overrides TREEHOSTER_DATA_DIR).',
        )
        parser.add_argument(
            '--plugin',
            dest='plugins',
            action='append',
            default=None,
            help='Importer plugin Python file path or dotted module path (repeatable).',
        )
        parser.add_argument(
            '--skip-citations',
            action='store_true',
            default=False,
            help='Pass skip_citations=True in ImportContext options (used by plugins that auto-import citations).',
        )
        parser.add_argument(
            '--no-lob',
            action='store_true',
            default=False,
            help='Skip generating Land of Birth (`lob::*`) tags.',
        )
        parser.add_argument(
            '--no-surname-origin',
            action='store_true',
            default=False,
            help='Skip generating Origin of Surname (`sur::*`) tags.',
        )
        parser.add_argument(
            '--verbose-people',
            action='store_true',
            default=False,
            help='Print each imported person name.',
        )

    def handle(self, *args, **options):
        jobs = None
        if options['gedcom_path']:
            if not options['owner_username']:
                raise CommandError('--owner is required when specifying --gedcom.')
            root_spec = options['root_atid'] or options['root_name'] or None
            vis = VISIBILITY_CLI_MAP.get(options['visibility']) if options['visibility'] else None
            jobs = [
                GedcomImportJob(
                    gedcom_path=Path(options['gedcom_path']),
                    owner_username=options['owner_username'],
                    tree_name=options['tree_name'],
                    tree_slug=options['tree_slug'],
                    visibility=vis,
                    root_person_spec=root_spec,
                    me_person_spec=options['me_atid'],
                    root_scope=options['root_scope'],
                    prune_to_root=options['prune_to_root'],
                )
            ]

        pipeline_options = {
            'skip_citations': options['skip_citations'],
            'skip_site': options['skip_site'],
            'no_lob': options['no_lob'],
            'no_surname_origin': options['no_surname_origin'],
            'verbose': options['verbose_people'],
        }

        try:
            trees = run_import_pipeline(
                jobs=jobs,
                data_dir=options['data_dir'],
                plugin_specs=options['plugins'],
                options=pipeline_options,
                stdout=self.stdout,
            )
        except (FileNotFoundError, ValueError) as ex:
            raise CommandError(str(ex))

        self._reset_sequences()
        self.stdout.write(self.style.SUCCESS(f'Import complete: {len(trees)} tree(s) imported.'))

    def _reset_sequences(self) -> None:
        db_alias = settings.TREES_DB_LABEL
        conn = connections[db_alias]
        models = list(apps.get_app_config('trees').get_models())
        statements = conn.ops.sequence_reset_sql(no_style(), models)
        if not statements:
            return
        with conn.cursor() as cursor:
            for sql in statements:
                cursor.execute(sql)
