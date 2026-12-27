"""Standard Django management command to run a local dev server for a built deployment."""

import os
from pathlib import Path
import subprocess
import sys

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from trees.deployments import deployment_db_path, get_active_deployment


class Command(BaseCommand):
    help = 'Preview a locally built deployment with Django runserver without modifying .env.'

    def add_arguments(self, parser):
        parser.add_argument('slug', help='Deployment slug to preview (e.g. mybranch).')
        parser.add_argument('--port', default='8000', help='Port to bind (default: 8000).')
        parser.add_argument('--addr', default='127.0.0.1', help='Host address to bind (default: 127.0.0.1).')
        parser.add_argument('--noreload', action='store_true', default=False, help='Pass --noreload to runserver.')
        parser.add_argument('--data-dir', dest='data_dir', default=None)
        parser.add_argument('--plugin', dest='plugins', action='append', default=None)

    def handle(self, *args, **options):
        try:
            spec = get_active_deployment(
                options['slug'],
                data_dir=options['data_dir'],
                plugin_specs=options['plugins'],
                stdout=self.stdout,
            )
        except ValueError as ex:
            raise CommandError(str(ex))

        db_name = spec.server.db_name if spec.server else None
        db_path = deployment_db_path(spec.slug, db_name=db_name)
        if not db_path.is_file():
            raise CommandError(
                f'Deployment "{spec.slug}" has not been built yet ({db_path} not found).\n'
                f'Run `python manage.py build_deployment {spec.slug}` first.'
            )

        env = os.environ.copy()
        env['TREEHOSTER_DEPLOYMENT'] = spec.slug
        env['REQUIRE_LOGIN'] = '1' if spec.require_login else '0'
        env['ENABLE_LOGIN'] = '1' if spec.enable_login else '0'
        if options['data_dir']:
            env['TREEHOSTER_DATA_DIR'] = str(Path(options['data_dir']).expanduser().resolve())
        if options['plugins']:
            env['TREEHOSTER_IMPORTER'] = ','.join(options['plugins'])

        manage_py = str(Path(settings.BASE_DIR) / 'manage.py')
        cmd = [sys.executable, manage_py, 'runserver', f'{options["addr"]}:{options["port"]}']
        if options['noreload']:
            cmd.append('--noreload')

        self.stdout.write(
            self.style.SUCCESS(
                f'Previewing "{spec.slug}" ({spec.title}) at http://{options["addr"]}:{options["port"]}/ '
                f'(DB: {db_path})'
            )
        )
        try:
            subprocess.run(cmd, env=env, check=False)
        except KeyboardInterrupt:
            pass
