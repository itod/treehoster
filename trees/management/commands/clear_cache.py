"""Standard Django management command to clear all configured caches."""

from pathlib import Path
import shutil

from django.conf import settings
from django.core.cache import caches
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Clear all configured Django caches (and optionally recreate CACHE_DIR).'

    def add_arguments(self, parser):
        parser.add_argument(
            '--recreate-dir',
            action='store_true',
            default=False,
            help='Remove and recreate settings.CACHE_DIR on disk in addition to clearing Django cache backends.',
        )

    def handle(self, *args, **options):
        cleared = []
        for alias in settings.CACHES:
            caches[alias].clear()
            cleared.append(alias)

        if options['recreate_dir'] and getattr(settings, 'CACHE_DIR', ''):
            cache_dir = Path(settings.CACHE_DIR)
            if cache_dir.exists():
                shutil.rmtree(cache_dir)
            cache_dir.mkdir(parents=True, exist_ok=True)
            self.stdout.write(f'Recreated cache directory: {cache_dir}')

        self.stdout.write(self.style.SUCCESS(f'Cleared caches: {", ".join(cleared)}'))
