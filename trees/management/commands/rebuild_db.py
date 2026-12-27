"""Standard Django management command to rebuild the database, load fixtures, and seed enums."""

from pathlib import Path
import shutil
import subprocess
import sys

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connections, transaction

from trees.deployments import get_active_deployment, sync_django_sites_for_deployment
from trees.importers.base import load_plugins, resolve_data_dir, resolve_fixture_paths
from trees.management.commands.seed_enums import seed_domain_enums
from trees.models import Website


class Command(BaseCommand):
    help = 'Drop and recreate the database, regenerate migrations, load fixtures, and seed domain enums.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--force',
            action='store_true',
            default=False,
            help='Required to run when settings.PRODUCTION is True.',
        )
        parser.add_argument(
            '--no-fixtures',
            action='store_true',
            default=False,
            help='Skip loading site/group/user JSON fixtures.',
        )
        parser.add_argument(
            '--data-dir',
            dest='data_dir',
            default=None,
            help='External data directory (overrides TREEHOSTER_DATA_DIR in .env).',
        )
        parser.add_argument(
            '--plugin',
            dest='plugins',
            action='append',
            default=None,
            help='Importer plugin file path or dotted module path (repeatable).',
        )

    def handle(self, *args, **options):
        if settings.PRODUCTION and not options['force']:
            raise CommandError('Refusing to rebuild database in PRODUCTION mode without --force.')

        db_label = settings.TREES_DB_LABEL
        data_dir = resolve_data_dir(options['data_dir'])
        plugins = load_plugins(data_dir=data_dir, plugin_specs=options['plugins'])
        deployment = get_active_deployment(data_dir=data_dir, plugin_specs=options['plugins'])

        self._kill_db(db_label)
        self._create_db(db_label)

        if not options['no_fixtures']:
            self._load_fixtures(db_label, plugins=plugins, data_dir=data_dir, deployment=deployment)

        if deployment is not None:
            sync_django_sites_for_deployment(deployment, using=db_label)

        created = seed_domain_enums(using=db_label)
        Website.objects.using(db_label).filter(id=1).update(status=Website.Status.READY)
        self.stdout.write(self.style.SUCCESS(f'Database rebuilt and ready ({created} enum/website rows seeded).'))

    def _kill_db(self, db_label: str) -> None:
        connections.close_all()
        db_cfg = settings.DATABASES[db_label]
        if not settings.TREES_USE_POSTGRES:
            sqlite_path = Path(db_cfg['NAME'])
            if sqlite_path.exists():
                sqlite_path.unlink()
                self.stdout.write(f'Removed SQLite database: {sqlite_path}')
            sqlite_path.parent.mkdir(parents=True, exist_ok=True)

        if settings.TREES_USE_POSTGRES:
            self._reset_postgres_db(
                db_name=settings.TREES_DB_NAME,
                username=settings.TREES_DB_USERNAME,
            )

    def _reset_postgres_db(self, db_name: str, username: str) -> None:
        sql = (
            f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='{db_name}';\n"
            f"DROP DATABASE IF EXISTS {db_name};\n"
            f"CREATE DATABASE {db_name};\n"
            f"GRANT ALL PRIVILEGES ON DATABASE {db_name} TO {username};\n"
            f"ALTER ROLE {username} SET client_encoding TO 'utf8';\n"
            f"ALTER ROLE {username} SET default_transaction_isolation TO 'read committed';\n"
            f"ALTER ROLE {username} SET timezone TO 'UTC';\n"
        )
        subprocess.run(
            ['psql', f'--username={username}'],
            input=sql,
            text=True,
            check=True,
        )

    def _create_db(self, db_label: str) -> None:
        trees_mig_dir = Path(settings.BASE_DIR) / 'trees' / 'migrations'
        pycache = trees_mig_dir / '__pycache__'
        if pycache.exists():
            shutil.rmtree(pycache)
        for mig_file in trees_mig_dir.glob('[0-9]*.py'):
            mig_file.unlink()

        manage_py = str(Path(settings.BASE_DIR) / 'manage.py')
        subprocess.run([sys.executable, manage_py, 'makemigrations'], check=True)
        subprocess.run(
            [sys.executable, manage_py, 'migrate', f'--database={db_label}', '--run-syncdb'],
            check=True,
        )

    def _load_fixtures(self, db_label: str, *, plugins, data_dir, deployment=None) -> None:
        fixture_names = ('site', 'group', 'user')
        if deployment is not None and not deployment.include_user_fixtures:
            fixture_names = ('site', 'group')
        fixtures = resolve_fixture_paths(
            plugins=plugins,
            data_dir=data_dir,
            fixture_names=fixture_names,
            deployment=deployment,
            stdout=self.stdout,
        )
        with transaction.atomic(using=db_label):
            if any(name == 'site' for name, _ in fixtures):
                from django.contrib.sites.models import Site

                # Remove Django's post-migrate default Site(pk=SITE_ID, domain='example.com')
                # so the open-source site.json fixture never collides on django_site.domain.
                Site.objects.using(db_label).all().delete()
            for name, fixture_path in fixtures:
                self.stdout.write(f'** Loading {name} fixture: {fixture_path}')
                call_command('loaddata', str(fixture_path), database=db_label)
