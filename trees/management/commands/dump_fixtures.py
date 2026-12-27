"""Standard Django management command to dump user/model fixtures safely in pure Python."""

from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from trees.importers.base import resolve_data_dir


DEFAULT_MODELS = ('auth.user',)


class Command(BaseCommand):
    help = 'Dump model fixtures to <TREEHOSTER_DATA_DIR>/fixtures (or --output-dir).'

    def add_arguments(self, parser):
        parser.add_argument(
            '--output-dir',
            dest='output_dir',
            default=None,
            help='Target directory for dumped JSON fixtures (defaults to <TREEHOSTER_DATA_DIR>/fixtures if configured, else ./fixtures).',
        )
        parser.add_argument(
            '--models',
            nargs='+',
            default=list(DEFAULT_MODELS),
            help='Model labels to dump in app_label.model_name format (default: auth.user).',
        )
        parser.add_argument(
            '--force',
            action='store_true',
            default=False,
            help='Allow running when settings.PRODUCTION is True.',
        )

    def handle(self, *args, **options):
        if settings.PRODUCTION and not options['force']:
            raise CommandError('Refusing to dump fixtures in PRODUCTION mode without --force.')

        if options['output_dir']:
            out_dir = Path(options['output_dir']).expanduser()
        else:
            data_dir = resolve_data_dir()
            out_dir = (data_dir / 'fixtures') if data_dir is not None else (Path(settings.BASE_DIR) / 'fixtures')

        out_dir.mkdir(parents=True, exist_ok=True)

        for model_label in options['models']:
            if '.' not in model_label:
                raise CommandError(f'Invalid model label "{model_label}" (expected app_label.model_name).')
            _, model_name = model_label.split('.', 1)
            out_path = out_dir / f'{model_name}.json'
            with open(out_path, 'w', encoding='utf-8') as fp:
                call_command('dumpdata', model_label, indent=2, stdout=fp)
            self.stdout.write(self.style.SUCCESS(f'Dumped {model_label} -> {out_path}'))
