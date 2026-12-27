"""Standard Django management command to collect, verify, and deploy media files."""

from pathlib import Path
import subprocess

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from trees.importers.media import (
    get_referenced_media_paths,
    run_media_deploy,
    verify_media_integrity,
)


class Command(BaseCommand):
    help = 'Collect media files into MEDIA_ROOT, verify DB media integrity, or push to a remote server.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--remote',
            action='store_true',
            default=False,
            help='Push collected media to the configured remote server/backend (rsync or ImportPlugin.deploy_media).',
        )
        parser.add_argument(
            '--check',
            action='store_true',
            default=False,
            help='Audit all DB-referenced CitationImage paths against MEDIA_ROOT without copying or pushing files.',
        )
        parser.add_argument(
            '--all-files',
            action='store_true',
            default=False,
            help='Sync/deploy all matching files from MediaSource folders instead of only DB-referenced files.',
        )
        parser.add_argument(
            '--no-collect',
            action='store_true',
            default=False,
            help='Skip local collection into MEDIA_ROOT before running --remote deployment.',
        )
        parser.add_argument(
            '--delete',
            action='store_true',
            default=False,
            help='Delete extra files in target directory not present in source (applies to local sync and --all-files remote rsync).',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            default=False,
            help='Preview what would be copied/transferred without modifying local or remote files.',
        )
        parser.add_argument(
            '--source-dir',
            dest='source_dir',
            default=None,
            help='Explicit local source directory (overrides ImportPlugin.get_media_sources()).',
        )
        parser.add_argument(
            '--media-subdir',
            dest='media_subdir',
            default='citations',
            help='Subdirectory under MEDIA_ROOT when using --source-dir (default: citations).',
        )
        parser.add_argument(
            '--host',
            dest='host',
            default=None,
            help='Override remote host/IP for --remote.',
        )
        parser.add_argument(
            '--user',
            dest='user',
            default=None,
            help='Override remote SSH username for --remote.',
        )
        parser.add_argument(
            '--remote-dir',
            dest='remote_dir',
            default=None,
            help='Override remote MEDIA_ROOT directory for --remote.',
        )
        parser.add_argument(
            '--ssh-port',
            dest='ssh_port',
            type=int,
            default=None,
            help='Override remote SSH port for --remote (default: 22).',
        )
        parser.add_argument(
            '--ssh-key',
            dest='ssh_key',
            default=None,
            help='Override SSH private key path for --remote.',
        )
        parser.add_argument(
            '--remote-group',
            dest='remote_group',
            default=None,
            help='Override remote chgrp group name for --remote (pass "" to skip chgrp).',
        )
        parser.add_argument(
            '--data-dir',
            dest='data_dir',
            default=None,
            help='External data directory (overrides TREEHOSTER_DATA_DIR).',
        )
        parser.add_argument(
            '--plugin',
            dest='plugins',
            action='append',
            default=None,
            help='Importer plugin Python file path or dotted module path (repeatable).',
        )

    def handle(self, *args, **options):
        media_root = Path(settings.MEDIA_ROOT)

        if options['check']:
            from trees.deployments import get_active_deployment

            active_dep = get_active_deployment(
                data_dir=options['data_dir'],
                plugin_specs=options['plugins'],
                stdout=self.stdout,
            )
            effective_media_dir = (
                active_dep.server.media_dir
                if (active_dep is not None and active_dep.server is not None)
                else settings.MEDIA_DIR
            )
            referenced = get_referenced_media_paths()
            missing = verify_media_integrity(media_root)
            self.stdout.write(f'MEDIA_URL:  {settings.MEDIA_URL}')
            self.stdout.write(f'MEDIA_ROOT: {media_root}')
            self.stdout.write(f'MEDIA_DIR:  {effective_media_dir}')
            self.stdout.write(
                f'Expected Nginx directive:\n'
                f'  location /media/ {{ alias {effective_media_dir.rstrip("/")}/; }}'
            )
            self.stdout.write(f'DB-referenced media files: {len(referenced)}')
            if missing:
                self.stdout.write(self.style.WARNING(f'Missing in MEDIA_ROOT ({len(missing)}):'))
                for rel in missing[:30]:
                    self.stdout.write(f'  - {rel}')
                if len(missing) > 30:
                    self.stdout.write(f'  ... (+{len(missing) - 30} more)')
            else:
                self.stdout.write(self.style.SUCCESS('All DB-referenced media files exist in MEDIA_ROOT.'))
            return

        referenced_only = not options['all_files']
        mode_tag = 'DRY RUN' if options['dry_run'] else ('REMOTE DEPLOY' if options['remote'] else 'LOCAL SYNC')
        scope_tag = 'DB-referenced only' if referenced_only else 'all source files'
        self.stdout.write(f'[{mode_tag}] Scope: {scope_tag} | MEDIA_ROOT: {media_root}')

        try:
            report = run_media_deploy(
                data_dir=options['data_dir'],
                plugin_specs=options['plugins'],
                media_root=media_root,
                source_dir=options['source_dir'],
                media_subdir=options['media_subdir'],
                referenced_only=referenced_only,
                collect=not options['no_collect'],
                remote=options['remote'],
                delete_extra=options['delete'],
                dry_run=options['dry_run'],
                host=options['host'],
                user=options['user'],
                remote_dir=options['remote_dir'],
                ssh_port=options['ssh_port'],
                ssh_key=options['ssh_key'],
                remote_group=options['remote_group'],
                stdout=self.stdout,
            )
        except (FileNotFoundError, ValueError, subprocess.CalledProcessError) as ex:
            raise CommandError(str(ex))

        if not options['no_collect']:
            self.stdout.write(
                f'  Local collect -> scanned: {report.files_scanned} | '
                f'copied: {report.files_copied} | unchanged: {report.files_unchanged} | '
                f'deleted: {report.files_deleted}'
            )

        if options['remote']:
            self.stdout.write(
                f'  Remote target -> {report.remote_target} | '
                f'files queued/deployed: {report.files_deployed}'
            )

        if report.missing_db_files:
            self.stdout.write(self.style.WARNING(
                f'Missing DB-referenced files ({len(report.missing_db_files)}):'
            ))
            for rel in report.missing_db_files[:20]:
                self.stdout.write(f'  - {rel}')

        for warning in report.warnings:
            self.stdout.write(self.style.WARNING(f'Warning: {warning}'))

        for err in report.errors:
            self.stdout.write(self.style.ERROR(f'Error: {err}'))

        if not report.errors:
            self.stdout.write(self.style.SUCCESS(f'Media deployment ({report.mode}) complete.'))
