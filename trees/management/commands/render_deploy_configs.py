"""Standard Django management command to render Nginx, Gunicorn, and production .env configs."""

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from trees.deployments import discover_deployments, write_deployment_configs
from trees.importers.base import resolve_data_dir


class Command(BaseCommand):
    help = 'Render Nginx, Gunicorn systemd socket/service, and .env.production files for deployment(s).'

    def add_arguments(self, parser):
        parser.add_argument(
            'slug',
            nargs='?',
            default=None,
            help='Deployment slug to render (omit when using --all).',
        )
        parser.add_argument(
            '--all',
            dest='render_all',
            action='store_true',
            default=False,
            help='Render server configs for all discovered deployments.',
        )
        parser.add_argument(
            '--output-dir',
            dest='output_dir',
            default=None,
            help='Optional output directory (defaults to <deployment_dir>/generated/).',
        )
        parser.add_argument(
            '--force',
            action='store_true',
            default=False,
            help='Overwrite existing .env.production (regenerates DJANGO_SECRET_KEY).',
        )
        parser.add_argument('--data-dir', dest='data_dir', default=None)
        parser.add_argument('--plugin', dest='plugins', action='append', default=None)

    def handle(self, *args, **options):
        all_deps = discover_deployments(
            data_dir=options['data_dir'],
            plugin_specs=options['plugins'],
            stdout=self.stdout,
        )
        if not all_deps:
            raise CommandError('No deployments discovered.')

        if options['render_all']:
            targets = list(all_deps.values())
        elif options['slug']:
            slug = options['slug'].strip().lower()
            if slug not in all_deps:
                raise CommandError(
                    f'Unknown deployment "{slug}". Available: {", ".join(sorted(all_deps.keys()))}'
                )
            targets = [all_deps[slug]]
        else:
            raise CommandError('Specify a deployment <slug> or pass --all.')

        data_dir = resolve_data_dir(options['data_dir'])
        for spec in targets:
            if options['output_dir']:
                out_dir = Path(options['output_dir']).expanduser()
                if options['render_all']:
                    out_dir = out_dir / spec.slug
            elif spec.source_dir is not None:
                out_dir = spec.source_dir / 'generated'
            elif data_dir is not None:
                out_dir = data_dir / 'deployments' / spec.slug / 'generated'
            else:
                raise CommandError(
                    f'Cannot determine output directory for "{spec.slug}"; pass --output-dir.'
                )

            written = write_deployment_configs(spec, out_dir, force_env=options['force'])
            self.stdout.write(self.style.SUCCESS(f'Rendered server configs for "{spec.slug}" -> {out_dir}:'))
            for key, path in written.items():
                if key == 'env_skipped':
                    self.stdout.write(f'  - env    : preserved existing {path} (use --force to regenerate)')
                else:
                    self.stdout.write(f'  - {key:<16}: {path}')
