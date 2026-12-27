"""Standard Django management command to validate declarative YAML/TOML data & deployment configs."""

from django.core.management.base import BaseCommand, CommandError

from trees.config_loader import validate_data_dir
from trees.importers.base import resolve_data_dir


class Command(BaseCommand):
    help = 'Validate shared config.{yaml,yml,toml} and all deployments under TREEHOSTER_DATA_DIR.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--data-dir',
            dest='data_dir',
            default=None,
            help='Data directory to validate (overrides TREEHOSTER_DATA_DIR).',
        )

    def handle(self, *args, **options):
        data_dir = resolve_data_dir(options['data_dir'])
        if data_dir is None:
            raise CommandError(
                'No data directory configured. Set TREEHOSTER_DATA_DIR in .env or pass --data-dir.'
            )

        repo_config, deployments, errors = validate_data_dir(data_dir)
        cfg_desc = str(repo_config.source_path) if repo_config.source_path else '(convention defaults; no config.yaml/toml)'
        self.stdout.write(f'Data dir     : {data_dir}')
        self.stdout.write(f'Shared config: {cfg_desc}')
        self.stdout.write(f'Deployments  : {len(deployments)} discovered')

        for spec in deployments:
            cfg_name = spec.config_path.name if spec.config_path else 'plugin'
            self.stdout.write(
                f'  - [{spec.slug}] {spec.title} ({spec.domain}) via {cfg_name} — '
                f'{len(spec.import_jobs)} tree(s), {len(spec.pages)} page(s), {len(spec.menu_items)} menu item(s)'
            )

        if errors:
            self.stdout.write(self.style.ERROR(f'\nFound {len(errors)} validation error(s):'))
            for err in errors:
                self.stdout.write(self.style.ERROR(f'  * {err}'))
            raise CommandError('Configuration validation failed.')

        self.stdout.write(self.style.SUCCESS('All configurations are valid.'))
