"""Standard Django management command to scaffold a new TreeHoster deployment profile."""

from django.core.management.base import BaseCommand, CommandError

from trees.deployments import scaffold_deployment
from trees.importers.base import resolve_data_dir
from trees.models import RootScope


class Command(BaseCommand):
    help = 'Scaffold a new deployment directory under <TREEHOSTER_DATA_DIR>/deployments/<slug>/.'

    def add_arguments(self, parser):
        parser.add_argument('slug', help='Short lowercase identifier for the deployment (e.g. myfamily).')
        parser.add_argument('--domain', required=True, help='Primary domain name (e.g. myfamily.example.com).')
        parser.add_argument('--title', required=True, help='Display title for the website.')
        parser.add_argument(
            '--private',
            action='store_true',
            default=False,
            help='Require login to view anything on the site (Private Deployment Mode).',
        )
        parser.add_argument(
            '--root-name',
            default='',
            help='Optional root person spec (e.g. "Jane Doe 1870" or "@I123@").',
        )
        parser.add_argument(
            '--root-scope',
            choices=[RootScope.ALL, RootScope.UPSTREAM, RootScope.DOWNSTREAM],
            default=RootScope.ALL,
            help='Subtree scope around root person (all, upstream, downstream).',
        )
        parser.add_argument(
            '--prune-to-root',
            action='store_true',
            default=False,
            help='Enable build-time pruning of people outside root_scope.',
        )
        parser.add_argument(
            '--owner',
            default='admin',
            help='Owner username for the imported tree (default: admin).',
        )
        parser.add_argument(
            '--gedcom-relpath',
            default='tree.ged',
            help='GEDCOM path relative to TREEHOSTER_DATA_DIR (default: tree.ged).',
        )
        parser.add_argument(
            '--no-pages',
            action='store_true',
            default=False,
            help='Do not create starter Home/About HTML pages or custom menu items.',
        )
        parser.add_argument(
            '--data-dir',
            dest='data_dir',
            default=None,
            help='External data directory (overrides TREEHOSTER_DATA_DIR).',
        )
        parser.add_argument(
            '--format',
            dest='config_format',
            choices=['yaml', 'toml', 'py'],
            default='yaml',
            help='Deployment config format to scaffold (default: yaml).',
        )
        parser.add_argument(
            '--force',
            action='store_true',
            default=False,
            help='Overwrite existing deployment config and starter pages if present.',
        )

    def handle(self, *args, **options):
        data_dir = resolve_data_dir(options['data_dir'])
        if data_dir is None:
            raise CommandError(
                'No data directory configured. Set TREEHOSTER_DATA_DIR in .env or pass --data-dir.'
            )

        try:
            dep_dir = scaffold_deployment(
                data_dir,
                slug=options['slug'],
                domain=options['domain'],
                title=options['title'],
                require_login=options['private'],
                root_name=options['root_name'],
                root_scope=options['root_scope'],
                prune_to_root=options['prune_to_root'],
                owner_username=options['owner'],
                gedcom_relpath=options['gedcom_relpath'],
                include_pages=not options['no_pages'],
                config_format=options['config_format'],
                force=options['force'],
            )
        except (ValueError, FileExistsError) as ex:
            raise CommandError(str(ex))

        cfg_filename = f'deployment.{options["config_format"]}'
        self.stdout.write(self.style.SUCCESS(f'Scaffolded deployment at {dep_dir}'))
        self.stdout.write(
            f'Next steps:\n'
            f'  1. Edit {dep_dir / cfg_filename} (GEDCOM path, root person, server target)\n'
            f'  2. Validate      : python manage.py validate_config\n'
            f'  3. Build locally : python manage.py build_deployment {options["slug"]}\n'
            f'  4. Preview       : python manage.py preview_deployment {options["slug"]}'
        )
