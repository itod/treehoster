"""Standard Django management command to list all configured TreeHoster deployments."""

from django.core.management.base import BaseCommand

from trees.deployments import (
    deployment_db_path,
    discover_deployments,
    get_sqlite_referenced_media_paths,
)


class Command(BaseCommand):
    help = 'List all discovered TreeHoster deployments and their local/remote status.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--data-dir',
            dest='data_dir',
            default=None,
            help='External data directory containing deployments/ (overrides TREEHOSTER_DATA_DIR).',
        )
        parser.add_argument(
            '--plugin',
            dest='plugins',
            action='append',
            default=None,
            help='Importer plugin Python file path or dotted module path (repeatable).',
        )

    def handle(self, *args, **options):
        deployments = discover_deployments(
            data_dir=options['data_dir'],
            plugin_specs=options['plugins'],
            stdout=self.stdout,
        )
        if not deployments:
            self.stdout.write(
                'No deployments discovered. Create one with '
                '`python manage.py init_deployment <slug> --domain <domain> --title <title>`.'
            )
            return

        for slug, spec in deployments.items():
            auth_mode = 'PRIVATE (login required)' if spec.require_login else 'PUBLIC (no login)'
            job = spec.import_jobs[0] if spec.import_jobs else None
            if job:
                prune_str = 'pruned' if job.prune_to_root else 'runtime'
                root_desc = f'scope={job.root_scope} ({prune_str})'
                if job.root_person_spec:
                    root_desc += f', root={job.root_person_spec}'
            else:
                root_desc = 'no GEDCOM job configured'

            db_name = spec.server.db_name if spec.server else None
            db_path = deployment_db_path(slug, db_name=db_name)
            if db_path.is_file():
                size_kb = db_path.stat().st_size // 1024
                media_cnt = len(get_sqlite_referenced_media_paths(db_path))
                local_status = f'built ({size_kb} KB, {media_cnt} media ref(s)) -> {db_path}'
            else:
                local_status = 'not built yet'

            if spec.server:
                remote_desc = (
                    f'{spec.server.target_prefix}:{spec.server.project_dir} '
                    f'({spec.server.gunicorn_service})'
                )
            else:
                remote_desc = '(no remote server target)'

            cfg_label = f' ({spec.config_path.name})' if spec.config_path else ''
            self.stdout.write(f'[{slug}] {spec.title} — https://{spec.domain}{cfg_label}')
            self.stdout.write(f'  Auth   : {auth_mode}')
            self.stdout.write(f'  Tree   : {root_desc}')
            self.stdout.write(
                f'  Content: {len(spec.pages)} page(s), {len(spec.page_images)} page image(s), '
                f'{len(spec.menu_items)} top menu item(s), citations={"yes" if spec.include_citations else "no"}'
            )
            self.stdout.write(f'  Local  : {local_status}')
            self.stdout.write(f'  Remote : {remote_desc}')
