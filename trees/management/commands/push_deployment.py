"""Standard Django management command to push a built deployment (DB + media) to its remote server."""

import subprocess

from django.core.management.base import BaseCommand, CommandError

from trees.deployments import get_active_deployment, push_deployment_remote


class Command(BaseCommand):
    help = 'Push a locally built deployment SQLite DB and DB-referenced media to its remote server.'

    def add_arguments(self, parser):
        parser.add_argument('slug', help='Deployment slug to push (e.g. mybranch).')
        parser.add_argument(
            '--dry-run',
            action='store_true',
            default=False,
            help='Preview rsync and SSH actions without modifying the remote server.',
        )
        parser.add_argument(
            '--db-only',
            action='store_true',
            default=False,
            help='Push only the SQLite database (skip media upload).',
        )
        parser.add_argument(
            '--media-only',
            action='store_true',
            default=False,
            help='Push only DB-referenced media files (skip DB upload, collectstatic, and restart).',
        )
        parser.add_argument(
            '--restart-only',
            action='store_true',
            default=False,
            help='Skip DB/media upload and only run remote collectstatic, clear_cache, and Gunicorn restart.',
        )
        parser.add_argument(
            '--no-restart',
            action='store_true',
            default=False,
            help='Do not restart Gunicorn after uploading.',
        )
        parser.add_argument(
            '--no-static',
            action='store_true',
            default=False,
            help='Skip remote collectstatic.',
        )
        parser.add_argument(
            '--no-cache',
            action='store_true',
            default=False,
            help='Skip remote clear_cache.',
        )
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

        push_db = True
        push_media = True
        collect_static = not options['no_static']
        clear_cache = not options['no_cache']
        restart = not options['no_restart']

        if options['db_only']:
            push_media = False
        elif options['media_only']:
            push_db = False
            collect_static = False
            clear_cache = False
            restart = False
        elif options['restart_only']:
            push_db = False
            push_media = False

        try:
            summary = push_deployment_remote(
                spec,
                push_db=push_db,
                push_media=push_media,
                collect_static=collect_static,
                clear_cache=clear_cache,
                restart=restart,
                dry_run=options['dry_run'],
                stdout=self.stdout,
            )
        except (FileNotFoundError, ValueError, subprocess.CalledProcessError) as ex:
            raise CommandError(str(ex))

        mode_label = 'DRY-RUN ' if summary['dry_run'] else ''
        self.stdout.write(
            self.style.SUCCESS(
                f'{mode_label}Push complete for "{spec.slug}" -> {summary["remote_target"]}: '
                f'db={"yes" if summary["db_pushed"] else "no"}, '
                f'media={summary["media_deployed"]} file(s), '
                f'restarted={"yes" if summary["restarted"] else "no"}.'
            )
        )
        if summary['missing_media']:
            self.stdout.write(
                self.style.WARNING(
                    f'Missing local media files ({len(summary["missing_media"])}): '
                    + ', '.join(summary['missing_media'][:10])
                )
            )
