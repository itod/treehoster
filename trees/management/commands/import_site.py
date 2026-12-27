"""Standard Django management command to import Website settings, Pages, Images, and Menu from plugins."""

from django.core.management.base import BaseCommand, CommandError

from trees.importers.site_content import run_site_import


class Command(BaseCommand):
    help = 'Import/refresh Website config, Home & Story Pages, PageImages, and Main Menu from ImportPlugin extensions.'

    def add_arguments(self, parser):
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

    def handle(self, *args, **options):
        try:
            from trees.search import rebuild_search_index, suspend_search_indexing

            with suspend_search_indexing():
                summary = run_site_import(
                    data_dir=options['data_dir'],
                    plugin_specs=options['plugins'],
                    stdout=self.stdout,
                )
            rebuild_search_index(stdout=self.stdout)
        except (FileNotFoundError, ValueError) as ex:
            raise CommandError(str(ex))

        self.stdout.write(
            self.style.SUCCESS(
                f'Site import finished: {summary["pages_upserted"]} page(s), '
                f'{summary["images_upserted"]} image(s), '
                f'{summary["menu_items_synced"]} menu item(s).'
            )
        )
